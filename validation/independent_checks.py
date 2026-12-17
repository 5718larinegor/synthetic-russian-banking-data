"""Independent test suite (Qwen / G1 role) — does NOT reuse generator logic.

Checks the LIVE database against spec/08 invariants and spec/04-07 business rules
with adversarial SQL. Reports PASS/FAIL with violation counts and sample keys.

Run against a dedicated beta database with SRB_DB set.
"""

from __future__ import annotations

import json
import os
import sys

import psycopg

from generator.db import connect

# Each check: (id, title, sql_returning_violation_count, sample_sql_or_None)
CHECKS = [
    # ---- A. Time / lifecycle ---------------------------------------------
    (
        "A1",
        "posted_at >= created_at (монотонность создания->проведения)",
        "SELECT count(*) FROM srb.payments WHERE posted_at IS NOT NULL AND posted_at < created_at",
        "SELECT payment_id, created_at, posted_at FROM srb.payments WHERE posted_at IS NOT NULL AND posted_at < created_at LIMIT 3",
    ),
    (
        "A2",
        "event_at монотонно не убывает по seq (INV-LCE)",
        "SELECT count(*) FROM srb.payment_lifecycle_events e WHERE e.seq>1 AND e.event_at < "
        "(SELECT event_at FROM srb.payment_lifecycle_events p WHERE p.payment_id=e.payment_id AND p.seq=e.seq-1)",
        "SELECT e.payment_id, e.seq, e.event_at FROM srb.payment_lifecycle_events e WHERE e.seq>1 AND e.event_at < "
        "(SELECT event_at FROM srb.payment_lifecycle_events p WHERE p.payment_id=e.payment_id AND p.seq=e.seq-1) LIMIT 3",
    ),
    (
        "A3",
        "возврат проведён НЕ раньше оригинала",
        "SELECT count(*) FROM srb.payments r JOIN srb.payments o ON o.payment_id=r.related_payment_id "
        "WHERE r.posted_at <= o.posted_at",
        "SELECT r.payment_id, r.posted_at AS refund_posted, o.posted_at AS orig_posted FROM srb.payments r "
        "JOIN srb.payments o ON o.payment_id=r.related_payment_id WHERE r.posted_at <= o.posted_at LIMIT 3",
    ),
    (
        "A4",
        "value_date <= posted_at::date",
        "SELECT count(*) FROM srb.payments WHERE value_date > posted_at::date",
        None,
    ),
    (
        "A5",
        "posted_at в горизонте 2024-01-01..2025-12-31",
        "SELECT count(*) FROM srb.payments WHERE posted_at IS NOT NULL AND posted_at::date NOT BETWEEN '2024-01-01' AND '2025-12-31'",
        None,
    ),
    (
        "A6",
        "created_at в горизонте",
        "SELECT count(*) FROM srb.payments WHERE created_at::date NOT BETWEEN '2024-01-01' AND '2025-12-31'",
        None,
    ),
    (
        "A7",
        "событие возврата и поручение совпадают по очереди и времени",
        """
        WITH r AS (SELECT related_payment_id payment_id,posted_at,
            row_number() over(partition by related_payment_id order by payment_id) n,
            lag(posted_at) over(partition by related_payment_id order by payment_id) prev
            FROM srb.payments WHERE related_payment_id IS NOT NULL),
        e AS (SELECT payment_id,event_at,row_number() over(partition by payment_id order by seq) n
            FROM srb.payment_lifecycle_events WHERE to_status IN ('PARTIALLY_REFUNDED','REFUNDED'))
        SELECT count(*) FROM r FULL JOIN e USING(payment_id,n)
        WHERE event_at IS DISTINCT FROM posted_at OR posted_at<=prev""",
        None,
    ),
    # ---- B. Matrix / scenario / conditional ------------------------------
    (
        "B1",
        "INTRABANK_TRANSFER: разные client_id (spec/03,06)",
        "SELECT count(*) FROM srb.payments p JOIN srb.accounts s ON s.account_id=p.sender_account_id "
        "JOIN srb.accounts r ON r.account_id=p.receiver_account_id "
        "WHERE p.payment_scenario='INTRABANK_TRANSFER' AND s.client_id=r.client_id",
        "SELECT p.payment_id, s.client_id FROM srb.payments p JOIN srb.accounts s ON s.account_id=p.sender_account_id "
        "JOIN srb.accounts r ON r.account_id=p.receiver_account_id WHERE p.payment_scenario='INTRABANK_TRANSFER' AND s.client_id=r.client_id LIMIT 3",
    ),
    (
        "B2",
        "OWN_ACCOUNT_TRANSFER: один client, разные account",
        "SELECT count(*) FROM srb.payments p JOIN srb.accounts s ON s.account_id=p.sender_account_id "
        "JOIN srb.accounts r ON r.account_id=p.receiver_account_id "
        "WHERE p.payment_scenario='OWN_ACCOUNT_TRANSFER' AND (s.client_id<>r.client_id OR s.account_id=r.account_id)",
        None,
    ),
    (
        "B3",
        "зарплатный реестр имеет batch_id (spec/06)",
        "SELECT count(*) FROM srb.payments WHERE purpose_category IN ('SALARY','ADVANCE') AND batch_id IS NULL",
        "SELECT payment_id, direction, transfer_method FROM srb.payments WHERE purpose_category IN ('SALARY','ADVANCE') AND batch_id IS NULL LIMIT 3",
    ),
    (
        "B4",
        "FX: тройка receiver_amount/receiver_currency/fx_rate согласована и receiver_amount=round(amount*fx_rate,2)",
        "SELECT count(*) FROM srb.payments WHERE purpose_category='FX' AND "
        "(receiver_amount IS NULL OR receiver_currency_code IS NULL OR fx_rate IS NULL "
        "OR receiver_amount <> round(amount*fx_rate,2))",
        None,
    ),
    (
        "B5",
        "не-FX: тройка FX полей NULL",
        "SELECT count(*) FROM srb.payments WHERE purpose_category<>'FX' AND "
        "(receiver_amount IS NOT NULL OR receiver_currency_code IS NOT NULL OR fx_rate IS NOT NULL)",
        None,
    ),
    (
        "B6",
        "CASH_IN: cash_in_source обязателен",
        "SELECT count(*) FROM srb.payments WHERE tx_type='CASH_IN' AND cash_in_source IS NULL",
        None,
    ),
    (
        "B7",
        "матрица method/type/channel (spec/06)",
        "SELECT count(*) FROM srb.payments WHERE NOT ("
        "(transfer_method='SBP' AND tx_type IN ('P2P','PAYMENT') AND channel IN ('SBP_APP','API')) OR "
        "(transfer_method='CARD_TO_CARD' AND tx_type='P2P' AND channel IN ('APP_MOBILE','WEB','ATM','API')) OR "
        "(transfer_method='INTERNAL' AND tx_type IN ('P2P','PAYMENT','FOREIGN') AND channel IN ('APP_MOBILE','WEB','BRANCH','API')) OR "
        "(transfer_method='REKVIZITY' AND tx_type IN ('PAYMENT','BUDGET') AND channel IN ('APP_MOBILE','WEB','BRANCH','API')) OR "
        "(transfer_method='ACQUIRING' AND tx_type='POS' AND channel IN ('POS_TERMINAL','ACQUIRING_DAY')) OR "
        "(transfer_method='CASH' AND tx_type IN ('CASH_IN','CASH_OUT') AND channel IN ('ATM','BRANCH')) OR "
        "(transfer_method='SWIFT' AND tx_type='FOREIGN' AND channel IN ('WEB','BRANCH','API')))",
        "SELECT payment_id, transfer_method, tx_type, channel FROM srb.payments WHERE NOT ("
        "(transfer_method='SBP' AND tx_type IN ('P2P','PAYMENT') AND channel IN ('SBP_APP','API')) OR "
        "(transfer_method='CARD_TO_CARD' AND tx_type='P2P' AND channel IN ('APP_MOBILE','WEB','ATM','API')) OR "
        "(transfer_method='INTERNAL' AND tx_type IN ('P2P','PAYMENT','FOREIGN') AND channel IN ('APP_MOBILE','WEB','BRANCH','API')) OR "
        "(transfer_method='REKVIZITY' AND tx_type IN ('PAYMENT','BUDGET') AND channel IN ('APP_MOBILE','WEB','BRANCH','API')) OR "
        "(transfer_method='ACQUIRING' AND tx_type='POS' AND channel IN ('POS_TERMINAL','ACQUIRING_DAY')) OR "
        "(transfer_method='CASH' AND tx_type IN ('CASH_IN','CASH_OUT') AND channel IN ('ATM','BRANCH')) OR "
        "(transfer_method='SWIFT' AND tx_type='FOREIGN' AND channel IN ('WEB','BRANCH','API'))) LIMIT 3",
    ),
    (
        "B8",
        "ACQUIRING IN (не возврат): проведение T+1 (следующий рабочий день после created)",
        "SELECT count(*) FROM srb.payments p WHERE p.transfer_method='ACQUIRING' AND p.direction='IN' AND p.related_payment_id IS NULL AND "
        "p.posted_at::date IS DISTINCT FROM (SELECT min(c.date) FROM srb.calendar c WHERE c.date > p.created_at::date AND c.is_working)",
        "SELECT p.payment_id, p.created_at::date, p.posted_at::date FROM srb.payments p WHERE p.transfer_method='ACQUIRING' AND p.direction='IN' AND p.related_payment_id IS NULL AND "
        "p.posted_at::date IS DISTINCT FROM (SELECT min(c.date) FROM srb.calendar c WHERE c.date > p.created_at::date AND c.is_working) LIMIT 3",
    ),
    (
        "B9",
        "INTERNAL FOREIGN только конверсия (purpose FX)",
        "SELECT count(*) FROM srb.payments WHERE transfer_method='INTERNAL' AND tx_type='FOREIGN' AND purpose_category<>'FX'",
        None,
    ),
    (
        "B10",
        "наличные: payment_scenario NULL (spec/06)",
        "SELECT count(*) FROM srb.payments WHERE tx_type IN ('CASH_IN','CASH_OUT') AND payment_scenario IS NOT NULL",
        None,
    ),
    # ---- C. Accounting ----------------------------------------------------
    (
        "C1",
        "каждый когда-либо POSTED платёж имеет PAYMENT_AMOUNT junction (INV-2)",
        "SELECT count(*) FROM srb.payments p WHERE p.status IN ('POSTED','REVERSED','PARTIALLY_REFUNDED','REFUNDED') "
        "AND NOT EXISTS (SELECT 1 FROM srb.accounting_doc_payments j WHERE j.payment_id=p.payment_id AND j.doc_role='PAYMENT_AMOUNT')",
        None,
    ),
    (
        "C2",
        "непроведённые платежи без документов/проводок (INV-2)",
        "SELECT count(*) FROM srb.payments p WHERE p.status IN ('NEW','ACCEPTED','SUSPENDED','DECLINED') "
        "AND EXISTS (SELECT 1 FROM srb.accounting_doc_payments j WHERE j.payment_id=p.payment_id)",
        None,
    ),
    (
        "C3",
        "reversal 1:1: сумма/валюта/счёт/GL совпадают, dc противоположен (INV-2c)",
        "SELECT count(*) FROM srb.postings rp JOIN srb.postings op ON op.posting_id=rp.reversal_of_posting_id "
        "WHERE rp.amount<>op.amount OR rp.currency_code<>op.currency_code "
        "OR rp.account_id IS DISTINCT FROM op.account_id OR rp.gl_account_code<>op.gl_account_code OR rp.dc=op.dc",
        None,
    ),
    (
        "C4",
        "сумма возвратов <= principal оригинала (INV-REFUND)",
        "SELECT count(*) FROM (SELECT related_payment_id, sum(amount) s FROM srb.payments WHERE related_payment_id IS NOT NULL GROUP BY 1) r "
        "JOIN srb.payments o ON o.payment_id=r.related_payment_id WHERE r.s > o.amount",
        None,
    ),
    (
        "C5",
        "статус оригинала REFUNDED iff полный возврат, PARTIALLY_REFUNDED iff частичный",
        "SELECT count(*) FROM (SELECT related_payment_id, sum(amount) s FROM srb.payments WHERE related_payment_id IS NOT NULL GROUP BY 1) r "
        "JOIN srb.payments o ON o.payment_id=r.related_payment_id "
        "WHERE (r.s=o.amount AND o.status<>'REFUNDED') OR (r.s<o.amount AND o.status<>'PARTIALLY_REFUNDED')",
        None,
    ),
    (
        "C6",
        "ACQUIRING batch: gross=sum(ACQUIRING_SETTLEMENT), net+fee=gross (INV-ACQ)",
        "SELECT count(*) FROM srb.accounting_docs d WHERE d.doc_kind='ACQUIRING_BATCH' AND "
        "(SELECT sum(amount) FROM srb.accounting_doc_payments j WHERE j.doc_id=d.doc_id AND j.doc_role='ACQUIRING_SETTLEMENT') "
        "<> (SELECT sum(amount) FROM srb.postings p WHERE p.doc_id=d.doc_id AND p.dc='DEBIT')",
        None,
    ),
    (
        "C7",
        "клиринг GL40911 обнуляется (сумма Дт-Кт=0) (INV-ACQ)",
        "SELECT abs(sum(CASE WHEN dc='DEBIT' THEN amount ELSE -amount END)) FROM srb.postings WHERE gl_account_code='40911'",
        None,
    ),
    (
        "C8",
        "TECHNICAL_DOCUMENT без junction (INV-2b)",
        "SELECT count(*) FROM srb.accounting_docs d WHERE d.doc_kind='TECHNICAL_DOCUMENT' "
        "AND EXISTS (SELECT 1 FROM srb.accounting_doc_payments j WHERE j.doc_id=d.doc_id)",
        None,
    ),
    (
        "C9",
        "posted_at::date == doc_date для проводок (INV-DEBEQ)",
        "SELECT count(*) FROM srb.postings p JOIN srb.accounting_docs d USING(doc_id) WHERE p.posted_at::date <> d.doc_date",
        None,
    ),
    (
        "C10",
        "fold-документ: сумма Дт == PAYMENT_AMOUNT+FEE junction",
        "SELECT count(*) FROM srb.accounting_docs d WHERE d.doc_kind='PAYMENT_ORDER' "
        "AND EXISTS (SELECT 1 FROM srb.accounting_doc_payments j WHERE j.doc_id=d.doc_id AND j.doc_role='FEE') "
        "AND (SELECT sum(amount) FROM srb.postings p WHERE p.doc_id=d.doc_id AND p.dc='DEBIT') "
        "<> (SELECT sum(amount) FROM srb.accounting_doc_payments j WHERE j.doc_id=d.doc_id AND j.doc_role IN ('PAYMENT_AMOUNT','FEE'))",
        None,
    ),
    # ---- D. State ---------------------------------------------------------
    (
        "D1",
        "daily continuity: opening = closing предыдущего дня с движением",
        "SELECT count(*) FROM (SELECT account_id, date, opening, lag(closing) OVER (PARTITION BY account_id ORDER BY date) pc "
        "FROM srb.account_daily_state) x WHERE pc IS NOT NULL AND opening<>pc",
        None,
    ),
    (
        "D2",
        "monthly credits/debits = сумма daily за месяц",
        "SELECT count(*) FROM srb.monthly_statements_summary m WHERE "
        "(m.credits,m.debits) <> (SELECT coalesce(sum(credits),0), coalesce(sum(debits),0) FROM srb.account_daily_state d "
        "WHERE d.account_id=m.account_id AND date_trunc('month',d.date)=m.month)",
        None,
    ),
    (
        "D3",
        "min_day<=opening,closing<=max_day",
        "SELECT count(*) FROM srb.account_daily_state WHERE min_day>opening OR min_day>closing OR max_day<opening OR max_day<closing",
        None,
    ),
    (
        "D4",
        "проводки вне дат действия счёта (open/close) (INV-1d)",
        "SELECT count(*) FROM srb.postings p JOIN srb.accounts a USING(account_id) "
        "WHERE p.posted_at::date < a.open_date OR (a.close_date IS NOT NULL AND p.posted_at::date > a.close_date)",
        "SELECT p.posting_id, p.account_id, p.posted_at::date, a.open_date, a.close_date FROM srb.postings p JOIN srb.accounts a USING(account_id) "
        "WHERE p.posted_at::date < a.open_date OR (a.close_date IS NOT NULL AND p.posted_at::date > a.close_date) LIMIT 3",
    ),
    (
        "D5",
        "проводки по счетам BLOCKED/FROZEN (несовместимый статус) (INV-1d)",
        "SELECT count(*) FROM srb.postings p JOIN srb.accounts a USING(account_id) WHERE a.status IN ('BLOCKED','FROZEN') AND p.posted_at::date>=a.status_date",
        "SELECT p.posting_id, p.account_id, a.status FROM srb.postings p JOIN srb.accounts a USING(account_id) WHERE a.status IN ('BLOCKED','FROZEN') AND p.posted_at::date>=a.status_date LIMIT 3",
    ),
    (
        "D6",
        "seed as_of_date = max(open_date, 2024-01-01)",
        "SELECT count(*) FROM srb.account_opening_balances ob JOIN srb.accounts a USING(account_id) "
        "WHERE ob.as_of_date <> greatest(a.open_date, DATE '2024-01-01')",
        None,
    ),
    (
        "D7",
        "итоговый closing = seed + сумма всех клиентских проводок",
        "SELECT count(*) FROM (SELECT account_id, closing, row_number() OVER (PARTITION BY account_id ORDER BY date DESC) rn "
        "FROM srb.account_daily_state) last JOIN srb.account_opening_balances ob USING(account_id) "
        "WHERE last.rn=1 AND last.closing <> ob.balance + "
        "(SELECT coalesce(sum(CASE WHEN dc='CREDIT' THEN amount ELSE -amount END),0) FROM srb.postings p WHERE p.account_id=last.account_id)",
        None,
    ),
    # ---- E. Formats / refs / participants --------------------------------
    (
        "E1",
        "account_number: 20 цифр, префикс=GL-код",
        "SELECT count(*) FROM srb.accounts WHERE account_number !~ '^[0-9]{20}$' OR left(account_number,5)<>gl_account_id",
        None,
    ),
    (
        "E2",
        "INN длина по типу (10 UL / 12 FL/IP)",
        "SELECT count(*) FROM srb.clients WHERE inn IS NOT NULL AND "
        "((client_type='UL' AND length(inn)<>10) OR (client_type IN ('FL','IP') AND length(inn)<>12))",
        None,
    ),
    (
        "E3",
        "KPP только у UL",
        "SELECT count(*) FROM srb.clients WHERE kpp IS NOT NULL AND client_type<>'UL'",
        None,
    ),
    (
        "E4",
        "IP/UL: дата регистрации <= начало обслуживания",
        "SELECT count(*) FROM srb.clients WHERE client_type IN ('IP','UL') AND birth_or_reg_date > relationship_started_at",
        "SELECT client_id, client_type, birth_or_reg_date, relationship_started_at FROM srb.clients "
        "WHERE client_type IN ('IP','UL') AND birth_or_reg_date > relationship_started_at LIMIT 3",
    ),
    (
        "E5",
        "FL: совершеннолетие к началу обслуживания",
        "SELECT count(*) FROM srb.clients WHERE client_type='FL' AND relationship_started_at < birth_or_reg_date + interval '18 years'",
        None,
    ),
    (
        "E6",
        "привязки: is_current iff valid_to NULL; интервалы пары не пересекаются (INV-INST)",
        "SELECT count(*) FROM srb.account_instruments a JOIN srb.account_instruments b "
        "ON a.account_id=b.account_id AND a.instrument_id=b.instrument_id AND a.account_instrument_id<b.account_instrument_id "
        "WHERE a.valid_from < coalesce(b.valid_to,'infinity') AND b.valid_from < coalesce(a.valid_to,'infinity')",
        None,
    ),
    (
        "E7",
        "is_current <=> valid_to IS NULL",
        "SELECT count(*) FROM srb.account_instruments WHERE is_current <> (valid_to IS NULL)",
        None,
    ),
    (
        "E8",
        "sanctions_match_date только при sanctions_match=true",
        "SELECT count(*) FROM srb.clients WHERE sanctions_match_date IS NOT NULL AND sanctions_match IS DISTINCT FROM true",
        None,
    ),
    (
        "E9",
        "calendar: 731 день, day_of_week корректен",
        "SELECT count(*) FROM srb.calendar WHERE day_of_week <> extract(isodow from date)",
        None,
    ),
    (
        "E10",
        "сессии связаны с платежами (login_at<=created_at) — spec/07 шаг 3",
        "SELECT count(*) FROM srb.payments p JOIN srb.sessions s ON s.session_id=p.session_id WHERE s.login_at > p.created_at",
        None,
    ),
    # ---- F. Statements ----------------------------------------------------
    (
        "F1",
        "выписка: running balance непрерывен от opening (INV-7d)",
        "SELECT count(*) FROM (SELECT request_id, line_no, debit, credit, balance_after, "
        "lag(balance_after) OVER (PARTITION BY request_id ORDER BY line_no) pb FROM srb_export.statement_rows) x "
        "JOIN srb_export.statement_runs r USING(request_id) "
        "WHERE (x.pb IS NULL AND x.balance_after <> r.opening_balance + x.credit - x.debit) "
        "OR (x.pb IS NOT NULL AND x.balance_after <> x.pb + x.credit - x.debit)",
        None,
    ),
    (
        "F2",
        "выписка: row_count == фактическое число строк",
        "SELECT count(*) FROM srb_export.statement_runs r WHERE r.row_count <> "
        "(SELECT count(*) FROM srb_export.statement_rows s WHERE s.request_id=r.request_id)",
        None,
    ),
    (
        "F3",
        "выписка: строки == клиентские проводки счёта за период (INV-7d)",
        "SELECT count(*) FROM srb_export.statement_runs r WHERE r.row_count <> "
        "(SELECT count(*) FROM srb.postings p WHERE p.account_id=r.account_id AND p.posted_at::date BETWEEN r.period_start AND r.period_end)",
        None,
    ),
    (
        "F4",
        "выписка: line_no непрерывен 1..n",
        "SELECT count(*) FROM (SELECT request_id, max(line_no) mx, count(*) c, min(line_no) mn FROM srb_export.statement_rows GROUP BY 1) x "
        "WHERE mx<>c OR mn<>1",
        None,
    ),
]

