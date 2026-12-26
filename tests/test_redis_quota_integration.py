"""Run the production Lua reservation scripts against a real Redis service."""
import os
import uuid

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.api.routes.docking import (
    RESERVE_CONCURRENT_JOB_LUA,
    RESERVE_DAILY_JOB_LUA,
)
from app.core.security import tenant_active_jobs_key, tenant_daily_usage_key


@pytest_asyncio.fixture
async def redis_client():
    client = Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/15"),
        decode_responses=True,
    )
    await client.flushdb()
    try:
        assert await client.ping()
        yield client
    finally:
        await client.flushdb()
        await client.aclose()


@pytest.mark.asyncio
async def test_daily_quota_lua_allows_limit_then_rejects_without_overcount(redis_client):
    key = f"test:daily:{uuid.uuid4()}"
    first = await redis_client.eval(RESERVE_DAILY_JOB_LUA, 1, key, 3600, 2)
    second = await redis_client.eval(RESERVE_DAILY_JOB_LUA, 1, key, 3600, 2)
    third = await redis_client.eval(RESERVE_DAILY_JOB_LUA, 1, key, 3600, 2)

    assert first == [1, 1]
    assert second == [1, 2]
    assert third == [0, 2]
    assert await redis_client.get(key) == "2"
    assert await redis_client.ttl(key) > 0


@pytest.mark.asyncio
async def test_concurrency_lua_enforces_cap_and_releases_capacity(redis_client):
    key = f"test:active:{uuid.uuid4()}"
    now = 1_900_000_000
    first_id, second_id, third_id = "task-a", "task-b", "task-c"

    first = await redis_client.eval(
        RESERVE_CONCURRENT_JOB_LUA, 1, key, now, now + 60, 2, first_id, 3600
    )
    second = await redis_client.eval(
        RESERVE_CONCURRENT_JOB_LUA, 1, key, now, now + 60, 2, second_id, 3600
    )
    third = await redis_client.eval(
        RESERVE_CONCURRENT_JOB_LUA, 1, key, now, now + 60, 2, third_id, 3600
    )

    assert first == [1, 1]
    assert second == [1, 2]
    assert third == [0, 2]
    assert await redis_client.zcard(key) == 2

    await redis_client.zrem(key, first_id)
    retry = await redis_client.eval(
        RESERVE_CONCURRENT_JOB_LUA, 1, key, now, now + 60, 2, third_id, 3600
    )
    assert retry == [1, 2]
    assert await redis_client.zcard(key) == 2


@pytest.mark.asyncio
async def test_expired_concurrency_leases_are_pruned_atomically(redis_client):
    key = f"test:active-expired:{uuid.uuid4()}"
    await redis_client.zadd(key, {"expired-task": 99})
    result = await redis_client.eval(
        RESERVE_CONCURRENT_JOB_LUA, 1, key, 100, 160, 1, "new-task", 3600
    )

    assert result == [1, 1]
    assert await redis_client.zrange(key, 0, -1) == ["new-task"]


@pytest.mark.asyncio
async def test_daily_and_concurrency_counters_are_isolated_by_tenant(redis_client):
    day = "2026-12-26"
    tenant_a_daily = tenant_daily_usage_key("lab-a", day)
    tenant_b_daily = tenant_daily_usage_key("lab-b", day)
    tenant_a_active = tenant_active_jobs_key("lab-a")
    tenant_b_active = tenant_active_jobs_key("lab-b")

    await redis_client.eval(RESERVE_DAILY_JOB_LUA, 1, tenant_a_daily, 3600, 5)
    await redis_client.zadd(tenant_a_active, {"task-a": 1})

    assert await redis_client.get(tenant_a_daily) == "1"
    assert await redis_client.get(tenant_b_daily) is None
    assert await redis_client.zcard(tenant_a_active) == 1
    assert await redis_client.zcard(tenant_b_active) == 0
