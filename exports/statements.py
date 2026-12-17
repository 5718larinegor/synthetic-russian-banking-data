"""F1 — bank statements: reusable statement formation + 500 deterministic sample runs.

generate_statement() forms a statement for any account + period (<=12 months, spec/04);
generate() produces 500 deterministic sample runs (spec/07 step 7).
Rows derived from postings (one client posting -> one row), ordered
(posted_at, doc_id, line_no, posting_id), running balance_after, checksum.
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

from generator.config import Params
from generator.db import connect, copy_rows
from generator.rng import rng_for

RUN_COLS = [
    "request_id",
    "account_id",
    "period_start",
    "period_end",
    "requested_by",
    "requested_at",
    "generated_at",
    "row_count",
    "checksum",
    "format",
    "status",
    "opening_balance",
    "closing_balance",
]
ROW_COLS = [
    "request_id",
    "line_no",
    "source_posting_id",
    "posted_at",
    "value_date",
    "doc_no",
    "doc_kind",
    "debit",
    "credit",
    "balance_after",
    "counterparty_instrument_hash",
    "purpose_text",
    "purpose_category",
    "nds_flag",
]

N_STATEMENTS = 500


def _kop(v: int) -> str:
    sign = "-" if v < 0 else ""
    k = abs(v)
    return f"{sign}{k // 100}.{k % 100:02d}"


def _period_days(ps: date, pe: date) -> int:
    return (pe - ps).days


def generate_statement(
    conn,
    account_id: int,
    period_start: date,
    period_end: date,
    requested_by: str = "CLIENT_APP",
    fmt: str = "CSV",
) -> dict:
    """Form one statement for an arbitrary account + period (<= 12 months)."""
    if period_end < period_start:
        raise ValueError("period_end < period_start")
    valid = conn.execute(
        """
        SELECT %s::date < %s::date + interval '12 months'
            AND %s >= b.as_of_date AND %s <= least(a.close_date, g.period_end)
        FROM srb.accounts a JOIN srb.account_opening_balances b USING(account_id)
        JOIN srb_meta.generation_runs g ON g.run_id=b.generation_run_id
        WHERE a.account_id=%s""",
        (period_end, period_start, period_start, period_end, account_id),
    ).fetchone()
    if not valid or not valid[0]:
        raise ValueError("Invalid account or period outside the account lifetime / 12 months")

    ps_s, pe_s = period_start.isoformat(), period_end.isoformat()
    cur = conn.cursor()

    # opening balance = seed + net client postings before period start
    cur.execute(
        """
        SELECT coalesce((SELECT balance FROM srb.account_opening_balances WHERE account_id=%s), 0)
             + coalesce((SELECT sum(CASE WHEN dc='CREDIT' THEN amount ELSE -amount END)
                         FROM srb.postings WHERE account_id=%s AND posted_at::date < %s), 0)
    """,
        (account_id, account_id, ps_s),
    )
    opening = int(round(cur.fetchone()[0] * 100))

    cur.execute(
        """
        SELECT p.posting_id, p.dc, p.amount, p.posted_at, p.value_date,
               d.doc_no, d.doc_kind, p.doc_id, p.line_no,
               pay.purpose_text, pay.purpose_category, pay.nds_flag
        FROM srb.postings p
        JOIN srb.accounting_docs d USING (doc_id)
        LEFT JOIN srb.accounting_doc_payments j ON j.doc_id = p.doc_id AND j.doc_role = 'PAYMENT_AMOUNT'
        LEFT JOIN srb.payments pay ON pay.payment_id = j.payment_id
        WHERE p.account_id = %s AND p.posted_at::date BETWEEN %s AND %s
        ORDER BY p.posted_at, p.doc_id, p.line_no, p.posting_id
    """,
        (account_id, ps_s, pe_s),
    )

    balance = opening
    line_no = 0
    chk = hashlib.sha256()
    row_batch = []
    for pid, dc, amt, posted_at, vd, doc_no, doc_kind, doc_id, ln, ptext, pcat, nds in cur:
        a = int(round(amt * 100))
        if dc == "CREDIT":
            credit, debit = a, 0
            balance += a
        else:
            debit, credit = a, 0
            balance -= a
        line_no += 1
        row_batch.append(
            [
                None,
                str(line_no),
                str(pid),
                posted_at.strftime("%Y-%m-%d %H:%M:%S"),
                vd.isoformat(),
                doc_no,
                doc_kind,
                _kop(debit),
                _kop(credit),
                _kop(balance),
                None,
                ptext,
                pcat,
                "t" if nds else None,
            ]
        )
        chk.update(f"{pid}|{dc}|{a}|{balance}".encode("utf-8"))

    # reserve request_id and insert
    cur.execute("SELECT coalesce(max(request_id), 0) + 1 FROM srb_export.statement_runs")
    request_id = cur.fetchone()[0]

    run_row = [
        str(request_id),
        str(account_id),
        ps_s,
        pe_s,
        requested_by,
        pe_s + " 23:00:00",
        pe_s + " 23:00:01",
        str(line_no),
        chk.hexdigest(),
        fmt,
        "READY",
        _kop(opening),
        _kop(balance),
    ]
    for r in row_batch:
        r[0] = str(request_id)

    copy_rows(conn, "srb_export.statement_runs", RUN_COLS, [run_row])
    copy_rows(conn, "srb_export.statement_rows", ROW_COLS, row_batch)
    return {
        "request_id": request_id,
        "account_id": account_id,
        "period": (ps_s, pe_s),
        "rows": line_no,
        "opening": _kop(opening),
        "closing": _kop(balance),
    }


def generate(params: Params, conn=None, echo: bool = True) -> dict:
    """Generate 500 deterministic sample statements."""
    conn = conn or connect()

    rng = rng_for("statements", params.seed, "runs", params.period_start)
    PERIOD = date.fromisoformat(params.period_start)
    PEND = date.fromisoformat(params.period_end)

    cur = conn.cursor()
    cur.execute(
        """SELECT account_id, greatest(open_date,%s),least(close_date,%s)
        FROM srb.accounts a WHERE EXISTS (SELECT FROM srb.postings p WHERE p.account_id=a.account_id)
        ORDER BY md5(a.account_id::text || %s),account_id LIMIT %s""",
        (PERIOD, PEND, str(params.seed), N_STATEMENTS),
    )
    chosen = cur.fetchall()
    total_rows = 0
    for aid, first, last in chosen:
        ps = first + timedelta(days=int(rng.integers(0, (last - first).days + 1)))
        months = int(rng.integers(1, 12))
        pe = min(ps + timedelta(days=months * 31), last)
        r = generate_statement(conn, aid, ps, pe)
        total_rows += r["rows"]

    if echo:
        print(f"[statements] runs={len(chosen)} rows={total_rows}")
    return {"statement_runs": len(chosen), "statement_rows": total_rows}


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Form one statement")
    parser.add_argument("--account", type=int, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    # Ad hoc requests must never change the released 500 examples.
    with connect() as db, db.transaction(force_rollback=True):
        print(generate_statement(db, args.account, args.start, args.end))
        for row in db.execute(
            "SELECT line_no,posted_at,debit,credit,balance_after FROM srb_export.statement_rows WHERE request_id=(SELECT max(request_id) FROM srb_export.statement_runs) ORDER BY line_no"
        ):
            print(*row)


if __name__ == "__main__":
    main()
