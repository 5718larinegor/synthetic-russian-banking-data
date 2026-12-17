"""G1 — independent invariant checker (SQL-based).

Reports PASS/FAIL per HARD invariant from spec/08 with actual counts.
Exit 0 = all HARD invariants pass; 1 = at least one FAIL.
"""

from __future__ import annotations

from generator.db import connect

CHECKS = [
    (
        "INV-KEYS orphans (accounts)",
        """
        SELECT count(*) FROM srb.accounts a LEFT JOIN srb.clients c USING(client_id) WHERE c.client_id IS NULL""",
    ),
    (
        "INV-KEYS clients w/o accounts",
        """
        SELECT count(*) FROM srb.clients c LEFT JOIN srb.accounts a USING(client_id) WHERE a.account_id IS NULL""",
    ),
    (
        "INV-MATRIX OUT parties",
        """
        SELECT count(*) FROM srb.payments WHERE direction='OUT' AND (sender_account_id IS NULL OR receiver_ec_id IS NULL OR sender_ec_id IS NOT NULL OR receiver_account_id IS NOT NULL)""",
    ),
    (
        "INV-MATRIX IN parties",
        """
        SELECT count(*) FROM srb.payments WHERE direction='IN' AND (sender_ec_id IS NULL OR receiver_account_id IS NULL OR sender_account_id IS NOT NULL OR receiver_ec_id IS NOT NULL)""",
    ),
    (
        "INV-MATRIX INT parties",
        """
        SELECT count(*) FROM srb.payments WHERE direction='INT' AND (sender_account_id IS NULL OR receiver_account_id IS NULL OR sender_ec_id IS NOT NULL OR receiver_ec_id IS NOT NULL)""",
    ),
    (
        "INV-MATRIX self-transfer",
        """
        SELECT count(*) FROM srb.payments WHERE sender_account_id = receiver_account_id""",
    ),
    (
        "INV-LCE seq gaps",
        """
        SELECT count(*) FROM (SELECT payment_id FROM srb.payment_lifecycle_events GROUP BY payment_id HAVING max(seq)<>count(*) OR min(seq)<>1) x""",
    ),
    (
        "INV-LCE chain broken",
        """
        SELECT count(*) FROM srb.payment_lifecycle_events e WHERE e.seq>1 AND from_status <> (SELECT to_status FROM srb.payment_lifecycle_events p WHERE p.payment_id=e.payment_id AND p.seq=e.seq-1)""",
    ),
    (
        "INV-LCE status=last to",
        """
        SELECT count(*) FROM srb.payments p JOIN LATERAL (SELECT to_status FROM srb.payment_lifecycle_events e WHERE e.payment_id=p.payment_id ORDER BY seq DESC LIMIT 1) l ON true WHERE l.to_status<>p.status""",
    ),
    (
        "INV-DEBEQ debit=credit",
        """
        SELECT count(*) FROM (SELECT doc_id FROM srb.postings GROUP BY doc_id HAVING sum(CASE WHEN dc='DEBIT' THEN amount ELSE -amount END)<>0) x""",
    ),
    (
        "INV-DOC-LEVEL <2 postings",
        """
        SELECT count(*) FROM (SELECT doc_id FROM srb.postings GROUP BY doc_id HAVING count(*)<2) x""",
    ),
    (
        "INV-DOC-LEVEL currency mismatch",
        """
        SELECT count(*) FROM srb.postings p JOIN srb.accounting_docs d USING(doc_id) WHERE p.currency_code<>d.currency_code""",
    ),
    (
        "INV-2b account GL mismatch",
        """
        SELECT count(*) FROM srb.postings p JOIN srb.accounts a USING(account_id) WHERE p.gl_account_code<>a.gl_account_id""",
    ),
    (
        "INV-2b account currency mismatch",
        """
        SELECT count(*) FROM srb.postings p JOIN srb.accounts a USING(account_id) WHERE p.currency_code<>a.currency_code""",
    ),
    (
        "INV-1 opening+credits-debits=closing",
        """
        SELECT count(*) FROM srb.account_daily_state WHERE opening+credits-debits<>closing""",
    ),
    (
        "INV-1c daily keys = distinct days",
        """
        SELECT (SELECT count(*) FROM srb.account_daily_state) - (SELECT count(DISTINCT (account_id, posted_at::date)) FROM srb.postings WHERE account_id IS NOT NULL)""",
    ),
    (
        "INV-1d min_day >= -overdraft_limit",
        """
        SELECT count(*) FROM srb.account_daily_state d JOIN srb.accounts a USING(account_id) WHERE d.min_day < -a.overdraft_limit""",
    ),
    (
        "INV-REFUND refund status POSTED",
        """
        SELECT count(*) FROM srb.payments p WHERE p.related_payment_id IS NOT NULL AND p.status<>'POSTED'""",
    ),
]


def run(conn=None) -> dict:
    conn = conn or connect()
    results = []
    for name, sql in CHECKS:
        n = conn.execute(sql).fetchone()[0]
        results.append((name, int(n)))
    return results


def report(conn=None) -> int:
    results = run(conn)
    failed = [r for r in results if r[1] != 0]
    print("=== Invariant check (spec/08) ===")
    for name, n in results:
        status = "PASS" if n == 0 else "FAIL"
        print(f"  {status:4} {name}: {n}")
    print(f"=== {len(results) - len(failed)}/{len(results)} PASS ===")
    if failed:
        print("FAILING:", ", ".join(f"{n}({c})" for n, c in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    import sys

    with connect() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        result = report(db)
    sys.exit(result)
