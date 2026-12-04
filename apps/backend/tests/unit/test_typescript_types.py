"""The dashboard's generated API types: the generator, and that the file is current."""

from __future__ import annotations

import pytest

from accc.api.typescript import OUTPUT, current_schema, render, render_component, ts_type


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({}, "unknown"),
        ({"type": "string", "format": "date-time"}, "string"),
        ({"type": "integer"}, "number"),
        ({"type": "boolean"}, "boolean"),
        ({"type": "null"}, "null"),
        ({"$ref": "#/components/schemas/JobOut"}, "JobOut"),
        ({"$ref": "#/components/schemas/Item-Output"}, "Item_Output"),
        ({"enum": ["a", "b"], "type": "string"}, '"a" | "b"'),
        ({"const": "x"}, '"x"'),
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "string | null"),
        ({"type": ["integer", "null"]}, "number | null"),
        ({"type": "array", "items": {"type": "string"}}, "string[]"),
        (
            {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "integer"}]}},
            "(string | number)[]",
        ),
        ({"type": "object", "additionalProperties": True}, "Record<string, unknown>"),
        ({"type": "object", "additionalProperties": {"type": "integer"}}, "Record<string, number>"),
        (
            {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]},
            "{ a: string; }",
        ),
    ],
)
def test_type_expressions(schema: dict, expected: str) -> None:  # type: ignore[type-arg]
    assert ts_type(schema) == expected


def test_interfaces_mark_optional_fields_and_keep_descriptions() -> None:
    text = render_component(
        "Thing",
        {
            "type": "object",
            "description": "A thing.",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "note": {"type": "string", "description": "Free text */ with a comment end"},
                "odd-name": {"type": "integer"},
            },
        },
    )
    assert text == (
        "/** A thing. */\n"
        "export interface Thing {\n"
        "  id: string;\n"
        "  /** Free text * / with a comment end */\n"
        "  note?: string;\n"
        '  "odd-name"?: number;\n'
        "}\n"
    )


def test_response_fields_are_always_required() -> None:
    schema = current_schema()["components"]["schemas"]
    session = schema["SessionOut"]
    assert set(session["required"]) == set(session["properties"])


def test_committed_types_match_the_api() -> None:
    expected = render(current_schema())
    actual = OUTPUT.read_text(encoding="utf-8")
    assert actual == expected, (
        "apps/dashboard/src/api/types.gen.ts is out of date: "
        "run `uv run python -m accc.api.typescript`"
    )
