"""A3 — seed_static: accounts + account_opening_balances generation.

Account numbers are conditional synthetic 20-digit values (spec/12 Q03): GL code (5)
+ ISO currency numeric (3) + dense account id (12). Not claimed normatively verified.
"""

from __future__ import annotations

from datetime import date, timedelta

from ..config import Params
from ..rng import rng_for

# account_kind -> GL code (spec/04 model mapping)
KIND_GL = {
    "CURRENT": "40817",
    "SAVINGS": "40817",
    "SETTLEMENT": "40702",
    "DEPOSIT": "42301",
    "SPECIAL": "40820",
    "TRANSIT": "40911",
}


def _rand_date(rng, start: date, end: date) -> date:
    days = (end - start).days
    return start + timedelta(days=int(rng.integers(0, days + 1)))


def _kop(kopecks: int) -> str:
    sign = "-" if kopecks < 0 else ""
    k = abs(kopecks)
    return f"{sign}{k // 100}.{k % 100:02d}"


def generate(params: Params, residence_list: list[bool], clients) -> tuple[list[tuple], list[tuple]]:
    """Return (account_rows, opening_balance_rows)."""
    rng = rng_for("seed_static", params.seed, "accounts", params.period_start)
    fl, ip, ul = params.clients_fl, params.clients_ip, params.clients_ul
    acc_fl, acc_ip, acc_ul = params.accounts_fl, params.accounts_ip, params.accounts_ul
    PERIOD = date.fromisoformat(params.period_start)

    account_rows: list[tuple] = []
    opening_rows: list[tuple] = []
    account_meta: list[tuple] = []
    state = {"acc_id": 0}

    def emit(
        client_id,
        kind,
        currency,
        open_date,
        status,
        close_date,
        status_reason,
        status_date,
        overdraft_allowed,
        overdraft_limit,
        daily_limit,
        balance_kopecks,
    ):
        state["acc_id"] += 1
        acc_id = state["acc_id"]
        gl = KIND_GL[kind]
        num = f"{gl}{currency}{acc_id:012d}"
        as_of = max(open_date, PERIOD)
        account_rows.append(
            (
                str(acc_id),
                str(client_id),
                "1",
                num,
                kind,
                gl,
                currency,
                open_date.isoformat(),
                close_date.isoformat() if close_date else None,
                status,
                status_reason,
                status_date.isoformat(),
                "t" if overdraft_allowed else "f",
                _kop(overdraft_limit),
                _kop(daily_limit) if daily_limit is not None else None,
            )
        )
        opening_rows.append(
            (
                str(acc_id),
                as_of.isoformat(),
                _kop(balance_kopecks),
                "SEED",
                "1",
            )
        )
        account_meta.append((acc_id, client_id, kind, currency, open_date.isoformat()))

    def emit_client(client_id, client_type, residence, extra_count):
        is_nonres = not residence
        if client_type == "FL":
            primary_kind = "SPECIAL" if is_nonres else "CURRENT"
            extra_kinds = ["SAVINGS", "DEPOSIT"]
        elif client_type == "IP":
            primary_kind = "SPECIAL" if is_nonres else "SETTLEMENT"
            extra_kinds = ["SETTLEMENT"]
        else:  # UL
            primary_kind = "SPECIAL" if is_nonres else "SETTLEMENT"
            extra_kinds = ["DEPOSIT"]

        rel = date.fromisoformat(clients[client_id - 1][10])
        open_date = min(date(2025, 12, 31), rel + timedelta(days=int(rng.integers(0, 60))))
        status = str(rng.choice(["ACTIVE", "BLOCKED", "FROZEN", "CLOSED"], p=[0.92, 0.03, 0.02, 0.03]))
        close_date = None
        status_reason = None
        status_date = open_date
        if status == "CLOSED":
            close_date = _rand_date(rng, open_date, date(2025, 12, 31))
            status_date = close_date
            status_reason = "счёт закрыт (условно)"
        elif status == "BLOCKED":
            status_date = _rand_date(rng, open_date, date(2025, 12, 31))
            status_reason = "блокировка по заявлению (условно)"
        elif status == "FROZEN":
            status_date = _rand_date(rng, open_date, date(2025, 12, 31))
            status_reason = "заморозка (условно)"

        overdraft_allowed = rng.random() < 0.05
        overdraft_limit = int(rng.integers(5_000_000, 50_000_000)) if overdraft_allowed else 0
        daily_limit = (
            int(rng.integers(10_000_000, 1_000_000_000))
            if (client_type in ("IP", "UL") and rng.random() < 0.5)
            else None
        )

        # Synthetic opening amounts, in kopecks, segmented by customer type.
        lo, hi = {"FL": (15_000, 320_000), "IP": (500_000, 4_000_000), "UL": (2_000_000, 12_000_000)}[
            client_type
        ]
        balance = int(rng.integers(lo * 100, hi * 100))

        emit(
            client_id,
            primary_kind,
            "643",
            open_date,
            status,
            close_date,
            status_reason,
            status_date,
            overdraft_allowed,
            overdraft_limit,
            daily_limit,
            balance,
        )

        for j in range(extra_count):
            kind = extra_kinds[j % len(extra_kinds)]
            cur = "643"
            if kind in ("SAVINGS", "DEPOSIT", "SPECIAL"):
                r = rng.random()
                cur = "840" if r < 0.02 else ("978" if r < 0.03 else "643")
            eopen = _rand_date(rng, open_date, date(2025, 12, 31))
            emit(
                client_id,
                kind,
                cur,
                eopen,
                "ACTIVE",
                None,
                None,
                eopen,
                False,
                0,
                None,
                int(rng.integers(lo * 100, hi * 100))
                if cur == "643"
                else int(rng.integers(150_000, 1_500_000)),
            )

    # FL clients: client_id 1..fl
    extra_total = acc_fl - fl
    for i in range(fl):
        extra = extra_total * (i + 1) // fl - extra_total * i // fl
        emit_client(i + 1, "FL", residence_list[i], extra)

    # IP clients: client_id fl+1 .. fl+ip
    extra_total = acc_ip - ip
    for i in range(ip):
        extra = extra_total * (i + 1) // ip - extra_total * i // ip
        emit_client(fl + i + 1, "IP", residence_list[fl + i], extra)

    # UL clients: client_id fl+ip+1 .. fl+ip+ul
    extra_total = acc_ul - ul
    for i in range(ul):
        extra = extra_total * (i + 1) // ul - extra_total * i // ul
        emit_client(fl + ip + i + 1, "UL", residence_list[fl + ip + i], extra)

    return account_rows, opening_rows, account_meta
