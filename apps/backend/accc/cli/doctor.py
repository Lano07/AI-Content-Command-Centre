"""``accc doctor``: check this computer and the configuration, without changing anything.

Run it on the Acer after setup and share the output if anything fails. It prints
plain ASCII so it can be pasted anywhere.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from accc.config import LOOPBACK_HOSTS, Settings
from accc.database.migrate import current_revision, head_revision
from accc.database.session import Database, database_file

PAID_CLAUDE_VARIABLES = {
    "ANTHROPIC_API_KEY": "switches Claude Code from your subscription to pay-per-token API billing",
    "ANTHROPIC_AUTH_TOKEN": "sends Claude Code requests with a paid API credential",
    "CLAUDE_CODE_USE_BEDROCK": "routes Claude Code through Amazon Bedrock (billed by AWS)",
    "CLAUDE_CODE_USE_VERTEX": "routes Claude Code through Google Vertex AI (billed by Google)",
}
OTHER_PAID_KEYS = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "REPLICATE_API_TOKEN",
    "FAL_KEY",
    "STABILITY_API_KEY",
    "ELEVENLABS_API_KEY",
    "RUNWAYML_API_SECRET",
    "COMFY_API_KEY",
)
SYNC_FOLDER_MARKERS = (
    "onedrive",
    "google drive",
    "googledrive",
    "my drive",
    "dropbox",
    "icloud",
    "icloud drive",
    "iclouddrive",
    "box sync",
)


@dataclass(frozen=True)
class Check:
    level: str  # OK | INFO | WARN | FAIL
    name: str
    detail: str


def _total_memory_gb() -> float | None:
    try:
        if sys.platform == "win32":

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return status.ullTotalPhys / 1024**3
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / 1024**2
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _env_file_values(settings: Settings) -> dict[str, str]:
    values: dict[str, str] = {}
    if settings.env_file.is_file():
        for line in settings.env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return values


def _in_sync_folder(path: Path) -> bool:
    lowered = str(path).lower()
    if any(marker in lowered for marker in SYNC_FOLDER_MARKERS):
        return True
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(variable)
        if root and path.is_relative_to(Path(root).resolve()):
            return True
    return False


def run_checks(settings: Settings) -> list[Check]:
    checks: list[Check] = []
    add = lambda level, name, detail: checks.append(Check(level, name, detail))  # noqa: E731

    # -- computer -------------------------------------------------------------
    add(
        "OK" if sys.version_info >= (3, 11) else "FAIL",
        "python",
        f"Python {platform.python_version()} ({sys.executable})",
    )
    add("INFO", "system", f"{platform.system()} {platform.release()} ({platform.machine()})")
    memory = _total_memory_gb()
    add(
        "INFO",
        "hardware",
        f"{os.cpu_count() or '?'} logical CPUs, "
        f"{f'{memory:.1f} GB RAM' if memory else 'RAM unknown'}; no discrete GPU is assumed",
    )

    # -- zero spend -------------------------------------------------------------
    file_values = _env_file_values(settings)
    for name, why in PAID_CLAUDE_VARIABLES.items():
        where = [
            label
            for label, present in (
                ("environment", bool(os.environ.get(name))),
                (".env", bool(file_values.get(name))),
            )
            if present
        ]
        if where:
            add("FAIL", "zero-spend", f"{name} is set ({', '.join(where)}): it {why}. Remove it.")
    if not any(c.name == "zero-spend" for c in checks):
        add("OK", "zero-spend", "no Claude API key or paid Claude Code routing configured")
    present_keys = [k for k in OTHER_PAID_KEYS if os.environ.get(k) or file_values.get(k)]
    if present_keys:
        add(
            "WARN",
            "paid-keys",
            f"{', '.join(present_keys)} set; this project never uses them - make sure nothing "
            "else bills them",
        )

    # -- configuration ---------------------------------------------------------------
    add("INFO", "home", str(settings.home))
    if not settings.env_file.is_file():
        add("FAIL", "env-file", f"{settings.env_file} not found: run `uv run accc init`")
    problems = settings.secret_problems()
    for problem in problems:
        add("FAIL", "secrets", problem)
    if not problems:
        add("OK", "secrets", "secret key and the three role tokens are set and distinct")
    if settings.host not in LOOPBACK_HOSTS:
        level = "WARN" if settings.allow_remote_bind else "FAIL"
        add(level, "bind", f"ACCC_HOST={settings.host} exposes the API beyond this computer")
    else:
        add("OK", "bind", f"listens on {settings.host}:{settings.port} (this computer only)")

    # -- data folder -------------------------------------------------------------------
    data = settings.data_path.resolve()
    if _in_sync_folder(data):
        add(
            "FAIL",
            "data-folder",
            f"{data} is inside a cloud-synced folder; SQLite files can be corrupted there. "
            "Set ACCC_DATA_DIR to a local folder such as C:\\accc-data",
        )
    else:
        add("OK", "data-folder", str(data))
    probe = data if data.exists() else data.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    free_gb = shutil.disk_usage(probe).free / 1024**3
    add(
        "FAIL" if free_gb < 2 else "WARN" if free_gb < 10 else "OK",
        "disk",
        f"{free_gb:.1f} GB free on the data drive",
    )

    # -- database and registries ------------------------------------------------------------
    db_file = database_file(settings.sqlalchemy_url)
    if db_file is not None and not db_file.exists():
        add("WARN", "database", "not created yet: run `uv run accc init`")
    else:
        db = Database(settings.sqlalchemy_url)
        try:
            current, head = current_revision(db.engine), head_revision()
            if current == head:
                add("OK", "database", f"schema revision {current}")
            else:
                add(
                    "WARN",
                    "database",
                    f"schema revision {current or 'none'}, latest {head}: `accc serve` upgrades "
                    "it (with a backup first)",
                )
        except Exception as error:
            add("FAIL", "database", f"cannot open: {error}")
        finally:
            db.dispose()
    try:
        from accc.registry.approval_policy import load_approval_policy
        from accc.services.bootstrap import load_registry_files

        config, workflows = load_registry_files(settings)
        load_approval_policy(settings.config_path / "approval-policy.toml")
        add(
            "OK",
            "registries",
            f"{len(config.providers)} providers, {len(config.models)} models, "
            f"{len(workflows)} workflows",
        )
    except Exception as error:
        add("FAIL", "registries", str(error))

    # -- server and tools ---------------------------------------------------------------
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        in_use = sock.connect_ex(("127.0.0.1", settings.port)) == 0
    add(
        "INFO",
        "port",
        f"{settings.port} is in use (the command centre may already be running)"
        if in_use
        else f"{settings.port} is free",
    )
    dist = settings.dashboard_path / "index.html"
    npm = NPM_COMMAND
    add(
        "OK" if dist.is_file() else "WARN",
        "dashboard",
        "built"
        if dist.is_file()
        else f"not built: run `{npm} --prefix apps/dashboard ci` and "
        f"`{npm} --prefix apps/dashboard run build`",
    )
    node = shutil.which("node")
    if node is None:
        add("INFO", "node", "not found (only needed to build the dashboard)")
    else:
        version = node_version(node)
        if version is None:
            add("WARN", "node", f"found ({node}) but `node --version` did not answer")
        elif version < MIN_NODE:
            wanted = ".".join(map(str, MIN_NODE))
            add("WARN", "node", f"{_dotted(version)} found; the dashboard build needs {wanted}+")
        else:
            add("OK", "node", f"{_dotted(version)} ({node})")
    problem = typescript_binary_problem(settings.home / "apps" / "dashboard")
    if problem:
        add("WARN", "typescript", problem)
    found = shutil.which("git")
    add("INFO", "git", f"found ({found})" if found else "not found (version control)")

    # -- local tools (Milestone 2) ------------------------------------------------------
    from accc.cli.tools import tool_config
    from accc_worker.tools import engine_problems

    engines = engine_problems(tool_config(settings))
    add(
        "OK" if engines["ffmpeg"] is None else "INFO",
        "ffmpeg",
        "ready for rendering videos" if engines["ffmpeg"] is None else str(engines["ffmpeg"]),
    )
    add(
        "OK" if engines["kokoro"] is None else "INFO",
        "kokoro",
        "ready for narration" if engines["kokoro"] is None else str(engines["kokoro"]),
    )

    # -- YouTube (Milestone 6) ----------------------------------------------------------
    if not settings.youtube_configured:
        add("INFO", "youtube", "not set up (optional): see docs/youtube-setup.md")
    else:
        add("OK", "youtube", "OAuth client set; connect channels on the Channels page")
        store = credential_store()
        add(
            "OK" if store else "WARN",
            "credential-store",
            f"YouTube sign-ins are kept in {store}"
            if store
            else "no system credential store found; YouTube sign-in will not work",
        )
    return checks


def credential_store() -> str | None:
    """The system credential store keyring would use (None if there is none)."""
    import keyring
    from keyring.backends.fail import Keyring as Unavailable

    backend = keyring.get_keyring()
    return None if isinstance(backend, Unavailable) else type(backend).__name__


NPM_COMMAND = "npm.cmd" if sys.platform == "win32" else "npm"  # PowerShell may block npm.ps1


def node_platform() -> str | None:
    """Node's name for this computer, e.g. ``win32-x64`` or ``linux-arm64``."""
    system = {"win32": "win32", "linux": "linux", "darwin": "darwin"}.get(sys.platform)
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(
        platform.machine().lower()
    )
    return f"{system}-{arch}" if system and arch else None


