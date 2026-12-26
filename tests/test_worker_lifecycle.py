"""Safe lifecycle tests for the Celery docking task; no chemistry or network work."""
from app.core.security import tenant_active_jobs_key, tenant_daily_metrics_key
from app.workers.docking_tasks import dock_ligand_task


class RecordingRedis:
    def __init__(self):
        self.hash_updates = []
        self.expirations = []
        self.removals = []
        self.closed = False

    @classmethod
    def from_url(cls, *args, **kwargs):
        return cls()

    def hincrby(self, key, field, amount):
        self.hash_updates.append((key, field, amount))

    def expire(self, key, seconds):
        self.expirations.append((key, seconds))

    def zrem(self, key, member):
        self.removals.append((key, member))

    def close(self):
        self.closed = True


def run_validation_failure(monkeypatch, *, smiles, pdb_id, tenant_id, task_id):
    monkeypatch.setattr("app.workers.docking_tasks.redis.Redis", RecordingRedis)
    # Capture the exact instance created by the task.
    original_from_url = RecordingRedis.from_url.__func__

    def make_client(cls, *args, **kwargs):
        created = original_from_url(cls, *args, **kwargs)
        clients.append(created)
        return created

    clients = []
    monkeypatch.setattr(RecordingRedis, "from_url", classmethod(make_client))
    dock_ligand_task.push_request(id=task_id)
    try:
        result = dock_ligand_task.run(
            smiles=smiles,
            pdb_id=pdb_id,
            tenant_id=tenant_id,
            usage_day="2026-12-26",
        )
    finally:
        dock_ligand_task.pop_request()
    return result, clients[0]


def test_worker_validation_failure_records_failed_usage_and_releases_slot(monkeypatch):
    tenant_id = "worker-tenant-a"
    task_id = "worker-task-validation"
    result, client = run_validation_failure(
        monkeypatch,
        smiles="CCO",
        pdb_id="invalid",
        tenant_id=tenant_id,
        task_id=task_id,
    )

    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert result == {"status": "error", "error": "Invalid PDB accession"}
    assert (metrics_key, "failed_jobs", 1) in client.hash_updates
    assert (metrics_key, "compute_seconds", 1) in client.hash_updates
    assert client.expirations == [(metrics_key, 90 * 24 * 60 * 60)]
    assert client.removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert client.closed is True


def test_worker_empty_smiles_still_runs_cleanup_without_loading_chemistry(monkeypatch):
    tenant_id = "worker-tenant-b"
    task_id = "worker-task-empty-smiles"
    result, client = run_validation_failure(
        monkeypatch,
        smiles="",
        pdb_id="1abc",
        tenant_id=tenant_id,
        task_id=task_id,
    )

    assert result == {"status": "error", "error": "SMILES input is empty or too long"}
    assert (tenant_daily_metrics_key(tenant_id, "2026-12-26"), "failed_jobs", 1) in client.hash_updates
    assert client.removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert client.closed is True


def test_worker_metrics_failure_does_not_mask_task_result_or_skip_client_close(monkeypatch):
    clients = []

    class BrokenMetricsRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

        def hincrby(self, key, field, amount):
            raise OSError("private redis connection detail")

    monkeypatch.setattr("app.workers.docking_tasks.redis.Redis", BrokenMetricsRedis)
    dock_ligand_task.push_request(id="worker-task-redis-down")
    try:
        result = dock_ligand_task.run(
            smiles="CCO",
            pdb_id="invalid",
            tenant_id="worker-tenant-outage",
            usage_day="2026-12-26",
        )
    finally:
        dock_ligand_task.pop_request()

    assert result == {"status": "error", "error": "Invalid PDB accession"}
    assert len(clients) == 1
    assert clients[0].closed is True


