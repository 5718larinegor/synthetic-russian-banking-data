"""Derived balances. PostgreSQL can spill the ordered window to disk."""

from ..config import Params
from ..db import guard


def run_requisite(params: Params, conn) -> int:
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO srb.requisite_registry
          (registry_id, kind, normalized_value, hash_value, account_count,
           distinct_client_count, first_seen_at, last_seen_at)
        SELECT i.instrument_id, i.kind, i.normalized_value, i.hash_value,
               count(DISTINCT ai.account_id),
               count(DISTINCT a.client_id),
               min(ai.valid_from),
               max(coalesce(ai.valid_to, ai.valid_from))
        FROM srb.instruments i
        LEFT JOIN srb.account_instruments ai USING (instrument_id)
        LEFT JOIN srb.accounts a USING (account_id)
        GROUP BY i.instrument_id, i.kind, i.normalized_value, i.hash_value
        ORDER BY i.instrument_id
    """)
    return cur.rowcount


def run(params: Params, conn, echo=True):
    guard()
    daily = conn.execute("""
        INSERT INTO srb.account_daily_state
          (account_id,date,opening,credits,debits,closing,min_day,max_day)
        WITH movement AS (
          SELECT account_id,posted_at::date AS d,
                 CASE WHEN dc='CREDIT' THEN amount ELSE -amount END delta,
                 balance + sum(CASE WHEN dc='CREDIT' THEN amount ELSE -amount END)
                    OVER (PARTITION BY account_id ORDER BY posted_at,doc_id,line_no,posting_id
                          ROWS UNBOUNDED PRECEDING) AS after_tx,
                 row_number() OVER (PARTITION BY account_id,posted_at::date
                     ORDER BY posted_at,doc_id,line_no,posting_id) AS n
          FROM srb.postings JOIN srb.account_opening_balances USING(account_id)
        ), totals AS (
          SELECT account_id,d,max(after_tx-delta) FILTER(WHERE n=1) AS opening,
                 sum(greatest(delta,0)) AS credits,sum(greatest(-delta,0)) AS debits,
                 min(after_tx) AS low,max(after_tx) AS high
          FROM movement GROUP BY account_id,d
        )
        SELECT account_id,d,opening,credits,debits,opening+credits-debits,
               least(opening,low),greatest(opening,high)
        FROM totals ORDER BY account_id,d""").rowcount
    monthly = conn.execute("""
        INSERT INTO srb.monthly_statements_summary
          (account_id,month,credits,debits,closing_balance)
        SELECT account_id,date_trunc('month',date)::date,sum(credits),sum(debits),
               (array_agg(closing ORDER BY date DESC))[1]
        FROM srb.account_daily_state GROUP BY 1,2 ORDER BY 1,2""").rowcount
    return {"daily": daily, "monthly": monthly, "requisite_registry": run_requisite(params, conn)}
