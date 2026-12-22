"""Running a job on Kaggle's free GPUs through the official Kaggle CLI.

The worker on your computer keeps the job's lease and does this:

1. writes a private, GPU-enabled Kaggle *script* with the job's settings embedded in it;
2. ``kaggle kernels push``: a new version of one notebook (so your Kaggle account holds one
   notebook with a version per job, not a new notebook per job);
3. ``kaggle kernels status`` every 20 seconds while it waits (heartbeats keep the lease alive);
4. ``kaggle kernels output`` to download the results, using them only if ``result.json``
   belongs to this job and attempt.

A run goes on at Kaggle when this computer sleeps or the worker is closed. ``Kaggle`` writes
down which run belongs to which job, so the job's next attempt waits for that run instead of
starting a second one, which would cost the free GPU time twice.

The Kaggle credential is never read or passed on here: the Kaggle CLI finds it itself.
"""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError, JobError, RetryableJobError
from accc_worker.process import run_tool

PLACEHOLDER = "__ACCC_JOB__"
#: Where a script that needs files (pictures to animate) receives them, in base85.
FILES_PLACEHOLDER = "__ACCC_FILES__"
#: Kaggle refuses a script of 1 MB or more; this leaves some room (ADR-037).
MAX_SCRIPT_BYTES = 950_000
_LINE = 120  # characters of base85 per line, so editors can still open the script
#: How often a job goes back to a run it started, before it starts a new one after all.
MAX_PICK_UPS = 3
#: How much of a failed run's own log is shown on the job page.
LAST_LINES = 20
SIGN_IN_HINT = (
    "Kaggle is not signed in on this computer. Run the Kaggle CLI's `auth login` once "
    "(see `uv run accc tools check`), then retry the job"
)


def kernel_id(username: str, slug: str) -> str:
    return f"{username}/{slug}"


def kernel_metadata(username: str, slug: str, accelerator: str) -> dict[str, Any]:
    """Private, headless script with a GPU and internet (for the package and model downloads)."""
    return {
        "id": kernel_id(username, slug),
        "title": slug,  # Kaggle derives the slug from the title
        "code_file": "run.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": "true",
        "enable_gpu": "true",
        "enable_internet": "true",
        "machine_shape": accelerator,
        "dataset_sources": [],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }


def render_script(template: str, job: dict[str, Any], files: Sequence[bytes] = ()) -> str:
    """Embed the job's settings in the script (base64, so no quoting can break the code), and
    its files if the script takes any (base85: a quarter larger than the files themselves)."""
    if template.count(PLACEHOLDER) != 1:
        raise ValueError("the remote script must contain the job placeholder exactly once")
    encoded = base64.b64encode(json.dumps(job, separators=(",", ":")).encode("utf-8")).decode()
    script = template.replace(PLACEHOLDER, encoded)
    if FILES_PLACEHOLDER in template or files:
        if template.count(FILES_PLACEHOLDER) != 1:
            raise ValueError("the remote script must contain the files placeholder exactly once")
        text = base64.b85encode(b"".join(files)).decode("ascii")
        lines = (text[start : start + _LINE] for start in range(0, len(text), _LINE))
        script = script.replace(FILES_PLACEHOLDER, "\n".join(lines))
    if len(script.encode("utf-8")) > MAX_SCRIPT_BYTES:
        raise ValueError("the script is too large for Kaggle (1 MB at most)")
    return script


