"""Registry files: providers.toml and workflow JSON files."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from accc.registry import RegistryError
from accc.registry.providers import load_provider_config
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
