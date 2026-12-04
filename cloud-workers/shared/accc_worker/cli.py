"""Command line for the worker runtime.

    accc-worker run --server http://127.0.0.1:8000 --providers mock local-cpu
    accc-worker engines      # which engines can run on this computer, and why not
    accc-worker selftest

The worker token is read from an environment variable (default
``ACCC_WORKER_TOKEN``), never from a command-line argument, so it does not end
up in shell history or process listings.
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import socket
import sys
import tempfile
from pathlib import Path

from accc_worker import PROTOCOL, __version__
from accc_worker.handlers import supported_engines, supported_workflows
from accc_worker.tools import ToolConfig, engine_problems


def _default_worker_id() -> str:
    host = socket.gethostname().split(".")[0][:32] or "worker"
    return f"{host}-{os.getpid()}"


def ready_engines(
    requested: list[str] | None, tools: ToolConfig
) -> tuple[list[str], dict[str, str]]:
    """Engines to offer: those requested (default: all) that can run on this computer."""
    problems = engine_problems(tools)
    wanted = requested or supported_engines()
    ready = [e for e in wanted if e in problems and problems[e] is None]
    skipped = {e: problems.get(e) or "unknown engine" for e in wanted if e not in ready}
    return ready, skipped


def _cmd_run(args: argparse.Namespace) -> int:
    from accc_worker.errors import RequestRejected
    from accc_worker.http_transport import HttpTransport
    from accc_worker.runner import Worker

    token = os.environ.get(args.token_env, "")
    if not token:
        print(f"error: environment variable {args.token_env} is not set", file=sys.stderr)
        return 2
    tools = ToolConfig.from_environment()
    engines, skipped = ready_engines(args.engines, tools)
    log = logging.getLogger("accc_worker")
    for engine, reason in skipped.items():
        log.warning("engine %s is not offered: %s", engine, reason)
    if not engines:
        print("error: no engine can run on this computer", file=sys.stderr)
        return 2
    transport = HttpTransport(args.server, token)
    worker = Worker(
        transport,
        worker_id=args.worker_id,
        providers=args.providers,
        engines=engines,
        workdir_root=Path(args.workdir) if args.workdir else None,
        keep_workdirs=args.keep_workdirs,
        tools=tools,
    )
    logging.getLogger("accc_worker").info(
        "worker %s polling %s for providers=%s engines=%s",
        args.worker_id,
        args.server,
        args.providers,
        engines,
    )
    try:
        outcomes = worker.run(
            poll_interval=args.poll_interval,
            max_jobs=1 if args.once else args.max_jobs,
            exit_when_idle=args.exit_when_idle or args.once,
        )
    except KeyboardInterrupt:
        print("worker stopped", file=sys.stderr)
        return 130
    except RequestRejected as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    failed = [o for o in outcomes if o.status != "completed"]
    return 1 if failed and args.once else 0


def _cmd_engines(_: argparse.Namespace) -> int:
    for engine, problem in engine_problems(ToolConfig.from_environment()).items():
        print(f"{engine:10} {'ready' if problem is None else 'not ready: ' + problem}")
    return 0


def _cmd_selftest(_: argparse.Namespace) -> int:
    """Run every mock handler locally, without a server, and check the outputs."""
    from accc_worker.selftest import run_selftest

    with tempfile.TemporaryDirectory(prefix="accc-selftest-") as tmp:
        results = run_selftest(Path(tmp))
    for line in results:
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="accc-worker", description=__doc__.splitlines()[0])
    parser.add_argument(
        "--version", action="version", version=f"accc-worker {__version__} ({PROTOCOL})"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="pull and run jobs from the command centre")
    run.add_argument("--server", default="http://127.0.0.1:8000")
    run.add_argument(
        "--token-env",
        default="ACCC_WORKER_TOKEN",
        help="name of the environment variable holding the worker token",
    )
    run.add_argument("--worker-id", default=_default_worker_id())
    run.add_argument("--providers", nargs="+", default=["mock"])
    run.add_argument(
        "--engines", nargs="+", default=None, help="default: every engine that is ready here"
    )
    run.add_argument("--poll-interval", type=float, default=5.0)
    run.add_argument("--max-jobs", type=int, default=None)
    run.add_argument("--once", action="store_true", help="process at most one job, then exit")
    run.add_argument("--exit-when-idle", action="store_true", help="exit when no job is waiting")
    run.add_argument("--workdir", default=None, help="parent folder for temporary job folders")
    run.add_argument("--keep-workdirs", action="store_true", help="keep job folders (debugging)")
    run.set_defaults(func=_cmd_run)

    engines = sub.add_parser("engines", help="show which engines can run on this computer")
    engines.set_defaults(func=_cmd_engines)

    selftest = sub.add_parser("selftest", help="run the mock handlers locally (no server)")
    selftest.set_defaults(func=_cmd_selftest)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("accc_worker").debug(
        "python %s on %s; workflows: %s",
        platform.python_version(),
        platform.system(),
        ", ".join(supported_workflows()),
    )
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
