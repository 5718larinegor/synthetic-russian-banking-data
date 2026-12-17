"""A3 — seed_static: external_counterparties generation.

Includes a small fixed set of technical cash/terminal counterparties (no bank_id)
whose ids are stable for the payment planner; remaining rows are external
persons/orgs/merchants/budget recipients (conditional synthetic requisites).
"""

from __future__ import annotations

from ..config import Params
from ..rng import rng_for

# Fixed technical counterparty ids (stable for the payment planner).
TECH_ATM_CASH_IN = 1
TECH_BRANCH_CASH_IN = 2
TECH_ATM_CASH_OUT = 3
TECH_SWIFT = 4
TECH_BUDGET = 5

_TECH = [
    (TECH_ATM_CASH_IN, "Технический контрагент: касса ATM (наличные)"),
    (TECH_BRANCH_CASH_IN, "Технический контрагент: касса BRANCH (наличные)"),
    (TECH_ATM_CASH_OUT, "Технический контрагент: терминал выдачи наличных"),
    (TECH_SWIFT, "Технический контрагент: SWIFT-расчёты"),
    (TECH_BUDGET, "Технический контрагент: казначейство/бюджет"),
]


def _inn_person(idx: int) -> str:
    head = f"77{2000000 + idx:08d}"
    return head + f"{sum(int(c) for c in head) % 97:02d}"


def _inn_org(idx: int) -> str:
    head = f"7{3000000 + idx:07d}"
    return head + f"{sum(int(c) for c in head) % 97:02d}"


def generate(params: Params, acct_num: list[tuple]) -> list[tuple]:
    """acct_num: list of (instrument_id, normalized_value) for ACCOUNT_NUMBER instruments."""
    rng = rng_for("seed_static", params.seed, "counterparties", params.period_start)
    n = params.n_external_counterparties

    rows: list[tuple] = []
    for ec_id, name in _TECH:
        rows.append((str(ec_id), None, None, None, None, None, None, "RU", None, None, "0", "0.00"))

    for i in range(n - len(_TECH)):
        ec_id = len(_TECH) + i + 1
        r = rng.random()
        if r < 0.30:
            ctype = "person"
            inn = _inn_person(i + 1)
            kpp = None
        elif r < 0.75:
            ctype = "org"
            inn = _inn_org(i + 1)
            kpp = f"77{5000000 + i:04d}"
        elif r < 0.95:
            ctype = "merchant"
            inn = _inn_org(i + 1)
            kpp = f"77{6000000 + i:04d}"
        else:
            ctype = "budget"
            inn = _inn_org(i + 1)
            kpp = f"77{7000000 + i:04d}"

        country = "RU" if rng.random() < 0.95 else str(rng.choice(["US", "DE", "CN", "KZ", "BY"]))

        inst_id = None
        bank_account = None
        if i < len(acct_num):
            aid, val = acct_num[i]
            inst_id = aid
            bank_account = val

        if bank_account is None:
            bank_account = f"40702{i + 1:015d}"

        bank_id = None
        bank_bic = None
        if ctype != "budget":
            bank_id = int(rng.integers(2, params.n_banks + 1))
            bank_bic = f"04{800000 + (bank_id - 1):07d}"

        rows.append(
            (
                str(ec_id),
                inst_id,
                inn,
                kpp,
                bank_bic,
                bank_account,
                str(bank_id) if bank_id else None,
                country,
                None,
                None,
                "0",
                "0.00",
            )
        )

    return rows
