"""``accc tools``: prepare and check the local CPU worker's tools.

    uv run accc tools check              # what is ready on this computer
    uv run accc tools check --verify     # also re-check model files against their SHA-256
    uv run accc tools install            # Kokoro: isolated environment + model files
    uv run accc tools install kaggle     # the Kaggle CLI, for image jobs on Kaggle's free GPUs

Installing needs no account and costs nothing: it creates tools/<tool>/.venv from the
pinned versions in tools/<tool>/uv.lock and downloads the files listed in
config/tools.toml, refusing any file whose checksum differs. Signing in to Kaggle is a
separate step that only you take (the Kaggle CLI's `auth login`).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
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
    if settings.kaggle_username:
        environ["ACCC_KAGGLE_USERNAME"] = settings.kaggle_username
    return ToolConfig.from_environment(environ)


def kaggle_cli_path(settings: Settings) -> Path:
    folder = "Scripts" if sys.platform == "win32" else "bin"
    name = "kaggle.exe" if sys.platform == "win32" else "kaggle"
    return settings.tools_path / "kaggle" / ".venv" / folder / name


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
        typer.echo(f"[{'  OK' if problem is None else '  --'}] {engine:10} {problem or 'ready'}")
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


TOOLS = ("kokoro", "kaggle")


def _sync_environment(settings: Settings, tool: str) -> None:
    project = settings.tools_path / tool
    if not (project / "pyproject.toml").is_file():
        fail(f"{project} is missing: is this a complete copy of the repository?")
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        fail("uv not found: install it first (Windows: winget install --id=astral-sh.uv -e)")
    typer.echo(f"Creating the isolated {tool} environment (tools/{tool}/.venv)...")
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    result = subprocess.run(  # noqa: S603 - uv's path comes from uv itself or PATH
        [uv, "sync", "--project", str(project), "--locked"], env=environment, check=False
    )
    if result.returncode != 0:
        fail(f"uv could not create the {tool} environment (see the messages above)")


def _install_kokoro(settings: Settings) -> None:
    try:
        config = load_tools_config(settings.config_path / "tools.toml")
    except RegistryError as error:
        fail(str(error))
    _sync_environment(settings, "kokoro")
    typer.echo("Model files:")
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
    typer.echo("Kokoro is ready. Next: switch on 'Local CPU worker' in the dashboard (Providers),")
    typer.echo("then restart the worker: uv run accc worker")


def _install_kaggle(settings: Settings) -> None:
    _sync_environment(settings, "kaggle")
    cli = kaggle_cli_path(settings)
    typer.echo("")
    typer.echo("The Kaggle CLI is installed. The next steps are yours (they connect your account):")
    typer.echo("  1. On kaggle.com: sign in, and verify your phone number (Settings), which Kaggle")
    typer.echo("     requires before notebooks may use a GPU and the internet.")
    typer.echo(f"  2. Sign the CLI in to your account:  {cli} auth login")
    typer.echo("  3. Add your Kaggle username to .env:  ACCC_KAGGLE_USERNAME=<your username>")
    typer.echo("  4. In the dashboard, Providers: switch on 'Kaggle notebooks (free GPU quota)'.")
    typer.echo("  5. Restart the worker: uv run accc worker")


@tools_app.command("install")
def install(
    tools: Annotated[
        list[str] | None, typer.Argument(help="Tools to install: kokoro (default), kaggle")
    ] = None,
) -> None:
    """Create a tool's isolated environment (and download Kokoro's model files)."""
    wanted = tools or ["kokoro"]
    unknown = [t for t in wanted if t not in TOOLS]
    if unknown:
        choices = ", ".join(TOOLS)
        fail(f"unknown tool {', '.join(unknown)}: choose from {choices} (FFmpeg is your own copy)")
    settings = _settings()
    for tool in wanted:
        if tool == "kokoro":
            _install_kokoro(settings)
        else:
            _install_kaggle(settings)
