"""Malformed receptor response metadata must fail closed and clean up safely."""
import pytest

from app.core.security import tenant_active_jobs_key, tenant_daily_metrics_key
from app.workers.docking_tasks import dock_ligand_task


class RecordingRedis:
    def __init__(self):
        self.hash_updates = []
        self.removals = []
        self.closed = False

    @classmethod
    def from_url(cls, *args, **kwargs):
        return cls()

    def hincrby(self, key, field, amount):
        self.hash_updates.append((key, field, amount))

    def expire(self, key, seconds):
        pass

    def zrem(self, key, member):
        self.removals.append((key, member))

    def close(self):
        self.closed = True


@pytest.mark.parametrize(
    "content_length",
    ["not-a-number", "-1", "+1", " 1", "1 ", "١"],
)
def test_worker_rejects_malformed_content_length_and_releases_slot(
    monkeypatch, content_length
):
    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class MalformedHeaderResponse:
        headers = {"content-length": content_length}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            raise AssertionError("body must not be read with malformed Content-Length")

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(
        worker_module.httpx,
        "stream",
        lambda *args, **kwargs: MalformedHeaderResponse(),
    )
    monkeypatch.setattr(
        worker_module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("subprocess must not run")
        ),
    )

    task_id = "worker-task-malformed-content-length"
    tenant_id = "worker-tenant-malformed-content-length"
    dock_ligand_task.push_request(id=task_id)
    try:
        result = dock_ligand_task.run(
            smiles="CCO",
            pdb_id="1abc",
            tenant_id=tenant_id,
            usage_day="2026-12-26",
        )
    finally:
        dock_ligand_task.pop_request()

    assert result == {
        "status": "error",
        "error": "Docking task failed unexpectedly",
    }
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True