def test_worker_subprocess_timeout_is_sanitized_and_releases_slot(monkeypatch):
    import subprocess

    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class FakeStreamResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield b"mock receptor data"

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(worker_module.httpx, "stream", lambda *args, **kwargs: FakeStreamResponse())

    def timeout_subprocess(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="mock-obabel", timeout=worker_module.PREPARATION_TIMEOUT_SECONDS)

    monkeypatch.setattr(worker_module.subprocess, "run", timeout_subprocess)
    task_id = "worker-task-timeout"
    tenant_id = "worker-tenant-timeout"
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

    assert result == {"status": "error", "error": "Docking execution timed out"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True


def test_worker_receptor_network_failure_is_sanitized_and_releases_slot(monkeypatch):
    import httpx

    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)

    def fail_stream(*args, **kwargs):
        raise httpx.ConnectError("private endpoint and socket details")

    monkeypatch.setattr(worker_module.httpx, "stream", fail_stream)
    task_id = "worker-task-network-failure"
    tenant_id = "worker-tenant-network-failure"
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

    assert result == {"status": "error", "error": "Docking task failed unexpectedly"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True


def test_worker_subprocess_failure_is_sanitized_and_releases_slot(monkeypatch):
    import subprocess

    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class FakeStreamResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield b"mock receptor data"

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(worker_module.httpx, "stream", lambda *args, **kwargs: FakeStreamResponse())

    def fail_subprocess(*args, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=2,
            cmd="mock-obabel",
            stderr="private command output and filesystem paths",
        )

    monkeypatch.setattr(worker_module.subprocess, "run", fail_subprocess)
    task_id = "worker-task-subprocess-failure"
    tenant_id = "worker-tenant-subprocess-failure"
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

    assert result == {"status": "error", "error": "Docking preparation failed"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True



def test_worker_rejects_receptor_from_oversized_content_length_and_releases_slot(monkeypatch):
    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class OversizedHeaderResponse:
        headers = {"content-length": "9"}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            raise AssertionError("body must not be read when Content-Length exceeds the limit")

    monkeypatch.setattr(worker_module, "MAX_RECEPTOR_BYTES", 8)
    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(worker_module.httpx, "stream", lambda *args, **kwargs: OversizedHeaderResponse())
    monkeypatch.setattr(
        worker_module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("subprocess must not run")),
    )

    task_id = "worker-task-large-content-length"
    tenant_id = "worker-tenant-large-content-length"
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

    assert result == {"status": "error", "error": "Docking task failed unexpectedly"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True


def test_worker_stops_streaming_receptor_after_download_limit_and_releases_slot(monkeypatch):
    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class OversizedStreamResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield b"123456"
            yield b"789"

    monkeypatch.setattr(worker_module, "MAX_RECEPTOR_BYTES", 8)
    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(worker_module.httpx, "stream", lambda *args, **kwargs: OversizedStreamResponse())
    monkeypatch.setattr(
        worker_module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("subprocess must not run")),
    )

    task_id = "worker-task-stream-size-limit"
    tenant_id = "worker-tenant-stream-size-limit"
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

    assert result == {"status": "error", "error": "Docking task failed unexpectedly"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True



def test_worker_rejects_empty_receptor_download_and_releases_slot(monkeypatch):
    import app.workers.docking_tasks as worker_module

    clients = []

    class CapturingRedis(RecordingRedis):
        @classmethod
        def from_url(cls, *args, **kwargs):
            client = cls()
            clients.append(client)
            return client

    class EmptyStreamResponse:
        headers = {"content-length": "0"}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            return iter(())

    monkeypatch.setattr(worker_module.redis, "Redis", CapturingRedis)
    monkeypatch.setattr(worker_module.httpx, "stream", lambda *args, **kwargs: EmptyStreamResponse())
    monkeypatch.setattr(
        worker_module.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("subprocess must not run")),
    )

    task_id = "worker-task-empty-receptor"
    tenant_id = "worker-tenant-empty-receptor"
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

    assert result == {"status": "error", "error": "Docking task failed unexpectedly"}
    assert len(clients) == 1
    metrics_key = tenant_daily_metrics_key(tenant_id, "2026-12-26")
    assert (metrics_key, "failed_jobs", 1) in clients[0].hash_updates
    assert clients[0].removals == [(tenant_active_jobs_key(tenant_id), task_id)]
    assert clients[0].closed is True
