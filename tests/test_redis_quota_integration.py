"""Run the production Lua reservation scripts against a real Redis service."""
import asyncio
import os
import uuid
from types import SimpleNamespace

from fastapi import HTTPException

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.api.routes.docking import (
    RESERVE_CONCURRENT_JOB_LUA,
    RESERVE_DAILY_JOB_LUA,
    verify_task_owner,
    get_docking_status,
    stream_docking_status,
    submit_docking,
    DockRequest,
    utc_day_window,
)
from app.core.config import settings
from app.core.security import (
    task_owner_key,
    tenant_active_jobs_key,
    tenant_daily_usage_key,
)


@pytest_asyncio.fixture
async def redis_client(monkeypatch):
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/15")
    monkeypatch.setattr(settings, "REDIS_URL", redis_url)
    client = Redis.from_url(
        redis_url,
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


@pytest.mark.asyncio
async def test_task_owner_allows_only_the_submitting_tenant(redis_client):
    task_id = str(uuid.uuid4())
    await redis_client.set(task_owner_key(task_id), "lab-a", ex=3600)

    await verify_task_owner(task_id, SimpleNamespace(state=SimpleNamespace(tenant_id="lab-a")))

    with pytest.raises(HTTPException) as exc:
        await verify_task_owner(
            task_id, SimpleNamespace(state=SimpleNamespace(tenant_id="lab-b"))
        )
    assert exc.value.status_code == 404
    assert exc.value.detail == "Docking task not found"


@pytest.mark.asyncio
async def test_task_owner_fails_closed_for_missing_or_expired_metadata(redis_client):
    task_id = str(uuid.uuid4())
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-a"))

    with pytest.raises(HTTPException) as missing:
        await verify_task_owner(task_id, request)
    assert missing.value.status_code == 404

    await redis_client.set(task_owner_key(task_id), "lab-a", ex=1)
    await asyncio.sleep(1.1)

    with pytest.raises(HTTPException) as expired:
        await verify_task_owner(task_id, request)
    assert expired.value.status_code == 404



@pytest.mark.asyncio
async def test_task_owner_returns_service_unavailable_when_redis_fails(monkeypatch):
    class BrokenRedis:
        @classmethod
        def from_url(cls, *args, **kwargs):
            return cls()

        async def get(self, key):
            raise OSError("private redis connection detail")

        async def aclose(self):
            return None

    monkeypatch.setattr("app.api.routes.docking.Redis", BrokenRedis)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-a"))

    with pytest.raises(HTTPException) as exc:
        await verify_task_owner(str(uuid.uuid4()), request)

    assert exc.value.status_code == 503
    assert exc.value.detail == "Task ownership service is unavailable"



@pytest.mark.asyncio
async def test_status_route_rejects_another_tenant_before_reading_celery(
    redis_client, monkeypatch
):
    task_id = str(uuid.uuid4())
    await redis_client.set(task_owner_key(task_id), "lab-a", ex=3600)

    def unexpected_async_result(*args, **kwargs):
        raise AssertionError("Celery result must not be read for a different tenant")

    monkeypatch.setattr("app.api.routes.docking.AsyncResult", unexpected_async_result)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-b"))

    with pytest.raises(HTTPException) as exc:
        await get_docking_status(task_id, request)

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_status_route_reads_celery_only_after_owner_check(redis_client, monkeypatch):
    task_id = str(uuid.uuid4())
    await redis_client.set(task_owner_key(task_id), "lab-a", ex=3600)

    class PendingTask:
        state = "PENDING"

    def fake_async_result(received_id, app):
        assert received_id == task_id
        return PendingTask()

    monkeypatch.setattr("app.api.routes.docking.AsyncResult", fake_async_result)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-a"))

    response = await get_docking_status(task_id, request)

    assert response == {"task_id": task_id, "state": "PENDING", "message": "Task is queued"}


@pytest.mark.asyncio
async def test_sse_route_rejects_another_tenant_before_stream_creation(redis_client):
    task_id = str(uuid.uuid4())
    await redis_client.set(task_owner_key(task_id), "lab-a", ex=3600)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-b"))

    with pytest.raises(HTTPException) as exc:
        await stream_docking_status(task_id, request)

    assert exc.value.status_code == 404



@pytest.mark.asyncio
async def test_submit_reserves_tenant_usage_and_owner_before_queueing(
    redis_client, monkeypatch
):
    tenant_id = "lab-submit-success"
    monkeypatch.setattr(settings, "DEFAULT_DAILY_JOB_QUOTA", 3)
    monkeypatch.setattr(settings, "DEFAULT_MAX_CONCURRENT_JOBS", 2)
    monkeypatch.setattr(settings, "JOB_OWNERSHIP_TTL_SECONDS", 3600)
    queued = {}

    def fake_send_task(name, kwargs, queue, task_id):
        queued.update(name=name, kwargs=kwargs, queue=queue, task_id=task_id)

    monkeypatch.setattr("app.api.routes.docking.celery_app.send_task", fake_send_task)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id=tenant_id))
    response = await submit_docking(
        DockRequest(smiles="CCO", pdb_id="1abc", exhaustiveness=4), request
    )

    assert response.status == "submitted"
    assert queued["name"] == "dock_ligand"
    assert queued["queue"] == "docking"
    assert queued["kwargs"]["tenant_id"] == tenant_id
    assert queued["kwargs"]["smiles"] == "CCO"
    assert response.task_id == queued["task_id"]
    assert await redis_client.get(task_owner_key(response.task_id)) == tenant_id

    day, _, _ = utc_day_window()
    assert await redis_client.get(tenant_daily_usage_key(tenant_id, day)) == "1"
    assert await redis_client.zscore(tenant_active_jobs_key(tenant_id), response.task_id) is not None


