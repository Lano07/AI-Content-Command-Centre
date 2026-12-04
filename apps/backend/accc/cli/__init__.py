"""The ``accc`` command line.

uv run accc init        first-time setup
uv run accc serve       run the command centre
uv run accc worker      run the worker (mock media, Kokoro narration, FFmpeg rendering)
uv run accc tools ...   install and check the local tools
uv run accc doctor      check this computer
uv run accc jobs ...    agent commands (Claude Code uses these)
"""

from __future__ import annotations

import typer

from accc import __version__
from accc.cli import admin, agent, tools

app = typer.Typer(
    name="accc",
    help="AI Content Command Centre: free-first, human-approved content production.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

app.command()(admin.init)
app.command()(admin.serve)
app.command()(admin.worker)
app.command()(admin.doctor)
app.command()(agent.status)
app.add_typer(admin.db_app, name="db")
app.add_typer(admin.registry_app, name="registry")
app.add_typer(tools.tools_app, name="tools")
app.add_typer(agent.channels_app, name="channels")
app.add_typer(agent.projects_app, name="projects")
app.add_typer(agent.jobs_app, name="jobs")
app.add_typer(agent.approvals_app, name="approvals")
app.add_typer(agent.assets_app, name="assets")
app.add_typer(agent.providers_app, name="providers")
app.add_typer(agent.workflows_app, name="workflows")


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(f"accc {__version__}")


def main() -> None:
    app()
