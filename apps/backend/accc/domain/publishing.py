"""Publishing rules that need no network: YouTube's metadata limits and the upload body.

Every upload is private (ADR-031): YouTube makes a video public when ``privacyStatus`` is
left out, so the body always sets it, and a test holds it there. The audience
(``selfDeclaredMadeForKids``) comes from the channel and the AI disclosure
(``containsSyntheticMedia``) from the operator's editorial checklist; both are required.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

TITLE_MAX_CHARS = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX_CHARS = 500
#: YouTube's video categories that suit this command centre's channels.
CATEGORIES: dict[int, str] = {
    1: "Film & Animation",
    10: "Music",
    15: "Pets & Animals",
    17: "Sports",
    19: "Travel & Events",
    20: "Gaming",
    22: "People & Blogs",
    23: "Comedy",
    24: "Entertainment",
    26: "Howto & Style",
    27: "Education",
    28: "Science & Technology",
}
DEFAULT_CATEGORY = 24
#: Uploads a project may make a day with the default quota (videos.insert has its own bucket).
DAILY_UPLOADS = 100


def tags_length(tags: Sequence[str]) -> int:
    """How YouTube counts tag length: a tag with a space counts with its quotes, plus commas."""
    lengths = [len(tag) + (2 if " " in tag else 0) for tag in tags]
    return sum(lengths) + max(0, len(tags) - 1)


def metadata_problems(
    title: str, description: str, tags: Sequence[str], category_id: int
) -> list[str]:
    """What YouTube would refuse in this title, description and tag list."""
    problems = []
    if not title.strip():
        problems.append("the title is empty")
    if len(title) > TITLE_MAX_CHARS:
        problems.append(f"the title has {len(title)} characters; YouTube allows {TITLE_MAX_CHARS}")
    size = len(description.encode("utf-8"))
    if size > DESCRIPTION_MAX_BYTES:
        problems.append(f"the description is {size} bytes; YouTube allows {DESCRIPTION_MAX_BYTES}")
    for name, text in (("title", title), ("description", description)):
        if "<" in text or ">" in text:
            problems.append(f"the {name} contains < or >, which YouTube does not accept")
    if any(not tag.strip() for tag in tags):
        problems.append("a tag is empty")
    if any("<" in tag or ">" in tag or "," in tag for tag in tags):
        problems.append("tags may not contain <, > or commas")
    if tags_length(tags) > TAGS_MAX_CHARS:
        problems.append(f"the tags add up to {tags_length(tags)} characters; YouTube allows 500")
    if category_id not in CATEGORIES:
        problems.append(f"category {category_id} is not one of {sorted(CATEGORIES)}")
    return problems


def with_credits(description: str, credits: Sequence[str]) -> str:
    """The description with every credit line the licences ask for (added once, at the end)."""
    missing = [line for line in credits if line and line not in description]
    if not missing:
        return description
    joined = "\n".join(missing)
    return f"{description.rstrip()}\n\n{joined}" if description.strip() else joined


def video_resource(
    *,
    title: str,
    description: str,
    tags: Sequence[str],
    category_id: int,
    made_for_kids: bool,
    synthetic_media: bool,
    language: str,
) -> dict[str, Any]:
    """The body of a ``videos.insert`` request. Privacy is always private."""
    snippet: dict[str, Any] = {
        "title": title,
        "description": description,
        "categoryId": str(category_id),
        "defaultLanguage": language,
        "defaultAudioLanguage": language,
    }
    if tags:
        snippet["tags"] = list(tags)
    return {
        "snippet": snippet,
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": made_for_kids,
            "containsSyntheticMedia": synthetic_media,
            "embeddable": True,
            "license": "youtube",
        },
    }
