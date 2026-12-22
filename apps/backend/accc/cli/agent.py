"""Agent commands: what Claude Code (or you) can do through the API with the agent token.

Every command accepts ``--json`` for machine-readable output. None of them can
approve anything: approvals are decided by the operator in the dashboard.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

import typer

from accc.cli.client import ApiClient, ApiError, default_server
from accc.cli.output import fail, print_json, print_table
from accc.config import get_settings

channels_app = typer.Typer(help="Channels (read-only for the agent).", no_args_is_help=True)
projects_app = typer.Typer(help="Projects.", no_args_is_help=True)
jobs_app = typer.Typer(help="Generation jobs.", no_args_is_help=True)
approvals_app = typer.Typer(
    help="Approvals (read-only: decide them in the dashboard).", no_args_is_help=True
)
assets_app = typer.Typer(help="Generated files.", no_args_is_help=True)
providers_app = typer.Typer(help="Providers and models (read-only).", no_args_is_help=True)
workflows_app = typer.Typer(help="Workflows (read-only).", no_args_is_help=True)

JsonFlag = Annotated[bool, typer.Option("--json", help="Print JSON")]
ServerOption = Annotated[str | None, typer.Option(help="Command centre URL", envvar="ACCC_SERVER")]

TERMINAL = {"completed", "failed", "cancelled", "blocked_by_policy"}


@contextmanager
def api(server: str | None) -> Iterator[ApiClient]:
    get_settings.cache_clear()
    settings = get_settings()
    if settings.agent_token is None:
        fail("ACCC_AGENT_TOKEN is not set: run `uv run accc init`")
    client = ApiClient(server or default_server(settings), settings.agent_token.get_secret_value())
    try:
        yield client
    except ApiError as error:
        prefix = f"HTTP {error.status}: " if error.status else ""
        fail(f"{prefix}{error}")
    finally:
        client.close()


def _emit(data: Any, as_json: bool, render: Callable[[Any], None]) -> None:
    if as_json:
        print_json(data)
    else:
        render(data)


def _parse_inputs(items: list[str]) -> list[dict[str, str]]:
    inputs = []
    for item in items:
        role, sep, asset_id = item.partition("=")
        if not sep or not role.strip() or not asset_id.strip():
            fail(f"--input must look like role=asset-id, got '{item}'")
        inputs.append({"role": role.strip(), "asset_id": asset_id.strip()})
    return inputs


def _parse_params(params: list[str], params_json: str | None) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if params_json:
        try:
            loaded = json.loads(params_json)
        except json.JSONDecodeError as error:
            fail(f"--params-json is not valid JSON: {error}", code=2)
        if not isinstance(loaded, dict):
            fail("--params-json must be a JSON object", code=2)
        values.update(loaded)
    seen: dict[str, list[Any]] = {}
    for item in params:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            fail(f"--param must look like name=value, got '{item}'", code=2)
        try:
            value = json.loads(raw)  # numbers, true/false, null, "quoted text"
        except json.JSONDecodeError:
            value = raw  # plain text
        seen.setdefault(key, []).append(value)
    for key, found in seen.items():
        # Repeating a name makes a list, which avoids quoting JSON in PowerShell:
        # -p scenes="a fox" -p scenes="fresh snow"
        values[key] = found[0] if len(found) == 1 else found
    return values


# -- status -------------------------------------------------------------------------------


def status(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Overview: job counts, pending approvals, workers online."""
    with api(server) as client:
        data = client.get("/system/status")

    def render(d: dict[str, Any]) -> None:
        counts = {k: v for k, v in d["job_counts"].items() if v}
        typer.echo(f"version {d['version']}  database {d['database_revision']}")
        typer.echo(f"jobs: {counts or 'none'}")
        typer.echo(
            f"pending approvals: {d['pending_approvals']}  workers online: "
            f"{d['workers_online']}  providers enabled: {d['providers_enabled']}"
        )

    _emit(data, as_json, render)