def typescript_binary_problem(dashboard: Path) -> str | None:
    """TypeScript 7 ships its compiler as a per-platform package that npm can skip.

    Seen on Windows: `npm ci` finished without the compiler, and the build stopped
    with "Unable to resolve @typescript/typescript-win32-x64".
    """
    package = dashboard / "node_modules" / "typescript" / "package.json"
    target = node_platform()
    if target is None or not package.is_file():
        return None
    native = dashboard / "node_modules" / "@typescript" / f"typescript-{target}" / "package.json"
    if native.is_file():
        return None
    try:
        version = json.loads(package.read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None
    return (
        "TypeScript's compiler for this computer is missing, so the dashboard build will fail. "
        f"Fix: {NPM_COMMAND} --prefix apps/dashboard install --no-save "
        f"@typescript/typescript-{target}@{version}"
    )


MIN_NODE = (22, 12)  # Vite 8 and Vitest 5 need Node 20.19+ or 22.12+; package.json asks for 22.12+


def parse_node_version(text: str) -> tuple[int, int, int] | None:
    """``"v22.23.5"`` -> ``(22, 23, 5)``; anything else -> None."""
    parts = text.strip().removeprefix("v").split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def node_version(executable: str) -> tuple[int, int, int] | None:
    try:
        # The path comes from shutil.which("node"), not from user input.
        result = subprocess.run(  # noqa: S603
            [executable, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_node_version(result.stdout) if result.returncode == 0 else None


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def format_checks(checks: list[Check]) -> list[str]:
    return [f"[{c.level:>4}] {c.name:<12} {c.detail}" for c in checks]
