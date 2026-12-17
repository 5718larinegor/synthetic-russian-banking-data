-- Technical beta. Full profile, seed 42. Run with psql -X -v ON_ERROR_STOP=1.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH by_payment AS (
    SELECT p.payment_id, count(DISTINCT j.doc_id) AS docs,
           count(l.posting_id) AS lines, count(l.account_id) AS client_lines,
           count(*) FILTER (WHERE l.dc = 'DEBIT' AND l.gl_account_code = '30102'
                              AND l.amount = p.amount AND l.currency_code = p.currency_code) AS incoming,
           count(*) FILTER (WHERE l.dc = 'CREDIT' AND l.gl_account_code = '40911'
                              AND l.amount = p.amount AND l.currency_code = p.currency_code) AS clearing
    FROM srb_public.payments p
    LEFT JOIN srb_public.accounting_doc_payments j
      ON j.payment_id = p.payment_id AND j.doc_role = 'PAYMENT_AMOUNT'
    LEFT JOIN srb_public.postings l ON l.doc_id = j.doc_id
    WHERE p.purpose_category = 'ACQUIRING' AND p.direction = 'IN'
      AND p.related_payment_id IS NULL
    GROUP BY p.payment_id
)
SELECT count(*) AS tested, count(*) FILTER (WHERE docs <> 1 OR lines <> 2
     OR client_lines <> 0 OR incoming <> 1 OR clearing <> 1) AS violations
FROM by_payment;
-- Expected: 2232166 tested, 0 violations. Empty input is not a pass.
ROLLBACK;
