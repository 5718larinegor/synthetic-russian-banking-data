"""Configuration: load canonical params (schema/params.json), apply scale preset,
and precompute deterministic counts shared across generator stages.

Exact quotas apply to the FULL profile (spec/09). Demo / 50k are scaled
proportionally (spec/07: demo/other scales recalculated proportionally).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARAMS_PATH = os.path.join(PROJECT_ROOT, "schema", "params.json")

SCALE_PRESETS = {
    "demo": 5000,
    "50k": 50000,
    "full": 200000,
    "500k": 500000,
}


def _load_params() -> dict:
    with open(PARAMS_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _round(n: float) -> int:
    return int(round(n))


@dataclass
class Params:
    scale_preset: str = "full"
    seed: int = 42
    bank_preset: str = "mixed"
    period_start: str = "2024-01-01"
    period_end: str = "2025-12-31"

    scale: float = field(init=False)
    clients_total: int = field(init=False)
    # client / account composition
    clients_fl: int = field(init=False)
    clients_ip: int = field(init=False)
    clients_ul: int = field(init=False)
    accounts_fl: int = field(init=False)
    accounts_ip: int = field(init=False)
    accounts_ul: int = field(init=False)
    accounts_total: int = field(init=False)
    # reference volumes
    n_banks: int = field(init=False)
    n_currencies: int = field(init=False)
    n_calendar: int = field(init=False)
    n_chart: int = field(init=False)
    n_instruments: int = field(init=False)
    n_account_instruments: int = field(init=False)
    n_external_counterparties: int = field(init=False)
    n_merchant_instruments: int = field(init=False)
    n_seed_balances: int = field(init=False)
    # payment totals (scaled; exact only for full)
    P: int = field(init=False)

    def __post_init__(self) -> None:
        p = _load_params()
        target = SCALE_PRESETS.get(self.scale_preset, 200000)
        self.scale = target / 200000.0
        cc = p["client_composition"]
        self.clients_fl = _round(cc["full_counts"]["FL"] * self.scale)
        self.clients_ip = _round(cc["full_counts"]["IP"] * self.scale)
        self.clients_ul = _round(cc["full_counts"]["UL"] * self.scale)
        # force exact total
        self.clients_ul = max(0, target - self.clients_fl - self.clients_ip)
        self.clients_total = self.clients_fl + self.clients_ip + self.clients_ul

        ac = cc["accounts_full"]
        self.accounts_fl = _round(ac["FL"] * self.scale)
        self.accounts_ip = _round(ac["IP"] * self.scale)
        self.accounts_ul = _round(ac["UL"] * self.scale)
        self.accounts_total = self.accounts_fl + self.accounts_ip + self.accounts_ul
        # every client has >= 1 account
        assert self.accounts_fl >= self.clients_fl
        assert self.accounts_ip >= self.clients_ip
        assert self.accounts_ul >= self.clients_ul

        rv = p["reference_volumes"]
        self.n_banks = rv["banks"]
        self.n_currencies = rv["currencies"]
        self.n_calendar = rv["calendar"]
        self.n_chart = rv["chart_of_accounts"]
        self.n_instruments = _round(rv["instruments"] * self.scale)
        self.n_account_instruments = _round(rv["account_instruments"] * self.scale)
        self.n_external_counterparties = _round(rv["external_counterparties"] * self.scale)
        self.n_merchant_instruments = _round(rv["merchant_instruments"] * self.scale)
        self.n_seed_balances = self.accounts_total

        pt = p["payment_totals"]
        self.P = _round(pt["P"] * self.scale)

    @property
    def period_days(self) -> int:
        from datetime import date

        s = date.fromisoformat(self.period_start)
        e = date.fromisoformat(self.period_end)
        return (e - s).days + 1