CHECKS += [
    (
        "G1",
        "Даты обслуживания",
        "SELECT count(*) FROM srb.accounts JOIN srb.clients USING(client_id) WHERE open_date<relationship_started_at",
        None,
    ),
    (
        "G2",
        "Период выписки",
        """SELECT count(*) FROM srb_export.statement_runs r
        JOIN srb.accounts a USING(account_id) JOIN srb.account_opening_balances b USING(account_id)
        WHERE r.period_start<b.as_of_date OR r.period_end>a.close_date OR r.opening_balance IS DISTINCT FROM
        (b.balance+(SELECT coalesce(sum(CASE WHEN dc='CREDIT' THEN amount ELSE -amount END),0)
         FROM srb.postings p WHERE p.account_id=r.account_id AND p.posted_at::date<r.period_start))""",
        None,
    ),
    (
        "G3",
        "Нулевой лаг внутри банка",
        "SELECT count(*) FROM srb.payments WHERE direction='INT' AND posted_at::date<>created_at::date",
        None,
    ),
    (
        "G4",
        "Метод и дата зарплаты",
        """WITH dates AS (
        SELECT max(c.date) d FROM srb.calendar t JOIN srb.calendar c ON c.date<=t.date AND c.is_working
        WHERE extract(day from t.date) in (5,20) GROUP BY t.date)
        SELECT count(*) FROM srb.payments LEFT JOIN dates ON posted_at::date=d
        WHERE purpose_category IN ('SALARY','ADVANCE') AND
        (d IS NULL OR tx_type<>'PAYMENT' OR transfer_method NOT IN ('INTERNAL','REKVIZITY'))""",
        None,
    ),
    (
        "G5",
        "Время и единственность пакетов",
        """WITH batches AS (
        SELECT batch_id,receiver_instrument_id,posted_at::date dt,currency_code,receiver_account_id,max(posted_at) last_tx
        FROM srb.payments WHERE purpose_category='ACQUIRING' GROUP BY 1,2,3,4,5),
        settled AS (SELECT batch_id,posted_at,account_id FROM srb.accounting_docs JOIN srb.postings USING(doc_id)
           WHERE doc_kind='ACQUIRING_BATCH' AND account_id IS NOT NULL)
        SELECT (count(*)-count(distinct (receiver_instrument_id,dt,currency_code,receiver_account_id)))+
               (count(*)-count(distinct batch_id))+
               count(*) filter(where last_tx is null or posted_at is null or posted_at<=last_tx or posted_at::date<>dt
                 or account_id<>receiver_account_id) FROM batches FULL JOIN settled USING(batch_id)""",
        None,
    ),
    (
        "G6",
        "Факты внешних контрагентов",
        """WITH x AS (
        SELECT coalesce(sender_ec_id,receiver_ec_id) ec_id,count(*) n,sum(amount) v,min(posted_at) f,max(posted_at) l
        FROM srb.payments WHERE posted_at is not null AND direction IN ('IN','OUT') GROUP BY 1)
        SELECT count(*) FROM srb.external_counterparties LEFT JOIN x USING(ec_id)
        WHERE (tx_count,volume,first_seen_at,last_seen_at) IS DISTINCT FROM (coalesce(n,0),coalesce(v,0),f,l)""",
        None,
    ),
    (
        "G7",
        "Сессии, клиент и квота",
        """WITH x AS (
        SELECT p.session_id sid,s.client_id sc,a.client_id ac,
          direction IN ('INT','OUT') AND channel IN ('SBP_APP','APP_MOBILE','WEB','BRANCH','ATM') eligible
        FROM srb.payments p LEFT JOIN srb.sessions s USING(session_id) LEFT JOIN srb.accounts a ON a.account_id=p.sender_account_id)
        SELECT abs(count(sid)-count(*) filter(where eligible)*7/10)
             + count(sid)-count(distinct sid)+count(*) filter(where sid is not null AND (NOT eligible OR sc IS DISTINCT FROM ac)) FROM x""",
        None,
    ),
    (
        "G8",
        "Дни и строки журнала",
        """SELECT count(*) FROM srb.calendar c FULL JOIN srb_meta.generation_run_chunks g ON chunk_day=c.date
        WHERE c.date IS NULL OR status IS DISTINCT FROM 'COMMITTED' OR checksum IS NULL OR rows_written<1""",
        None,
    ),
    (
        "G9",
        "Срок связи торговой точки",
        """SELECT count(*) FROM srb.payments p WHERE receiver_instrument_id IS NOT NULL
       AND NOT EXISTS(SELECT FROM srb.account_instruments a WHERE a.instrument_id=p.receiver_instrument_id
       AND a.account_id=p.receiver_account_id AND p.posted_at>=valid_from AND (valid_to IS NULL OR p.posted_at<valid_to))""",
        None,
    ),
    (
        "G10",
        "События проведения",
        """SELECT count(*) FROM srb.payments p LEFT JOIN
       (SELECT payment_id,min(event_at) t,count(*) n FROM srb.payment_lifecycle_events WHERE to_status='POSTED' GROUP BY 1) e
       USING(payment_id) WHERE posted_at IS DISTINCT FROM t OR n>1 OR NOT EXISTS
       (SELECT FROM srb.payment_lifecycle_events s WHERE s.payment_id=p.payment_id AND seq=1 AND from_status='NEW' AND event_at>=p.created_at)""",
        None,
    ),
    (
        "G11",
        "Ежедневные ключи",
        """SELECT count(*) FROM srb.account_daily_state d FULL JOIN
        (SELECT DISTINCT account_id,posted_at::date AS date FROM srb.postings WHERE account_id IS NOT NULL) p USING(account_id,date)
        WHERE d.account_id IS NULL OR p.account_id IS NULL""",
        None,
    ),
    (
        "G13",
        "Зарплатный диапазон и стабильность сумм",
        """SELECT count(*) FROM (
        SELECT receiver_account_id FROM srb.payments WHERE purpose_category='SALARY'
        GROUP BY 1 HAVING min(amount)<20000 OR max(amount)>180000 OR min(amount)<>max(amount)) x""",
        None,
    ),
    (
        "G14",
        "Переходы и причины",
        """SELECT count(*) FROM srb.payment_lifecycle_events
       WHERE (to_status IN ('DECLINED','SUSPENDED','REVERSED') AND coalesce(reason,'')='')
          OR NOT ((from_status='NEW' AND to_status IN ('ACCEPTED','DECLINED'))
          OR (from_status='ACCEPTED' AND to_status IN ('SUSPENDED','DECLINED','POSTED'))
          OR (from_status='SUSPENDED' AND to_status IN ('DECLINED','POSTED'))
          OR (from_status='POSTED' AND to_status IN ('REVERSED','REFUNDED','PARTIALLY_REFUNDED'))
          OR (from_status='PARTIALLY_REFUNDED' AND to_status IN ('PARTIALLY_REFUNDED','REFUNDED')))""",
        None,
    ),
    (
        "G15",
        "Сверка выписки с источником",
        """SELECT count(*) FROM srb_export.statement_rows s
       JOIN srb_export.statement_runs r USING(request_id) JOIN srb.postings p ON p.posting_id=s.source_posting_id
       WHERE r.account_id IS DISTINCT FROM p.account_id OR s.posted_at<>p.posted_at OR s.value_date<>p.value_date
          OR s.posted_at::date NOT BETWEEN r.period_start AND r.period_end
          OR (CASE WHEN p.dc='CREDIT' THEN s.credit ELSE s.debit END)<>p.amount""",
        None,
    ),
    (
        "G16",
        "Полнота и суммы выплат эквайринга",
        """WITH x AS (
       SELECT batch_id,sum(amount) gross,count(*) n FROM srb.payments WHERE purpose_category='ACQUIRING' GROUP BY batch_id)
       SELECT count(*) FROM x LEFT JOIN srb.accounting_docs a ON a.batch_id=x.batch_id AND a.doc_kind='ACQUIRING_BATCH'
       WHERE a.doc_id IS NULL OR (SELECT count(*) FROM srb.accounting_doc_payments j
          WHERE j.doc_id=a.doc_id AND j.doc_role='ACQUIRING_SETTLEMENT')<>x.n
          OR round(gross*0.02,2) IS DISTINCT FROM (SELECT sum(p.amount) FROM srb.postings p
             WHERE p.doc_id=a.doc_id AND p.posting_kind='ACQUIRING_FEE')""",
        None,
    ),
    (
        "G17",
        "Счёт и дата сессии",
        """SELECT count(*) FROM srb.sessions s JOIN srb.clients c USING(client_id)
       WHERE login_at::date<relationship_started_at OR login_at::date NOT BETWEEN '2024-01-01' AND '2025-12-31'""",
        None,
    ),
    (
        "G18",
        "Порядок дат реквизитов",
        """SELECT count(*) FROM srb.account_instruments ai JOIN srb.accounts a USING(account_id)
       WHERE valid_from::date < open_date OR (close_date IS NOT NULL AND (valid_to IS NULL OR valid_to::date>close_date+1))""",
        None,
    ),
    (
        "G19",
        "Порядок нескольких возвратов",
        """SELECT count(*) FROM (
       SELECT related_payment_id,posted_at,lag(posted_at) OVER(PARTITION BY related_payment_id ORDER BY payment_id) prev
       FROM srb.payments WHERE related_payment_id IS NOT NULL) r WHERE posted_at<=prev""",
        None,
    ),
    (
        "G20",
        "Остатки за месяц",
        """WITH x AS (
        SELECT account_id,date_trunc('month',date)::date AS month,max(date) last_day
        FROM srb.account_daily_state GROUP BY 1,2)
        SELECT count(*) FROM x FULL JOIN srb.monthly_statements_summary m USING(account_id,month)
        LEFT JOIN srb.account_daily_state d ON d.account_id=x.account_id AND d.date=x.last_day
        WHERE m.closing_balance IS DISTINCT FROM d.closing""",
        None,
    ),
    (
        "G21",
        "Хэши реквизитов",
        """SELECT count(*) FROM srb.instruments
        WHERE hash_value <> encode(sha256(convert_to(normalized_value,'UTF8')),'hex')""",
        None,
    ),
    (
        "G12",
        "Активность счёта при создании",
        """SELECT count(*) FROM srb.payments p
        LEFT JOIN srb.accounts a ON a.account_id=p.sender_account_id
        LEFT JOIN srb.accounts b ON b.account_id=p.receiver_account_id
        WHERE p.created_at::date<greatest(a.open_date,b.open_date)""",
        None,
    ),
]


