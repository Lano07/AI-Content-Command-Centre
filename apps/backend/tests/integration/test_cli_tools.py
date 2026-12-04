"""`accc tools`, the worker's tool settings, job inputs on the command line, and doctor checks."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import socket
from pathlib import Path

import httpx2
import pytest
import typer
from typer.testing import CliRunner

from accc.cli import app
from accc.cli.agent import _parse_inputs, _parse_params
from accc.cli.doctor import node_platform, typescript_binary_problem
from accc.cli.tools import download, file_state, tool_config
from accc.config import get_settings, load_settings
from accc.registry.tools import DownloadSpec

REPO = Path(__file__).resolve().parents[4]
runner = CliRunner()
CONTENT = b"model weights" * 100


def spec(**changes: object) -> DownloadSpec:
    values: dict[str, object] = {
        "id": "test-model",
        "tool": "kokoro",
        "file": "kokoro/model.onnx",
        "url": "https://example.test/model.onnx",
        "size": len(CONTENT),
        "sha256": hashlib.sha256(CONTENT).hexdigest(),
        "licence": "Apache-2.0",
        "source": "https://example.test",
        "verified_on": "2026-12-04",
        **changes,
    }
    return DownloadSpec.model_validate(values)


def client(content: bytes = CONTENT, status: int = 200) -> httpx2.Client:
    return httpx2.Client(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(status, content=content))
    )


def test_downloads_are_saved_only_when_they_match(tmp_path: Path) -> None:
    target = tmp_path / "models" / "kokoro" / "model.onnx"
    messages: list[str] = []
    download(spec(), target, messages.append, client())
    assert target.read_bytes() == CONTENT
    assert messages[-1].endswith("100%")
    assert file_state(target, spec(), verify=True) is None

    damaged = tmp_path / "damaged.onnx"
    with pytest.raises(ValueError, match="does not match"):
        download(spec(), damaged, messages.append, client(CONTENT[:-1] + b"X"))
    assert not damaged.exists() and not damaged.with_name("damaged.onnx.part").exists()
    with pytest.raises(ValueError, match="larger than"):
        download(spec(), damaged, messages.append, client(CONTENT + b"extra"))
    with pytest.raises(httpx2.HTTPStatusError):
        download(spec(), damaged, messages.append, client(b"", 404))
    assert not damaged.exists()


def test_file_state_explains_what_is_wrong(tmp_path: Path) -> None:
    path = tmp_path / "model.onnx"
    assert file_state(path, spec(), verify=False) == "missing"
    path.write_bytes(b"short")
    assert "wrong size" in str(file_state(path, spec(), verify=False))
    path.write_bytes(b"x" * len(CONTENT))
    assert file_state(path, spec(), verify=False) is None  # size only
    assert file_state(path, spec(), verify=True) == "checksum does not match"


def test_inputs_from_the_command_line() -> None:
    assert _parse_inputs(["images=ast_1", " narration = ast_2 "]) == [
        {"role": "images", "asset_id": "ast_1"},
        {"role": "narration", "asset_id": "ast_2"},
    ]
    with pytest.raises(typer.Exit):
        _parse_inputs(["images"])


def test_the_worker_finds_tools_in_the_repository_and_data_folder(tmp_path: Path) -> None:
    settings = load_settings(home=tmp_path, data_dir=tmp_path / "data")
    tools = tool_config(settings)
    assert tools.tools_dir == (tmp_path / "tools").resolve()
    assert (
        tools.kokoro_model
        == (tmp_path / "data" / "models" / "kokoro" / "kokoro-v1.0.onnx").resolve()
    )
    moved = load_settings(home=tmp_path, models_dir=tmp_path / "elsewhere")
    assert tool_config(moved).models_dir == (tmp_path / "elsewhere").resolve()


@pytest.fixture
def cli_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copy(REPO / ".env.example", home / ".env.example")
    monkeypatch.setenv("ACCC_HOME", str(home))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setenv("ACCC_PORT", str(sock.getsockname()[1]))
    get_settings.cache_clear()
    yield home
    get_settings.cache_clear()


def test_tools_check_reports_each_engine_and_model(cli_home: Path) -> None:
    result = runner.invoke(app, ["tools", "check"])
    assert result.exit_code == 0, result.output
    assert re.search(r"\]\s+mock\s+ready", result.output)
    assert re.search(r"\]\s+diffusers\s+", result.output)  # the Kaggle engine is listed too
    assert "kokoro" in result.output and "run `uv run accc tools install`" in result.output
    assert "kokoro/kokoro-v1.0.onnx: missing" in result.output


def test_tools_install_refuses_unknown_tools(cli_home: Path) -> None:
    result = runner.invoke(app, ["tools", "install", "comfyui"])
    assert result.exit_code != 0
    assert "unknown tool comfyui: choose from kokoro, kaggle" in result.output


def test_a_missing_typescript_compiler_is_explained(tmp_path: Path) -> None:
    target = node_platform()
    assert target is not None  # the platforms this project supports all have a name
    dashboard = tmp_path / "dashboard"
    assert typescript_binary_problem(dashboard) is None  # nothing installed: nothing to say
    package = dashboard / "node_modules" / "typescript" / "package.json"
    package.parent.mkdir(parents=True)
    package.write_text(json.dumps({"name": "typescript", "version": "7.0.2"}), encoding="utf-8")
    problem = typescript_binary_problem(dashboard)
    assert problem is not None
    assert f"@typescript/typescript-{target}@7.0.2" in problem
    native = dashboard / "node_modules" / "@typescript" / f"typescript-{target}" / "package.json"
    native.parent.mkdir(parents=True)
    native.write_text("{}", encoding="utf-8")
    assert typescript_binary_problem(dashboard) is None


def test_repeating_a_parameter_makes_a_list() -> None:
    values = _parse_params(["scenes=a fox at dawn", "scenes=fresh snow", "seed=7"], None)
    assert values == {"scenes": ["a fox at dawn", "fresh snow"], "seed": 7}
    assert _parse_params(["scenes=only one"], None) == {"scenes": "only one"}
