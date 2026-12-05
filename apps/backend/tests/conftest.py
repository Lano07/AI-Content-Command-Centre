"""Shared fixtures for the backend tests.

Every test gets its own project home (a copy of ``config/`` and ``workflows/``
in a temporary folder), its own SQLite database and its own app instance, so
tests never touch the real ``.env``, ``data/`` or each other.

- ``start_app(**settings)`` starts an app; tests that change config files first
  edit ``home`` and then call it. ``app_client`` is a default app.
- ``operator`` / ``agent`` / ``worker`` are clients that send that role's token.
- ``flow`` has short-hands for the common steps (channel -> project -> job -> ...).
- ``clock`` moves time forward (lease expiry, session expiry, stale verification).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from accc import timeutil
from accc.api.app import create_app
from accc.config import Settings, load_settings
from accc.database.migrate import upgrade
from accc.database.session import Database
from accc.services.runtime import Runtime
from accc_worker.context import JobContext
from accc_worker.handlers import get_handler
from accc_worker.protocol import JobManifest

REPO = Path(__file__).resolve().parents[3]
TOKENS = {
    "operator": "test-operator-token-0123456789abcdefghij",
    "agent": "test-agent-token-0123456789abcdefghijklmn",
    "worker": "test-worker-token-0123456789abcdefghijklm",
}
SECRET_KEY = "test-secret-key-0123456789abcdefghijklmnop"
BASE_URL = "http://127.0.0.1:8000"
_real_utcnow = timeutil.utcnow


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No setting may leak in from the developer's shell."""
    for name in list(os.environ):
        if name.startswith(("ACCC_", "ANTHROPIC_", "CLAUDE_CODE_USE_")):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def tokens() -> dict[str, str]:
    return dict(TOKENS)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A private project home that a test may modify before starting the app."""
    root = tmp_path / "home"
    shutil.copytree(REPO / "config", root / "config")
    shutil.copytree(REPO / "workflows", root / "workflows")
    refresh_verification_dates(root / "config" / "providers.toml")
    return root


def refresh_verification_dates(path: Path) -> None:
    """Pretend the real registry's facts were checked today.

    Remote providers are refused 180 days after their check, which is right in real use but
    would make these tests fail on a calendar date. Tests of that rule use their own entries.
    """
    today = datetime.now(UTC).date().isoformat()
    text = re.sub(
        r"(?m)^(verified_on = )\d{4}-\d{2}-\d{2}", rf"\g<1>{today}", path.read_text("utf-8")
    )
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def make_settings(home: Path) -> Callable[..., Settings]:
    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "environment": "test",
            "home": home,
            "data_dir": home / "data",
            "dashboard_dist": home / "no-dashboard",
            "secret_key": SECRET_KEY,
            "operator_token": TOKENS["operator"],
            "agent_token": TOKENS["agent"],
            "worker_token": TOKENS["worker"],
            # The background sweep would race with tests that move the clock; tests
            # trigger lease expiry explicitly instead (claim or run_maintenance).
            "lease_sweep_seconds": 600,
            # Likewise, tests run queued YouTube uploads themselves (run_uploads).
            "upload_poll_seconds": 600,
        }
        values.update(overrides)
        return load_settings(**values)

    return factory


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


def migrate(settings: Settings) -> None:
    settings.ensure_directories()
    db = Database(settings.sqlalchemy_url)
    try:
        upgrade(db.engine, settings.backups_path)
    finally:
        db.dispose()


class Clock:
    """Replaces ``accc.timeutil.utcnow`` so tests can jump forward in time."""

    def __init__(self) -> None:
        self.offset = timedelta(0)

    def now(self) -> datetime:
        return _real_utcnow() + self.offset

    def advance(self, seconds: float) -> None:
        self.offset += timedelta(seconds=seconds)

    def reset(self) -> None:
        self.offset = timedelta(0)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(timeutil, "utcnow", clock.now)
    return clock


class AppStarter:
    """Starts apps on demand and stops them all at the end of the test."""

    def __init__(self, make_settings: Callable[..., Settings]) -> None:
        self.make_settings = make_settings
        self.running: list[TestClient] = []

    def __call__(self, **overrides: Any) -> TestClient:
        settings = self.make_settings(**overrides)
        migrate(settings)
        client = TestClient(create_app(settings), base_url=BASE_URL)
        client.__enter__()
        self.running.append(client)
        return client

    def stop(self, client: TestClient) -> None:
        if client in self.running:
            self.running.remove(client)
            client.__exit__(None, None, None)

    def stop_all(self) -> None:
        for client in reversed(list(self.running)):
            self.stop(client)


@pytest.fixture
def start_app(make_settings: Callable[..., Settings]) -> Iterator[AppStarter]:
    starter = AppStarter(make_settings)
    yield starter
    starter.stop_all()


@pytest.fixture
def app_client(start_app: AppStarter) -> TestClient:
    return start_app()


def runtime_of(client: TestClient) -> Runtime:
    return client.app.state.runtime  # type: ignore[attr-defined,no-any-return]


@pytest.fixture
def runtime(app_client: TestClient) -> Runtime:
    return runtime_of(app_client)


class RoleClient:
    """A test client that sends one role's bearer token with every request."""

    def __init__(self, client: TestClient, token: str) -> None:
        self.client = client
        self.token = token

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.token}", **kwargs.pop("headers", {})}
        return self.client.request(method, path, headers=headers, **kwargs)

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self.request("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Any:
        return self.request("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self.request("DELETE", path, **kwargs)


def role_clients(client: TestClient) -> dict[str, RoleClient]:
    return {role: RoleClient(client, token) for role, token in TOKENS.items()}


@pytest.fixture
def operator(app_client: TestClient) -> RoleClient:
    return RoleClient(app_client, TOKENS["operator"])


@pytest.fixture
def agent(app_client: TestClient) -> RoleClient:
    return RoleClient(app_client, TOKENS["agent"])


@pytest.fixture
def worker(app_client: TestClient) -> RoleClient:
    return RoleClient(app_client, TOKENS["worker"])


IMAGE_PARAMS = {"prompt": "a fox in the snow", "width": 64, "height": 96, "simulate_seconds": 0}
NARRATION_PARAMS = {"text": "Hello there. How are you today?", "simulate_seconds": 0}


class Flow:
    """Short-hands for the common steps. Each asserts the step succeeded."""

    def __init__(self, client: TestClient, workdir: Path) -> None:
        roles = role_clients(client)
        self.client = client
        self.operator, self.agent, self.worker = roles["operator"], roles["agent"], roles["worker"]
        self.workdir = workdir
        self._project_id: str | None = None
        self._channel_count = 0

    @property
    def runtime(self) -> Runtime:
        return runtime_of(self.client)

    # -- setup ---------------------------------------------------------------------
    def channel(self, **fields: Any) -> dict[str, Any]:
        self._channel_count += 1
        body = {"name": f"Test Channel {self._channel_count}", "kind": "entertainment", **fields}
        response = self.operator.post("/api/channels", json=body)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def project(self, channel_id: str | None = None, **fields: Any) -> dict[str, Any]:
        if channel_id is None:
            channel_id = self.channel()["id"]
        body = {"channel_id": channel_id, "title": "Test project", **fields}
        response = self.agent.post("/api/projects", json=body)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def default_project(self) -> str:
        if self._project_id is None:
            self._project_id = self.project()["id"]
        return self._project_id

    def create_job(
        self,
        workflow: str = "mock.placeholder-image",
        parameters: dict[str, Any] | None = None,
        project_id: str | None = None,
        **fields: Any,
    ) -> Any:
        """POST /api/jobs and return the raw response."""
        if parameters is None:
            parameters = NARRATION_PARAMS if workflow.startswith("mock.narration") else IMAGE_PARAMS
        body = {
            "project_id": project_id or self.default_project(),
            "workflow_id": workflow,
            "parameters": parameters,
            **fields,
        }
        return self.agent.post("/api/jobs", json=body)

    def job(self, workflow: str = "mock.placeholder-image", **kwargs: Any) -> dict[str, Any]:
        response = self.create_job(workflow, **kwargs)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def decide(self, approval_id: str, decision: str = "approve", note: str = "") -> Any:
        return self.operator.post(
            f"/api/approvals/{approval_id}/decision", json={"decision": decision, "note": note}
        )

    def approve(self, approval_id: str) -> dict[str, Any]:
        response = self.decide(approval_id)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def queued_job(self, workflow: str = "mock.placeholder-image", **kwargs: Any) -> dict[str, Any]:
        job = self.job(workflow, **kwargs)
        assert job["status"] == "awaiting_approval", job
        self.approve(job["approval_id"])
        job = self.get_job(job["id"])
        assert job["status"] == "queued", job
        return job

    def get_job(self, job_id: str) -> dict[str, Any]:
        response = self.agent.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def events(self, job_id: str) -> list[tuple[str | None, str]]:
        return [(e["from_status"], e["to_status"]) for e in self.get_job(job_id)["events"]]

    # -- worker protocol -----------------------------------------------------------------
    def claim_response(
        self, worker_id: str = "test-worker", providers: list[str] | None = None, **fields: Any
    ) -> Any:
        body = {
            "worker_id": worker_id,
            "providers": providers or ["mock"],
            "engines": ["mock"],
            "protocol": "accc.job/1",
            **fields,
        }
        return self.worker.post("/api/worker/claim", json=body)

    def claim(self, worker_id: str = "test-worker", providers: list[str] | None = None) -> Any:
        """The manifest of the claimed job, or None when nothing is waiting."""
        response = self.claim_response(worker_id, providers)
        assert response.status_code in (200, 204), response.text
        return None if response.status_code == 204 else response.json()

    @staticmethod
    def lease(manifest: dict[str, Any]) -> dict[str, str]:
        return {"X-ACCC-Lease": manifest["lease"]["token"]}

    def heartbeat(
        self, manifest: dict[str, Any], phase: str = "running", progress: float = 0.5
    ) -> Any:
        return self.worker.post(
            f"/api/worker/jobs/{manifest['job_id']}/heartbeat",
            json={"phase": phase, "progress": progress, "message": "working"},
            headers=self.lease(manifest),
        )

    def upload(
        self,
        manifest: dict[str, Any],
        filename: str,
        content: bytes,
        role: str,
        media_type: str,
        checksum: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        sent = {
            **self.lease(manifest),
            "Content-Type": media_type,
            "X-ACCC-Output-Role": role,
            "X-ACCC-SHA256": sha256(content) if checksum is None else checksum,
            **(headers or {}),
        }
        return self.worker.put(
            f"/api/worker/jobs/{manifest['job_id']}/outputs/{filename}",
            content=content,
            headers=sent,
        )

    def complete(self, manifest: dict[str, Any], outputs: list[dict[str, Any]]) -> Any:
        return self.worker.post(
            f"/api/worker/jobs/{manifest['job_id']}/complete",
            json={"outputs": outputs, "metrics": {"runtime_seconds": 0.1}, "log_tail": "done"},
            headers=self.lease(manifest),
        )

    def fail(
        self, manifest: dict[str, Any], code: str = "transient_error", retryable: bool = True
    ) -> Any:
        return self.worker.post(
            f"/api/worker/jobs/{manifest['job_id']}/fail",
            json={"error": {"code": code, "message": "it broke"}, "retryable": retryable},
            headers=self.lease(manifest),
        )

    def produce(self, manifest: dict[str, Any]) -> list[dict[str, Any]]:
        """Run the real mock handler. Returns completion entries plus ``content`` bytes."""
        parsed = JobManifest.from_dict(manifest)  # also checks the protocol contract
        handler = get_handler(parsed.workflow.engine, parsed.workflow.key)
        assert handler is not None, parsed.workflow.key
        folder = self.workdir / "work" / f"{manifest['job_id']}-{manifest['attempt']}"
        folder.mkdir(parents=True, exist_ok=True)
        produced = handler(JobContext(manifest=parsed, workdir=folder))
        outputs = []
        for item in produced:
            content = item.path.read_bytes()
            outputs.append(
                {
                    "filename": item.path.name,
                    "role": item.role,
                    "media_type": item.media_type,
                    "sha256": sha256(content),
                    "size": len(content),
                    "metadata": item.metadata,
                    "content": content,
                }
            )
        return outputs

    @staticmethod
    def entries(outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Completion entries without the file bytes."""
        return [{k: v for k, v in o.items() if k != "content"} for o in outputs]

    def upload_all(self, manifest: dict[str, Any], outputs: list[dict[str, Any]]) -> None:
        for output in outputs:
            response = self.upload(
                manifest,
                output["filename"],
                output["content"],
                output["role"],
                output["media_type"],
            )
            assert response.status_code == 201, response.text

    def run_job(self, manifest: dict[str, Any]) -> dict[str, Any]:
        """Do what a worker does: heartbeat, produce, upload, complete."""
        assert self.heartbeat(manifest).status_code == 200
        outputs = self.produce(manifest)
        assert self.heartbeat(manifest, "uploading", 0.9).status_code == 200
        self.upload_all(manifest, outputs)
        response = self.complete(manifest, self.entries(outputs))
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]


@pytest.fixture
def make_flow(tmp_path: Path) -> Callable[[TestClient], Flow]:
    return lambda client: Flow(client, tmp_path)


@pytest.fixture
def flow(app_client: TestClient, make_flow: Callable[[TestClient], Flow]) -> Flow:
    return make_flow(app_client)


# -- extra registry entries for policy tests ---------------------------------------------

TEST_REGISTRY = """
[[providers]]
id = "test-remote"
name = "Test remote free provider"
kind = "cloud_notebook"
execution = "remote"
transport = "http_pull"
cost_class = "free"
integration_status = "available"
capabilities = ["image"]
source = "https://example.org/free-tier"
verified_on = {today}

[[providers]]
id = "test-trial"
name = "Test trial provider"
kind = "hosted_api"
execution = "remote"
transport = "http_pull"
cost_class = "trial"
integration_status = "available"
capabilities = ["image"]
source = "https://example.org/trial-terms"
verified_on = {today}

[[models]]
id = "test-unreviewed"
name = "Model whose licence was not reviewed"
capability = "image"
commercial_use = "unknown"
"""

ANY_PROVIDER = ["mock", "test-remote", "test-trial", "comfy-partner-nodes", "colab-free"]


def add_test_registry(home: Path) -> None:
    """Extra providers, a model and workflows that exercise every policy rule."""
    today = datetime.now(UTC).date().isoformat()
    with (home / "config" / "providers.toml").open("a", encoding="utf-8") as handle:
        handle.write(TEST_REGISTRY.format(today=today))
    base = json.loads(
        (home / "workflows" / "mock" / "placeholder-image.v1.json").read_text(encoding="utf-8")
    )
    folder = home / "workflows" / "test"
    folder.mkdir()
    variants = {
        "test.any-provider": {"providers": ANY_PROVIDER},
        "test.non-commercial": {"model": "flux2-klein-9b"},
        "test.unreviewed": {"model": "test-unreviewed"},
    }
    for key, changes in variants.items():
        data = {**base, "key": key, "name": key, **changes}
        (folder / f"{key}.v1.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def policy_flow(home: Path, start_app: AppStarter, make_flow: Callable[[TestClient], Flow]) -> Flow:
    """A flow whose registry also has the test providers, model and workflows above."""
    add_test_registry(home)
    return make_flow(start_app())
