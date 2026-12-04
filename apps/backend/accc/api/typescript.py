"""Generate TypeScript types for the dashboard from the API's OpenAPI schema.

The dashboard imports these types, so the TypeScript compiler catches any
mismatch between what the API sends and what the dashboard expects. A test
fails when the committed file is out of date.

    uv run python -m accc.api.typescript           # rewrite the file
    uv run python -m accc.api.typescript --check   # exit 1 if it is out of date

Only the subset of JSON Schema that FastAPI and Pydantic produce is handled:
objects, arrays, string/number/boolean/null, enums, ``anyOf`` and ``$ref``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

OUTPUT = Path(__file__).resolve().parents[3] / "dashboard" / "src" / "api" / "types.gen.ts"
HEADER = (
    "// Generated from the command centre's API schema by `uv run python -m accc.api.typescript`.\n"
    "// Do not edit by hand: change the Pydantic schemas, then regenerate.\n"
)
_IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_PRIMITIVES = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean"}


def type_name(name: str) -> str:
    """Component names such as ``Item-Output`` become valid identifiers (``Item_Output``)."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return cleaned if not cleaned[:1].isdigit() else f"_{cleaned}"


def _union(parts: list[str]) -> str:
    unique = list(dict.fromkeys(parts))
    return " | ".join(unique) if unique else "never"


def ts_type(schema: dict[str, Any] | bool) -> str:
    """The TypeScript type expression for one schema node."""
    if schema is True or schema == {}:
        return "unknown"
    if schema is False:
        return "never"
    assert isinstance(schema, dict)
    if "$ref" in schema:
        return type_name(schema["$ref"].rsplit("/", 1)[-1])
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return _union([json.dumps(value) for value in schema["enum"]])
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return _union([_wrap(ts_type(option)) for option in schema[key]])
    if "allOf" in schema:
        return " & ".join(_wrap(ts_type(part)) for part in schema["allOf"]) or "unknown"
    kind = schema.get("type")
    if isinstance(kind, list):
        return _union([ts_type({**schema, "type": k}) for k in kind])
    if kind in _PRIMITIVES:
        return _PRIMITIVES[kind]
    if kind == "null":
        return "null"
    if kind == "array":
        return f"{_wrap(ts_type(schema.get('items', {})))}[]"
    if kind == "object" or "properties" in schema:
        if schema.get("properties"):
            return _inline_object(schema)
        extra = schema.get("additionalProperties", True)
        return f"Record<string, {ts_type(extra if isinstance(extra, dict) else {})}>"
    return "unknown"


def _wrap(expression: str) -> str:
    """Parenthesise unions and intersections inside arrays and other unions."""
    return f"({expression})" if (" | " in expression or " & " in expression) else expression


def _property_name(name: str) -> str:
    return name if _IDENTIFIER.match(name) else json.dumps(name)


def _doc(text: str, indent: str) -> str:
    cleaned = " ".join(text.split()).replace("*/", "* /")
    return f"{indent}/** {cleaned} */\n"


def _members(schema: dict[str, Any], indent: str) -> str:
    required = set(schema.get("required", []))
    lines = []
    for name, prop in schema.get("properties", {}).items():
        if isinstance(prop, dict) and prop.get("description"):
            lines.append(_doc(prop["description"], indent))
        optional = "" if name in required else "?"
        lines.append(f"{indent}{_property_name(name)}{optional}: {ts_type(prop)};\n")
    return "".join(lines)


def _inline_object(schema: dict[str, Any]) -> str:
    return "{ " + _members(schema, "").replace("\n", " ").strip() + " }"


def render_component(name: str, schema: dict[str, Any]) -> str:
    out = ""
    if schema.get("description"):
        out += _doc(schema["description"], "")
    if schema.get("type") == "object" and "properties" in schema:
        return out + f"export interface {type_name(name)} {{\n{_members(schema, '  ')}}}\n"
    return out + f"export type {type_name(name)} = {ts_type(schema)};\n"


def render(openapi: dict[str, Any]) -> str:
    components = openapi.get("components", {}).get("schemas", {})
    blocks = [render_component(name, components[name]) for name in sorted(components)]
    return HEADER + "\n" + "\n".join(blocks)


def current_schema() -> dict[str, Any]:
    """The schema of the app as it is now (no database or secrets needed)."""
    from accc.api.app import create_app
    from accc.config import load_settings

    return create_app(load_settings(environment="test")).openapi()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the file is out of date")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    text = render(current_schema())
    existing = args.output.read_text(encoding="utf-8") if args.output.is_file() else None
    if args.check:
        if existing != text:
            print(f"{args.output} is out of date: run `uv run python -m accc.api.typescript`")
            return 1
        print(f"{args.output} is up to date")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
