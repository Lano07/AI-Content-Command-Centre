"""``accc tools``: prepare and check the local CPU worker's tools.

    uv run accc tools check              # what is ready on this computer
    uv run accc tools check --verify     # also re-check model files against their SHA-256
    uv run accc tools install            # Kokoro: isolated environment + model files

Installing needs no account and costs nothing: it creates tools/kokoro/.venv from the
pinned versions in tools/kokoro/uv.lock and downloads the files listed in
config/tools.toml, refusing any file whose checksum differs.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import httpx2
import typer

from accc.cli.output import fail
from accc.config import Settings, get_settings
from accc.registry import RegistryError
from accc.registry.tools import DownloadSpec, load_tools_config
from accc_worker.tools import ToolConfig, engine_problems, ffmpeg_info

tools_app = typer.Typer(
    help="Local tools: Kokoro narration and FFmpeg rendering.", no_args_is_help=True
)


def _settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


def tool_config(settings: Settings) -> ToolConfig:
    """The tool locations a worker started by `accc worker` uses."""
    environ = {
        **os.environ,
        "ACCC_TOOLS_DIR": str(settings.tools_path),
        "ACCC_MODELS_DIR": str(settings.models_path),
    }
    return ToolConfig.from_environment(environ)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_state(path: Path, spec: DownloadSpec, *, verify: bool) -> str | None:
    """None if the file is present and correct, else what is wrong with it."""
    if not path.is_file():
        return "missing"
    if path.stat().st_size != spec.size:
        return f"wrong size ({path.stat().st_size} bytes, expected {spec.size})"
    if verify and sha256_file(path) != spec.sha256:
        return "checksum does not match"
    return None


def download(
    spec: DownloadSpec,
    destination: Path,
    echo: Callable[[str], None] = typer.echo,
    client: httpx2.Client | None = None,
) -> None:
    """Download ``spec`` to ``destination``; the file only appears if size and checksum match."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    digest, size, reported = hashlib.sha256(), 0, 0
    own = client is None
    http = client or httpx2.Client(
        follow_redirects=True, timeout=httpx2.Timeout(60.0, connect=30.0)
    )
    try:
        with http.stream("GET", spec.url) as response, partial.open("wb") as handle:
            response.raise_for_status()
            for chunk in response.iter_bytes(1024 * 1024):
                handle.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                if size > spec.size:
                    raise ValueError(f"{spec.file}: larger than the expected {spec.size} bytes")
                percent = size * 100 // spec.size
                if percent >= reported + 10:
                    reported = percent - percent % 10
                    echo(f"  {spec.file}: {reported}%")
        if size != spec.size or digest.hexdigest() != spec.sha256:
            raise ValueError(
                f"{spec.file}: the download does not match its recorded size and SHA-256; "
                "it was not saved"
            )
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
        if own:
            http.close()


@tools_app.command("check")
def check(
    verify: Annotated[bool, typer.Option(help="Also verify model files' SHA-256 (slower)")] = False,
) -> None:
    """Show which engines can run here, and the state of each model file."""
    settings = _settings()
    tools = tool_config(settings)
    for engine, problem in engine_problems(tools).items():
        typer.echo(f"[{'  OK' if problem is None else '  --'}] {engine:8} {problem or 'ready'}")
    if tools.ffmpeg:
        version = ffmpeg_info(tools.ffmpeg).version
        label = ".".join(map(str, version)) if version else "development build"
        typer.echo(f"       ffmpeg   {tools.ffmpeg} ({label})")
    typer.echo(f"       font     {tools.caption_font or 'none found (set ACCC_CAPTION_FONT)'}")
    try:
        config = load_tools_config(settings.config_path / "tools.toml")
    except RegistryError as error:
        fail(str(error))
    for spec in config.downloads:
        state = file_state(settings.models_path / spec.file, spec, verify=verify)
        present = "present, checksum OK" if verify else "present"
        typer.echo(f"       model    {spec.file}: {state or present}")


@tools_app.command("install")
def install(
    tool: Annotated[str, typer.Argument(help="The tool to install")] = "kokoro",
) -> None:
    """Create the isolated Kokoro environment and download its model files."""
    if tool != "kokoro":
        fail("only 'kokoro' can be installed in this version (FFmpeg comes from your system)")
    settings = _settings()
    try:
        config = load_tools_config(settings.config_path / "tools.toml")
    except RegistryError as error:
        fail(str(error))
    project = settings.tools_path / "kokoro"
    if not (project / "pyproject.toml").is_file():
        fail(f"{project} is missing: is this a complete copy of the repository?")
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        fail("uv not found: install it first (Windows: winget install --id=astral-sh.uv -e)")

    typer.echo("1/2  Creating the isolated Kokoro environment (tools/kokoro/.venv)...")
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    result = subprocess.run(  # noqa: S603 - uv's path comes from uv itself or PATH
        [uv, "sync", "--project", str(project), "--locked"], env=environment, check=False
    )
    if result.returncode != 0:
        fail("uv could not create the Kokoro environment (see the messages above)")

    typer.echo("2/2  Model files:")
    for spec in config.for_tool("kokoro"):
        destination = settings.models_path / spec.file
        if file_state(destination, spec, verify=True) is None:
            typer.echo(f"  {spec.file}: already present, checksum OK")
            continue
        host = urlparse(spec.url).hostname
        typer.echo(
            f"  {spec.file}: downloading {spec.size / 1e6:.0f} MB from {host} ({spec.licence})"
        )
        try:
            download(spec, destination)
        except (httpx2.HTTPError, OSError, ValueError) as error:
            fail(f"download failed: {error}")
        typer.echo(f"  {spec.file}: saved, checksum OK")

    problem = engine_problems(tool_config(settings))["kokoro"]
    if problem:
        fail(f"Kokoro is still not ready: {problem}")
    typer.echo("")
    typer.echo("Kokoro is ready. Next:")
    typer.echo("  1. In the dashboard, Providers: switch on 'Local CPU worker'.")
    typer.echo("  2. Restart the worker: uv run accc worker")
