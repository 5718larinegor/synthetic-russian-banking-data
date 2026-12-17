"""Hashing and canonical serialization (spec/07, spec/04 domain H)."""

from __future__ import annotations

import hashlib
import json


def sha256_hex(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def sha256_bytes_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(obj) -> str:
    """Canonical JSON: sorted keys, compact separators, no ASCII escaping."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def kopeck_str(kopecks: int) -> str:
    """Format integer kopecks as a fixed 2-decimal string, e.g. 12345 -> '123.45'."""
    sign = "-" if kopecks < 0 else ""
    k = abs(kopecks)
    return f"{sign}{k // 100}.{k % 100:02d}"


def kopeck_decimal(kopecks: int):
    """Return a Decimal from integer kopecks (exact, no float)."""
    from decimal import Decimal

    return Decimal(kopecks) / Decimal(100)
