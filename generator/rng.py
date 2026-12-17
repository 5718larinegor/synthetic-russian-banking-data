"""Deterministic RNG streams (PCG64, NumPy pinned).

Per spec/07: a deterministic seed stream is derived from master_seed + version +
entity name + chunk_day (+ object/profile key as needed). No system now(), no
Python hash(), no locale, no thread-order dependence.
"""

from __future__ import annotations

import hashlib

import numpy as np

SCHEMA_VERSION = "2.1.2"


def stream_seed(*parts) -> int:
    """Derive a stable 64-bit seed from the concatenation of canonical parts."""
    key = "|".join(str(p) for p in parts)
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def rng_for(*parts) -> np.random.Generator:
    """Return an independent PCG64 generator for the given stream key."""
    return np.random.Generator(np.random.PCG64(stream_seed(*parts)))


def rng_for_key(
    master_seed: int, entity: str, chunk_day: str, object_key: str = ""
) -> np.random.Generator:
    return rng_for(SCHEMA_VERSION, master_seed, entity, chunk_day, object_key)


def ints(rng: np.random.Generator, low: int, high: int, size: int) -> np.ndarray:
    """Uniform integers in [low, high] inclusive (high must be <= int64 max)."""
    return rng.integers(low, high + 1, size=size, dtype="int64")


def choice(rng: np.random.Generator, values, size: int):
    return rng.choice(values, size=size)


def weighted(rng: np.random.Generator, keys: list, weights: list, size: int):
    """Sample keys according to weights (normalized), size samples."""
    w = np.asarray(weights, dtype="float64")
    w = w / w.sum()
    idx = rng.choice(len(keys), size=size, p=w)
    return np.asarray(keys, dtype=object)[idx]
