"""End to end: the real server, the real CLI (as the agent) and the real worker process.

Run on its own with ``uv run pytest -m e2e`` (about 40 seconds). It starts
``accc serve`` on a free port with a temporary home folder, so it never touches
your own ``.env`` or ``data/``. Short leases make the crash test quick.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import pytest

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[2]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def read_env_file(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def wait_for(check: Callable[[], Any], timeout: float, what: str, interval: float = 0.2) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


@dataclass
class CommandCentre:
    home: Path
    url: str
    env: dict[str, str]
    operator: httpx2.Client
    csrf: str

    def cli(self, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "accc", *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def cli_json(self, *args: str) -> Any:
        result = self.cli(*args, "--json")
        assert result.returncode == 0, result.stderr + result.stdout
        return json.loads(result.stdout)

    def start_worker(self, *args: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [sys.executable, "-m", "accc", "worker", "--poll-interval", "0.5", *args],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def post(self, path: str, body: dict[str, Any]) -> Any:
        response = self.operator.post(path, json=body, headers={"X-ACCC-CSRF": self.csrf})
        assert response.status_code < 300, response.text
        return response.json()

    def approve(self, approval_id: str) -> None:
        self.post(f"/api/approvals/{approval_id}/decision", {"decision": "approve"})

    def job(self, job_id: str) -> dict[str, Any]:
        response = self.operator.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]


@pytest.fixture(scope="module")
def centre(tmp_path_factory: pytest.TempPathFactory) -> Iterator[CommandCentre]:
    home = tmp_path_factory.mktemp("accc-home")
    shutil.copytree(REPO / "config", home / "config")
    shutil.copytree(REPO / "workflows", home / "workflows")
    shutil.copy(REPO / ".env.example", home / ".env.example")
    # Remote providers expire 180 days after their facts were checked; keep the copy current.
    registry = home / "config" / "providers.toml"
    today = time.strftime("%Y-%m-%d")
    registry.write_text(
        re.sub(
            r"(?m)^(verified_on = )\d{4}-\d{2}-\d{2}", rf"\g<1>{today}", registry.read_text("utf-8")
        ),
        encoding="utf-8",
    )
    port = free_port()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ACCC_", "ANTHROPIC_", "CLAUDE_CODE_USE_"))
    }
    env.update(
        ACCC_HOME=str(home),
        ACCC_PORT=str(port),
        ACCC_LEASE_SECONDS="10",
        ACCC_LEASE_SWEEP_SECONDS="1",
        ACCC_HEARTBEAT_INTERVAL_SECONDS="2",
        PYTHONUNBUFFERED="1",
    )
    init = subprocess.run(
        [sys.executable, "-m", "accc", "init"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert init.returncode == 0, init.stderr + init.stdout
    log = (home / "server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "-m", "accc", "serve"], env=env, stdout=log, stderr=subprocess.STDOUT
    )
    url = f"http://127.0.0.1:{port}"
    client = httpx2.Client(base_url=url, timeout=10)
    try:

        def healthy() -> bool:
            assert server.poll() is None, (home / "server.log").read_text(encoding="utf-8")
            try:
                return client.get("/api/health").status_code == 200
            except httpx2.TransportError:
                return False

        wait_for(healthy, 60, "the server to start")
        token = read_env_file(home / ".env")["ACCC_OPERATOR_TOKEN"]
        session = client.post("/api/auth/login", json={"token": token})
        assert session.status_code == 200, session.text
        yield CommandCentre(home, url, env, client, session.json()["csrf_token"])
    finally:
        client.close()
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()


@pytest.fixture(scope="module")
def project(centre: CommandCentre) -> dict[str, Any]:
    channel = centre.post("/api/channels", {"name": "E2E Channel", "kind": "entertainment"})
    return centre.cli_json(  # type: ignore[no-any-return]
        "projects", "create", "--channel", channel["id"], "--title", "E2E short"
    )


def create_job(
    centre: CommandCentre, project: dict[str, Any], workflow: str, *params: str
) -> dict[str, Any]:
    args = ["jobs", "create", "--project", project["id"], "--workflow", workflow]
    for param in params:
        args += ["-p", param]
    job: dict[str, Any] = centre.cli_json(*args)
    assert job["status"] == "awaiting_approval", job
    return job


def test_operator_agent_and_worker(centre: CommandCentre, project: dict[str, Any]) -> None:
    image = create_job(
        centre,
        project,
        "mock.placeholder-image",
        "prompt=a lighthouse at dusk",
        "width=64",
        "height=96",
        "simulate_seconds=0",
    )
    voice = create_job(
        centre,
        project,
        "mock.narration",
        "text=The lighthouse keeper waves. Night falls.",
        "simulate_seconds=0",
    )

    # The agent cannot approve: only the operator's session can.
    agent_token = read_env_file(centre.home / ".env")["ACCC_AGENT_TOKEN"]
    refused = httpx2.post(
        f"{centre.url}/api/approvals/{image['approval_id']}/decision",
        json={"decision": "approve"},
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert refused.status_code == 403
    for job in (image, voice):
        centre.approve(job["approval_id"])

    worker = centre.cli("worker", "--exit-when-idle", "--poll-interval", "0.5", timeout=120)
    assert worker.returncode == 0, worker.stdout + worker.stderr
    for job in (image, voice):
        waited = centre.cli("jobs", "wait", job["id"], "--timeout", "30", "--json")
        assert waited.returncode == 0, waited.stdout + waited.stderr
        assert json.loads(waited.stdout)["status"] == "completed"

    assets = centre.operator.get("/api/assets", params={"project_id": project["id"]}).json()
    assert sorted(a["media_type"] for a in assets) == [
        "application/x-subrip",
        "audio/wav",
        "image/png",
    ]
    png = next(a for a in assets if a["media_type"] == "image/png")
    content = centre.operator.get(png["content_url"]).content
    assert content.startswith(PNG_SIGNATURE)
    assert hashlib.sha256(content).hexdigest() == png["sha256"]

    reviews = centre.operator.get("/api/approvals", params={"status": "pending"}).json()
    assert {r["action"] for r in reviews} == {"accept_result"}
    for review in reviews:
        centre.approve(review["id"])
    statuses = {
        a["status"]
        for a in centre.operator.get("/api/assets", params={"project_id": project["id"]}).json()
    }
    assert statuses == {"approved"}

    overview = centre.cli_json("status")
    assert overview["job_counts"]["completed"] >= 2
    assert overview["pending_approvals"] == 0


def test_a_crashed_worker_loses_its_job_to_the_next_worker(
    centre: CommandCentre, project: dict[str, Any]
) -> None:
    job = create_job(
        centre,
        project,
        "mock.placeholder-image",
        "prompt=slow scene",
        "width=64",
        "height=64",
        "simulate_seconds=6",
    )
    centre.approve(job["approval_id"])
    worker = centre.start_worker()
    try:
        wait_for(lambda: centre.job(job["id"])["status"] == "running", 20, "the job to run")
    finally:
        worker.kill()  # no goodbye: the lease simply stops being renewed
        worker.wait(timeout=10)

    requeued = wait_for(
        lambda: (j := centre.job(job["id"]))["status"] == "queued" and j,
        30,
        "the lease to expire",
    )
    assert any("lease expired" in e["message"] for e in requeued["events"])

    rerun = centre.cli("worker", "--exit-when-idle", "--poll-interval", "0.5", timeout=120)
    assert rerun.returncode == 0, rerun.stdout
    finished = centre.job(job["id"])
    assert finished["status"] == "completed"
    assert finished["attempt"] == 2


def test_cancelling_a_running_job_stops_the_worker(
    centre: CommandCentre, project: dict[str, Any]
) -> None:
    job = create_job(
        centre,
        project,
        "mock.placeholder-image",
        "prompt=never mind",
        "width=64",
        "height=64",
        "simulate_seconds=30",
    )
    centre.approve(job["approval_id"])
    worker = centre.start_worker("--exit-when-idle")
    try:
        wait_for(lambda: centre.job(job["id"])["status"] == "running", 20, "the job to run")
        cancelled = centre.cli("jobs", "cancel", job["id"], "--reason", "changed my mind")
        assert cancelled.returncode == 0, cancelled.stdout + cancelled.stderr
        output, _ = worker.communicate(timeout=20)  # stops at its next heartbeat
    finally:
        if worker.poll() is None:
            worker.kill()
    assert worker.returncode == 0, output
    final = centre.job(job["id"])
    assert final["status"] == "cancelled"
    assert final["cancel_reason"] == "changed my mind"
    assert final["assets"] == []


HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
def test_approved_media_renders_into_a_vertical_short(
    centre: CommandCentre, project: dict[str, Any]
) -> None:
    image = create_job(
        centre, project, "mock.placeholder-image", "prompt=a fox", "simulate_seconds=0"
    )
    voice = create_job(
        centre,
        project,
        "mock.narration",
        "text=A fox runs. The snow is deep.",
        "simulate_seconds=0",
    )
    for job in (image, voice):
        centre.approve(job["approval_id"])
    worker = centre.cli("worker", "--exit-when-idle", "--poll-interval", "0.5", timeout=120)
    assert worker.returncode == 0, worker.stdout + worker.stderr
    files: dict[str, str] = {}
    for job in (image, voice):
        finished = centre.job(job["id"])
        assert finished["status"] == "completed", finished
        review = centre.operator.get("/api/approvals", params={"subject_id": job["id"]}).json()
        centre.approve(next(a["id"] for a in review if a["action"] == "accept_result"))
        files.update({a["role"]: a["id"] for a in finished["assets"]})

    # Rendering runs on the local CPU provider, which only the operator can switch on.
    agent_token = read_env_file(centre.home / ".env")["ACCC_AGENT_TOKEN"]
    refused = httpx2.patch(
        f"{centre.url}/api/providers/local-cpu",
        json={"enabled": True},
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert refused.status_code == 403
    switched = centre.operator.patch(
        "/api/providers/local-cpu", json={"enabled": True}, headers={"X-ACCC-CSRF": centre.csrf}
    )
    assert switched.status_code == 200, switched.text

    render = centre.cli_json(
        "jobs", "create", "--project", project["id"], "--workflow", "editing.vertical-short",
        "-p", "quality=draft",
        "--input", f"images={files['image']}",
        "--input", f"narration={files['narration']}",
        "--input", f"captions={files['captions']}",
    )  # fmt: skip
    assert render["status"] == "awaiting_approval", render
    centre.approve(render["approval_id"])
    worker = centre.cli("worker", "--exit-when-idle", "--poll-interval", "0.5", timeout=300)
    assert worker.returncode == 0, worker.stdout + worker.stderr
    waited = centre.cli("jobs", "wait", render["id"], "--timeout", "60", "--json")
    assert waited.returncode == 0, waited.stdout + waited.stderr
    finished = centre.job(render["id"])
    assert finished["status"] == "completed", finished
    by_role = {a["role"]: a for a in finished["assets"]}
    assert by_role["video"]["media_type"] == "video/mp4"
    video = centre.operator.get(by_role["video"]["content_url"]).content
    assert video[4:8] == b"ftyp"
    report = centre.operator.get(by_role["report"]["content_url"]).json()
    assert report["passed"], report
    assert report["inputs"]["images"] == 1


def fake_kaggle_cli(folder: Path) -> Path:
    """A launcher for the stand-in Kaggle CLI used by the worker tests."""
    fake = REPO / "cloud-workers" / "shared" / "tests" / "fixtures" / "fake_kaggle.py"
    if sys.platform == "win32":
        launcher = folder / "fake-kaggle.cmd"
        launcher.write_text(f'@"{sys.executable}" "{fake}" %*\r\n', encoding="utf-8")
    else:
        launcher = folder / "fake-kaggle"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)
    return launcher


def kaggle_env(centre: CommandCentre, folder: Path) -> dict[str, str]:
    """Kaggle switched on, and a worker environment that talks to the stand-in."""
    state = folder / "kaggle-state"
    state.mkdir()
    switched = centre.operator.patch(
        "/api/providers/kaggle-free", json={"enabled": True}, headers={"X-ACCC-CSRF": centre.csrf}
    )
    assert switched.status_code == 200, switched.text
    return {
        **centre.env,
        "ACCC_KAGGLE_USERNAME": "tester",
        "ACCC_KAGGLE_CLI": str(fake_kaggle_cli(folder)),
        "ACCC_KAGGLE_POLL_SECONDS": "0.2",
        "FAKE_KAGGLE_STATE": str(state),
        "FAKE_KAGGLE_MODE": "ok",
    }


def test_scene_images_come_back_from_kaggle(
    centre: CommandCentre, project: dict[str, Any], tmp_path: Path
) -> None:
    env = kaggle_env(centre, tmp_path)
    job = centre.cli_json(
        "jobs", "create", "--project", project["id"], "--workflow", "image.sdxl-scenes",
        "-p", 'scenes=["a red fox at the treeline", "fresh snow at dawn"]', "-p", "seed=11",
    )  # fmt: skip
    assert job["status"] == "awaiting_approval", job
    centre.approve(job["approval_id"])

    worker = subprocess.run(
        [sys.executable, "-m", "accc", "worker", "--exit-when-idle", "--poll-interval", "0.5"],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert worker.returncode == 0, worker.stdout + worker.stderr
    finished = centre.job(job["id"])
    assert finished["status"] == "completed", finished
    images = sorted(finished["assets"], key=lambda a: a["filename"])
    assert [(a["filename"], a["role"], a["media_type"]) for a in images] == [
        ("scene_01.png", "images", "image/png"),
        ("scene_02.png", "images", "image/png"),
    ]
    assert [a["metadata"]["seed"] for a in images] == [11, 12]
    assert finished["metrics"]["gpu"] == "Tesla T4"
    state = Path(env["FAKE_KAGGLE_STATE"])
    pushed = json.loads((state / "state.json").read_text(encoding="utf-8"))
    assert pushed["metadata"]["is_private"] == "true"  # the notebook on Kaggle is private
    assert pushed["job"]["prompts"][0].startswith("a red fox at the treeline, ")
    # Decide its own review, so the tests that count the waiting approvals can run after it.
    (review,) = centre.operator.get(
        "/api/approvals", params={"subject_id": job["id"], "status": "pending"}
    ).json()
    centre.approve(review["id"])


@pytest.mark.skipif(sys.platform == "win32", reason="sends Ctrl+C the way Linux and macOS do")
def test_a_closed_worker_picks_its_kaggle_run_up_again(
    centre: CommandCentre, project: dict[str, Any], tmp_path: Path
) -> None:
    env = kaggle_env(centre, tmp_path)
    state = Path(env["FAKE_KAGGLE_STATE"]) / "state.json"
    job = centre.cli_json(
        "jobs", "create", "--project", project["id"], "--workflow", "image.sdxl-scenes",
        "-p", 'scenes=["a red fox at the treeline"]', "-p", "seed=21",
    )  # fmt: skip
    centre.approve(job["approval_id"])
    command = [sys.executable, "-m", "accc", "worker", "--exit-when-idle", "--poll-interval", "0.5"]

    # The worker is closed (Ctrl+C) while Kaggle is still working on the images.
    worker = subprocess.Popen(
        command, env={**env, "FAKE_KAGGLE_MODE": "still_running"}, start_new_session=True
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if state.exists() and json.loads(state.read_text())["polls"] >= 2:
                break
            time.sleep(0.2)
        worker.send_signal(signal.SIGINT)
        worker.wait(timeout=30)
    finally:
        worker.kill()
    assert centre.job(job["id"])["status"] == "queued"

    # Started again, it waits for that run instead of paying for another one.
    again = subprocess.run(
        command, env=env, capture_output=True, text=True, timeout=120, check=False
    )
    assert again.returncode == 0, again.stdout + again.stderr
    finished = centre.job(job["id"])
    assert (finished["status"], finished["attempt"]) == ("completed", 2), finished
    assert finished["assets"][0]["metadata"]["seed"] == 21
    assert json.loads(state.read_text())["pushes"] == 1
    (review,) = centre.operator.get(
        "/api/approvals", params={"subject_id": job["id"], "status": "pending"}
    ).json()
    centre.approve(review["id"])


# -- Milestone 4: the production pipeline through the agent's CLI --------------------------

KOKORO_MODELS = os.environ.get("ACCC_TEST_KOKORO_MODELS")
HAS_KOKORO = bool(KOKORO_MODELS) and (REPO / "tools" / "kokoro" / ".venv").is_dir()

PIPELINE_SCENES = [
    {
        "narration": "A red fox stops in a silent field and tilts its head.",
        "visual": "a red fox listening in a snowy field at dawn",
    },
    {
        "narration": "Then it leaps high and dives nose first into the snow.",
        "visual": "a red fox mid-leap above deep snow",
    },
]


def draft_through_the_cli(centre: CommandCentre, folder: Path, title: str) -> dict[str, Any]:
    """Operator request -> agent project, source, script -> approval -> storyboard -> approval."""
    channel = centre.post("/api/channels", {"name": f"{title} channel", "kind": "entertainment"})
    request = centre.post(
        "/api/requests", {"channel_id": channel["id"], "title": title, "brief": "Mousing."}
    )
    assert request["id"] in [
        r["id"] for r in centre.cli_json("requests", "list", "--status", "open")
    ]
    project = centre.cli_json("requests", "start", request["id"])
    source = centre.cli_json(
        "sources", "add", "--project", project["id"],
        "--url", "https://example.org/fox", "--title", "How foxes hunt",
    )  # fmt: skip
    script_file = folder / "script.json"
    script_file.write_text(
        json.dumps(
            {
                "title": title,
                "body": " ".join(s["narration"] for s in PIPELINE_SCENES),
                "claims": [
                    {"text": "Foxes dive into snow to catch mice", "source_ids": [source["id"]]}
                ],
            }
        ),
        encoding="utf-8",
    )
    script = centre.cli_json(
        "scripts", "create", "--project", project["id"], "--file", str(script_file)
    )
    assert script["status"] == "pending_approval", script
    centre.approve(script["approval_id"])
    waited = centre.cli("scripts", "wait", script["id"], "--timeout", "20")
    assert waited.returncode == 0 and "approved" in waited.stdout, waited.stdout + waited.stderr

    board_file = folder / "storyboard.json"
    board_file.write_text(
        json.dumps({"script_id": script["id"], "style": "watercolour", "scenes": PIPELINE_SCENES}),
        encoding="utf-8",
    )
    board = centre.cli_json(
        "storyboards", "create", "--project", project["id"], "--file", str(board_file)
    )
    centre.approve(board["approval_id"])
    assert centre.cli("storyboards", "wait", board["id"], "--timeout", "20").returncode == 0
    switched = centre.operator.patch(
        "/api/providers/local-cpu", json={"enabled": True}, headers={"X-ACCC-CSRF": centre.csrf}
    )
    assert switched.status_code == 200, switched.text
    return {"channel": channel, "request": request, "project": project, "storyboard": board}


def approve_everything_pending(centre: CommandCentre) -> int:
    pending = centre.operator.get("/api/approvals", params={"status": "pending"}).json()
    for approval in pending:
        centre.approve(approval["id"])
    return len(pending)


def test_the_agent_drafts_and_produces_through_the_cli(
    centre: CommandCentre, tmp_path: Path
) -> None:
    made = draft_through_the_cli(centre, tmp_path, "Snow fox drafts")
    production = centre.cli_json(
        "storyboards", "produce", made["storyboard"]["id"], "--images", "placeholder"
    )
    assert production["stage"] == "awaiting_approval", production
    assert len(production["image_job_ids"]) == len(PIPELINE_SCENES)
    shown = centre.cli("productions", "show", production["id"])
    assert "awaiting_approval" in shown.stdout and production["narration_job_id"] in shown.stdout
    # Nothing is decided yet, so waiting gives up (and says why) instead of hanging.
    waited = centre.cli(
        "productions", "wait", production["id"], "--timeout", "1", "--interval", "0.5"
    )
    assert waited.returncode != 0 and "timed out" in (waited.stdout + waited.stderr)
    # The agent cannot approve its own work.
    agent_token = read_env_file(centre.home / ".env")["ACCC_AGENT_TOKEN"]
    pending = centre.operator.get("/api/approvals", params={"status": "pending"}).json()
    refused = httpx2.post(
        f"{centre.url}/api/approvals/{pending[0]['id']}/decision",
        json={"decision": "approve"},
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert refused.status_code == 403
    for approval in pending:  # leave the queue clean for the next test
        centre.post(f"/api/approvals/{approval['id']}/decision", {"decision": "reject"})


def tone_wav(seconds: float = 4.0, rate: int = 44100) -> bytes:
    import io
    import math
    import struct
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(
            b"".join(
                struct.pack("<hh", v, v)
                for v in (
                    int(8000 * math.sin(2 * math.pi * 220 * n / rate))
                    for n in range(int(seconds * rate))
                )
            )
        )
    return buffer.getvalue()


@pytest.mark.skipif(
    not HAS_KOKORO,
    reason="set ACCC_TEST_KOKORO_MODELS and run `uv run accc tools install` for the full pipeline",
)
def test_a_short_goes_from_request_to_approval(centre: CommandCentre, tmp_path: Path) -> None:
    made = draft_through_the_cli(centre, tmp_path, "Snow fox full")
    project = made["project"]

    # The operator adds a track to the library; the agent picks it for the video.
    meta = json.dumps(
        {
            "title": "Test chord",
            "licence": "CC0 1.0",
            "commercial_use": "allowed",
            "source_url": "https://example.org/chord",
            "verified_on": "2026-12-01",
        }
    )
    content = tone_wav()
    added = centre.operator.put(
        "/api/library/files/chord.wav",
        params={"meta": meta},
        content=content,
        headers={
            "X-ACCC-CSRF": centre.csrf,
            "Content-Type": "audio/wav",
            "X-ACCC-SHA256": hashlib.sha256(content).hexdigest(),
        },
    )
    assert added.status_code == 201, added.text
    music = centre.cli_json("library", "use", added.json()["id"], "--project", project["id"])
    production = centre.cli_json(
        "storyboards", "produce", made["storyboard"]["id"], "--music", music["id"]
    )
    assert production["settings"]["moving_scenes"] is True

    tools_env = {
        **kaggle_env(centre, tmp_path),
        "ACCC_TOOLS_DIR": str(REPO / "tools"),
        "ACCC_MODELS_DIR": str(KOKORO_MODELS),
    }

    def run_worker() -> None:
        result = subprocess.run(
            [sys.executable, "-m", "accc", "worker", "--exit-when-idle", "--poll-interval", "0.5"],
            env=tools_env,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    assert approve_everything_pending(centre) == 2
    run_worker()  # real Kokoro narration, and pictures from the stand-in for Kaggle
    assert approve_everything_pending(centre) == 2  # review results
    ready = centre.cli(
        "productions", "wait", production["id"], "--until", "ready", "--timeout", "30"
    )
    assert ready.returncode == 0, ready.stdout + ready.stderr

    # Moving scenes (Milestone 8): the pictures travel to Kaggle inside the script and come
    # back as clips. One is kept, the other scene stays a picture.
    moving = centre.cli_json(
        "productions", "animate", production["id"], "--action", "1=The fox tilts its head"
    )
    assert moving["stage"] == "clips_approval", moving
    assert approve_everything_pending(centre) == 1
    run_worker()
    clip_job = centre.job(moving["clip_job_ids"][0])
    assert clip_job["status"] == "completed", clip_job
    clips = [a for a in clip_job["assets"] if a["role"] == "clips"]
    assert len(clips) == len(PIPELINE_SCENES) and clip_job["metrics"]["clips"] == len(clips)
    assert approve_everything_pending(centre) == 1
    centre.cli_json("productions", "takes", production["id"], "--clip", "2=still")
    again = centre.cli(
        "productions", "wait", production["id"], "--until", "ready", "--timeout", "30"
    )
    assert again.returncode == 0, again.stdout + again.stderr

    rendered = centre.cli_json("productions", "render", production["id"])
    assert rendered["stage"] == "render_approval", rendered
    assert approve_everything_pending(centre) == 1
    run_worker()  # real FFmpeg render with scene timing and the music bed
    video_ready = centre.cli(
        "productions", "wait", production["id"], "--until", "video", "--timeout", "60"
    )
    assert video_ready.returncode == 0, video_ready.stdout + video_ready.stderr

    finished = centre.job(rendered["render_job_id"])
    by_role = {a["role"]: a for a in finished["assets"]}
    report = centre.operator.get(by_role["report"]["content_url"]).json()
    assert report["passed"] and report["scene_timing"] == "narration", report
    assert report["music"]["relative_db"] == -18
    assert [scene["source"] for scene in report["scenes"]] == ["clip", "picture"], report
    saved = centre.cli_json("assets", "download", by_role["video"]["id"], "--to", str(tmp_path))
    assert Path(saved["path"]).read_bytes()[4:8] == b"ftyp"

    # The quality reviewer reports through the CLI; the operator completes the checklist.
    report_file = tmp_path / "review.json"
    report_file.write_text(
        json.dumps({"summary": "Fine.", "recommendation": "approve", "findings": []}),
        encoding="utf-8",
    )
    video_id = by_role["video"]["id"]
    checklist = centre.cli_json("reviews", "report", video_id, "--file", str(report_file))
    assert not checklist["complete"]
    keys = [i["key"] for i in checklist["items"] if i["kind"] == "manual"]
    updated = centre.operator.put(
        f"/api/assets/{video_id}/editorial",
        json={"answers": dict.fromkeys(keys, True), "synthetic_media": False},
        headers={"X-ACCC-CSRF": centre.csrf},
    )
    assert updated.json()["complete"], updated.text
    assert approve_everything_pending(centre) == 1  # the video itself
    done = centre.cli_json("productions", "show", production["id"])
    assert done["stage"] == "done", done
    final = centre.cli_json("projects", "show", project["id"])
    assert final["status"] == "approved" and final["requests"][0]["status"] == "done"

    # Publishing (Milestone 6): the agent can see YouTube's state, and an upload to a channel
    # that is not connected is refused in plain words. Connecting is the operator's.
    youtube = centre.cli_json("youtube", "status")
    assert youtube["configured"] is False and youtube["accounts"] == []
    refused = centre.cli(
        "uploads", "prepare", "--asset", video_id, "--title", "Snow fox", "--tag", "fox"
    )
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "connect the channel" in refused.stdout + refused.stderr
    assert centre.cli_json("uploads", "list", "--project", project["id"]) == []

    # Characters (Milestone 5): the agent creates one through the CLI and sees it listed.
    channel_id = project["channel_id"]
    pip = centre.cli_json(
        "characters", "create", "--channel", channel_id, "--name", "Pip",
        "--description", "a small round blue robot with a yellow antenna",
    )  # fmt: skip
    assert pip["name"] == "Pip" and pip["current_version"] is None
    listed = centre.cli_json("characters", "list", "--channel", channel_id)
    assert [c["id"] for c in listed] == [pip["id"]]
    shown = centre.cli("characters", "show", pip["id"])
    assert shown.returncode == 0 and "approved version: none yet" in shown.stdout