def room_for_files(template: str, job: dict[str, Any]) -> int:
    """How many bytes of files fit in this job's script."""
    left = MAX_SCRIPT_BYTES - len(render_script(template, job).encode("utf-8"))
    return max(0, left * _LINE // (_LINE + 1) * 4 // 5 - 4)


def parse_status(text: str) -> str:
    """``user/slug has status "KernelWorkerStatus.RUNNING"`` -> ``running``."""
    found = re.search(r'has status "([^"]+)"', text)
    word = (found.group(1) if found else text).lower()
    for status, needles in (
        ("complete", ("complete",)),
        ("error", ("error",)),
        ("cancelled", ("cancel",)),
        ("running", ("running",)),
        ("queued", ("queued", "new_script")),
    ):
        if any(needle in word for needle in needles):
            return status
    return "unknown"


def parse_version(text: str) -> int | None:
    found = re.search(r"Kernel version (\d+) successfully", text)
    return int(found.group(1)) if found else None


def _signed_out(text: str) -> bool:
    lowered = text.lower()
    return "authentication required" in lowered or ("401" in lowered and "unauthorized" in lowered)


def last_lines(log: str, count: int = LAST_LINES) -> list[str]:
    """The last lines a run printed. Kaggle saves a log as a JSON list of pieces of text; of a
    progress bar only the newest state counts."""
    with suppress(ValueError, TypeError, KeyError):  # otherwise it is plain text, or cut short
        log = "".join(str(piece["data"]) for piece in json.loads(log))
    lines = [line.rstrip("\r").rsplit("\r", 1)[-1].rstrip() for line in log.split("\n")]
    return [line for line in lines if line.strip()][-count:]


class Kaggle:
    """The few Kaggle CLI commands a job needs, run through ``run_tool`` (cancellable)."""

    def __init__(self, ctx: JobContext, command: Sequence[str], username: str, slug: str) -> None:
        self.ctx = ctx
        self.command = list(command)
        self.kernel = kernel_id(username, slug)
        folder = ctx.tools.state_dir
        self._note = folder / f"kaggle-{slug}.json" if folder else None

    # -- which run belongs to this job --------------------------------------------------------
    def remember(self, version: int | None) -> None:
        """Write down that the notebook's newest run was started for this job."""
        self._write(
            {
                "kernel": self.kernel,
                "job_id": self.ctx.manifest.job_id,
                "attempt": self.ctx.manifest.attempt,
                "version": version,
                "started_at": time.strftime("%Y-%m-%d %H:%M"),
                "picked_up": 0,
            }
        )

    def pick_up(self) -> dict[str, Any] | None:
        """The run that an earlier attempt of this job started, if there is one to wait for."""
        try:
            run = json.loads(self._note.read_text(encoding="utf-8")) if self._note else None
            ours = run and (run["kernel"], run["job_id"]) == (
                self.kernel,
                self.ctx.manifest.job_id,
            )
            if not ours or int(run["picked_up"]) >= MAX_PICK_UPS:
                return None
            found = {**run, "attempt": int(run["attempt"]), "picked_up": int(run["picked_up"]) + 1}
        except (OSError, ValueError, TypeError, KeyError):
            return None
        self._write(found)
        return found

    def forget(self) -> None:
        """This job's run is of no use (it failed): the next attempt starts a new one."""
        if self._note is not None:
            with suppress(OSError):  # a note that stays is read once more, and fails again
                self._note.unlink()

    def _write(self, run: dict[str, Any]) -> None:
        if self._note is None:
            return
        try:
            self._note.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._note.with_suffix(".tmp")
            temporary.write_text(json.dumps(run, indent=2), encoding="utf-8")
            temporary.replace(self._note)
        except OSError as error:  # not worth failing the job for
            self.ctx.log(f"kaggle: could not write down which run this is: {error}")

    def _run(self, label: str, *args: str, routine: bool = False) -> str:
        lines: list[str] = []
        result = run_tool(
            self.ctx,
            [*self.command, *args],
            cwd=self.ctx.workdir,
            label=label,
            on_line=lines.append,
            check=False,
            routine=routine,
        )
        text = "\n".join([*lines, result.stderr_tail])
        if _signed_out(text):
            raise FatalJobError(SIGN_IN_HINT, code="kaggle_not_signed_in")
        if result.returncode != 0:
            last = next((line for line in reversed(text.splitlines()) if line.strip()), "")
            raise RetryableJobError(f"{label} failed: {last}"[:500], code="kaggle_cli_failed")
        return text

    def push(self, folder: Path, accelerator: str, timeout_seconds: int) -> int | None:
        text = self._run(
            "kaggle push",
            "kernels", "push", "-p", str(folder),
            "--accelerator", accelerator, "-t", str(timeout_seconds),
        )  # fmt: skip
        if "push error" in text.lower():
            message = text.lower().split("push error", 1)[1].strip(" :")
            raise FatalJobError(
                f"Kaggle refused the notebook: {message}"[:500], code="kaggle_push_refused"
            )
        return parse_version(text)

    def status(self) -> str:
        # Asked every 20 seconds: logging each time would push everything else out of the log.
        text = self._run("kaggle status", "kernels", "status", self.kernel, routine=True)
        return parse_status(text)

    def output(self, destination: Path) -> None:
        destination.mkdir(parents=True, exist_ok=True)
        self._run("kaggle output", "kernels", "output", self.kernel, "-p", str(destination), "-o")

    def gpu_hours(self) -> dict[str, Any] | None:
        """This week's free GPU time as Kaggle counts it: hours used, left and in all, and the
        day new ones come. Good to know but never needed, so None if Kaggle does not say."""
        try:
            text = self._run("kaggle quota", "quota", "--csv")
        except JobError:
            return None
        found = re.search(r"^GPU,([\d.]+)h,([\d.]+)h,([\d.]+)h,(\S*)", text, re.MULTILINE)
        if not found:
            return None
        used, left, total = (round(float(hours), 1) for hours in found.groups()[:3])
        return {"used": used, "left": left, "total": total, "renewed": found[4][:10]}

    def log_in(self, folder: Path) -> str:
        """The run's own log, which ``output`` saves next to the files the run made."""
        try:
            path = folder / f"{self.kernel.split('/', 1)[1]}.log"
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