# Independent expected cardinalities, not read from the generator.
def volumes(profile):
    target = {
        "demo": (280000, 561732, 5000, 11374, 340584, 753969, 417426, 212500, 27250, 40000),
        "50k": (2800000, 5617321, 50000, 113750, 3405846, 7539710, 4174279, 2125000, 272500, 400000),
        "500k": (
            28000000,
            56173220,
            500000,
            1137500,
            34058466,
            75397105,
            41742803,
            21250000,
            2725000,
            4000000,
        ),
        "full": (
            11200000,
            22469288,
            200000,
            455000,
            13623387,
            30158844,
            16697121,
            8500000,
            1090000,
            1600000,
        ),
    }
    names = (
        "payments",
        "payment_lifecycle_events",
        "clients",
        "accounts",
        "accounting_docs",
        "postings",
        "accounting_doc_payments",
        "sessions",
        "instruments",
        "account_instruments",
    )
    if profile not in target:
        raise ValueError(f"No approved QA volume profile for {profile}")
    for i, (name, count) in enumerate(zip(names, target[profile]), start=1):
        yield (f"V{i}", name, f"SELECT count(*) FROM srb.{name}", count)
    yield ("V11", "statement_runs", "SELECT count(*) FROM srb_export.statement_runs", 500)
    yield ("V12", "calendar", "SELECT count(*) FROM srb.calendar", 731)
    yield ("V13", "registry", "SELECT count(*) FROM srb.requisite_registry", target[profile][8])


