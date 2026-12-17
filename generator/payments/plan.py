"""B1+B2 — global payment intention plan and lifecycle events.

Deterministic: exact quotas (see quotas.py), PCG64 streams, stable idempotency keys.
Outgoing amounts are capped to available balance during a chronological walk so the
ledger stays balance-feasible (min 1 RUB).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from itertools import islice

from ..config import Params
from ..hash_utils import sha256_hex
from ..rng import rng_for
from .quotas import Quotas
from .quotas import compute as compute_quotas

# fixed technical counterparty ids (see seed_static/counterparties.py)
TECH_CASH_IN_ATM = 1
TECH_CASH_IN_BRANCH = 2
TECH_CASH_OUT = 3
TECH_SWIFT = 4
TECH_BUDGET = 5

PURPOSE_TEXT = {
    "P2P_PERSONAL": "Перевод между физическими лицами",
    "OWN_TRANSFER": "Перевод между собственными счетами",
    "SALARY": "Заработная плата",
    "PENSION": "Пенсионная выплата",
    "ADVANCE": "Аванс по зарплате",
    "GOODS": "Оплата товаров",
    "SERVICES": "Оплата услуг",
    "CASH": "Операция с наличными",
    "ACQUIRING": "Эквайринговая операция",
    "FX": "Конверсия валюты",
    "FOREIGN": "Валютный перевод",
    "TAX_FZL": "Налоговый платёж",
    "TAX_BUSINESS": "Налоговый платёж организации",
    "REFUND": "Возврат средств",
    "OTHER": "Валютный перевод",
}


@dataclass(slots=True)
class Pay:
    """Compact payment intention record (memory-bounded for the full run)."""

    pid: int
    direction: str
    created_day: date
    tx_type: str
    method: str
    channel: str
    purpose: str
    scenario: object
    sender_acct: object
    receiver_acct: object
    sender_ec: object
    receiver_ec: object
    receiver_inst: object
    amount: int
    currency: str
    fx_rate: object
    _fx: object
    receiver_amount: object
    receiver_currency: object
    nds: object
    cash_in_source: object
    cash_out_bic: object
    vo: object
    batch_id: object
    related: object
    status: str
    trajectory: str
    is_refund: bool
    _settle: object
    _refund_frac: object
    _posted_day: object = None
    _posted_hm: object = None


def load_meta(conn, params: Params) -> dict:
    cur = conn.cursor()

    accounts = []
    cur.execute(
        "SELECT account_id, client_id, account_kind, currency_code, overdraft_limit "
        "FROM srb.accounts WHERE status = 'ACTIVE' AND open_date <= '2025-12-01' ORDER BY account_id"
    )
    for a in cur:
        accounts.append((a[0], a[1], a[2], a[3], int(a[4] * 100)))

    seed = {}
    cur.execute("SELECT account_id, balance FROM srb.account_opening_balances")
    for r in cur:
        seed[r[0]] = int(r[1] * 100)

    merchants = conn.execute("""
        SELECT ai.instrument_id, ai.account_id
        FROM srb.account_instruments ai JOIN srb.instruments i USING(instrument_id)
        WHERE ai.is_current AND i.kind='MERCHANT_NAME' ORDER BY ai.instrument_id
    """).fetchall()

    external_ecs = []
    cur.execute("SELECT ec_id FROM srb.external_counterparties WHERE ec_id > 5 ORDER BY ec_id")
    for r in cur:
        external_ecs.append(r[0])

    working = set()
    cur.execute("SELECT date FROM srb.calendar WHERE is_working ORDER BY date")
    for r in cur:
        working.add(r[0].isoformat())

    fx_by_client = {}
    cur.execute(
        "SELECT client_id, account_id, currency_code FROM srb.accounts "
        "WHERE status = 'ACTIVE' AND open_date <= '2025-12-01' AND currency_code <> '643' ORDER BY client_id, account_id"
    )
    for cid, aid, curcy in cur:
        fx_by_client.setdefault(cid, []).append((aid, curcy))

    opened = dict(conn.execute("SELECT account_id, open_date FROM srb.accounts"))
    profiles = dict(conn.execute("SELECT client_id, occupation_category FROM srb.clients"))
    return {
        "opened": opened,
        "profiles": profiles,
        "accounts": accounts,
        "seed": seed,
        "merchants": merchants,
        "external_ecs": external_ecs,
        "working": working,
        "fx_by_client": fx_by_client,
    }


def income(p):
    base = 20_000_00 + p.receiver_acct * 17989 % 120_000_00
    return {"SALARY": base, "ADVANCE": base // 2, "PENSION": 15_000_00 + base // 8}[p.purpose]


def fund_payroll(instructions, employers, balances, first_batch):
    """Match recurring employees to solvent employers before discretionary spending."""
    import heapq
    from collections import Counter, defaultdict

    employees = defaultdict(list)
    for p in instructions:
        if p.direction == "INT" and p.purpose in ("SALARY", "ADVANCE"):
            employees[p.receiver_acct].append(p)
    available = [(-balances[aid], aid) for aid in employers]
    heapq.heapify(available)
    reserved = Counter()
    groups = {}
    for orders in employees.values():
        _limit, employer = heapq.heappop(available)
        for p in orders:
            p.sender_acct = employer
            key = employer, p.created_day
            p.batch_id = groups.setdefault(key, first_batch + len(groups))
            amount = income(p)
            reserved[employer] += amount + (amount * 15 + 500) // 1000
        if reserved[employer] + 2000_00 >= balances[employer]:
            raise ValueError("Insufficient funds for payroll")
        heapq.heappush(available, (reserved[employer] - balances[employer], employer))
    return reserved


def split_refund(principal):
    first = principal * 40 // 100
    return first, principal - first


def convert(kopecks, rate_in_hundredths):
    return (kopecks * rate_in_hundredths + 50) // 100


@lru_cache(maxsize=2048)
def _day(ordinal):
    return date.fromordinal(ordinal)


def _rand_day(rng, start: date, end: date) -> date:
    days = (end - start).days
    return _day(start.toordinal() + int(rng.integers(0, days + 1)))


def _kop(v) -> str:
    sign = "-" if v < 0 else ""
    k = abs(v)
    return f"{sign}{k // 100}.{k % 100:02d}"


def build(params: Params, meta: dict, sink=None):
    """Generate plan. If sink is provided, stream rows via sink(payment_row, event_rows); else return (payment_rows, event_rows)."""
    q: Quotas = compute_quotas(params.scale_preset)
    rng = rng_for("payments", params.seed, "plan", params.period_start)
    PERIOD = date.fromisoformat(params.period_start)
    PEND = date.fromisoformat(params.period_end)

    accounts = meta["accounts"]
    seed = meta["seed"]
    merchants = meta["merchants"]
    ext = meta["external_ecs"]
    working = meta["working"]
    fx_by_client = meta["fx_by_client"]

    balance = dict(seed)
    overdraft = {a[0]: a[4] for a in accounts}
    # Passive savings/deposits are not part of the transfer pool. Keep FX pairs available.
    rub_accounts = [
        a
        for a in accounts
        if a[3] == "643"
        and (a[2] not in ("SAVINGS", "DEPOSIT") or a[0] % 3 == 0 or a[1] in fx_by_client)
    ]
    acct_by_kind = {}
    for a in rub_accounts:
        acct_by_kind.setdefault(a[2], []).append(a)
    account_client = {a[0]: a[1] for a in rub_accounts}
    multi_by_client = {}
    for a in rub_accounts:
        multi_by_client.setdefault(a[1], []).append(a[0])
    multi_clients = [cid for cid, aids in multi_by_client.items() if len(aids) >= 2]

    from bisect import bisect_right
    from collections import Counter

    opened = meta["opened"]
    profiles = meta["profiles"]
    workdays = sorted(map(date.fromisoformat, working))

    def payroll_days(days):
        return [
            workdays[bisect_right(workdays, d) - 1]
            for d in (PERIOD + timedelta(days=i) for i in range(params.period_days))
            if d.day in days and d >= workdays[0]
        ]

    paydays, pensions = payroll_days((5, 20)), payroll_days((3,))
    workers = [
        a[0]
        for a in acct_by_kind["CURRENT"]
        if opened[a[0]] <= PERIOD and profiles[a[1]] == "WAGE_EMPLOYEE"
    ]
    retired = [
        a[0]
        for a in acct_by_kind["CURRENT"]
        if opened[a[0]] <= PERIOD and profiles[a[1]] == "PENSIONER"
    ]
    employers = [a[0] for a in acct_by_kind["SETTLEMENT"] if opened[a[0]] <= PERIOD]
    rng.shuffle(workers)
    rng.shuffle(employers)
    payroll_index = Counter()
    payments: list[Pay] = []
    pid = 0

    def new_payment(direction, created_day, tx_type, method, channel, purpose, scenario=None):
        nonlocal pid
        pid += 1
        return Pay(
            pid=pid,
            direction=direction,
            created_day=created_day,
            tx_type=tx_type,
            method=method,
            channel=channel,
            purpose=purpose,
            scenario=scenario,
            sender_acct=None,
            receiver_acct=None,
            sender_ec=None,
            receiver_ec=None,
            receiver_inst=None,
            amount=0,
            currency="643",
            fx_rate=None,
            _fx=None,
            receiver_amount=None,
            receiver_currency=None,
            nds=None,
            cash_in_source=None,
            cash_out_bic=None,
            vo=None,
            batch_id=None,
            related=None,
            status="POSTED",
            trajectory="normal",
            is_refund=False,
            _settle=None,
            _refund_frac=None,
        )

    def pick_ext():
        return ext[int(rng.integers(0, len(ext)))]

    def fl_account():
        pool = acct_by_kind.get("CURRENT")
        return pool[int(rng.integers(0, len(pool)))][0]

    def settlement_account():
        pool = acct_by_kind.get("SETTLEMENT") or acct_by_kind.get("CURRENT")
        return pool[int(rng.integers(0, len(pool)))][0]

    def any_account():
        return rub_accounts[int(rng.integers(0, len(rub_accounts)))][0]

    # 1. Acquiring IN (A): groups of 5, round-robin merchant, batch T+1
    n_merch = len(merchants)
    used = set()
    batch_idx = 0
    remaining = q.A
    while remaining > 0:
        size = min(5, remaining)
        inst, owner_acc = merchants[batch_idx % n_merch]
        while True:
            t = _rand_day(rng, PERIOD, workdays[-1] - timedelta(days=1))
            settle = workdays[bisect_right(workdays, t)]
            if (inst, settle) not in used:
                used.add((inst, settle))
                break
        for _ in range(size):
            p = new_payment("IN", t, "POS", "ACQUIRING", "POS_TERMINAL", "ACQUIRING")
            p.sender_ec = pick_ext()
            p.receiver_acct = owner_acc
            p.receiver_inst = inst
            p.batch_id = batch_idx + 1
            p._settle = settle
            payments.append(p)
        batch_idx += 1
        remaining -= size

    del used
    # 2. Conversion (X): own foreign -> own RUB (only eligible clients)
    rub_by_client = {}
    for a in accounts:
        if a[3] == "643":
            rub_by_client.setdefault(a[1], []).append(a[0])
    fx_eligible = [cid for cid in fx_by_client if cid in rub_by_client]
    for _ in range(q.X):
        t = _rand_day(rng, PERIOD, PEND)
        p = new_payment("INT", t, "FOREIGN", "INTERNAL", "WEB", "FX", "OWN_ACCOUNT_TRANSFER")
        if fx_eligible:
            cid = fx_eligible[int(rng.integers(0, len(fx_eligible)))]
            fx_accs = fx_by_client[cid]
            src_aid, src_cur = fx_accs[int(rng.integers(0, len(fx_accs)))]
            dst_aid = rub_by_client[cid][int(rng.integers(0, len(rub_by_client[cid])))]
            p.sender_acct = src_aid
            p.receiver_acct = dst_aid
            p.currency = src_cur
            p._fx = int(rng.integers(8000, 11000))
            p.fx_rate = f"{p._fx // 100}.{p._fx % 100:02d}000000"
        payments.append(p)

    # 3. Direct pool (D)
    direct = []
    for cat, count in q.direct_categories:
        print(f"[plan] {cat}: {count:,}", flush=True)
        for _ in range(count):
            t = _rand_day(rng, PERIOD, PEND)
            if cat == "OWN":
                p = new_payment(
                    "INT",
                    t,
                    "PAYMENT",
                    "INTERNAL",
                    "APP_MOBILE",
                    "OWN_TRANSFER",
                    "OWN_ACCOUNT_TRANSFER",
                )
                cid = multi_clients[int(rng.integers(0, len(multi_clients)))]
                aids = multi_by_client[cid]
                src = aids[int(rng.integers(0, len(aids)))]
                dst = src
                while dst == src:
                    dst = aids[int(rng.integers(0, len(aids)))]
                p.sender_acct = src
                p.receiver_acct = dst
            elif cat == "INTRABANK":
                salary = rng.random() < 0.25
                p = new_payment(
                    "INT",
                    t,
                    "PAYMENT",
                    "INTERNAL" if salary else "REKVIZITY",
                    "BRANCH" if salary else "WEB",
                    "SALARY" if salary else ("SERVICES" if rng.random() < 0.5 else "GOODS"),
                    "INTRABANK_TRANSFER",
                )
                if salary:
                    p.sender_acct = settlement_account()
                    p.receiver_acct = fl_account()
                else:
                    sender = any_account()
                    receiver = any_account()
                    for _ in range(10):
                        if account_client.get(receiver) != account_client.get(sender):
                            break
                        receiver = any_account()
                    p.sender_acct = sender
                    p.receiver_acct = receiver
            elif cat == "OUT_P2P":
                p = new_payment(
                    "OUT",
                    t,
                    "P2P",
                    "SBP" if rng.random() < 0.5 else "CARD_TO_CARD",
                    "SBP_APP" if rng.random() < 0.5 else "APP_MOBILE",
                    "P2P_PERSONAL",
                )
                p.sender_acct = fl_account()
                p.receiver_ec = pick_ext()
            elif cat == "OUT_POS":
                p = new_payment("OUT", t, "POS", "ACQUIRING", "POS_TERMINAL", "GOODS")
                p.sender_acct = fl_account()
                p.receiver_ec = pick_ext()
            elif cat == "OUT_BUDGET":
                p = new_payment(
                    "OUT",
                    t,
                    "BUDGET",
                    "REKVIZITY",
                    "WEB",
                    "TAX_FZL" if rng.random() < 0.6 else "TAX_BUSINESS",
                )
                p.sender_acct = settlement_account()
                p.receiver_ec = TECH_BUDGET if rng.random() < 0.5 else pick_ext()
            elif cat == "CASH_OUT":
                p = new_payment(
                    "OUT", t, "CASH_OUT", "CASH", "ATM" if rng.random() < 0.7 else "BRANCH", "CASH"
                )
                p.sender_acct = fl_account()
                p.receiver_ec = TECH_CASH_OUT
            elif cat == "SWIFT_OUT":
                p = new_payment("OUT", t, "FOREIGN", "SWIFT", "WEB", "OTHER")
                p.sender_acct = settlement_account()
                p.receiver_ec = TECH_SWIFT if rng.random() < 0.5 else pick_ext()
                p.vo = f"{int(rng.integers(1000, 9999)):04d}"
            elif cat == "IN_P2P":
                salary = rng.random() < 0.15
                p = new_payment(
                    "IN",
                    t,
                    "PAYMENT" if salary else "P2P",
                    "SBP" if rng.random() < 0.5 else "CARD_TO_CARD",
                    "SBP_APP" if rng.random() < 0.5 else "APP_MOBILE",
                    "SALARY" if salary else "P2P_PERSONAL",
                )
                p.sender_ec = pick_ext()
                p.receiver_acct = fl_account()
            else:  # CASH_IN
                p = new_payment(
                    "IN", t, "CASH_IN", "CASH", "ATM" if rng.random() < 0.5 else "BRANCH", "CASH"
                )
                p.sender_ec = TECH_CASH_IN_ATM if rng.random() < 0.5 else TECH_CASH_IN_BRANCH
                p.receiver_acct = fl_account()
                p.cash_in_source = p.channel
                p.sender_ec = TECH_CASH_IN_ATM if p.channel == "ATM" else TECH_CASH_IN_BRANCH
            if p.purpose == "SALARY":
                # Stable employee/firm assignment, repeated payroll over the calendar.
                k = payroll_index[p.direction]
                payroll_index[p.direction] += 1
                offset = 0 if p.direction == "INT" else len(workers) // 2
                worker = k % max(1, len(workers) // 2)
                slot = (k // max(1, len(workers) // 2) + worker // 12) % len(paydays)
                p.receiver_acct = workers[worker + offset]
                p.created_day = paydays[slot]
                if p.created_day.day >= 15:
                    p.purpose = "ADVANCE"
                firm = worker // 12
                if p.direction == "INT":
                    p.sender_acct = employers[firm % len(employers)]
                else:
                    p.sender_ec = ext[firm % len(ext)]
                    p.method, p.channel = "REKVIZITY", "API"
                p.batch_id = q.B + 1 + (firm * 2 + int(p.direction == "IN")) * len(paydays) + slot
            elif cat == "IN_P2P" and rng.random() < 0.1:
                k = payroll_index["pension"]
                payroll_index["pension"] += 1
                p.purpose, p.tx_type, p.method, p.channel = "PENSION", "PAYMENT", "REKVIZITY", "API"
                p.receiver_acct = retired[k % len(retired)]
                p.sender_ec = TECH_BUDGET
                p.created_day = pensions[(k // len(retired) + k % len(retired)) % len(pensions)]
            elif p.method in ("SBP", "CARD_TO_CARD"):
                p.channel = "SBP_APP" if p.method == "SBP" else "APP_MOBILE"
            direct.append(p)
            payments.append(p)

    # 4. Refunds (F): separate orders referencing OUT_POS originals
    pos_originals = list(
        islice(
            (p for p in direct if p.purpose == "GOODS" and p.direction == "OUT"), q.unique_originals
        )
    )
    orig_refunds = {}  # original pid -> [refund payment dicts]
    for i, orig in enumerate(pos_originals):
        n_refunds = 2 if i < q.refund_chains_two else 1
        rps = []
        for j in range(n_refunds):
            t = _rand_day(rng, PERIOD, PEND)
            rp = new_payment("IN", t, orig.tx_type, orig.method, orig.channel, "REFUND")
            rp.sender_ec = orig.receiver_ec
            rp.receiver_acct = orig.sender_acct
            rp.related = orig.pid
            rp.is_refund = True
            rp._refund_frac = int(rng.integers(10, 51))
            rps.append(rp)
            payments.append(rp)
        orig_refunds[orig.pid] = rps

    # 5. Declined / suspended (never posted)
    for _ in range(q.new_declined):
        t = _rand_day(rng, PERIOD, PEND)
        p = new_payment("OUT", t, "P2P", "SBP", "SBP_APP", "P2P_PERSONAL")
        p.sender_acct = fl_account()
        p.receiver_ec = pick_ext()
        p.status = "DECLINED"
        p.trajectory = "new_declined"
        payments.append(p)
    for _ in range(q.suspended_final):
        t = _rand_day(rng, PERIOD, PEND)
        p = new_payment("OUT", t, "P2P", "SBP", "SBP_APP", "P2P_PERSONAL")
        p.sender_acct = fl_account()
        p.receiver_ec = pick_ext()
        p.status = "SUSPENDED"
        p.trajectory = "suspended_final"
        payments.append(p)
    for _ in range(q.suspended_declined):
        t = _rand_day(rng, PERIOD, PEND)
        p = new_payment("OUT", t, "P2P", "SBP", "SBP_APP", "P2P_PERSONAL")
        p.sender_acct = fl_account()
        p.receiver_ec = pick_ext()
        p.status = "DECLINED"
        p.trajectory = "suspended_declined"
        payments.append(p)

    # 6. Mark reversals (R) among OUT direct transfers + suspended_posted subset
    out_direct = (
        p for p in direct if p.direction == "OUT" and p.purpose in ("P2P_PERSONAL", "SERVICES")
    )
    for p in islice(out_direct, q.R):
        p.trajectory = "reversed"
        p.status = "REVERSED"
    del out_direct
    posted_primary = (p for p in payments if not p.is_refund and p.status in ("POSTED", "REVERSED"))
    for p in islice(posted_primary, q.suspended_posted):
        if p.trajectory == "normal":
            p.trajectory = "suspended_posted"
    del posted_primary
    times = {(h, m): (h, m) for h in range(8, 18) for m in range(60)}
    print("[plan] calendar", flush=True)

    for p in payments:
        if p.is_refund:
            continue
        first = max(PERIOD, opened.get(p.sender_acct, PERIOD), opened.get(p.receiver_acct, PERIOD))
        last = PEND - timedelta(days=20) if p.pid in orig_refunds else PEND
        if not first <= p.created_day <= last:
            p.created_day = _rand_day(rng, first, last)
        if p.pid in orig_refunds:
            day = p.created_day
            for rp in orig_refunds[p.pid]:
                day += timedelta(days=int(rng.integers(1, 11)))
                rp.created_day = day

    # compute posted day + intra-day time for each payment (deterministic) BEFORE the walk
    for p in payments:
        if p.status not in ("POSTED", "REVERSED", "PARTIALLY_REFUNDED", "REFUNDED"):
            p._posted_day = None
            p._posted_hm = None
            continue
        if p.purpose == "ACQUIRING":
            p._posted_day = p._settle
        elif p.is_refund:
            p._posted_day = p.created_day
        else:
            lag = 0
            if (
                p.method == "REKVIZITY"
                and p.direction != "INT"
                and p.purpose not in ("SALARY", "ADVANCE", "PENSION")
            ):
                lag = int(rng.integers(0, 4))
            elif p.method == "SWIFT":
                lag = int(rng.integers(1, 3))
            if lag:
                p.created_day = min(p.created_day, workdays[-lag] - timedelta(days=1))
                d = workdays[bisect_right(workdays, p.created_day) + lag - 1]
            else:
                d = p.created_day
            p._posted_day = d
        p._posted_hm = times[int(rng.integers(8, 18)), int(rng.integers(0, 59))]

    # commission assignment (deterministic, disjoint; consistent with accounting stage)
    # IDs are allocated in ascending order, so only a one-byte fee flag is needed.
    eligible = (
        p.pid
        for p in payments
        if p.direction in ("INT", "OUT")
        and p.purpose not in ("ACQUIRING", "FX", "REFUND")
        and p.status == "POSTED"
        and p.pid not in orig_refunds
    )
    fee_flags = bytearray(q.P + 1)
    for payment_id in islice(eligible, q.fold_count + q.standalone_count):
        fee_flags[payment_id] = 1
    del eligible
    payroll = fund_payroll(direct, employers, balance, q.B + q.P + 1)
    del direct, rub_by_client, multi_by_client, multi_clients
    # Keep a reserve for future principal, minimum fees and scheduled service charges.
    pending = Counter(
        p.sender_acct for p in payments if p.sender_acct and p.status in ("POSTED", "REVERSED")
    )
    for aid in balance:
        if aid in account_client:
            balance[aid] -= 2000_00

    # Chronological walk; acquiring credits remain unavailable to the planner.
    def by_day():
        # Keep original FK order in payments; only sort references for one day.
        buckets = [[] for _ in range(params.period_days)]
        for item in payments:
            ordinal = ((item._posted_day or item.created_day) - PERIOD).days
            buckets[ordinal].append(item)
        for group in buckets:
            group.sort(key=lambda x: (x._posted_hm or (0, 0), x.purpose == "ACQUIRING"))
            yield from group
            group.clear()

    print("[plan] balances", flush=True)
    for p in by_day():
        if p.is_refund:
            p.amount = 0
            continue
        if p.status in ("DECLINED", "SUSPENDED"):
            p.amount = int(rng.integers(20_00, 20_000_00))
            continue
        cur = p.currency
        if p.purpose == "ACQUIRING":
            amt = int(rng.integers(500_00, 50_000_00))
        elif p.purpose == "FX":
            amt = (
                int(rng.integers(10_00, 1000_00))
                if cur != "643"
                else int(rng.integers(1000_00, 100_000_00))
            )
        elif p.purpose in ("SALARY", "ADVANCE", "PENSION"):
            amt = income(p)
        elif p.purpose in ("TAX_FZL", "TAX_BUSINESS"):
            amt = int(rng.integers(500_00, 500_000_00))
        elif p.purpose == "CASH":
            amt = int(rng.integers(1_000_00, 100_000_00))
        elif p.tx_type == "FOREIGN":
            amt = int(rng.integers(10_000_00, 2_000_000_00))
        elif p.purpose == "GOODS":
            amt = int(rng.integers(200_00, 50_000_00))
        elif p.purpose == "OWN_TRANSFER":
            amt = int(rng.integers(1_000_00, 200_000_00))
        else:
            amt = int(rng.integers(200_00, 50_000_00))
        # cap outgoing to available balance; fees are debited together with principal
        aid = p.sender_acct
        if aid is not None:
            pending[aid] -= 1
            fixed = p.purpose in ("SALARY", "ADVANCE")
            if fixed:
                payroll[aid] -= amt + (amt * 15 + 500) // 1000
            avail = balance[aid] + overdraft.get(aid, 0) - payroll[aid]
            has_fee = fee_flags[p.pid]
            budget = avail - pending[aid] * 300
            if budget < 300:
                raise ValueError(f"Insufficient reserve for account {aid}")
            # Spread limited funds across remaining instructions, with room for fees.
            cap = min(budget, max(300, 2 * avail // (pending[aid] + 2)))
            if not fixed:
                amt = min(amt, (cap - 100) * 1000 // 1015 if has_fee else cap)
            fee = max(100, (amt * 15 + 500) // 1000) if has_fee else 0
            if amt + fee > budget:
                raise ValueError("Payroll reservation violated")
            balance[aid] -= amt + fee
            if p.status == "REVERSED":
                balance[aid] += amt
        rid = p.receiver_acct
        if rid is not None and amt > 0:
            # Do not spend unconfirmed merchant proceeds during planning.
            credit_amt = (
                0 if p.purpose == "ACQUIRING" else convert(amt, p._fx) if p.purpose == "FX" else amt
            )
            balance[rid] = balance.get(rid, 0) + credit_amt
        p.amount = amt

    for orig in pos_originals:
        refunds = orig_refunds[orig.pid]
        if len(refunds) == 2:
            refunds[0].amount, refunds[1].amount = split_refund(orig.amount)
        else:
            refunds[0].amount = orig.amount * refunds[0]._refund_frac // 100

    for p in payments:
        if p.purpose == "FX":
            p.receiver_amount = convert(p.amount, p._fx)
        # external settlement scenario (cash has payment_scenario NULL per spec/06)
        if p.scenario is None and p.direction in ("OUT", "IN") and p.purpose != "CASH":
            p.scenario = "INTERBANK_TRANSFER"

    # 8. Emit rows + events (streamed through sink when provided).
    # Emit in pid order so refunds (higher pid) always follow their originals (lower pid),
    # which keeps the related_payment_id FK satisfied under batched COPY.
    del pending, payroll, fee_flags, balance, overdraft
    payment_rows, event_rows = (None, None) if sink is not None else ([], [])
    doc_counter = {}
    status_by_pid = {}
    for orig_pid, rps in orig_refunds.items():
        if len(rps) == 2:
            status_by_pid[orig_pid] = "REFUNDED"
        else:
            status_by_pid[orig_pid] = "PARTIALLY_REFUNDED"

    def fmt_ts(day, hh, mm, ss=0):
        return day.isoformat() + f" {hh:02d}:{mm:02d}:{ss:02d}"

    for p in payments:
        day = p.created_day
        dk = day.isoformat()
        doc_counter[dk] = doc_counter.get(dk, 0) + 1
        doc_no = f"{doc_counter[dk]:06d}"

        posted = p.status in ("POSTED", "REVERSED", "PARTIALLY_REFUNDED", "REFUNDED")
        if posted:
            posted_day = p._posted_day
            hh, mm = p._posted_hm
            posted_at = fmt_ts(posted_day, hh, mm)
            value_date = posted_day.isoformat()
        else:
            posted_at = None
            value_date = None

        if posted and day == p._posted_day:
            minute = hh * 60 + mm - int(rng.integers(1, 31))
            created_at = fmt_ts(day, *divmod(minute, 60))
        else:
            created_at = fmt_ts(day, int(rng.integers(8, 20)), int(rng.integers(0, 60)))
        idem = sha256_hex(f"{p.pid}|{p.direction}|{p.amount}|{day.isoformat()}")
        status = status_by_pid.get(p.pid, p.status)

        payment_row = [
            str(p.pid),
            "1",
            idem,
            p.direction,
            str(p.sender_acct) if p.sender_acct else None,
            str(p.receiver_acct) if p.receiver_acct else None,
            str(p.sender_ec) if p.sender_ec else None,
            str(p.receiver_ec) if p.receiver_ec else None,
            str(p.receiver_inst) if p.receiver_inst else None,
            _kop(p.amount),
            p.currency,
            _kop(p.receiver_amount) if p.receiver_amount is not None else None,
            "643" if p.receiver_amount is not None else None,
            p.fx_rate,
            p.tx_type,
            p.method,
            p.channel,
            p.scenario,
            p.purpose,
            PURPOSE_TEXT.get(p.purpose, "Платёж по реквизитам"),
            p.nds,
            p.cash_in_source,
            p.cash_out_bic,
            p.vo,
            doc_no,
            created_at,
            posted_at,
            value_date,
            str(p.batch_id) if p.batch_id else None,
            str(p.related) if p.related else None,
            None,  # session_id
            status,
        ]

        # lifecycle events (seq continuous)
        if p.trajectory == "new_declined":
            seqs = [("NEW", "DECLINED", created_at, "BANK_AUTO", "отказ до исполнения (условно)")]
        elif p.trajectory == "suspended_final":
            seqs = [
                ("NEW", "ACCEPTED", created_at, "BANK_AUTO", None),
                ("ACCEPTED", "SUSPENDED", created_at, "BANK_AUTO", "приостановка (условно)"),
            ]
        elif p.trajectory == "suspended_declined":
            seqs = [
                ("NEW", "ACCEPTED", created_at, "BANK_AUTO", None),
                ("ACCEPTED", "SUSPENDED", created_at, "BANK_AUTO", "приостановка (условно)"),
                ("SUSPENDED", "DECLINED", created_at, "BANK_AUTO", "финальный отказ (условно)"),
            ]
        elif p.trajectory == "suspended_posted":
            seqs = [
                ("NEW", "ACCEPTED", created_at, "BANK_AUTO", None),
                ("ACCEPTED", "SUSPENDED", created_at, "BANK_AUTO", "приостановка (условно)"),
                ("SUSPENDED", "POSTED", posted_at, "BANK_AUTO", None),
            ]
        elif p.trajectory == "reversed":
            seqs = [
                ("NEW", "ACCEPTED", created_at, "BANK_AUTO", None),
                ("ACCEPTED", "POSTED", posted_at, "BANK_AUTO", None),
                ("POSTED", "REVERSED", posted_at, "RECONCILIATION", "полный сторно (условно)"),
            ]
        else:
            seqs = [
                ("NEW", "ACCEPTED", created_at, "BANK_AUTO", None),
                ("ACCEPTED", "POSTED", posted_at, "BANK_AUTO", None),
            ]
        # append refund events on originals
        if p.pid in orig_refunds and not p.is_refund:
            rps = orig_refunds[p.pid]
            for j, rp in enumerate(rps):
                last = j == len(rps) - 1
                target = "REFUNDED" if (len(rps) == 2 and last) else "PARTIALLY_REFUNDED"
                seqs.append(
                    (
                        "POSTED" if j == 0 else "PARTIALLY_REFUNDED",
                        target,
                        fmt_ts(rp._posted_day, *rp._posted_hm),
                        "BANK_AUTO",
                        None,
                    )
                )
        evts = []
        for seq_no, (f, t, at, actor, reason) in enumerate(seqs, start=1):
            evts.append([str(p.pid), str(seq_no), f, t, at, actor, reason])
        if sink is not None:
            sink(payment_row, evts)
            payments[p.pid - 1] = None  # free emitted intentions during the long COPY phase
        else:
            payment_rows.append(payment_row)
            event_rows.extend(evts)

    if sink is not None:
        return None, None
    return payment_rows, event_rows
