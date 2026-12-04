"""IDs are readable, unique and sort by creation time; times are UTC."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from accc.ids import is_valid_id, new_id
from accc.timeutil import isoformat


def test_new_id_has_prefix_and_ulid() -> None:
    value = new_id("job")
    assert value.startswith("job_")
    assert len(value) == len("job_") + 26
    assert is_valid_id(value)
    assert is_valid_id(value, "job")


def test_ids_sort_by_creation_time() -> None:
    first = new_id("job")
    time.sleep(0.003)
    second = new_id("job")
    assert first < second


def test_ids_are_unique() -> None:
    assert len({new_id("ast") for _ in range(2000)}) == 2000


@pytest.mark.parametrize("prefix", ["", "j", "JOB", "toolong", "jo1", "jo_"])
def test_prefix_must_be_short_lowercase(prefix: str) -> None:
    with pytest.raises(ValueError, match="prefix"):
        new_id(prefix)


def test_is_valid_id_rejects_malformed_values() -> None:
    assert not is_valid_id("job_123")
    assert not is_valid_id(new_id("job"), "ast")
    assert not is_valid_id("job_" + "I" * 26)  # I, L, O and U are not in the alphabet
    assert not is_valid_id("../etc/passwd")


def test_isoformat_is_utc_with_z() -> None:
    assert isoformat(None) is None
    assert isoformat(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02T03:04:05Z"
    plus_two = timezone(timedelta(hours=2))
    assert isoformat(datetime(2026, 1, 2, 5, 4, 5, tzinfo=plus_two)) == "2026-01-02T03:04:05Z"
