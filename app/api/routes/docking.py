import asyncio
import json
from datetime import datetime, time, timedelta, timezone
from uuid import UUID, uuid4

from celery.result import AsyncResult
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from redis.asyncio import Redis

from app.core.config import settings
from app.core.security import is_valid_pdb_id, parse_tenant_daily_quotas, task_owner_key, tenant_daily_usage_key
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/api/docking", tags=["docking"])

RESERVE_DAILY_JOB_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
if current > tonumber(ARGV[2]) then
    redis.call('DECR', KEYS[1])
    return {0, current - 1}
end
return {1, current}
"""


def daily_quota_for_tenant(tenant_id: str) -> int:
    if settings.DEFAULT_DAILY_JOB_QUOTA < 1:
        raise ValueError("DEFAULT_DAILY_JOB_QUOTA must be positive")
    overrides = parse_tenant_daily_quotas(settings.TENANT_DAILY_JOB_QUOTAS)
    return overrides.get(tenant_id, settings.DEFAULT_DAILY_JOB_QUOTA)


def utc_day_window(now: datetime | None = None) -> tuple[str, int, datetime]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    tomorrow = datetime.combine(current.date() + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return current.date().isoformat(), max(1, int((tomorrow - current).total_seconds())), tomorrow


class DockRequest(BaseModel):
    smiles: str = Field(min_length=1, max_length=4096)
    pdb_id: str
    exhaustiveness: int = Field(default=8, ge=1, le=32)

    @field_validator("pdb_id")
    @classmethod
    def validate_pdb_id(cls, value: str) -> str:
        if not is_valid_pdb_id(value):
            raise ValueError("pdb_id must be a four-character PDB accession")
        return value.lower()


class TaskResponse(BaseModel):
    task_id: str
    status: str
    message: str


async def verify_task_owner(task_id: str, request: Request) -> None:
    """Fail closed when ownership metadata is missing or belongs to another tenant."""
    tenant_id = getattr(request.state, "tenant_id", "_legacy_shared")
    redis_client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        owner = await redis_client.get(task_owner_key(task_id))
    except Exception:
        raise HTTPException(503, "Task ownership service is unavailable") from None
    finally:
        await redis_client.aclose()
    if owner is None or owner != tenant_id:
        # 404 avoids disclosing whether another tenant's task identifier exists.
        raise HTTPException(404, "Docking task not found")


@router.post("/submit", response_model=TaskResponse)
async def submit_docking(req: DockRequest, request: Request):
    tenant_id = getattr(request.state, "tenant_id", "_legacy_shared")
    task_id = str(uuid4())
    try:
        daily_limit = daily_quota_for_tenant(tenant_id)
    except ValueError:
        raise HTTPException(503, "Usage quota configuration is invalid") from None
    usage_day, ttl_seconds, reset_at = utc_day_window()
    usage_key = tenant_daily_usage_key(tenant_id, usage_day)
    redis_client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    quota_reserved = False
    try:
        allowed, used = await redis_client.eval(
            RESERVE_DAILY_JOB_LUA, 1, usage_key, ttl_seconds, daily_limit
        )
        if not allowed:
            raise HTTPException(
                429,
                detail={
                    "error": "daily_job_quota_exceeded",
                    "daily_limit": daily_limit,
                    "used": int(used),
                    "resets_at": reset_at.isoformat(),
                },
                headers={"Retry-After": str(ttl_seconds)},
            )
        quota_reserved = True
        # Persist ownership before enqueueing so a fast worker cannot race the ACL.
        stored = await redis_client.set(
            task_owner_key(task_id),
            tenant_id,
            ex=settings.JOB_OWNERSHIP_TTL_SECONDS,
            nx=True,
        )
        if not stored:
            raise RuntimeError("Unable to reserve task ownership metadata")
    except HTTPException:
        if quota_reserved:
            await redis_client.decr(usage_key)
        raise
    except Exception:
        if quota_reserved:
            try:
                await redis_client.decr(usage_key)
            except Exception:
                pass
        raise HTTPException(503, "Usage and task ownership service is unavailable") from None
    finally:
        await redis_client.aclose()

    try:
        celery_app.send_task(
            "dock_ligand",
            kwargs={
                "smiles": req.smiles,
                "pdb_id": req.pdb_id,
                "exhaustiveness": req.exhaustiveness,
            },
            queue="docking",
            task_id=task_id,
        )
    except Exception:
        cleanup = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            await cleanup.delete(task_owner_key(task_id))
            await cleanup.decr(usage_key)
        except Exception:
            # Redis may also be unavailable during rollback; ownership metadata
            # has a TTL and the daily counter naturally expires at UTC midnight.
            pass
        finally:
            await cleanup.aclose()
        raise HTTPException(503, "Docking queue is unavailable") from None

    return TaskResponse(
        task_id=task_id,
        status="submitted",
        message=f"Poll /api/docking/{task_id} or use SSE at /api/docking/{task_id}/stream",
    )


@router.get("/usage/daily")
async def get_daily_usage(request: Request):
    """Return only the authenticated tenant's own daily submission usage."""
    tenant_id = getattr(request.state, "tenant_id", "_legacy_shared")
    try:
        daily_limit = daily_quota_for_tenant(tenant_id)
    except ValueError:
        raise HTTPException(503, "Usage quota configuration is invalid") from None
    usage_day, _, reset_at = utc_day_window()
    redis_client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        used = int(await redis_client.get(tenant_daily_usage_key(tenant_id, usage_day)) or 0)
    except Exception:
        raise HTTPException(503, "Usage metering service is unavailable") from None
    finally:
        await redis_client.aclose()
    return {
        "period": "UTC day",
        "date": usage_day,
        "jobs_submitted": used,
        "daily_limit": daily_limit,
        "remaining": max(0, daily_limit - used),
        "resets_at": reset_at.isoformat(),
    }


@router.get("/{task_id}")
async def get_docking_status(task_id: str, request: Request):
    try:
        task_id = str(UUID(task_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid task identifier") from None
    await verify_task_owner(task_id, request)
    task = AsyncResult(task_id, app=celery_app)
    response = {"task_id": task_id, "state": task.state}
    if task.state == "PENDING":
        response["message"] = "Task is queued"
    elif task.state == "PROGRESS":
        response["progress"] = task.info
    elif task.state == "SUCCESS":
        response["result"] = task.result
    elif task.state == "FAILURE":
        response["error"] = "Docking task failed"
    return response


@router.get("/{task_id}/stream")
async def stream_docking_status(task_id: str, request: Request):
    """Stream progress only to the tenant that submitted the docking task."""
    try:
        task_id = str(UUID(task_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid task identifier") from None
    await verify_task_owner(task_id, request)

    async def event_generator():
        last_state = None
        while True:
            if await request.is_disconnected():
                break

            task = AsyncResult(task_id, app=celery_app)
            payload = {"task_id": task_id, "state": task.state}
            if task.state == "PROGRESS":
                payload["progress"] = task.info
            elif task.state == "SUCCESS":
                payload["result"] = task.result
            elif task.state == "FAILURE":
                payload["error"] = "Docking task failed"

            current_state = f"{task.state}-{json.dumps(task.info) if task.info else ''}"
            if current_state != last_state:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last_state = current_state

            if task.state in ("SUCCESS", "FAILURE"):
                break
            await asyncio.sleep(2)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
