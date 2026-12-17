"""C2 — accounting engine: documents, junction, double-entry postings (streamed/batched).

Implements spec/05. Payments are processed in posted-order batches; docs/junction/
postings are COPY-loaded in batches so peak memory is bounded for the full 11.2m run.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256

from ..config import Params
from ..db import connect, copy_rows
from ..payments.quotas import compute as compute_quotas
from ..rng import rng_for

NOSTRO = "30102"
CASH_GL = "20202"
INCOME = "70601"
EXPENSE = "70606"
ACCRUAL = "47423"
TRANSIT = "40911"


DOC_COLS = [
    "doc_id",
    "bank_id",
    "doc_kind",
    "doc_no",
    "doc_date",
    "currency_code",
    "status",
    "doc_basis",
    "reversal_of_doc_id",
    "batch_id",
    "created_at",
]
JUNCTION_COLS = ["payment_id", "doc_id", "doc_role", "amount"]
POSTING_COLS = [
    "posting_id",
    "doc_id",
    "line_no",
    "account_id",
    "dc",
    "amount",
    "currency_code",
    "gl_account_code",
    "value_date",
    "posted_at",
    "posting_kind",
    "reversal_of_posting_id",
    "linked_doc_id",
    "bank_id",
]


PAY_COLS_SELECT = (
    "payment_id, direction, sender_account_id, receiver_account_id, "
    "amount, currency_code, receiver_amount, purpose_category, doc_no, "
    "posted_at, value_date, batch_id, related_payment_id, status"
)


def _kop(v: int) -> str:
    sign = "-" if v < 0 else ""
    k = abs(v)
    return f"{sign}{k // 100}.{k % 100:02d}"


def _fee(amount_kopecks: int) -> int:
    return max(100, (amount_kopecks * 15 + 500) // 1000)


def load_accounts(conn) -> dict:
    out = {}
    cur = conn.cursor()
    cur.execute("SELECT account_id, gl_account_id, currency_code FROM srb.accounts")
    for aid, gl, curcy in cur:
        out[aid] = (gl, curcy)
    return out


def _commission_sets(conn, q):
    fold = set()
    standalone = set()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT payment_id FROM srb.payments
        WHERE direction IN ('INT','OUT') AND purpose_category NOT IN ('ACQUIRING','FX','REFUND')
          AND status = 'POSTED'
        ORDER BY payment_id LIMIT %s
    """,
        (q.fold_count,),
    )
    for (pid,) in cur:
        fold.add(pid)
    cur.execute(
        """
        SELECT payment_id FROM srb.payments
        WHERE direction IN ('INT','OUT') AND purpose_category NOT IN ('ACQUIRING','FX','REFUND')
          AND status = 'POSTED'
        ORDER BY payment_id LIMIT %s OFFSET %s
    """,
        (q.standalone_count, q.fold_count),
    )
    for (pid,) in cur:
        standalone.add(pid)
    return fold, standalone


