"""Production pipeline commands (Milestone 4): AI Studio requests, sources, scripts,
storyboards, productions, editorial reviews and the creative library.

Like every agent command, these use the agent token: they can draft, produce and report,
but never approve. Long texts (scripts, storyboards, review reports) are read from JSON
files, so no shell has to quote them.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Annotated, Any

import typer

from accc.cli.agent import JsonFlag, ServerOption, _emit, api
from accc.cli.output import fail, print_table

requests_app = typer.Typer(help="AI Studio: requests and pitches.", no_args_is_help=True)
sources_app = typer.Typer(help="Research sources of a project.", no_args_is_help=True)
scripts_app = typer.Typer(help="Script versions.", no_args_is_help=True)
storyboards_app = typer.Typer(help="Storyboard versions.", no_args_is_help=True)
productions_app = typer.Typer(help="Productions: narration, images, video.", no_args_is_help=True)
reviews_app = typer.Typer(help="Editorial checklists and quality reports.", no_args_is_help=True)
library_app = typer.Typer(help="Creative library (music).", no_args_is_help=True)

FileOption = Annotated[Path, typer.Option("--file", help="JSON file", exists=True, dir_okay=False)]
Timeout = Annotated[float, typer.Option(help="Give up after this many seconds")]
Interval = Annotated[float, typer.Option(help="Seconds between checks")]


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        fail(f"cannot read {path}: {error}")
    if not isinstance(data, dict):
        fail(f"{path} must hold a JSON object")
    return data


def _checks(items: list[dict[str, Any]]) -> None:
    for check in items:
        typer.echo(f"  [{check['severity']}] {check['message']}")


# -- AI Studio ---------------------------------------------------------------------------------


def _render_requests(rows: list[dict[str, Any]]) -> None:
    print_table(
        rows,
        [
            ("id", "ID", 30),
            ("kind", "KIND", 8),
            ("status", "STATUS", 12),
            ("title", "TITLE", 36),
            ("project_id", "PROJECT", 30),
        ],
    )


@requests_app.command("list")
def requests_list(
    status: Annotated[
        str | None, typer.Option(help="proposed | open | in_progress | done | declined")
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List AI Studio requests (open ones are waiting to be worked on)."""
    with api(server) as client:
        data = client.get("/requests", **({"status": status} if status else {}))
    _emit(data, as_json, _render_requests)


