"""A stand-in for the Kaggle CLI, for tests. Behaves like `kaggle kernels push/status/output`.

State lives in the folder named by FAKE_KAGGLE_STATE; FAKE_KAGGLE_MODE picks a scenario:
ok, signed_out, push_error, remote_oom, remote_failed, crash, stale; for pose sheets also
missing_pose (one figure fewer than asked for).
"""

import base64
import json
import os
import re
import struct
import sys
import zlib
from pathlib import Path

STATE = Path(os.environ["FAKE_KAGGLE_STATE"])
MODE = os.environ.get("FAKE_KAGGLE_MODE", "ok")


def png(width: int = 4, height: int = 4) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    raw = b"".join(b"\x00" + b"\x80\x40\x20" * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def load() -> dict:
    path = STATE / "state.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save(state: dict) -> None:
    (STATE / "state.json").write_text(json.dumps(state))


def main(args: list[str]) -> int:
    if MODE == "signed_out":
        print("Authentication required to call the Kaggle API.")
        return 1
    state = load()
    command = args[:2]
    if command == ["kernels", "push"]:
        folder = Path(args[args.index("-p") + 1])
        state["metadata"] = json.loads((folder / "kernel-metadata.json").read_text())
        script = (folder / "run.py").read_text()
        encoded = re.search(r'b64decode\("([A-Za-z0-9+/=]+)"\)', script).group(1)
        state["job"] = json.loads(base64.b64decode(encoded))
        state["accelerator"] = args[args.index("--accelerator") + 1]
        state["polls"] = 0
        save(state)
        if MODE == "push_error":
            print("Kernel push error: Notebook title is invalid")
            return 0
        print(
            "Kernel version 7 successfully pushed.  Please check progress at https://www.kaggle.com/code/x"
        )
        return 0
    if command == ["kernels", "status"]:
        state["polls"] = state.get("polls", 0) + 1
        save(state)
        if state["polls"] < 3:
            word = "QUEUED" if state["polls"] == 1 else "RUNNING"
        elif MODE in ("remote_oom", "remote_failed", "crash"):
            word = "ERROR"
        else:
            word = "COMPLETE"
        print(f'{args[2]} has status "KernelWorkerStatus.{word}"')
        return 0
    if command == ["kernels", "output"]:
        destination = Path(args[args.index("-p") + 1])
        destination.mkdir(parents=True, exist_ok=True)
        job = state["job"]
        state["outputs"] = state.get("outputs", 0) + 1
        save(state)
        if MODE == "crash":
            return 0
        if MODE == "stale" and state["outputs"] < 3:
            result = {"job_id": "job_earlier", "attempt": 1, "ok": True, "files": []}
        elif MODE == "remote_oom":
            result = {
                **_ids(job),
                "ok": False,
                "error": {"code": "out_of_memory", "message": "CUDA out of memory"},
            }
        elif MODE == "remote_failed":
            result = {
                **_ids(job),
                "ok": False,
                "error": {"code": "failed", "message": "ValueError: boom"},
            }
        elif "poses" in job:  # a character pose sheet (Milestone 5)
            result = _pose_sheets(job, destination)
        else:
            files, images = [], []
            takes = int(job.get("takes", 1))
            size = job.get("sharpen") or {"width": job["width"], "height": job["height"]}
            for index in range(len(job["prompts"])):
                for take in range(takes):
                    name = (
                        f"scene_{index + 1:02d}.png"
                        if takes == 1
                        else f"scene_{index + 1:02d}_take_{take + 1}.png"
                    )
                    (destination / name).write_bytes(png())
                    files.append(name)
                    images.append(
                        {
                            "file": name,
                            "scene": index + 1,
                            "take": take + 1,
                            "seed": job["seed"] + index + 1000 * take,
                            "width": size["width"],
                            "height": size["height"],
                        }
                    )
            result = {
                **_ids(job),
                "ok": True,
                "files": files,
                "images": images,
                "takes": takes,
                "sharpen": "done" if job.get("sharpen") else "off",
                "seed": job["seed"],
                "gpu": "Tesla T4",
                "peak_gpu_memory_gb": 9.8,
                "seconds": {"install": 30.0, "load_model": 60.0, "per_image": 14.2},
            }
        (destination / "result.json").write_text(json.dumps(result))
        return 0
    print(f"unexpected command: {args}")
    return 2


def _pose_sheets(job: dict, destination: Path) -> dict:
    files, images, takes = [], [], []
    for take in range(1, int(job.get("takes", 1)) + 1):
        seed = job["seed"] + 1000 * (take - 1)
        name = f"sheet_take_{take}.png"
        (destination / name).write_bytes(png())
        files.append(name)
        images.append({"file": name, "role": "sheet", "take": take, "seed": seed, "width": 4})
        found = len(job["poses"]) if MODE != "missing_pose" else len(job["poses"]) - 1
        for pose in range(1, found + 1):
            name = f"pose_{pose}_take_{take}.png"
            (destination / name).write_bytes(png())
            files.append(name)
            images.append(
                {
                    "file": name,
                    "role": "character",
                    "take": take,
                    "pose": pose,
                    "hint": job["poses"][pose - 1] if found == len(job["poses"]) else "",
                    "seed": seed,
                    "width": 4,
                    "height": 4,
                    "coverage": 0.6,
                    "touches_edge": False,
                }
            )
        takes.append({"take": take, "seed": seed, "found": found, "expected": len(job["poses"])})
    return {
        **_ids(job),
        "ok": True,
        "files": files,
        "images": images,
        "takes": takes,
        "sharpen": "done" if job.get("sharpen") else "off",
        "seed": job["seed"],
        "gpu": "Tesla T4",
        "seconds": {"install": 30.0, "load_model": 60.0, "per_image": 40.0},
    }


def _ids(job: dict) -> dict:
    return {"job_id": job["job_id"], "attempt": job["attempt"]}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