def run(params: Params, conn=None, echo: bool = True) -> dict:
    conn = conn or connect()
    meta = conn.execute(
        "SELECT seed,scale_preset,checksum_input FROM srb_meta.generation_runs WHERE run_id=1"
    ).fetchone()
    if not meta or meta[:2] != (params.seed, params.scale_preset):
        raise RuntimeError("Run/profile mismatch")
    if conn.execute("SELECT count(*) FROM srb.payments").fetchone()[0] != params.P:
        raise RuntimeError("Incomplete payment plan")
    q = compute_quotas(params.scale_preset)
    rng = rng_for("accounting", params.seed, "docs", params.period_start)
    accts = load_accounts(conn)
    fold_ids, standalone_ids = _commission_sets(conn, q)

    st = {"doc_id": 0, "posting_id": 0, "doc_no": 0}
    docs_b, junction_b, postings_b = [], [], []

    def new_doc(kind, doc_date, currency, status, basis, batch_id=None, reversal_of=None):
        st["doc_id"] += 1
        st["doc_no"] += 1
        doc_id = st["doc_id"]
        docs_b.append(
            [
                str(doc_id),
                "1",
                kind,
                f"{st['doc_no']:09d}",
                doc_date,
                currency,
                status,
                basis,
                str(reversal_of) if reversal_of else None,
                str(batch_id) if batch_id else None,
                doc_date + " 00:00:00",
            ]
        )
        return doc_id

    def post(
        doc_id,
        line_no,
        account_id,
        dc,
        amount,
        gl,
        currency,
        posted,
        vd,
        kind,
        reversal_of=None,
        linked_doc=None,
    ):
        st["posting_id"] += 1
        postings_b.append(
            [
                str(st["posting_id"]),
                str(doc_id),
                str(line_no),
                str(account_id) if account_id else None,
                dc,
                _kop(amount),
                currency,
                gl,
                vd,
                posted,
                kind,
                str(reversal_of) if reversal_of else None,
                str(linked_doc) if linked_doc else None,
                "1",
            ]
        )

    def junction_row(pid, doc_id, role, amount):
        junction_b.append([str(pid), str(doc_id), role, _kop(amount)])

    def flush():
        nonlocal docs_b, junction_b, postings_b
        if docs_b:
            copy_rows(conn, "srb.accounting_docs", DOC_COLS, docs_b)
            copy_rows(conn, "srb.accounting_doc_payments", JUNCTION_COLS, junction_b)
            copy_rows(conn, "srb.postings", POSTING_COLS, postings_b)
        docs_b, junction_b, postings_b = [], [], []

    def process(p):
        amt = int(round(p["amount"] * 100))
        cur = p["currency"]
        posted = p["posted_at"].strftime("%Y-%m-%d %H:%M:%S")
        vd = p["value_date"].isoformat()
        doc_date = p["posted_at"].strftime("%Y-%m-%d")
        basis = f"Основание: {p['purpose']}"

        if p["purpose"] == "REFUND":
            doc_id = new_doc("REFUND_DOCUMENT", doc_date, cur, "POSTED", basis)
            rgl = accts[p["receiver_acct"]][0]
            post(doc_id, 1, None, "DEBIT", amt, NOSTRO, cur, posted, vd, "PAYMENT_AMOUNT")
            post(doc_id, 2, p["receiver_acct"], "CREDIT", amt, rgl, cur, posted, vd, "PAYMENT_AMOUNT")
            junction_row(p["pid"], doc_id, "PAYMENT_AMOUNT", amt)
            if p["related"]:
                junction_row(p["related"], doc_id, "REFUND_SOURCE", amt)
            return
        if p["purpose"] == "ACQUIRING":
            doc_id = new_doc("PAYMENT_ORDER", doc_date, cur, "POSTED", basis, batch_id=p["batch_id"])
            post(doc_id, 1, None, "DEBIT", amt, NOSTRO, cur, posted, vd, "PAYMENT_AMOUNT")
            post(doc_id, 2, None, "CREDIT", amt, TRANSIT, cur, posted, vd, "PAYMENT_AMOUNT")
            junction_row(p["pid"], doc_id, "PAYMENT_AMOUNT", amt)
            return
        if p["purpose"] == "FX":
            src_cur = cur
            rub_amt = int(round(p["receiver_amount"] * 100)) if p["receiver_amount"] is not None else amt
            sgl = accts[p["sender_acct"]][0]
            d1 = new_doc("PAYMENT_ORDER", doc_date, src_cur, "POSTED", basis)
            post(d1, 1, p["sender_acct"], "DEBIT", amt, sgl, src_cur, posted, vd, "PAYMENT_AMOUNT")
            post(d1, 2, None, "CREDIT", amt, NOSTRO, src_cur, posted, vd, "PAYMENT_AMOUNT")
            junction_row(p["pid"], d1, "PAYMENT_AMOUNT", amt)
            rgl = accts[p["receiver_acct"]][0]
            d2 = new_doc("PAYMENT_ORDER", doc_date, "643", "POSTED", basis)
            post(d2, 1, None, "DEBIT", rub_amt, NOSTRO, "643", posted, vd, "PAYMENT_AMOUNT")
            post(d2, 2, p["receiver_acct"], "CREDIT", rub_amt, rgl, "643", posted, vd, "PAYMENT_AMOUNT")
            junction_row(p["pid"], d2, "PAYMENT_AMOUNT", rub_amt)
            return

        fee_mode = (
            "fold" if p["pid"] in fold_ids else ("standalone" if p["pid"] in standalone_ids else None)
        )
        fee = _fee(amt) if fee_mode else 0
        status = "REVERSED" if p["status"] == "REVERSED" else "POSTED"
        doc_id = new_doc("PAYMENT_ORDER", doc_date, cur, status, basis, batch_id=p["batch_id"])
        line = 1
        if p["direction"] == "INT":
            sgl = accts[p["sender_acct"]][0]
            rgl = accts[p["receiver_acct"]][0]
            if fee_mode == "fold":
                post(
                    doc_id,
                    line,
                    p["sender_acct"],
                    "DEBIT",
                    amt + fee,
                    sgl,
                    cur,
                    posted,
                    vd,
                    "PAYMENT_AMOUNT",
                )
                line += 1
                post(
                    doc_id,
                    line,
                    p["receiver_acct"],
                    "CREDIT",
                    amt,
                    rgl,
                    cur,
                    posted,
                    vd,
                    "PAYMENT_AMOUNT",
                )
                line += 1
                post(doc_id, line, None, "CREDIT", fee, INCOME, cur, posted, vd, "FEE")
                line += 1
            else:
                post(
                    doc_id, line, p["sender_acct"], "DEBIT", amt, sgl, cur, posted, vd, "PAYMENT_AMOUNT"
                )
                line += 1
                post(
                    doc_id,
                    line,
                    p["receiver_acct"],
                    "CREDIT",
                    amt,
                    rgl,
                    cur,
                    posted,
                    vd,
                    "PAYMENT_AMOUNT",
                )
                line += 1
            junction_row(p["pid"], doc_id, "PAYMENT_AMOUNT", amt)
            if fee_mode == "fold":
                junction_row(p["pid"], doc_id, "FEE", fee)
        elif p["direction"] == "OUT":
            sgl = accts[p["sender_acct"]][0]
            gl = CASH_GL if p["purpose"] == "CASH" else NOSTRO
            if fee_mode == "fold":
                post(
                    doc_id,
                    line,
                    p["sender_acct"],
                    "DEBIT",
                    amt + fee,
                    sgl,
                    cur,
                    posted,
                    vd,
                    "PAYMENT_AMOUNT",
                )
                line += 1
                post(doc_id, line, None, "CREDIT", amt, gl, cur, posted, vd, "PAYMENT_AMOUNT")
                line += 1
                post(doc_id, line, None, "CREDIT", fee, INCOME, cur, posted, vd, "FEE")
                line += 1
            else:
                post(
                    doc_id, line, p["sender_acct"], "DEBIT", amt, sgl, cur, posted, vd, "PAYMENT_AMOUNT"
                )
                line += 1
                post(doc_id, line, None, "CREDIT", amt, gl, cur, posted, vd, "PAYMENT_AMOUNT")
                line += 1
            junction_row(p["pid"], doc_id, "PAYMENT_AMOUNT", amt)
            if fee_mode == "fold":
                junction_row(p["pid"], doc_id, "FEE", fee)
        else:
            rgl = accts[p["receiver_acct"]][0]
            gl = CASH_GL if p["purpose"] == "CASH" else NOSTRO
            post(doc_id, line, None, "DEBIT", amt, gl, cur, posted, vd, "PAYMENT_AMOUNT")
            line += 1
            post(doc_id, line, p["receiver_acct"], "CREDIT", amt, rgl, cur, posted, vd, "PAYMENT_AMOUNT")
            line += 1
            junction_row(p["pid"], doc_id, "PAYMENT_AMOUNT", amt)

        if fee_mode == "standalone":
            fd = new_doc("MEMORIAL_ORDER", doc_date, cur, "POSTED", basis)
            sgl = accts[p["sender_acct"]][0]
            post(fd, 1, p["sender_acct"], "DEBIT", fee, sgl, cur, posted, vd, "FEE")
            post(fd, 2, None, "CREDIT", fee, INCOME, cur, posted, vd, "FEE")
            junction_row(p["pid"], fd, "FEE", fee)

        if p["status"] == "REVERSED":
            rd = new_doc("REVERSAL_DOCUMENT", doc_date, cur, "POSTED", basis, reversal_of=doc_id)
            # reverse the primary doc's postings (1:1); the primary doc has exactly the 2/3 postings just added
            prim = postings_b[-2:]
            assert all(x[1] == str(doc_id) for x in prim)
            for idx, x in enumerate(prim, start=1):
                rev_dc = "CREDIT" if x[4] == "DEBIT" else "DEBIT"
                post(
                    rd,
                    idx,
                    int(x[3]) if x[3] else None,
                    rev_dc,
                    int(Decimal(x[5]) * 100),
                    x[7],
                    cur,
                    posted,
                    vd,
                    "REVERSAL_PAIR",
                    reversal_of=int(x[0]),
                )
            junction_row(p["pid"], rd, "REVERSAL_PAIR", amt)

    # Commit documents, payment links, journal and progress together for each day.
    start = date.fromisoformat(params.period_start)
    committed = conn.execute("""SELECT chunk_day, status FROM srb_meta.generation_run_chunks
                               WHERE run_id=1 ORDER BY chunk_day""").fetchall()
    if any(
        d != start + timedelta(days=i) or state != "COMMITTED" for i, (d, state) in enumerate(committed)
    ):
        raise RuntimeError("Non-contiguous journal")
    st["doc_id"] = st["doc_no"] = conn.execute(
        "SELECT coalesce(max(doc_id),0) FROM srb.accounting_docs"
    ).fetchone()[0]
    st["posting_id"] = conn.execute("SELECT coalesce(max(posting_id),0) FROM srb.postings").fetchone()[0]
    total_junction = conn.execute("SELECT count(*) FROM srb.accounting_doc_payments").fetchone()[0]
    if (
        st["doc_id"] + st["posting_id"] + total_junction
        != conn.execute(
            "SELECT coalesce(sum(rows_written),0) FROM srb_meta.generation_run_chunks"
        ).fetchone()[0]
    ):
        raise RuntimeError("Journal does not match progress")
    clients = [
        a
        for (a,) in conn.execute(
            """SELECT account_id FROM srb.accounts
        WHERE currency_code='643' AND status='ACTIVE' AND open_date<=%s
        AND (account_kind NOT IN ('SAVINGS','DEPOSIT') OR account_id%%3=0) ORDER BY account_id""",
            (start,),
        )
    ]
    rng.shuffle(clients)
    tech = q.tech_T - q.tech_gl_only
    if tech > 16 * len(clients):
        raise ValueError("Insufficient reserve for service fees")
    cols = (
        "pid",
        "direction",
        "sender_acct",
        "receiver_acct",
        "amount",
        "currency",
        "receiver_amount",
        "purpose",
        "doc_no",
        "posted_at",
        "value_date",
        "batch_id",
        "related",
        "status",
    )
    for idx in range(len(committed), params.period_days):
        day = start + timedelta(days=idx)
        t = day.isoformat()
        batches = defaultdict(list)
        with conn.transaction():
            for row in conn.execute(
                f"""SELECT {PAY_COLS_SELECT} FROM srb.payments
                    WHERE posted_at >= %s AND posted_at < %s ORDER BY posted_at,payment_id""",
                (day, day + timedelta(days=1)),
            ):
                p = dict(zip(cols, row))
                process(p)
                if p["purpose"] == "ACQUIRING":
                    batches[p["batch_id"]].append(p)

            for bid, members in sorted(batches.items()):
                owner = members[0]["receiver_acct"]
                gross = sum(int(m["amount"] * 100) for m in members)
                fee = (gross * 2 + 50) // 100
                ts = (members[-1]["posted_at"] + timedelta(seconds=1)).isoformat(" ")
                doc = new_doc("ACQUIRING_BATCH", t, "643", "POSTED", "Эквайринг за день", batch_id=bid)
                post(doc, 1, None, "DEBIT", gross, TRANSIT, "643", ts, t, "ACQUIRING_SETTLEMENT")
                post(
                    doc,
                    2,
                    owner,
                    "CREDIT",
                    gross - fee,
                    accts[owner][0],
                    "643",
                    ts,
                    t,
                    "ACQUIRING_SETTLEMENT",
                )
                post(doc, 3, None, "CREDIT", fee, INCOME, "643", ts, t, "ACQUIRING_FEE")
                for m in members:
                    junction_row(m["pid"], doc, "ACQUIRING_SETTLEMENT", int(m["amount"] * 100))

            daily = rng_for("technical", params.seed, t)
            ts = t + " 20:00:00"
            for i in range(idx, q.tech_T, params.period_days):
                if i >= tech:
                    amt = int(daily.integers(50_00, 100_000_00))
                    doc = new_doc("TECHNICAL_DOCUMENT", t, "643", "TECH", "Внутренний расчёт")
                    post(doc, 1, None, "DEBIT", amt, ACCRUAL, "643", ts, t, "OTHER_TECH")
                    post(doc, 2, None, "CREDIT", amt, INCOME, "643", ts, t, "OTHER_TECH")
                else:
                    aid = clients[(i // 2 + (len(clients) // 2 if i % 2 else 0)) % len(clients)]
                    gl = accts[aid][0]
                    if i % 2:
                        amt = int(daily.integers(50_00, 250_00))
                        doc = new_doc("TECHNICAL_DOCUMENT", t, "643", "TECH", "Банковская комиссия")
                        post(doc, 1, aid, "DEBIT", amt, gl, "643", ts, t, "BANK_FEE")
                        post(doc, 2, None, "CREDIT", amt, INCOME, "643", ts, t, "BANK_FEE")
                    else:
                        amt = int(daily.integers(10_00, 1500_00))
                        doc = new_doc("TECHNICAL_DOCUMENT", t, "643", "TECH", "Начисление процентов")
                        post(doc, 1, None, "DEBIT", amt, EXPENSE, "643", ts, t, "INTEREST")
                        post(doc, 2, aid, "CREDIT", amt, gl, "643", ts, t, "INTEREST")

            net = defaultdict(int)
            for x in postings_b:
                net[x[1], x[6]] += int(x[5].replace(".", "")) * (1 if x[4] == "DEBIT" else -1)
            if any(net.values()) or len(net) != len(docs_b):
                raise ValueError(f"Unbalanced journal on {t}")
            total_junction += len(junction_b)
            count = len(docs_b) + len(postings_b) + len(junction_b)
            digest = sha256(repr((meta[2], t, docs_b, junction_b, postings_b)).encode()).hexdigest()
            flush()
            conn.execute(
                """INSERT INTO srb_meta.generation_run_chunks
                (run_id,chunk_day,rows_written,checksum,status) VALUES (1,%s,%s,%s,'COMMITTED')""",
                (day, count, digest),
            )
        if echo and idx % 60 == 0:
            print(f"[accounting] {t}: {st['posting_id']} postings", flush=True)
    return {"docs": st["doc_id"], "junction": total_junction, "postings": st["posting_id"]}