@requests_app.command("show")
def requests_show(request_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Show one request with its brief."""
    with api(server) as client:
        data = client.get(f"/requests/{request_id}")

    def render(d: dict[str, Any]) -> None:
        typer.echo(f"{d['title']}  [{d['kind']}, {d['status']}]  channel: {d['channel_id']}")
        if d["brief"]:
            typer.echo(d["brief"])
        if d["project_id"]:
            typer.echo(f"project: {d['project_id']}")

    _emit(data, as_json, render)


@requests_app.command("pitch")
def requests_pitch(
    channel: Annotated[str, typer.Option(help="Channel id")],
    title: Annotated[str, typer.Option(help="The idea in a few words")],
    brief: Annotated[str, typer.Option(help="Topic, angle, audience, why it is worth making")],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Pitch an idea. It waits until the operator accepts or declines it."""
    with api(server) as client:
        data = client.post("/requests", {"channel_id": channel, "title": title, "brief": brief})
    _emit(data, as_json, lambda d: typer.echo(f"pitched {d['id']}: waits for the operator"))


@requests_app.command("start")
def requests_start(request_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Start a project for an open request."""
    with api(server) as client:
        data = client.post(f"/requests/{request_id}/start")
    _emit(data, as_json, lambda d: typer.echo(f"started project {d['id']}: {d['title']}"))


# -- research -------------------------------------------------------------------------------


@sources_app.command("add")
def sources_add(
    project: Annotated[str, typer.Option(help="Project id")],
    url: Annotated[str, typer.Option(help="Web address of the source")],
    title: Annotated[str, typer.Option(help="Title of the page or document")],
    publisher: Annotated[str, typer.Option(help="Who published it")] = "",
    accessed_on: Annotated[str | None, typer.Option(help="YYYY-MM-DD (default: today)")] = None,
    excerpt: Annotated[str, typer.Option(help="The passage that supports the fact")] = "",
    notes: Annotated[str, typer.Option(help="Anything worth knowing")] = "",
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Record a research source; scripts link their stated facts to sources."""
    body: dict[str, Any] = {
        "url": url,
        "title": title,
        "publisher": publisher,
        "excerpt": excerpt,
        "notes": notes,
    }
    if accessed_on:
        body["accessed_on"] = accessed_on
    with api(server) as client:
        data = client.post(f"/projects/{project}/sources", body)
    _emit(data, as_json, lambda d: typer.echo(f"recorded source {d['id']}: {d['title']}"))


@sources_app.command("list")
def sources_list(
    project: Annotated[str, typer.Option(help="Project id")],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List a project's research sources."""
    with api(server) as client:
        data = client.get(f"/projects/{project}/sources")
    _emit(
        data,
        as_json,
        lambda rows: print_table(
            rows, [("id", "ID", 30), ("title", "TITLE", 40), ("url", "URL", 50)]
        ),
    )


# -- scripts and storyboards ------------------------------------------------------------------


def _render_script(d: dict[str, Any]) -> None:
    typer.echo(
        f"script v{d['version']} {d['id']}  [{d['status']}]  {d['word_count']} words, "
        f"about {d['estimated_seconds']:.0f}s"
    )
    typer.echo(f"title: {d['title']}\n\n{d['body']}\n")
    for claim in d["claims"]:
        typer.echo(f"  fact: {claim['text']}  sources: {', '.join(claim['source_ids']) or '-'}")
    if d["checks"]:
        typer.echo("checks:")
        _checks(d["checks"])


@scripts_app.command("create")
def scripts_create(
    project: Annotated[str, typer.Option(help="Project id")],
    file: FileOption,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Write a new script version from a JSON file: title, body, notes, claims.

    claims: [{"text": "a fact the script states", "source_ids": ["src_..."]}]
    """
    with api(server) as client:
        data = client.post(f"/projects/{project}/scripts", read_json(file))
    _emit(data, as_json, _render_script)


@scripts_app.command("show")
def scripts_show(script_id: str, as_json: JsonFlag = False, server: ServerOption = None) -> None:
    """Show a script version with its checks."""
    with api(server) as client:
        data = client.get(f"/scripts/{script_id}")
    _emit(data, as_json, _render_script)


@scripts_app.command("list")
def scripts_list(
    project: Annotated[str, typer.Option(help="Project id")],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List a project's script versions, newest first."""
    with api(server) as client:
        data = client.get(f"/projects/{project}/scripts")
    columns = [
        ("version", "V", 3),
        ("id", "ID", 30),
        ("status", "STATUS", 17),
        ("title", "TITLE", 40),
    ]
    _emit(data, as_json, lambda rows: print_table(rows, columns))


def _render_storyboard(d: dict[str, Any]) -> None:
    typer.echo(f"storyboard v{d['version']} {d['id']}  [{d['status']}]  script: {d['script_id']}")
    if d["style"]:
        typer.echo(f"style: {d['style']}")
    for number, scene in enumerate(d["scenes"], start=1):
        typer.echo(f"\n{number}. {scene['narration']}\n   picture: {scene['visual']}")
        if scene.get("action"):
            typer.echo(f"   moves: {scene['action']}")
    if d["checks"]:
        typer.echo("\nchecks:")
        _checks(d["checks"])


@storyboards_app.command("create")
def storyboards_create(
    project: Annotated[str, typer.Option(help="Project id")],
    file: FileOption,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Write a new storyboard version from a JSON file: style, negative_prompt, scenes.

    scenes: [{"narration": "the script's own words", "visual": "the picture",
              "action": "what moves in it", "motion": "push_in", "notes": ""}]
    """
    with api(server) as client:
        data = client.post(f"/projects/{project}/storyboards", read_json(file))
    _emit(data, as_json, _render_storyboard)


@storyboards_app.command("show")
def storyboards_show(
    storyboard_id: str, as_json: JsonFlag = False, server: ServerOption = None
) -> None:
    """Show a storyboard version, scene by scene."""
    with api(server) as client:
        data = client.get(f"/storyboards/{storyboard_id}")
    _emit(data, as_json, _render_storyboard)


def _wait_for_review(
    kind: str, item_id: str, timeout: float, interval: float, as_json: bool, server: str | None
) -> None:
    deadline = time.monotonic() + timeout
    with api(server) as client:
        while True:
            data = client.get(f"/{kind}s/{item_id}")
            if data["status"] != "pending_approval":
                break
            if time.monotonic() > deadline:
                fail(f"timed out: the {kind} still waits for the operator's review")
            time.sleep(interval)
        note = ""
        if data.get("approval_id"):
            note = client.get(f"/approvals/{data['approval_id']}").get("decision_note", "")
    _emit(
        {**data, "decision_note": note},
        as_json,
        lambda d: typer.echo(
            f"{kind} v{d['version']}: {d['status']}" + (f" ({note})" if note else "")
        ),
    )
    raise typer.Exit(0 if data["status"] == "approved" else 1)


@scripts_app.command("wait")
def scripts_wait(
    script_id: str,
    timeout: Timeout = 540,
    interval: Interval = 5,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Wait for the operator's review; exit code 0 when approved, 1 otherwise."""
    _wait_for_review("script", script_id, timeout, interval, as_json, server)


@storyboards_app.command("wait")
def storyboards_wait(
    storyboard_id: str,
    timeout: Timeout = 540,
    interval: Interval = 5,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Wait for the operator's review; exit code 0 when approved, 1 otherwise."""
    _wait_for_review("storyboard", storyboard_id, timeout, interval, as_json, server)


# -- productions -----------------------------------------------------------------------------


def _render_production(d: dict[str, Any]) -> None:
    typer.echo(f"production {d['id']}  [{d['stage']}] {d['stage_message']}")
    typer.echo(f"images: {d['image_source']}  narration job: {d['narration_job_id']}")
    typer.echo(f"image jobs: {', '.join(d['image_job_ids'])}")
    if d.get("clip_job_ids"):
        typer.echo(f"clip jobs: {', '.join(d['clip_job_ids'])}")
    if d["render_job_id"]:
        typer.echo(f"render job: {d['render_job_id']}")


@storyboards_app.command("produce")
def storyboards_produce(
    storyboard_id: str,
    images: Annotated[
        str | None,
        typer.Option(help="sdxl | placeholder (default: the channel profile, else sdxl)"),
    ] = None,
    voice: Annotated[str | None, typer.Option(help="Kokoro voice (default: profile)")] = None,
    speed: Annotated[float | None, typer.Option(help="Narration speed 0.5-2.0")] = None,
    music: Annotated[str | None, typer.Option(help="Music file of the project (asset id)")] = None,
    moving: Annotated[
        bool | None,
        typer.Option(
            "--moving/--still",
            help="Bring the pictures to life before the render (default: profile, else yes)",
        ),
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Create the narration and image jobs of an approved storyboard (each waits for approval)."""
    body = {
        "images": images,
        "voice": voice,
        "speed": speed,
        "music_asset_id": music,
        "moving_scenes": moving,
    }
    with api(server) as client:
        data = client.post(
            f"/storyboards/{storyboard_id}/produce",
            {k: v for k, v in body.items() if v is not None},
        )
    _emit(data, as_json, _render_production)


@productions_app.command("show")
def productions_show(
    production_id: str, as_json: JsonFlag = False, server: ServerOption = None
) -> None:
    """Where a production stands."""
    with api(server) as client:
        data = client.get(f"/productions/{production_id}")
    _emit(data, as_json, _render_production)


@productions_app.command("render")
def productions_render(
    production_id: str,
    motion: Annotated[str | None, typer.Option(help="ken_burns | still")] = None,
    music_volume: Annotated[
        float | None, typer.Option(help="Music level below the voice in dB (-40 to -6)")
    ] = None,
    captions: Annotated[str | None, typer.Option(help="pop | classic")] = None,
    transition: Annotated[str | None, typer.Option(help="fade | dip | slide | zoom | cut")] = None,
    grade: Annotated[
        str | None, typer.Option(help="cinematic | warm | cool | vivid | none")
    ] = None,
    whoosh: Annotated[
        bool | None, typer.Option("--whoosh/--no-whoosh", help="A soft sound at each scene change")
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Create the video job from the approved narration, images and clips (it waits for approval).

    Style options override the channel profile for this video.
    """
    body = {
        "motion": motion,
        "music_volume_db": music_volume,
        "caption_style": captions,
        "transition": transition,
        "grade": grade,
        "whoosh": whoosh,
    }
    with api(server) as client:
        data = client.post(
            f"/productions/{production_id}/render", {k: v for k, v in body.items() if v is not None}
        )
    _emit(data, as_json, _render_production)


def _scene_numbers(text: str) -> list[int]:
    """``"1,3-5"`` -> [1, 3, 4, 5]."""
    numbers: set[int] = set()
    for part in text.split(","):
        first, dash, last = part.strip().partition("-")
        if not first.strip().isdigit() or (dash and not last.strip().isdigit()):
            fail(f"--scenes expects numbers like 1,3-5, got {text!r}")
        numbers.update(range(int(first), int(last or first) + 1))
    if not numbers:
        fail(f"--scenes expects numbers like 1,3-5, got {text!r}")
    return sorted(numbers)


def _by_scene(option: str, items: list[str] | None, what: str) -> dict[str, str]:
    """Repeated ``SCENE=VALUE`` options as a dictionary."""
    values: dict[str, str] = {}
    for item in items or []:
        scene, _, value = item.partition("=")
        if not scene.strip().isdigit() or not value.strip():
            fail(f"{option} expects SCENE={what}, got {item!r}")
        values[scene.strip()] = value.strip()
    return values


@productions_app.command("animate")
def productions_animate(
    production_id: str,
    scenes: Annotated[
        str | None,
        typer.Option(help="Which scenes, like 1,3-5 (default: every scene without a clip)"),
    ] = None,
    action: Annotated[
        list[str] | None,
        typer.Option("--action", help='SCENE="what moves": instead of the storyboard\'s action'),
    ] = None,
    seed: Annotated[int | None, typer.Option(help="Repeat a run exactly (default: random)")] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Bring scenes to life: turn their pictures into video clips (each job waits for approval).

    Try one scene first: clips use a good part of the week's free Kaggle GPU time.
    """
    body: dict[str, Any] = {"actions": _by_scene("--action", action, '"what moves"')}
    if scenes:
        body["scenes"] = _scene_numbers(scenes)
    if seed is not None:
        body["seed"] = seed
    with api(server) as client:
        data = client.post(f"/productions/{production_id}/animate", body)
    _emit(data, as_json, _render_production)


@productions_app.command("takes")
def productions_takes(
    production_id: str,
    choose: Annotated[
        list[str] | None,
        typer.Option("--choose", help="SCENE=ASSET_ID: the take a scene uses (repeatable)"),
    ] = None,
    clip: Annotated[
        list[str] | None,
        typer.Option(
            "--clip",
            help="SCENE=ASSET_ID: the clip a scene plays; SCENE=still: its picture (repeatable)",
        ),
    ] = None,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Show every take and clip of every scene, or choose which ones the video uses."""
    choices = _by_scene("--choose", choose, "ASSET_ID")
    clips = {
        scene: None if value == "still" else value
        for scene, value in _by_scene("--clip", clip, "ASSET_ID or SCENE=still").items()
    }
    path = f"/productions/{production_id}/takes"
    with api(server) as client:
        if choices or clips:
            data = client.request("PUT", path, json={"choices": choices, "clips": clips})
        else:
            data = client.get(path)

    def render(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            typer.echo(f"scene {row['scene']}: {row['visual']}")
            for take in row["takes"]:
                mark = "*" if take["asset_id"] == row["chosen"] else " "
                typer.echo(f"  {mark} take {take['take']}  {take['asset_id']}  [{take['status']}]")
            for made in row["clips"]:
                mark = "*" if made["asset_id"] == row["chosen_clip"] else " "
                typer.echo(
                    f"  {mark} clip {made['seconds']:.1f}s  {made['asset_id']}  "
                    f"[{made['status']}]  {made['action']}"
                )

    _emit(data, as_json, render)


#: Stages where nothing more happens until someone acts on a problem.
PROBLEMS = {
    "blocked",
    "clips_failed",
    "failed",
    "render_failed",
    "results_rejected",
    "video_rejected",
    "superseded",
}
TARGETS = {
    # ready_to_animate: the pictures can be brought to life, or rendered as they are.
    "ready": {"ready_to_render", "ready_to_animate"},
    "video": {"video_review", "done"},
    "done": {"done"},
}


@productions_app.command("wait")
def productions_wait(
    production_id: str,
    until: Annotated[
        str, typer.Option(help="ready (for clips or the render) | video (to review) | done")
    ] = "ready",
    timeout: Timeout = 540,
    interval: Interval = 5,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Wait for a stage; exit code 0 when reached, 1 on a problem (blocked, failed, rejected)."""
    if until not in TARGETS:
        fail(f"--until must be one of {', '.join(TARGETS)}")
    deadline = time.monotonic() + timeout
    last = None
    with api(server) as client:
        while True:
            data = client.get(f"/productions/{production_id}")
            if data["stage"] != last and not as_json:
                typer.echo(f"{data['stage']}: {data['stage_message']}")
                last = data["stage"]
            if data["stage"] in TARGETS[until] or data["stage"] in PROBLEMS:
                break
            if time.monotonic() > deadline:
                fail(f"timed out at stage {data['stage']}: {data['stage_message']}")
            time.sleep(interval)
    if as_json:
        _emit(data, True, _render_production)
    raise typer.Exit(0 if data["stage"] in TARGETS[until] else 1)


# -- editorial review --------------------------------------------------------------------------


@reviews_app.command("checklist")
def reviews_checklist(
    asset_id: str, as_json: JsonFlag = False, server: ServerOption = None
) -> None:
    """Show a video's editorial checklist (only the operator ticks it)."""
    with api(server) as client:
        data = client.get(f"/assets/{asset_id}/editorial")

    def render(d: dict[str, Any]) -> None:
        for item in d["items"]:
            detail = f": {item['detail']}" if item["detail"] else ""
            typer.echo(f"  [{item['state']}] {item['label']}{detail}")
        typer.echo("complete" if d["complete"] else "missing: " + "; ".join(d["missing"]))

    _emit(data, as_json, render)


@reviews_app.command("report")
def reviews_report(
    asset_id: str, file: FileOption, as_json: JsonFlag = False, server: ServerOption = None
) -> None:
    """Add a quality report to a video from a JSON file: summary, recommendation, findings.

    recommendation: approve | fix | reject
    findings: [{"severity": "info|minor|major|blocker", "area": "pictures", "text": "..."}]
    """
    with api(server) as client:
        data = client.post(f"/assets/{asset_id}/editorial/report", read_json(file))
    _emit(data, as_json, lambda d: typer.echo(f"report added; checklist complete: {d['complete']}"))


# -- creative library --------------------------------------------------------------------------


@library_app.command("list")
def library_list(
    all_items: Annotated[bool, typer.Option("--all", help="Include retired tracks")] = False,
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """List music in the creative library with its licence."""
    with api(server) as client:
        data = client.get("/library", **({} if all_items else {"status": "active"}))
    columns = [
        ("id", "ID", 30),
        ("title", "TITLE", 28),
        ("licence", "LICENCE", 22),
        ("commercial_use", "COMMERCIAL", 14),
    ]
    _emit(data, as_json, lambda rows: print_table(rows, columns))


@library_app.command("use")
def library_use(
    item_id: str,
    project: Annotated[str, typer.Option(help="Project id")],
    as_json: JsonFlag = False,
    server: ServerOption = None,
) -> None:
    """Add a library track to a project as its music (the licence rules apply)."""
    with api(server) as client:
        data = client.post(f"/projects/{project}/music", {"library_item_id": item_id})
    _emit(data, as_json, lambda d: typer.echo(f"added music file {d['id']} ({d['filename']})"))
