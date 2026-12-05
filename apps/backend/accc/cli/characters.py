"""Character commands (Milestone 5): the recurring cast of kids episodes.

The agent can create a character, ask for a pose sheet (a Kaggle job the operator
approves) and write versions that name approved cut-outs. The operator approves each
version in the dashboard; nothing here approves anything.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from accc.cli.agent import JsonFlag, ServerOption, _emit, api
from accc.cli.output import fail, print_table
from accc.cli.pipeline import FileOption, read_json

characters_app = typer.Typer(help="Characters for kids episodes.", no_args_is_help=True)


def _render_character(d: dict[str, Any]) -> None:
    current = d["current_version"]
    typer.echo(
        f"{d['id']}: {d['name']} ({d['status']})  approved version: "
        f"{f'v{current}' if current else 'none yet'}  design project: {d['design_project_id']}"
    )
    for version in d["versions"]:
        voice = version["voice"]
        poses = ", ".join(f"{p['name']}={p['asset_id']}" for p in version["poses"])
        typer.echo(
            f"  v{version['version']} {version['status']}: voice {voice['voice']} "
            f"x{voice['speed']}; poses: {poses}"
        )
        for check in version["checks"]:
            typer.echo(f"    [{check['severity']}] {check['message']}")


@characters_app.command("list")
def characters_list(
    channel: Annotated[str | None, typer.Option(help="Channel id")] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List characters and their approved versions."""
    with api(server) as client:
        data = client.get("/characters", **({"channel_id": channel} if channel else {}))
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("name", "NAME", 20),
                ("status", "STATUS", 8),
                ("current_version", "APPROVED", 9),
                ("channel_id", "CHANNEL", 30),
            ],
        ),
    )


@characters_app.command("show")
def characters_show(
    character_id: str, as_json: JsonFlag = False, server: ServerOption = None
) -> None:
    """Show a character with every version, its poses and checks."""
    with api(server) as client:
        data = client.get(f"/characters/{character_id}")
    _emit(data, as_json, _render_character)


@characters_app.command("create")
def characters_create(
    channel: Annotated[str, typer.Option(help="Channel id")],
    name: Annotated[str, typer.Option(help="The character's name")],
    description: Annotated[str, typer.Option(help="What the character looks like")],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Create a character (and the design project its pose sheets are drawn in)."""
    body = {"channel_id": channel, "name": name, "description": description}
    with api(server) as client:
        data = client.post("/characters", body)
    _emit(data, as_json, _render_character)


@characters_app.command("draw")
def characters_draw(
    character_id: str,
    pose: Annotated[list[str], typer.Option(help="A pose, e.g. 'waving hello' (2 to 4)")],
    takes: Annotated[int, typer.Option(help="Sheets to choose from (1 to 4)")] = 2,
    style: Annotated[str, typer.Option(help="The drawing style (default: the channel's)")] = "",
    seed: Annotated[int | None, typer.Option(help="Fixed seed, to repeat a sheet")] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Ask for a pose sheet on Kaggle; the job waits for the operator's approval."""
    body: dict[str, Any] = {"poses": pose, "takes": takes, "style": style}
    if seed is not None:
        body["seed"] = seed
    with api(server) as client:
        data = client.post(f"/characters/{character_id}/pose-sheets", body)
    _emit(
        data,
        as_json,
        lambda d: typer.echo(
            f"{d['id']}: {d['status']} - {d['title']}"
            + (
                " (waiting for the operator's approval)"
                if d["status"] == "awaiting_approval"
                else ""
            )
        ),
    )


@characters_app.command("version")
def characters_version(
    character_id: str,
    file: FileOption,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Write a new version from a JSON file; it waits for the operator's review.

    {"description": "...", "personality": "...", "palette": [{"name": "sunny orange",
     "hex": "#FFA500"}], "voice": {"voice": "af_bella", "speed": 1.0},
     "relationships": [{"character_id": "chr_...", "relation": "best friend"}],
     "poses": [{"name": "waving", "asset_id": "ast_..."}], "notes": "..."}
    """
    body = read_json(Path(file))
    if not body.get("poses"):
        fail('the file needs "poses": the approved cut-outs, by name')
    with api(server) as client:
        data = client.post(f"/characters/{character_id}/versions", body)
    _emit(
        data,
        as_json,
        lambda d: typer.echo(
            f"{d['id']}: v{d['version']} {d['status']}"
            + "".join(f"\n  [{c['severity']}] {c['message']}" for c in d["checks"])
        ),
    )