# -- channels ---------------------------------------------------------------------------------


@channels_app.command("list")
def channels_list(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """List channels."""
    with api(server) as client:
        data = client.get("/channels")
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("name", "NAME", 30),
                ("kind", "KIND", 14),
                ("audience", "AUDIENCE", 14),
                ("monetised", "MONETISED", 9),
            ],
        ),
    )


# -- projects -----------------------------------------------------------------------------------


@projects_app.command("list")
def projects_list(
    channel: Annotated[str | None, typer.Option(help="Channel id")] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List projects (newest first)."""
    with api(server) as client:
        data = client.get("/projects", channel_id=channel)
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("title", "TITLE", 40),
                ("format", "FORMAT", 8),
                ("status", "STATUS", 18),
                ("channel_id", "CHANNEL", 30),
            ],
        ),
    )


@projects_app.command("create")
def projects_create(
    channel: Annotated[str, typer.Option(help="Channel id")],
    title: Annotated[str, typer.Option(help="Project title")],
    format: Annotated[str, typer.Option(help="short | episode | clip | other")] = "short",
    brief: Annotated[str, typer.Option(help="What the piece is about")] = "",
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Create a project in a channel."""
    with api(server) as client:
        data = client.post(
            "/projects", {"channel_id": channel, "title": title, "format": format, "brief": brief}
        )
    _emit(data, as_json, lambda d: typer.echo(f"created project {d['id']}: {d['title']}"))


@projects_app.command("show")
def projects_show(project_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Show a project with its jobs, files and approvals."""
    with api(server) as client:
        data = client.get(f"/projects/{project_id}")

    def render(d: dict[str, Any]) -> None:
        typer.echo(f"{d['title']}  [{d['status']}]  channel: {d['channel']['name']}")
        if d["brief"]:
            typer.echo(f"brief: {d['brief']}")
        typer.echo("\njobs:")
        print_table(
            d["jobs"],
            [
                ("id", "ID", 30),
                ("title", "TITLE", 30),
                ("status", "STATUS", 18),
                ("workflow_id", "WORKFLOW", 30),
            ],
        )
        typer.echo("\nfiles:")
        print_table(
            d["assets"],
            [
                ("id", "ID", 30),
                ("role", "ROLE", 12),
                ("filename", "FILE", 24),
                ("status", "STATUS", 15),
            ],
        )

    _emit(data, as_json, render)


# -- jobs ------------------------------------------------------------------------------------------


def _render_job(d: dict[str, Any]) -> None:
    typer.echo(f"{d['id']}  {d['title']}")
    typer.echo(
        f"status: {d['status']}  attempt {d['attempt']}/{d['max_attempts']}  "
        f"progress {round(d['progress'] * 100)}% {d['progress_message']}"
    )
    typer.echo(f"workflow: {d['workflow_id']}  provider: {d['provider_id']}")
    for reason in d.get("policy_reasons") or []:
        typer.echo(f"  refused: {reason['message']}")
    for warning in d.get("policy_warnings") or []:
        typer.echo(f"  warning: {warning['message']}")
    if d.get("error_code"):
        typer.echo(f"error: {d['error_code']}: {d['error_message']}")
    if d["status"] == "awaiting_approval":
        typer.echo("waiting for the operator to approve it in the dashboard")


@jobs_app.command("list")
def jobs_list(
    status: Annotated[list[str] | None, typer.Option(help="Filter by status (repeatable)")] = None,
    project: Annotated[str | None, typer.Option(help="Project id")] = None,
    limit: Annotated[int, typer.Option(help="Maximum rows")] = 50,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List jobs (newest first)."""
    with api(server) as client:
        data = client.get("/jobs", status=status, project_id=project, limit=limit)
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("title", "TITLE", 28),
                ("status", "STATUS", 18),
                ("attempt", "TRY", 3),
                ("provider_id", "PROVIDER", 12),
                ("progress_message", "NOTE", 30),
            ],
        ),
    )


