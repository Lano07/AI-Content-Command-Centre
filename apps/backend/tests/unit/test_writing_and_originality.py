"""Script, storyboard and originality rules (no database)."""

from __future__ import annotations

from accc.domain.originality import (
    RIGHT_QUOTE,
    EarlierScript,
    check_originality,
    jaccard,
    trigrams,
    words,
)
from accc.domain.writing import (
    chunks,
    estimate_seconds,
    scene_problems,
    scene_word_counts,
    spoken_words,
)

SCRIPT = (
    "A red fox hears a mouse under deep snow. It leaps high, nose first. "
    "Scientists think it uses the magnetic field to aim."
)


def test_words_are_split_like_the_narration_engine_splits_them() -> None:
    assert spoken_words("A red  fox,\nnose first.") == ["A", "red", "fox,", "nose", "first."]
    assert estimate_seconds(29) == 10.0
    assert estimate_seconds(29, speed=2.0) == 5.0
    assert estimate_seconds(29, speed=0) == 10.0  # a broken profile value is ignored


def test_scenes_must_reuse_the_script_words_in_order() -> None:
    good = [
        "A red fox hears a mouse under deep snow.",
        "It leaps high, nose first.",
        "Scientists think it uses the magnetic field to aim.",
    ]
    assert scene_problems(SCRIPT, good) == []
    assert scene_word_counts(good) == [9, 5, 9]
    # Line breaks and spacing do not matter; words do.
    assert scene_problems(SCRIPT, ["A red fox\nhears a mouse under deep snow. It", *good[1:]]) != []
    assert scene_problems(SCRIPT, [good[0], "It leaps  high,\nnose first.", good[2]]) == []

    changed = scene_problems(SCRIPT, [good[0], "It jumps high, nose first.", good[2]])
    assert changed and "'leaps'" in changed[0] and "'jumps'" in changed[0]
    assert "stop before the end" in scene_problems(SCRIPT, good[:2])[0]
    assert "past the end" in scene_problems(SCRIPT, [*good, "Extra words."])[0]
    assert "no narration" in scene_problems(SCRIPT, [good[0], "  ", *good[1:]])[0]


def test_chunks() -> None:
    assert chunks(list(range(10)), 8) == [list(range(8)), [8, 9]]
    assert chunks([], 8) == []


def earlier(
    body: str, *, title: str = "Other", channel: str = "chn_a", n: int = 1
) -> EarlierScript:
    return EarlierScript(f"prj_{n}", f"Project {n}", channel, 1, title, body)


def test_measures() -> None:
    curly = "Don" + RIGHT_QUOTE + "t STOP, don't!"
    assert words(curly) == ["don't", "stop", "don't"]
    a, b = trigrams(words("one two three four")), trigrams(words("one two three five"))
    assert jaccard(a, b) == 1 / 3
    assert jaccard(set(), set()) == 0.0


def test_near_copies_and_overlap_are_flagged_and_explained() -> None:
    near = SCRIPT.replace("deep snow", "thick snow")
    findings = check_originality("Snow fox", SCRIPT, "chn_a", [earlier(near)])
    assert [f.code for f in findings] == ["near_copy"]
    assert findings[0].severity == "warning" and findings[0].project_id == "prj_1"
    assert "Project 1" in findings[0].message

    unrelated = "Octopuses taste with their arms and can change colour in a blink."
    assert check_originality("Snow fox", SCRIPT, "chn_a", [earlier(unrelated)]) == []

    other_channel = check_originality("Snow fox", SCRIPT, "chn_a", [earlier(SCRIPT, channel="b")])
    assert "on another channel" in other_channel[0].message


def test_template_signatures_on_the_same_channel() -> None:
    def body(topic: str) -> str:
        return f"Did you know that {topic} is strange? Here is why. Follow for more!"

    history = [earlier(body(t), n=i) for i, t in enumerate(["sand", "ice", "glass"])]
    codes = [f.code for f in check_originality("New", body("fog"), "chn_a", history)]
    assert codes.count("repeated_opening") == 1
    assert codes.count("repeated_ending") == 1
    # Other channels do not count towards a template signature.
    elsewhere = [earlier(body(t), channel="chn_b", n=i) for i, t in enumerate(["sand", "ice"])]
    codes = [f.code for f in check_originality("New", body("fog"), "chn_a", elsewhere)]
    assert "repeated_opening" not in codes and "repeated_ending" not in codes


def test_similar_titles() -> None:
    findings = check_originality(
        "Why foxes dive into snow",
        "Completely different words here about a different topic entirely today.",
        "chn_a",
        [
            earlier(
                "Unrelated text about rivers and the sea and fish.", title="Why foxes dive in snow"
            )
        ],
    )
    assert [f.code for f in findings] == ["similar_title"]
