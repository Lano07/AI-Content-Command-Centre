"""Publishing commands (Milestone 6): private YouTube uploads.

The agent prepares an upload of a video the operator approved, then follows it; the
operator approves the upload in the dashboard. Nothing here connects an account or makes
a video public: connecting is the operator's (Channels page), and publishing happens in
YouTube Studio, by hand.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated, Any

import typer

from accc.cli.agent import JsonFlag, ServerOption, _emit, api
from accc.cli.output import fail, print_table
from accc.cli.pipeline import Interval, Timeout, read_json

uploads_app = typer.Typer(help="Private YouTube uploads.", no_args_is_help=True)
youtube_app = typer.Typer(help="YouTube connections (read only).", no_args_is_help=True)

FINISHED = {"uploaded", "failed", "rejected", "cancelled"}


@youtube_app.command("status")
def youtube_status(as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Is YouTube set up, and which channels are connected."""
    with api(server) as client:
        data = client.get("/youtube")

    def render(d: dict[str, Any]) -> None:
        if not d["configured"]:
            typer.echo("YouTube is not set up: the operator follows docs/youtube-setup.md")
        if not d["accounts"]:
            typer.echo("no channel is connected to YouTube (the operator connects on Channels)")
            return
        print_table(
            d["accounts"],
            [
                ("channel_id", "CHANNEL", 30),
                ("youtube_title", "YOUTUBE CHANNEL", 28),
                ("status", "STATUS", 16),
                ("connected_at", "CONNECTED", 20),
            ],
        )

    _emit(data, as_json, render)


def _render_upload(d: dict[str, Any]) -> None:
    sent = f"{d['bytes_sent'] / 1e6:.1f}/{d['size_bytes'] / 1e6:.1f} MB"
    typer.echo(f'{d["id"]}: {d["status"]} ({sent})  "{d["title"]}"')
    typer.echo(
        f"to: {d['youtube_title']} ({d['youtube_channel_id']})  privacy: {d['privacy']}  "
        f"made for kids: {'yes' if d['made_for_kids'] else 'no'}  "
        f"AI label: {'yes' if d['synthetic_media'] else 'no'}"
    )
    if d["status"] == "awaiting_approval":
        typer.echo("waiting for the operator to approve it in the dashboard (Approvals)")
    if d.get("error_message"):
        typer.echo(f"note: {d['error_code']}: {d['error_message']}")
    if d.get("studio_url"):
        state = d.get("youtube_state") or {}
        processing = state.get("processingStatus") or state.get("uploadStatus") or "unknown"
        typer.echo(f"on YouTube (private, {processing}): {d['studio_url']}")


@uploads_app.command("prepare")
def uploads_prepare(
    asset: Annotated[str, typer.Option(help="The approved video's asset id")],
    file: Annotated[
        Path | None,
        typer.Option("--file", help="JSON: title, description, tags, category_id", exists=True),
    ] = None,
    title: Annotated[str | None, typer.Option(help="Title (100 characters at most)")] = None,
    description: Annotated[str | None, typer.Option(help="Description")] = None,
    tag: Annotated[list[str] | None, typer.Option(help="A tag (repeat for more)")] = None,
    category: Annotated[int | None, typer.Option(help="YouTube category id")] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Prepare a private upload of an approved video. The operator approves it first.

    The audience (made for kids) comes from the channel, the AI label from the editorial
    checklist, and music credit lines are added to the description automatically.
    """
    body: dict[str, Any] = read_json(file) if file else {}
    body["asset_id"] = asset
    for key, value in (("title", title), ("description", description), ("category_id", category)):
        if value is not None:
            body[key] = value
    if tag:
        body["tags"] = tag
    if not body.get("title"):
        fail('give a title: --title or a JSON file with "title"')
    with api(server) as client:
        data = client.post("/uploads", body)
    _emit(data, as_json, _render_upload)


@uploads_app.command("list")
def uploads_list(
    project: Annotated[str | None, typer.Option(help="Project id")] = None,
    status: Annotated[
        str | None,
        typer.Option(help="awaiting_approval | queued | uploading | uploaded | failed | ..."),
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List uploads, newest first."""
    query = {k: v for k, v in (("project_id", project), ("status", status)) if v}
    with api(server) as client:
        data = client.get("/uploads", **query)
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows,
            [
                ("id", "ID", 30),
                ("status", "STATUS", 18),
                ("title", "TITLE", 36),
                ("youtube_video_id", "VIDEO", 14),
            ],
        ),
    )


@uploads_app.command("show")
def uploads_show(upload_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Show an upload: its details, progress and where it is on YouTube."""
    with api(server) as client:
        data = client.get(f"/uploads/{upload_id}")
    _emit(data, as_json, _render_upload)


@uploads_app.command("check")
def uploads_check(upload_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Ask YouTube how an uploaded video is processing."""
    with api(server) as client:
        data = client.post(f"/uploads/{upload_id}/check", {})
    _emit(data, as_json, _render_upload)


@uploads_app.command("wait")
def uploads_wait(
    upload_id: str,
    timeout: Timeout = 540,
    interval: Interval = 5,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Wait until the upload is on YouTube (exit code 0) or stopped (1)."""
    deadline = time.monotonic() + timeout
    last = None
    with api(server) as client:
        while True:
            data = client.get(f"/uploads/{upload_id}")
            if data["status"] != last and not as_json:
                typer.echo(
                    f"{data['status']}"
                    + (f": {data['error_message']}" if data.get("error_message") else "")
                )
                last = data["status"]
            if data["status"] in FINISHED:
                break
            if time.monotonic() > deadline:
                fail(f"timed out: the upload is still {data['status']}")
            time.sleep(interval)
    _emit(data, as_json, _render_upload)
    raise typer.Exit(0 if data["status"] == "uploaded" else 1)
