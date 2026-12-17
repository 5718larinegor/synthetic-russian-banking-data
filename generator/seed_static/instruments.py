"""A3 — seed_static: instruments registry + account_instruments links.

CARD/PHONE/ACCOUNT_NUMBER/MERCHANT_NAME values are conditional synthetic (spec/12).
Identity is (kind, normalized_value); hash_value = SHA-256 (non-unique).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..config import Params
from ..hash_utils import sha256_hex
from ..rng import rng_for


def _card(idx: int) -> str:
    return f"2200{idx:012d}"


def _phone(idx: int) -> str:
    return f"9{idx:09d}"


def _acct_num(idx: int) -> str:
    return f"40702{idx:015d}"


def _merchant(idx: int) -> str:
    return f"МЕРЧАНТ {idx:05d}"


def generate(params: Params, rows):
    """Own account numbers, merchant locations and customer-level card/phone history."""
    from collections import defaultdict

    rng = rng_for("seed_static", params.seed, "instruments", params.period_start)
    instruments, links, merchants = [], [], []
    retail = defaultdict(list)
    shops = []

    def inst(kind, value):
        key = len(instruments) + 1
        instruments.append((str(key), kind, value, sha256_hex(value)))
        return key

    def link(account, key, start, stop=None, source="ONBOARDING"):
        seq = str(len(links) + 1)
        links.append((seq, str(account), str(key), start, stop, seq, "f" if stop else "t", source))

    for row in rows:
        aid, cid = int(row[0]), int(row[1])
        start = row[7] + " 00:00:00"
        stop = (datetime.fromisoformat(row[8]) + timedelta(days=1)).isoformat(" ") if row[8] else None
        link(aid, inst("ACCOUNT_NUMBER", row[3]), start, stop)
        if cid <= params.clients_fl:
            retail[cid].append((aid, start, stop))
        elif row[4] == "SETTLEMENT" and row[9] == "ACTIVE" and row[7] <= params.period_start:
            shops.append((aid, start))

    for i in range(params.n_merchant_instruments):
        aid, start = shops[i % len(shops)]
        key = inst("MERCHANT_NAME", _merchant(i + 1))
        link(aid, key, start)
        merchants.append((key, aid))

    # Customer-level links. Replacements split actual intervals, never duplicate them.
    remaining = params.n_account_instruments - len(links) - sum(map(len, retail.values())) * 2
    serial = {"CARD": 0, "PHONE": 0}
    changes = {}
    candidates = []
    for cid, accounts in retail.items():
        for kind in ("PHONE", "CARD"):
            change = datetime(2024, 1, 1) + timedelta(days=int(rng.integers(1, 730)))
            at = change.isoformat(" ")
            gain = sum(start < at and (not stop or at < stop) for _, start, stop in accounts)
            if gain:
                candidates.append((rng.random() * (2 if kind == "PHONE" else 1), cid, kind, at, gain))
    for _, cid, kind, at, gain in sorted(candidates):
        if gain <= remaining:
            changes[cid, kind] = at
            remaining -= gain
        if not remaining:
            break
    if remaining:
        raise ValueError("Infeasible history quota")
    for cid, accounts in retail.items():
        for kind, render, source in [("PHONE", _phone, "PHONE_CHANGE"), ("CARD", _card, "CARD_REISSUE")]:
            serial[kind] += 1
            old = inst(kind, render(serial[kind]))
            at = changes.get((cid, kind))
            if at:
                serial[kind] += 1
                new = inst(kind, render(serial[kind]))
            for aid, start, stop in accounts:
                if not at or (stop and stop <= at):
                    link(aid, old, start, stop)
                else:
                    if start < at:
                        link(aid, old, start, at)
                    link(aid, new, max(start, at), stop, source if start < at else "LINK")

    external = params.n_instruments - len(instruments)
    if not 0 < external <= params.n_external_counterparties - 5:
        raise ValueError("Infeasible external instrument quota")
    for i in range(external):
        inst("ACCOUNT_NUMBER", _acct_num(i + 1))
    return instruments, links, merchants
