"""Originality checks: does a new script repeat earlier ones? (ADR-026)

The blueprint asks that templates never turn into repetitive, low-value mass production,
and that a human keeps the final judgement. So these checks warn and explain; they never
decide. The measures are plain enough to show on an approval card:

- **Whole script:** the share of three-word phrases two scripts have in common (Jaccard
  similarity of word trigrams). From ``NEAR_COPY`` the scripts are near-copies; from
  ``OVERLAP`` they overlap noticeably.
- **Title:** mostly the same words as an earlier title.
- **Opening and ending** (same channel only): the same first words, or the same last
  sentence, as several earlier scripts. That is the signature of a template.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from accc.domain.enums import CheckSeverity

NEAR_COPY = 0.5
OVERLAP = 0.25
SIMILAR_TITLE = 0.6
OPENING_WORDS = 4
#: Warn when the same opening or ending already appears in this many earlier scripts.
REPEATS = 2

RIGHT_QUOTE = "\u2019"
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")
_SENTENCE = re.compile(r"(?<=[.!?…])\s+")


@dataclass(frozen=True)
class EarlierScript:
    """The latest script of another project, for comparison."""

    project_id: str
    project_title: str
    channel_id: str
    version: int
    title: str
    body: str


@dataclass(frozen=True)
class Finding:
    code: str
    severity: CheckSeverity
    message: str
    project_id: str | None = None
    score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "severity": str(self.severity),
            "message": self.message,
        }
        if self.project_id:
            data["project_id"] = self.project_id
        if self.score is not None:
            data["score"] = round(self.score, 2)
        return data


def words(text: str) -> list[str]:
    """Lower-case words without punctuation; a curly apostrophe counts as a straight one."""
    return _WORD.findall(text.lower().replace(RIGHT_QUOTE, "'"))


def trigrams(tokens: Sequence[str]) -> set[tuple[str, ...]]:
    return {tuple(tokens[i : i + 3]) for i in range(len(tokens) - 2)}


def jaccard(a: set[Any], b: set[Any]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(" ".join(text.split())) if s]


def _opening(text: str) -> tuple[str, ...]:
    first = sentences(text)[:1]
    return tuple(words(first[0])[:OPENING_WORDS]) if first else ()


def _ending(text: str) -> tuple[str, ...]:
    last = sentences(text)[-1:]
    return tuple(words(last[0])) if last else ()


def check_originality(
    title: str, body: str, channel_id: str, earlier: Sequence[EarlierScript]
) -> list[Finding]:
    """Findings for a new script, compared with the latest scripts of other projects."""
    findings: list[Finding] = []
    mine = trigrams(words(body))
    my_title = set(words(title))
    for other in earlier:
        where = f"'{other.project_title}' (script v{other.version})"
        if other.channel_id != channel_id:
            where += " on another channel"
        score = jaccard(mine, trigrams(words(other.body)))
        if score >= NEAR_COPY:
            findings.append(
                Finding(
                    "near_copy",
                    CheckSeverity.WARNING,
                    f"{score:.0%} of its three-word phrases are shared with {where}: "
                    "a near-copy; rewrite it or be sure it adds something new",
                    other.project_id,
                    score,
                )
            )
        elif score >= OVERLAP:
            findings.append(
                Finding(
                    "overlap",
                    CheckSeverity.NOTICE,
                    f"{score:.0%} of its three-word phrases are shared with {where}",
                    other.project_id,
                    score,
                )
            )
        title_score = jaccard(my_title, set(words(other.title)))
        if title_score >= SIMILAR_TITLE:
            findings.append(
                Finding(
                    "similar_title",
                    CheckSeverity.NOTICE,
                    f"its title is much like {where}: '{other.title}'",
                    other.project_id,
                    title_score,
                )
            )

    same_channel = [other for other in earlier if other.channel_id == channel_id]
    opening = _opening(body)
    if len(opening) == OPENING_WORDS:
        repeats = [o for o in same_channel if _opening(o.body) == opening]
        if len(repeats) >= REPEATS:
            findings.append(
                Finding(
                    "repeated_opening",
                    CheckSeverity.NOTICE,
                    f"'{' '.join(opening)} ...' also opens {len(repeats)} earlier scripts on "
                    "this channel: a template signature",
                )
            )
    ending = _ending(body)
    if ending:
        repeats = [o for o in same_channel if _ending(o.body) == ending]
        if len(repeats) >= REPEATS:
            findings.append(
                Finding(
                    "repeated_ending",
                    CheckSeverity.NOTICE,
                    f"the last sentence also ends {len(repeats)} earlier scripts on this "
                    "channel: a template signature",
                )
            )
    return findings
