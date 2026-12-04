"""Readable, sortable, globally unique IDs such as ``job_01JF3Q8ZK6V4W2X9B7C5D1E0FA``.

Format: ``<prefix>_<ULID>``. A ULID is 48 bits of millisecond time plus 80 random
bits, encoded in Crockford base32 (26 characters). IDs sort by creation time and
stay unique across machines, so job and asset IDs can safely appear in worker
folders, notebooks and logs.
"""

from __future__ import annotations

import re
import secrets
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ID_RE = re.compile(r"^[a-z]{2,4}_[0-9A-HJKMNP-TV-Z]{26}$")


def _ulid() -> str:
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    chars = []
    for _ in range(26):
        value, index = divmod(value, 32)
        chars.append(_ALPHABET[index])
    return "".join(reversed(chars))


def new_id(prefix: str) -> str:
    if not re.fullmatch(r"[a-z]{2,4}", prefix):
        raise ValueError("prefix must be 2-4 lowercase letters")
    return f"{prefix}_{_ulid()}"


def is_valid_id(value: str, prefix: str | None = None) -> bool:
    if not _ID_RE.match(value):
        return False
    return prefix is None or value.startswith(f"{prefix}_")
