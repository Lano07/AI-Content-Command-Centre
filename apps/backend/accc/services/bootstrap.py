"""Start-up: check configuration, open the database, load and sync the registries."""

from __future__ import annotations

from accc.config import Settings
from accc.database.migrate import current_revision, head_revision
from accc.database.session import Database
from accc.registry.approval_policy import load_approval_policy
from accc.registry.providers import ProviderConfig, load_provider_config
from accc.registry.workflows import LoadedWorkflow, load_workflows
from accc.services.registry_sync import SyncReport, check_workflow_references, sync_registries
from accc.services.runtime import Runtime


class StartupError(RuntimeError):
    """The command centre cannot start; the message says how to fix it."""


def load_registry_files(settings: Settings) -> tuple[ProviderConfig, list[LoadedWorkflow]]:
    config = load_provider_config(settings.config_path / "providers.toml")
    workflows = load_workflows(settings.workflows_path, settings.home)
    check_workflow_references(config, workflows)
    return config, workflows


def sync_from_files(runtime: Runtime) -> SyncReport:
    config, workflows = load_registry_files(runtime.settings)
    with runtime.db.write() as session:
        return sync_registries(session, runtime, config, workflows)


def build_runtime(settings: Settings, *, check_secrets: bool = True, sync: bool = True) -> Runtime:
    if check_secrets:
        problems = settings.secret_problems()
        if problems:
            raise StartupError("configuration problems:\n  - " + "\n  - ".join(problems))
    settings.ensure_directories()
    db = Database(settings.sqlalchemy_url)
    try:
        current, head = current_revision(db.engine), head_revision()
        if current != head:
            raise StartupError(
                f"the database is at revision {current or 'none'} but this version needs {head}. "
                "Run `uv run accc db upgrade` (`accc serve` does this automatically)."
            )
        policy = load_approval_policy(settings.config_path / "approval-policy.toml")
        runtime = Runtime(settings=settings, db=db, approval_policy=policy)
        if sync:
            sync_from_files(runtime)
    except BaseException:
        db.dispose()
        raise
    return runtime