@pytest.mark.asyncio
async def test_submit_queue_failure_rolls_back_owner_quota_and_concurrency(
    redis_client, monkeypatch
):
    tenant_id = "lab-submit-rollback"
    monkeypatch.setattr(settings, "DEFAULT_DAILY_JOB_QUOTA", 3)
    monkeypatch.setattr(settings, "DEFAULT_MAX_CONCURRENT_JOBS", 2)
    monkeypatch.setattr(settings, "JOB_OWNERSHIP_TTL_SECONDS", 3600)

    attempted = {}

    def fail_send_task(*args, **kwargs):
        attempted.update(kwargs)
        raise OSError("private broker connection detail")

    monkeypatch.setattr("app.api.routes.docking.celery_app.send_task", fail_send_task)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id=tenant_id))

    with pytest.raises(HTTPException) as exc:
        await submit_docking(
            DockRequest(smiles="CCO", pdb_id="1abc", exhaustiveness=4), request
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == "Docking queue is unavailable"
    day, _, _ = utc_day_window()
    assert await redis_client.get(tenant_daily_usage_key(tenant_id, day)) == "0"
    assert await redis_client.zcard(tenant_active_jobs_key(tenant_id)) == 0
    assert attempted["task_id"]
    assert await redis_client.get(task_owner_key(attempted["task_id"])) is None


@pytest.mark.asyncio
async def test_submit_rejects_daily_quota_without_overcounting(redis_client, monkeypatch):
    tenant_id = "lab-submit-quota"
    monkeypatch.setattr(settings, "DEFAULT_DAILY_JOB_QUOTA", 1)
    monkeypatch.setattr(settings, "DEFAULT_MAX_CONCURRENT_JOBS", 2)
    day, _, _ = utc_day_window()
    usage_key = tenant_daily_usage_key(tenant_id, day)
    await redis_client.set(usage_key, 1, ex=3600)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id=tenant_id))

    with pytest.raises(HTTPException) as exc:
        await submit_docking(
            DockRequest(smiles="CCO", pdb_id="1abc", exhaustiveness=4), request
        )

    assert exc.value.status_code == 429
    assert exc.value.detail["error"] == "daily_job_quota_exceeded"
    assert await redis_client.get(usage_key) == "1"
    assert await redis_client.zcard(tenant_active_jobs_key(tenant_id)) == 0



@pytest.mark.asyncio
async def test_submit_concurrency_rejection_reverses_daily_reservation(
    redis_client, monkeypatch
):
    tenant_id = "lab-submit-concurrency"
    monkeypatch.setattr(settings, "DEFAULT_DAILY_JOB_QUOTA", 5)
    monkeypatch.setattr(settings, "DEFAULT_MAX_CONCURRENT_JOBS", 1)
    day, _, _ = utc_day_window()
    usage_key = tenant_daily_usage_key(tenant_id, day)
    active_key = tenant_active_jobs_key(tenant_id)
    await redis_client.zadd(active_key, {"already-running": 4_000_000_000})
    request = SimpleNamespace(state=SimpleNamespace(tenant_id=tenant_id))

    def unexpected_enqueue(*args, **kwargs):
        raise AssertionError("A rejected request must never be enqueued")

    monkeypatch.setattr("app.api.routes.docking.celery_app.send_task", unexpected_enqueue)

    with pytest.raises(HTTPException) as exc:
        await submit_docking(
            DockRequest(smiles="CCO", pdb_id="1abc", exhaustiveness=4), request
        )

    assert exc.value.status_code == 429
    assert exc.value.detail["error"] == "concurrent_job_limit_exceeded"
    assert await redis_client.get(usage_key) == "0"
    assert await redis_client.zcard(active_key) == 1


@pytest.mark.asyncio
async def test_submit_returns_sanitized_503_when_redis_is_unavailable(monkeypatch):
    class BrokenRedis:
        @classmethod
        def from_url(cls, *args, **kwargs):
            return cls()

        async def eval(self, *args, **kwargs):
            raise OSError("private redis connection detail")

        async def aclose(self):
            return None

    monkeypatch.setattr("app.api.routes.docking.Redis", BrokenRedis)
    request = SimpleNamespace(state=SimpleNamespace(tenant_id="lab-submit-redis-down"))

    with pytest.raises(HTTPException) as exc:
        await submit_docking(
            DockRequest(smiles="CCO", pdb_id="1abc", exhaustiveness=4), request
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == "Usage and task ownership service is unavailable"
    assert "private redis connection detail" not in str(exc.value.detail)
