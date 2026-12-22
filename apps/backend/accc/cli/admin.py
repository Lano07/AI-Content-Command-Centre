"""Local administration commands: init, serve, worker, doctor, db, registry.

These work directly on this computer's files and database. Agent commands (in
``agent.py``) go through the HTTP API with the agent token instead.
"""

from __future__ import annotations

import os
from typing import Annotated

import typer

from accc.cli.output import fail
from accc.config import LOOPBACK_HOSTS, Settings, get_settings, load_settings

db_app = typer.Typer(help="Database migrations and backups.", no_args_is_help=True)
registry_app = typer.Typer(help="Provider, model and workflow registries.", no_args_is_help=True)


def _settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


def _migrate(settings: Settings, *, backup: bool = True) -> None:
    from accc.database.migrate import upgrade
    from accc.database.session import Database

    settings.ensure_directories()
    db = Database(settings.sqlalchemy_url)
    try:
        result = upgrade(db.engine, settings.backups_path, backup=backup)
    finally:
        db.dispose()
    if result.changed:
        typer.echo(f"database upgraded: {result.previous or 'empty'} -> {result.current}")
        if result.backup:
            typer.echo(f"backup saved: {result.backup}")


def init() -> None:
    """First-time setup: create .env with new secrets, the data folder and the database."""
    from accc.cli.envfile import ensure_env_file
    from accc.services.bootstrap import StartupError, build_runtime

    home = load_settings().home
    env_path, filled = ensure_env_file(home)
    typer.echo(f".env: {env_path}" + (f" (generated {', '.join(filled)})" if filled else ""))
    settings = _settings()
    _migrate(settings)
    try:
        runtime = build_runtime(settings)
    except StartupError as error:
        fail(str(error))
    runtime.close()
    typer.echo("registries synchronised from config/ and workflows/")
    typer.echo("")
    typer.echo("Next steps:")
    typer.echo(f"  1. uv run accc serve        (then open http://127.0.0.1:{settings.port})")
    typer.echo("  2. Sign in with the value of ACCC_OPERATOR_TOKEN from your .env file.")
    typer.echo("     Keep it private: it is the only key that can approve anything.")
    typer.echo("  3. uv run accc worker       (in a second terminal: runs the mock worker)")


def serve(
    host: Annotated[str | None, typer.Option(help="Address to listen on")] = None,
    port: Annotated[int | None, typer.Option(help="Port to listen on")] = None,
    migrate: Annotated[bool, typer.Option(help="Upgrade the database first")] = True,
) -> None:
    """Run the command centre (API + dashboard) on this computer."""
    import uvicorn

    from accc.api.app import create_app
    from accc.logging_setup import configure_logging
    from accc.services.bootstrap import StartupError, build_runtime

    settings = _settings()
    host = host or settings.host
    port = port or settings.port
    if host not in LOOPBACK_HOSTS and not settings.allow_remote_bind:
        fail(
            f"refusing to listen on {host}: the API would be reachable from your network. "
            "Set ACCC_ALLOW_REMOTE_BIND=true only if you have protected it (and add the host "
            "name to ACCC_ALLOWED_HOSTS)."
        )
    problems = settings.secret_problems()
    if problems:
        fail("configuration problems:\n  - " + "\n  - ".join(problems))
    configure_logging(settings)
    if migrate:
        _migrate(settings)
    try:
        runtime = build_runtime(settings)
    except StartupError as error:
        fail(str(error))
    app = create_app(settings, runtime=runtime)
    typer.echo(f"AI Content Command Centre on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        uvicorn.run(
            app, host=host, port=port, log_config=None, server_header=False, proxy_headers=False
        )
    finally:
        runtime.close()