@jobs_app.command("create")
def jobs_create(
    project: Annotated[str, typer.Option(help="Project id")],
    workflow: Annotated[str, typer.Option(help="Workflow id or key, e.g. mock.placeholder-image")],
    param: Annotated[
        list[str] | None,
        typer.Option(
            "--param", "-p", help="Parameter as name=value (repeatable); values are JSON if valid"
        ),
    ] = None,
    params_json: Annotated[
        str | None, typer.Option(help="All parameters as one JSON object")
    ] = None,
    title: Annotated[str, typer.Option(help="Short label for the job")] = "",
    provider: Annotated[
        str | None, typer.Option(help="Provider id (default: workflow's first)")
    ] = None,
    priority: Annotated[int, typer.Option(help="-10 (low) to 10 (high)")] = 0,
    input_: Annotated[
        list[str] | None,
        typer.Option(
            "--input",
            "-i",
            help="Input file as role=asset-id (repeatable, in order), e.g. images=ast_...",
        ),
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Create a generation job. It waits for the operator's approval before it can run."""
    body = {
        "project_id": project,
        "workflow_id": workflow,
        "parameters": _parse_params(param or [], params_json),
        "title": title,
        "priority": priority,
        "provider_id": provider,
        "inputs": _parse_inputs(input_ or []),
    }
    with api(server) as client:
        data = client.post("/jobs", body)
    _emit(data, as_json, _render_job)
    if data["status"] == "blocked_by_policy":
        raise typer.Exit(1)


@jobs_app.command("show")
def jobs_show(job_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Show a job with its history and files."""
    with api(server) as client:
        data = client.get(f"/jobs/{job_id}")

    def render(d: dict[str, Any]) -> None:
        _render_job(d)
        typer.echo("\nhistory:")
        print_table(
            d["events"],
            [
                ("at", "TIME", 27),
                ("to_status", "STATUS", 18),
                ("actor", "BY", 22),
                ("message", "NOTE", 60),
            ],
        )
        if d["assets"]:
            typer.echo("\nfiles:")
            print_table(
                d["assets"],
                [
                    ("id", "ID", 30),
                    ("role", "ROLE", 12),
                    ("filename", "FILE", 24),
                    ("status", "STATUS", 15),
                ],
            )
        measured = {key: value for key, value in d["metrics"].items() if value not in (None, [])}
        if measured:  # for a run on Kaggle: the minutes it took and the free GPU hours left
            typer.echo("\nmeasured: " + ", ".join(f"{k}={v}" for k, v in measured.items()))
        if d["log_tail"]:  # for a run that failed on Kaggle, this shows what it said last
            typer.echo(f"\nthe worker's log:\n{d['log_tail']}")

    _emit(data, as_json, render)


@jobs_app.command("cancel")
def jobs_cancel(
    job_id: str,
    reason: Annotated[str, typer.Option(help="Why")] = "",
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Cancel a job (a running worker stops at its next heartbeat)."""
    with api(server) as client:
        data = client.post(f"/jobs/{job_id}/cancel", {"reason": reason})
    _emit(data, as_json, _render_job)


@jobs_app.command("retry")
def jobs_retry(job_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Put a failed job back in the queue."""
    with api(server) as client:
        data = client.post(f"/jobs/{job_id}/retry")
    _emit(data, as_json, _render_job)


@jobs_app.command("wait")
def jobs_wait(
    job_id: str,
    timeout: Annotated[float, typer.Option(help="Give up after this many seconds")] = 600,
    interval: Annotated[float, typer.Option(help="Seconds between checks")] = 2,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Wait until a job finishes (completed, failed, cancelled or blocked)."""
    deadline = time.monotonic() + timeout
    last_status = None
    with api(server) as client:
        while True:
            data = client.get(f"/jobs/{job_id}")
            if data["status"] != last_status and not as_json:
                typer.echo(f"{data['status']} {data['progress_message']}".rstrip())
                last_status = data["status"]
            if data["status"] in TERMINAL:
                break
            if time.monotonic() > deadline:
                fail(f"timed out; job is still {data['status']}")
            time.sleep(interval)
    _emit(data, as_json, _render_job)
    raise typer.Exit(0 if data["status"] == "completed" else 1)


# -- approvals, assets, registries ----------------------------------------------------------------


@approvals_app.command("list")
def approvals_list(
    status: Annotated[
        str | None, typer.Option(help="pending | approved | rejected | cancelled")
    ] = ("pending"),
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List approvals. Deciding them is only possible in the dashboard."""
    with api(server) as client:
        data = client.get("/approvals", status=status)
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("action", "ACTION", 16),
                ("status", "STATUS", 9),
                ("title", "TITLE", 40),
                ("requested_by", "BY", 16),
            ],
        ),
    )


@assets_app.command("list")
def assets_list(
    project: Annotated[str | None, typer.Option(help="Project id")] = None,
    job: Annotated[str | None, typer.Option(help="Job id")] = None,
    status: Annotated[
        str | None,
        typer.Option(
            help="pending_review, approved or rejected (only approved files can be inputs)"
        ),
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List generated files."""
    with api(server) as client:
        data = client.get("/assets", project_id=project, job_id=job, status=status)
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("role", "ROLE", 10),
                ("filename", "FILE", 22),
                ("media_type", "TYPE", 20),
                ("size_bytes", "BYTES", 10),
                ("status", "STATUS", 15),
            ],
        ),
    )


@assets_app.command("download")
def assets_download(
    asset_id: str,
    to: Annotated[Path, typer.Option(help="Folder to save the file in", file_okay=False)],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Save a file (for example a video to review) and check its SHA-256."""
    with api(server) as client:
        asset = client.get(f"/assets/{asset_id}")
        content = client.download(f"/assets/{asset_id}/content")
    if hashlib.sha256(content).hexdigest() != asset["sha256"]:
        fail("the downloaded file does not match its recorded SHA-256")
    to.mkdir(parents=True, exist_ok=True)
    target = to / f"{asset_id}-{asset['filename']}"
    target.write_bytes(content)
    _emit(
        {"path": str(target), "size": len(content), "sha256": asset["sha256"]},
        as_json,
        lambda d: typer.echo(f"saved {d['path']} ({d['size']} bytes)"),
    )


@providers_app.command("list")
def providers_list(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """List providers with their cost class and whether they are enabled."""
    with api(server) as client:
        data = client.get("/providers")
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 20),
                ("cost_class", "COST", 8),
                ("integration_status", "STATUS", 10),
                ("enabled", "ENABLED", 7),
                ("verified_on", "VERIFIED", 10),
                ("name", "NAME", 40),
            ],
        ),
    )


@providers_app.command("models")
def providers_models(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """List models with their licences."""
    with api(server) as client:
        data = client.get("/models")
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 18),
                ("capability", "CAPABILITY", 13),
                ("commercial_use", "COMMERCIAL", 14),
                ("weights_licence", "WEIGHTS LICENCE", 28),
                ("verified_on", "VERIFIED", 10),
            ],
        ),
    )


@workflows_app.command("list")
def workflows_list(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """List workflows and the parameters they accept."""
    with api(server) as client:
        data = client.get("/workflows")

    def render(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            schema = row["parameters_schema"]
            required = set(schema.get("required", []))
            params = ", ".join(
                f"{name}{'*' if name in required else ''}" for name in schema.get("properties", {})
            )
            typer.echo(f"{row['id']}  [{row['status']}]  {row['name']}")
            typer.echo(f"    providers: {', '.join(row['providers'])}  parameters: {params}")
        typer.echo("(* = required)")

    _emit(data, as_json, render)
