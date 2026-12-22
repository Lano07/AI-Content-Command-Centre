"""Registry files: providers.toml and workflow JSON files."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from accc.registry import RegistryError
from accc.registry.providers import load_provider_config
from accc.registry.tools import load_tools_config
from accc.registry.workflows import (
    LoadedWorkflow,
    ParameterError,
    WorkflowSpec,
    load_workflows,
    prepare_parameters,
)
from accc.services.registry_sync import check_workflow_references

REPO = Path(__file__).resolve().parents[4]
IMAGE_WORKFLOW = REPO / "workflows" / "mock" / "placeholder-image.v1.json"

MOCK_PROVIDER = """
[[providers]]
id = "mock"
name = "Mock"
kind = "mock"
execution = "local"
transport = "http_pull"
cost_class = "free"
integration_status = "available"
capabilities = ["image"]
source = "here"
"""


def workflow_data(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(IMAGE_WORKFLOW.read_text(encoding="utf-8"))
    data.update(changes)
    return data


def write_config(folder: Path, text: str) -> Path:
    path = folder / "providers.toml"
    path.write_text(text, encoding="utf-8")
    return path


# -- the files shipped in the repository ----------------------------------------------------


def test_repository_registry_files_are_valid() -> None:
    config = load_provider_config(REPO / "config" / "providers.toml")
    workflows = load_workflows(REPO / "workflows", REPO)
    check_workflow_references(config, workflows)
    assert {w.spec.id for w in workflows} >= {"mock.placeholder-image@1", "mock.narration@1"}
    assert all(w.source_path.startswith("workflows/") for w in workflows)


def test_repository_providers_respect_zero_spend() -> None:
    config = load_provider_config(REPO / "config" / "providers.toml")
    for provider in config.providers:
        assert provider.source, provider.id
        if provider.cost_class in {"paid", "unknown"}:
            assert provider.integration_status == "excluded", provider.id
        if provider.execution == "remote":
            assert provider.verified_on is not None, provider.id
    mock = config.provider("mock")
    assert mock is not None
    assert (mock.cost_class, mock.integration_status) == ("free", "available")


def _matrix_row(matrix: str, item_id: str) -> str | None:
    prefix = f"| `{item_id}` |"
    return next((line for line in matrix.splitlines() if line.startswith(prefix)), None)


def test_provider_matrix_matches_the_registry() -> None:
    """docs/provider-matrix.md must list every provider and model with its key facts."""
    matrix = (REPO / "docs" / "provider-matrix.md").read_text(encoding="utf-8")
    config = load_provider_config(REPO / "config" / "providers.toml")
    problems = []
    for provider in config.providers:
        row = _matrix_row(matrix, provider.id)
        verified = provider.verified_on.isoformat() if provider.verified_on else "—"
        if row is None:
            problems.append(f"provider {provider.id}: no row")
        elif f"| {provider.cost_class} |" not in row or f"| {verified} |" not in row:
            problems.append(f"provider {provider.id}: cost class or verification date differs")
    for model in config.models:
        row = _matrix_row(matrix, model.id)
        verified = model.verified_on.isoformat() if model.verified_on else "—"
        if row is None:
            problems.append(f"model {model.id}: no row")
        elif f"| {model.commercial_use} |" not in row or f"| {verified} |" not in row:
            problems.append(f"model {model.id}: commercial use or verification date differs")
    assert not problems, "update docs/provider-matrix.md:\n" + "\n".join(problems)


# -- providers.toml ----------------------------------------------------------------------


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="defined twice"):
        load_provider_config(write_config(tmp_path, MOCK_PROVIDER + MOCK_PROVIDER))


def test_unknown_values_and_fields_are_refused(tmp_path: Path) -> None:
    cheap = MOCK_PROVIDER.replace('cost_class = "free"', 'cost_class = "cheap"')
    with pytest.raises(RegistryError):
        load_provider_config(write_config(tmp_path, cheap))
    with pytest.raises(RegistryError):
        load_provider_config(write_config(tmp_path, MOCK_PROVIDER + 'colour = "blue"\n'))


def test_missing_and_broken_files(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="not found"):
        load_provider_config(tmp_path / "missing.toml")
    with pytest.raises(RegistryError, match="invalid TOML"):
        load_provider_config(write_config(tmp_path, "[[providers]\n"))


def test_facts_checksum_covers_policy_facts_only(tmp_path: Path) -> None:
    spec = load_provider_config(write_config(tmp_path, MOCK_PROVIDER)).providers[0]
    renamed = spec.model_copy(update={"name": "Other name", "notes": "new notes"})
    assert renamed.facts_checksum() == spec.facts_checksum()
    changes = ({"cost_class": "trial"}, {"source": "elsewhere"}, {"verified_on": date(2026, 1, 1)})
    for change in changes:
        assert spec.model_copy(update=change).facts_checksum() != spec.facts_checksum()


# -- workflows -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"engine": "comfyui"},
        {"parameters": {"type": "object", "properties": {}}},
        {"parameters": {"type": "array", "additionalProperties": False}},
        {
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"x": {"type": "nonsense"}},
            }
        },
        {
            "outputs": [
                {"role": "image", "media_types": ["image/png"]},
                {"role": "image", "media_types": ["image/png"]},
            ]
        },
        {"outputs": [{"role": "image", "media_types": ["application/x-msdownload"]}]},
        {
            "outputs": [
                {"role": "image", "media_types": ["image/png"], "min_count": 2, "max_count": 1}
            ]
        },
        {"limits": {"max_runtime_seconds": 0, "max_output_bytes": 10}},
        {"key": "Bad Key"},
        {"surprise": True},
    ],
)
def test_invalid_workflows_are_refused(changes: dict[str, Any]) -> None:
    WorkflowSpec.model_validate(workflow_data())
    with pytest.raises(ValidationError):
        WorkflowSpec.model_validate(workflow_data(**changes))


def test_checksum_ignores_status_only() -> None:
    spec = WorkflowSpec.model_validate(workflow_data())
    assert WorkflowSpec.model_validate(workflow_data(status="deprecated")).checksum() == (
        spec.checksum()
    )
    assert WorkflowSpec.model_validate(workflow_data(description="changed")).checksum() != (
        spec.checksum()
    )


def test_load_workflows_reports_every_problem(tmp_path: Path) -> None:
    folder = tmp_path / "workflows"
    folder.mkdir()
    (folder / "a.json").write_text("{not json", encoding="utf-8")
    (folder / "b.json").write_text(json.dumps(workflow_data(engine="comfyui")), encoding="utf-8")
    (folder / "c.json").write_text(json.dumps(workflow_data()), encoding="utf-8")
    (folder / "d.json").write_text(json.dumps(workflow_data()), encoding="utf-8")
    with pytest.raises(RegistryError) as info:
        load_workflows(folder, tmp_path)
    message = str(info.value)
    assert "workflows/a.json: invalid JSON" in message
    assert "workflows/b.json" in message
    assert "also defined in workflows/c.json" in message


def test_workflow_references_are_checked() -> None:
    config = load_provider_config(REPO / "config" / "providers.toml")

    def loaded(**changes: Any) -> LoadedWorkflow:
        spec = WorkflowSpec.model_validate(workflow_data(**changes))
        return LoadedWorkflow(spec=spec, source_path="workflows/x.json")

    with pytest.raises(RegistryError, match="model 'missing'"):
        check_workflow_references(config, [loaded(model="missing")])
    with pytest.raises(RegistryError, match="provider 'nope'"):
        check_workflow_references(config, [loaded(providers=["nope"])])
    with pytest.raises(RegistryError, match="does not offer capability 'video'"):
        check_workflow_references(config, [loaded(capability="video")])


# -- job parameters ---------------------------------------------------------------------------

SCHEMA = workflow_data()["parameters"]


def test_defaults_are_filled_in() -> None:
    params = prepare_parameters(SCHEMA, {"prompt": "a fox"})
    assert params == {
        "prompt": "a fox",
        "width": 1080,
        "height": 1920,
        "seed": None,
        "simulate_seconds": 1,
        "fail_mode": "none",
    }


def test_every_parameter_problem_is_listed() -> None:
    with pytest.raises(ParameterError) as info:
        prepare_parameters(SCHEMA, {"width": "wide", "colour": "red"})
    problems = info.value.problems
    assert any(p.startswith("(parameters):") and "'prompt'" in p for p in problems)
    assert any(p.startswith("width:") for p in problems)
    assert any("'colour'" in p for p in problems)


def test_input_is_not_modified() -> None:
    original = {"prompt": "x"}
    prepare_parameters(SCHEMA, original)
    assert original == {"prompt": "x"}


# -- input rules and checksums (Milestone 2) ----------------------------------------------

#: Checksums of the workflows registered in Milestone 1. They must never change, or
#: existing databases would refuse to start (workflow versions are immutable).
M1_CHECKSUMS = {
    "mock.placeholder-image@1": "7c56d768493f29a01cf2d5b7a0e382df820c45bfbd1851212302e4a5afdfa9d6",
    "mock.narration@1": "a2c14ffbae4b4172af2798de5aba73304bee3bb18350c4f14e3b708d2eefffd0",
}


def test_registered_workflow_checksums_never_change() -> None:
    checksums = {w.spec.id: w.spec.checksum() for w in load_workflows(REPO / "workflows", REPO)}
    for workflow_id, checksum in M1_CHECKSUMS.items():
        assert checksums[workflow_id] == checksum, workflow_id


def test_input_rules_count_in_the_checksum() -> None:
    plain = WorkflowSpec.model_validate(workflow_data())
    rule = {"role": "images", "media_types": ["image/png"], "min_count": 1, "max_count": 3}
    with_inputs = WorkflowSpec.model_validate(workflow_data(inputs=[rule]))
    assert with_inputs.checksum() != plain.checksum()
    assert WorkflowSpec.model_validate(workflow_data(inputs=[])).checksum() == plain.checksum()


@pytest.mark.parametrize(
    "inputs",
    [
        [{"role": "images", "media_types": ["image/png"]}] * 2,  # duplicate role
        [{"role": "images", "media_types": ["application/x-msdownload"]}],
        [{"role": "images", "media_types": ["image/png"], "min_count": 3, "max_count": 1}],
        [{"role": "Images", "media_types": ["image/png"]}],
    ],
)
def test_invalid_input_rules_are_refused(inputs: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError):
        WorkflowSpec.model_validate(workflow_data(inputs=inputs))


def test_milestone_2_workflows_are_registered() -> None:
    specs = {w.spec.id: w.spec for w in load_workflows(REPO / "workflows", REPO)}
    narration = specs["voice.kokoro-narration@1"]
    assert (narration.engine, narration.model, narration.providers) == (
        "kokoro",
        "kokoro-82m",
        ["local-cpu"],
    )
    render = specs["editing.vertical-short@1"]
    assert render.engine == "ffmpeg"
    assert {r.role: (r.min_count, r.max_count) for r in render.inputs} == {
        "images": (1, 30),
        "narration": (1, 1),
        "captions": (0, 1),
    }


# -- config/tools.toml --------------------------------------------------------------------

DOWNLOAD = """
[[downloads]]
id = "kokoro-model"
tool = "kokoro"
file = "kokoro/model.onnx"
url = "https://example.org/model.onnx"
size = 10
sha256 = "%s"
licence = "Apache-2.0"
source = "https://example.org"
verified_on = 2026-12-04
"""


def test_repository_tool_downloads_are_valid() -> None:
    config = load_tools_config(REPO / "config" / "tools.toml")
    kokoro = {d.id: d for d in config.for_tool("kokoro")}
    assert set(kokoro) == {"kokoro-model", "kokoro-voices"}
    assert all(d.url.startswith("https://") and len(d.sha256) == 64 for d in kokoro.values())


@pytest.mark.parametrize(
    "change",
    [
        ('file = "kokoro/model.onnx"', 'file = "../outside.onnx"'),
        ('file = "kokoro/model.onnx"', 'file = "/etc/model.onnx"'),
        ('url = "https://', 'url = "http://'),
        ("sha256 = ", "sha256 = 'nothex' #"),
    ],
)
def test_unsafe_tool_downloads_are_refused(tmp_path: Path, change: tuple[str, str]) -> None:
    good = DOWNLOAD % ("a" * 64)
    path = tmp_path / "tools.toml"
    path.write_text(good, encoding="utf-8")
    load_tools_config(path)
    path.write_text(good.replace(*change), encoding="utf-8")
    with pytest.raises(RegistryError):
        load_tools_config(path)
    path.write_text(good + good, encoding="utf-8")
    with pytest.raises(RegistryError, match="defined twice"):
        load_tools_config(path)


def test_milestone_3_workflow_is_registered() -> None:
    specs = {w.spec.id: w.spec for w in load_workflows(REPO / "workflows", REPO)}
    sdxl = specs["image.sdxl-scenes@1"]
    assert (sdxl.engine, sdxl.model, sdxl.providers) == (
        "diffusers",
        "sdxl-base-1.0",
        ["kaggle-free"],
    )
    config = sdxl.engine_config
    assert config["model_repo"] == "stabilityai/stable-diffusion-xl-base-1.0"
    assert "diffusers==0.43.0" in config["packages"]  # the version tested is pinned
    assert config["accelerator"] == "NvidiaTeslaT4"
    kaggle = load_provider_config(REPO / "config" / "providers.toml").provider("kaggle-free")
    assert kaggle is not None
    assert (kaggle.cost_class, kaggle.integration_status, kaggle.capabilities) == (
        "free",
        "available",
        ["image", "video"],
    )


def test_the_clip_workflow_uses_only_checked_pinned_models() -> None:
    config = load_provider_config(REPO / "config" / "providers.toml")
    specs = {w.spec.id: w.spec for w in load_workflows(REPO / "workflows", REPO)}
    clips = specs["video.wan-scenes@1"]
    assert (clips.engine, clips.capability, clips.providers) == (
        "diffusers",
        "video",
        ["kaggle-free"],
    )
    helpers = clips.engine_config["helper_models"]
    assert len(helpers) == 2
    for model_id in [clips.model, *helpers]:  # all of them may be used on a monetised channel
        model = config.model(model_id)
        assert model is not None and model.commercial_use == "allowed", model_id
        assert model.verified_on is not None and model.code_licence and model.weights_licence
    # The exact files that were checked: a repository's name alone can change its contents.
    for name, source in clips.engine_config["models"].items():
        assert re.fullmatch(r"[0-9a-f]{40}", source["revision"]), name
    assert "diffusers==0.43.0" in clips.engine_config["packages"]


def test_an_unknown_helper_model_is_refused() -> None:
    config = load_provider_config(REPO / "config" / "providers.toml")
    data = workflow_data(engine_config={"helper_models": ["surprise-upscaler"]})
    loaded = LoadedWorkflow(WorkflowSpec.model_validate(data), "workflows/x.v1.json")
    with pytest.raises(RegistryError, match=r"'surprise-upscaler' is not in providers\.toml"):
        check_workflow_references(config, [loaded])


def test_one_text_value_counts_as_a_one_item_list() -> None:
    sdxl = next(
        w.spec
        for w in load_workflows(REPO / "workflows", REPO)
        if w.spec.key == "image.sdxl-scenes"
    )
    one = prepare_parameters(sdxl.parameters, {"scenes": "a fox at dawn"})
    assert one["scenes"] == ["a fox at dawn"]
    several = prepare_parameters(sdxl.parameters, {"scenes": ["a fox", "snow"]})
    assert several["scenes"] == ["a fox", "snow"]
    with pytest.raises(ParameterError):
        prepare_parameters(sdxl.parameters, {"scenes": ["x"] * 9})  # at most 8 scenes
