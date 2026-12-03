from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from uuid import UUID, uuid4
import os

from redis.asyncio import Redis

from app.core.config import settings
from app.core.security import is_valid_pdb_id, task_owner_key
import asyncio
import json
from celery.result import AsyncResult
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/api/docking", tags=["docking"])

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

@router.post("/submit", response_model=TaskResponse)
async def submit_docking(req: DockRequest, request: Request):
    # ارسال تسک با اسم (بدون ایمپورت کردن کدهای سنگین meeko)
    tenant_id = getattr(request.state, "tenant_id", "_legacy_shared")
    task_id = str(uuid4())
    redis_client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        # Persist ownership before enqueueing so a fast worker cannot race the ACL.
        stored = await redis_client.set(
            task_owner_key(task_id), tenant_id, ex=settings.JOB_OWNERSHIP_TTL_SECONDS, nx=True
        )
        if not stored:
            raise RuntimeError("Unable to reserve task ownership metadata")
    except Exception:
        await redis_client.aclose()
        raise HTTPException(503, "Task ownership service is unavailable") from None
    await redis_client.aclose()
    try:
        task = celery_app.send_task(
        "dock_ligand",
        kwargs={
            "smiles": req.smiles,
            "pdb_id": req.pdb_id,
            "exhaustiveness": req.exhaustiveness,
        },
        queue="docking",
    )
    return TaskResponse(
        task_id=task.id,
        status="submitted",
        message=f"Poll /api/docking/{task.id} or use SSE at /api/docking/{task.id}/stream",
    )

@router.get("/{task_id}")
async def get_docking_status(task_id: str):
    try:
        task_id = str(UUID(task_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid task identifier") from None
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
    """SSE endpoint برای مشاهده پیشرفت داکینگ به صورت زنده"""
    try:
        task_id = str(UUID(task_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid task identifier") from None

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
                payload["error"] = str(task.info)
            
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