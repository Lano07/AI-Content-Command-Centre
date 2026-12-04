"""Plain-ASCII output helpers (safe on any Windows console code page)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any, NoReturn

import typer


def print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _cell(value: Any, width: int) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\n", " ")
    return text if len(text) <= width else text[: max(1, width - 3)] + "..."


def print_table(rows: Iterable[dict[str, Any]], columns: Sequence[tuple[str, str, int]]) -> None:
    """``columns``: (key, header, max width)."""
    rows = list(rows)
    if not rows:
        typer.echo("(none)")
        return
    widths = []
    for key, header, max_width in columns:
        longest = max([len(header)] + [len(_cell(r.get(key), max_width)) for r in rows])
        widths.append(min(max_width, longest))
    typer.echo("  ".join(h.ljust(w) for (_, h, _), w in zip(columns, widths, strict=True)))
    typer.echo("  ".join("-" * w for w in widths))
    for row in rows:
        typer.echo(
            "  ".join(
                _cell(row.get(key), w).ljust(w)
                for (key, _, _), w in zip(columns, widths, strict=True)
            )
        )


def fail(message: str, code: int = 1) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)