def worker(
    once: Annotated[bool, typer.Option(help="Process at most one job, then exit")] = False,
    exit_when_idle: Annotated[bool, typer.Option(help="Exit when no job is waiting")] = False,
    poll_interval: Annotated[float, typer.Option(help="Seconds between polls")] = 5.0,
    server: Annotated[str | None, typer.Option(help="Command centre URL")] = None,
    providers: Annotated[
        str, typer.Option(help="Providers to take jobs for, comma-separated")
    ] = "mock,local-cpu,kaggle-free",
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """Run the worker: mock media, plus Kokoro, FFmpeg and Kaggle when they are set up."""
    from accc.cli.client import default_server
    from accc_worker.cli import main as worker_main

    settings = _settings()
    if settings.worker_token is None:
        fail("ACCC_WORKER_TOKEN is not set: run `uv run accc init`")
    # The worker reads its token from the environment, never from the command line.
    os.environ["ACCC_WORKER_TOKEN"] = settings.worker_token.get_secret_value()
    # Where the isolated tool environments and model files are (see `accc tools`).
    os.environ["ACCC_TOOLS_DIR"] = str(settings.tools_path)
    os.environ["ACCC_MODELS_DIR"] = str(settings.models_path)
    # Notes that outlive a job: which Kaggle run belongs to it, so it is never started twice.
    os.environ["ACCC_WORKER_STATE_DIR"] = str(settings.data_path / "worker")
    if settings.kaggle_username:
        os.environ["ACCC_KAGGLE_USERNAME"] = settings.kaggle_username
    args = [
        *(["-v"] if verbose else []),
        "run",
        "--server",
        server or default_server(settings),
        "--providers",
        *[p.strip() for p in providers.split(",") if p.strip()],
        "--poll-interval",
        str(poll_interval),
    ]
    if once:
        args.append("--once")
    if exit_when_idle:
        args.append("--exit-when-idle")
    raise typer.Exit(worker_main(args))


def doctor() -> None:
    """Check this computer and the configuration (nothing is changed)."""
    from accc.cli.doctor import format_checks, run_checks

    checks = run_checks(_settings())
    for line in format_checks(checks):
        typer.echo(line)
    failures = [c for c in checks if c.level == "FAIL"]
    typer.echo("")
    typer.echo(f"{len(failures)} problem(s) found." if failures else "All required checks passed.")
    raise typer.Exit(1 if failures else 0)


@db_app.command("upgrade")
def db_upgrade(
    backup: Annotated[bool, typer.Option(help="Back up the database first")] = True,
) -> None:
    """Upgrade the database to the latest schema (backing it up first)."""
    settings = _settings()
    _migrate(settings, backup=backup)
    typer.echo("database is up to date")


@db_app.command("current")
def db_current() -> None:
    """Show the database's schema revision."""
    from accc.database.migrate import current_revision, head_revision
    from accc.database.session import Database

    settings = _settings()
    db = Database(settings.sqlalchemy_url)
    try:
        typer.echo(f"current: {current_revision(db.engine) or 'none'}  latest: {head_revision()}")
    finally:
        db.dispose()


@db_app.command("backup")
def db_backup() -> None:
    """Copy the database to data/backups now."""
    from accc.database.migrate import backup_database
    from accc.database.session import database_file

    settings = _settings()
    path = database_file(settings.sqlalchemy_url)
    if path is None or not path.exists():
        fail("no database file yet")
    typer.echo(f"backup saved: {backup_database(path, settings.backups_path, 'manual')}")


@registry_app.command("check")
def registry_check() -> None:
    """Validate config/providers.toml, approval-policy.toml and workflows/ (no database)."""
    from accc.registry import RegistryError
    from accc.registry.approval_policy import load_approval_policy
    from accc.services.bootstrap import load_registry_files

    settings = _settings()
    try:
        config, workflows = load_registry_files(settings)
        policy = load_approval_policy(settings.config_path / "approval-policy.toml")
    except RegistryError as error:
        fail(str(error))
    typer.echo(
        f"providers: {len(config.providers)}, models: {len(config.models)}, "
        f"workflows: {len(workflows)}"
    )
    configurable = [a for a, rule in policy.as_dict().items() if not rule["locked"]]
    typer.echo(
        "approval policy: "
        + ", ".join(f"{a}={'required' if policy.requires(a) else 'off'}" for a in configurable)
    )
    typer.echo("registry files are valid")


@registry_app.command("sync")
def registry_sync() -> None:
    """Load the registry files into the database now (the server also does this at start)."""
    from accc.registry import RegistryError
    from accc.services.bootstrap import StartupError, build_runtime, sync_from_files

    settings = _settings()
    try:
        runtime = build_runtime(settings, sync=False)
        try:
            report = sync_from_files(runtime)
        finally:
            runtime.close()
    except (RegistryError, StartupError) as error:
        fail(str(error))
    for line in report.lines():
        typer.echo(line)