def main() -> int:
    conn = connect()
    conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
    DB = conn.info.dbname
    profile = conn.execute(
        "SELECT scale_preset FROM srb_meta.generation_runs WHERE run_id=1"
    ).fetchone()[0]
    cur = conn.cursor()
    results = []
    n_fail = 0

    print(f"=== Independent checks on DB '{DB}' ===\n")
    for cid, title, sql, sample in CHECKS:
        try:
            with conn.transaction():
                n = cur.execute(sql).fetchone()[0]
            n = 0 if n == 0 else str(n)
            status = "PASS" if n == 0 else "FAIL"
            if n:
                n_fail += 1
            line = f"[{status}] {cid}: {title} -> {n}"
            print(line)
            rec = {"id": cid, "title": title, "status": status, "violations": n}
            if n and sample:
                rows = cur.execute(sample).fetchall()
                rec["samples"] = [list(map(str, r)) for r in rows]
                for r in rows:
                    print(f"      sample: {r}")
            results.append(rec)
        except psycopg.Error as e:
            print(f"[ERR ] {cid}: {title} -> {type(e).__name__}: {str(e)[:120]}")
            results.append({"id": cid, "title": title, "status": "ERROR", "error": str(e)[:300]})
            n_fail += 1

    print("\n=== Volume checks ===")
    for cid, title, sql, target in volumes(profile):
        n = int(cur.execute(sql).fetchone()[0])
        if target is None:
            status = "INFO"
            print(f"[{status}] {cid}: {title} -> {n}")
            results.append({"id": cid, "title": title, "status": status, "value": n})
        else:
            status = "PASS" if n == target else "FAIL"
            if n != target:
                n_fail += 1
            print(f"[{status}] {cid}: {title} -> {n} (target {target})")
            results.append({"id": cid, "title": title, "status": status, "value": n, "target": target})

    conn.close()
    out = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "qa-reports",
        "beta",
        "out",
        "checks.json",
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"db": DB, "failures": n_fail, "results": results}, fh, ensure_ascii=False, indent=2)
    print(f"\n=== {n_fail} FAIL/ERROR; report -> {out} ===")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
