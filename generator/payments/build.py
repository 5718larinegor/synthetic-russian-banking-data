"""B1+B2 — build orchestration: generate payment plan + lifecycle events and COPY-load
in streaming batches (memory-bounded for the full 11.2m run)."""

from __future__ import annotations

from ..config import Params
from ..db import connect, copy_rows
from . import plan

PAYMENT_COLS = [
    "payment_id",
    "bank_id",
    "idempotency_key",
    "direction",
    "sender_account_id",
    "receiver_account_id",
    "sender_ec_id",
    "receiver_ec_id",
    "receiver_instrument_id",
    "amount",
    "currency_code",
    "receiver_amount",
    "receiver_currency_code",
    "fx_rate",
    "tx_type",
    "transfer_method",
    "channel",
    "payment_scenario",
    "purpose_category",
    "purpose_text",
    "nds_flag",
    "cash_in_source",
    "cash_out_terminal_bic",
    "vo_code",
    "doc_no",
    "created_at",
    "posted_at",
    "value_date",
    "batch_id",
    "related_payment_id",
    "session_id",
    "status",
]

EVENT_COLS = ["payment_id", "seq", "from_status", "to_status", "event_at", "actor", "reason"]

BATCH = 50_000


def run(params: Params, conn=None, echo: bool = True) -> dict:
    conn = conn or connect()
    from ..sessions import Sessions

    sessions = Sessions(params, conn)
    meta = plan.load_meta(conn, params)
    if echo:
        print("[payments] building plan ...")

    pay_batch, evt_batch = [], []
    total_p = total_e = 0

    def sink(prow, evts):
        nonlocal pay_batch, evt_batch, total_p, total_e
        prow[30] = sessions.assign(prow[4], prow[16], prow[25])
        pay_batch.append(prow)
        evt_batch.extend(evts)
        if len(pay_batch) >= BATCH:
            sessions.flush()
            copy_rows(conn, "srb.payments", PAYMENT_COLS, pay_batch)
            copy_rows(conn, "srb.payment_lifecycle_events", EVENT_COLS, evt_batch)
            total_p += len(pay_batch)
            total_e += len(evt_batch)
            pay_batch = []
            evt_batch = []
            if echo:
                print(f"[payments] {total_p} payments, {total_e} events ...")

    plan.build(params, meta, sink=sink)
    sessions.finish()
    if pay_batch:
        copy_rows(conn, "srb.payments", PAYMENT_COLS, pay_batch)
        copy_rows(conn, "srb.payment_lifecycle_events", EVENT_COLS, evt_batch)
        total_p += len(pay_batch)
        total_e += len(evt_batch)

    conn.execute("""
        WITH agg AS (
          SELECT coalesce(sender_ec_id,receiver_ec_id) ec_id, count(*) n,
                 sum(amount) volume,min(posted_at) first_seen,max(posted_at) last_seen
          FROM srb.payments WHERE posted_at IS NOT NULL AND direction<>'INT' GROUP BY 1)
        UPDATE srb.external_counterparties e SET tx_count=a.n,volume=a.volume,
          first_seen_at=a.first_seen,last_seen_at=a.last_seen FROM agg a WHERE e.ec_id=a.ec_id""")
    if echo:
        print(f"[payments] done. payments={total_p} events={total_e}")
    return {"payments": total_p, "events": total_e}
