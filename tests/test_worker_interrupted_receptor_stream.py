"""A receptor stream interrupted mid-download must not reach chemistry tools."""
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


def test_worker_rejects_interrupted_receptor_stream_and_releases_slot(monkeypatch):
    import httpx

    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class InterruptedStreamResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield b"partial mocked CIF content"
            raise httpx.ReadError("simulated interrupted response stream")

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(
        worker_module.httpx,
        "stream",
        lambda *args, **kwargs: InterruptedStreamResponse(),
    )
    monkeypatch.setattr(
        worker_module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("subprocess must not run for an incomplete receptor")
        ),
    )

    task_id = "worker-task-interrupted-receptor"
    tenant_id = "worker-tenant-interrupted-receptor"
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
