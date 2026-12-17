#!/usr/bin/env python
"""DDL / constraint tests for the SRB schema (PostgreSQL 16).

Covers the constraint layer of the canonical schema: NOT NULL, PK/FK/UNIQUE,
CHECK domains (M>0, U>=0, positive IDs, length masks), partial unique indexes
(INN, reversal links, current account_instrument), expression unique index
(bank_id, created_at::date, doc_no), and the statement_rows one-side rule.

Run after applying sql/schema.sql. Exit 0 = all PASS; 1 = at least one FAIL.
"""

from __future__ import annotations

import sys

import psycopg
from psycopg import errors as e

from generator.db import connect

PASS: list[tuple[str, str]] = []
FAIL: list[tuple[str, str]] = []

# SQL errors that indicate a BUG in the test itself, not a rejected invalid row.
_UNEXPECTED = (
    e.SyntaxError,
    e.UndefinedTable,
    e.UndefinedColumn,
    e.UndefinedObject,
    e.UndefinedFunction,
    e.InsufficientPrivilege,
)


def ok(name: str, detail: str = "") -> None:
    PASS.append((name, detail))


def fail(name: str, detail: str) -> None:
    FAIL.append((name, detail))


def main() -> int:
    conn = connect()
    if (
        not conn.info.dbname.startswith("srb_beta_ddl")
        or conn.execute("SELECT EXISTS(SELECT FROM srb.clients)").fetchone()[0]
    ):
        raise RuntimeError("DDL tests require a new srb_beta_ddl* database")
    cur = conn.cursor()

    def expect_fail(name: str, sql: str) -> None:
        try:
            cur.execute(sql)
            fail(name, "no error raised")
        except _UNEXPECTED as ex:
            fail(name, f"unexpected SQL error {type(ex).__name__}/{ex.sqlstate}")
        except psycopg.Error as ex:
            ok(name, f"{type(ex).__name__}/{ex.sqlstate}")

    # --- 0. Environment / schema presence -----------------------------------
    ver = cur.execute("SELECT version()").fetchone()[0]
    if ver.startswith("PostgreSQL 16"):
        ok("pg16_version", ver.split(",")[0])
    else:
        fail("pg16_version", ver)

    tables = {
        r[0]
        for r in cur.execute(
            "SELECT table_schema||'.'||table_name FROM information_schema.tables "
            "WHERE table_schema IN ('srb','srb_export','srb_meta')"
        ).fetchall()
    }
    expected = {
        "srb.banks",
        "srb.currencies",
        "srb.calendar",
        "srb.chart_of_accounts",
        "srb.clients",
        "srb.accounts",
        "srb.instruments",
        "srb.account_instruments",
        "srb.external_counterparties",
        "srb.sessions",
        "srb.payments",
        "srb.payment_lifecycle_events",
        "srb.accounting_docs",
        "srb.accounting_doc_payments",
        "srb.postings",
        "srb.account_opening_balances",
        "srb.account_daily_state",
        "srb.monthly_statements_summary",
        "srb.requisite_registry",
        "srb_export.statement_runs",
        "srb_export.statement_rows",
        "srb_meta.generation_runs",
        "srb_meta.generation_run_chunks",
    }
    missing = expected - tables
    if not missing:
        ok("tables_present", f"{len(tables)} core/meta/export tables")
    else:
        fail("tables_present", f"missing {sorted(missing)}")

    # --- Reference fixtures (valid) -----------------------------------------
    cur.execute(
        "INSERT INTO srb.currencies (currency_code,name,symbol) VALUES "
        "('643','Russian Ruble','RUB'),('840','US Dollar','USD'),('978','Euro','EUR') "
        "ON CONFLICT (currency_code) DO NOTHING"
    )
    cur.execute(
        "INSERT INTO srb.banks (bank_id,name,country) VALUES (1,'MODEL BANK','RU') "
        "ON CONFLICT (bank_id) DO NOTHING"
    )
    cur.execute(
        "INSERT INTO srb.chart_of_accounts (gl_account_code,name,gl_type,currency_rule) VALUES "
        "('40817','current','CLIENT_FUNDS','ANY'),('40702','settlement','CLIENT_FUNDS','ANY'),"
        "('40911','transit','CLEARING','RUB_ONLY'),('30102','nostro','NOSTRO','ANY'),"
        "('20202','cash','CASH','RUB_ONLY'),('70601','income','INCOME','ANY') "
        "ON CONFLICT (gl_account_code) DO NOTHING"
    )
    cur.execute(
        "INSERT INTO srb.calendar (date,is_working,day_of_week) VALUES ('2024-01-01',false,1) "
        "ON CONFLICT (date) DO NOTHING"
    )

    cur.execute(
        "INSERT INTO srb.clients (client_id,client_type,full_name,occupation_category,"
        "birth_or_reg_date,country,residence,relationship_started_at,kyc_level,"
        "beneficial_owner_known) VALUES "
        "(1001,'FL','TEST CLIENT','WAGE_EMPLOYEE','1990-01-01','RU',true,'2020-01-01','FULL','YES') "
        "ON CONFLICT (client_id) DO NOTHING"
    )
    cur.execute(
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date) VALUES "
        "(5001,1001,1,'40817000000000005001','CURRENT','40817','643','2020-01-01','ACTIVE','2020-01-01') "
        "ON CONFLICT (account_id) DO NOTHING"
    )
    cur.execute(
        "INSERT INTO srb.instruments (instrument_id,kind,normalized_value,hash_value) VALUES "
        "(7001,'ACCOUNT_NUMBER','4081700000000000999',repeat('a',64)) "
        "ON CONFLICT (instrument_id) DO NOTHING"
    )
    ok("positive_fixtures", "reference + client + account + instrument accepted")

    # --- Negative tests ------------------------------------------------------
    expect_fail("pk_duplicate_bank", "INSERT INTO srb.banks (bank_id,name,country) VALUES (1,'X','RU')")
    expect_fail("id_positive_bank", "INSERT INTO srb.banks (bank_id,name,country) VALUES (0,'X','RU')")

    expect_fail(
        "fk_account_client",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date) VALUES "
        "(5002,9999,1,'40817000000000005002','CURRENT','40817','643','2020-01-01','ACTIVE','2020-01-01')",
    )
    expect_fail(
        "fk_account_gl",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date) VALUES "
        "(5002,1001,1,'40817000000000005002','CURRENT','99999','643','2020-01-01','ACTIVE','2020-01-01')",
    )
    expect_fail(
        "unique_account_number",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date) VALUES "
        "(5002,1001,1,'40817000000000005001','CURRENT','40817','643','2020-01-01','ACTIVE','2020-01-01')",
    )
    expect_fail(
        "bank_id_own_only",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date) VALUES "
        "(5002,1001,2,'40817000000000005002','CURRENT','40817','643','2020-01-01','ACTIVE','2020-01-01')",
    )
    expect_fail(
        "close_before_open",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,close_date,status,status_date) VALUES "
        "(5002,1001,1,'40817000000000005002','CURRENT','40817','643','2020-02-01','2020-01-01','CLOSED','2020-01-01')",
    )
    expect_fail(
        "overdraft_negative",
        "INSERT INTO srb.accounts (account_id,client_id,bank_id,account_number,account_kind,"
        "gl_account_id,currency_code,open_date,status,status_date,overdraft_limit) VALUES "
        "(5002,1001,1,'40817000000000005002','CURRENT','40817','643','2020-01-01','ACTIVE','2020-01-01',-1)",
    )

    expect_fail("currency_code_set", "INSERT INTO srb.currencies VALUES ('000','X','X',2)")
    expect_fail("currency_decimals", "INSERT INTO srb.currencies VALUES ('111','X','X',3)")
    expect_fail("calendar_dow", "INSERT INTO srb.calendar VALUES ('2024-01-02',true,8,NULL)")

    cur.execute(
        "INSERT INTO srb.clients (client_id,client_type,full_name,inn,occupation_category,"
        "birth_or_reg_date,country,residence,relationship_started_at,kyc_level,"
        "beneficial_owner_known) VALUES "
        "(2001,'FL','C2','123456789012','WAGE_EMPLOYEE','1990-01-01','RU',true,'2020-01-01','FULL','YES')"
    )
    expect_fail(
        "inn_partial_unique",
        "INSERT INTO srb.clients (client_id,client_type,full_name,inn,occupation_category,"
        "birth_or_reg_date,country,residence,relationship_started_at,kyc_level,"
        "beneficial_owner_known) VALUES "
        "(2002,'FL','C3','123456789012','WAGE_EMPLOYEE','1990-01-01','RU',true,'2020-01-01','FULL','YES')",
    )
    cur.execute(
        "INSERT INTO srb.clients (client_id,client_type,full_name,inn,occupation_category,"
        "birth_or_reg_date,country,residence,relationship_started_at,kyc_level,"
        "beneficial_owner_known) VALUES "
        "(2003,'FL','C4',NULL,'WAGE_EMPLOYEE','1990-01-01','RU',true,'2020-01-01','FULL','YES')"
    )
    cur.execute(
        "INSERT INTO srb.clients (client_id,client_type,full_name,inn,occupation_category,"
        "birth_or_reg_date,country,residence,relationship_started_at,kyc_level,"
        "beneficial_owner_known) VALUES "
        "(2004,'FL','C5',NULL,'WAGE_EMPLOYEE','1990-01-01','RU',true,'2020-01-01','FULL','YES')"
    )
    ok("inn_null_ok", "two NULL INN accepted (partial unique index)")

    expect_fail(
        "instrument_kind_value_unique",
        "INSERT INTO srb.instruments (instrument_id,kind,normalized_value,hash_value) VALUES "
        "(7002,'ACCOUNT_NUMBER','4081700000000000999',repeat('b',64))",
    )

    cur.execute(
        "INSERT INTO srb.account_instruments (account_instrument_id,account_id,instrument_id,"
        "valid_from,event_seq,is_current,source) VALUES "
        "(8001,5001,7001,'2020-01-01 00:00:00',1,true,'ONBOARDING')"
    )
    expect_fail(
        "account_instrument_current_unique",
        "INSERT INTO srb.account_instruments (account_instrument_id,account_id,instrument_id,"
        "valid_from,event_seq,is_current,source) VALUES "
        "(8002,5001,7001,'2020-02-01 00:00:00',2,true,'LINK')",
    )
    expect_fail(
        "account_instrument_valid_to",
        "INSERT INTO srb.account_instruments (account_instrument_id,account_id,instrument_id,"
        "valid_from,valid_to,event_seq,is_current,source) VALUES "
        "(8003,5001,7001,'2020-02-01 00:00:00','2020-01-01 00:00:00',2,false,'LINK')",
    )

    expect_fail(
        "payment_amount_positive",
        "INSERT INTO srb.payments (payment_id,bank_id,idempotency_key,direction,amount,currency_code,"
        "tx_type,transfer_method,channel,purpose_category,purpose_text,doc_no,created_at,status) VALUES "
        "(9001,1,repeat('c',64),'OUT',0,'643','P2P','SBP','SBP_APP','P2P_PERSONAL',"
        "'test purpose text','DOC-1','2024-01-02 10:00:00','NEW')",
    )
    expect_fail(
        "payment_purpose_short",
        "INSERT INTO srb.payments (payment_id,bank_id,idempotency_key,direction,amount,currency_code,"
        "tx_type,transfer_method,channel,purpose_category,purpose_text,doc_no,created_at,status) VALUES "
        "(9001,1,repeat('c',64),'OUT',100,'643','P2P','SBP','SBP_APP','P2P_PERSONAL',"
        "'short','DOC-1','2024-01-02 10:00:00','NEW')",
    )
    cur.execute(
        "INSERT INTO srb.payments (payment_id,bank_id,idempotency_key,direction,amount,currency_code,"
        "tx_type,transfer_method,channel,purpose_category,purpose_text,doc_no,created_at,status) VALUES "
        "(9001,1,repeat('c',64),'OUT',100,'643','P2P','SBP','SBP_APP','P2P_PERSONAL',"
        "'test purpose text','DOC-1','2024-01-02 10:00:00','NEW')"
    )
    expect_fail(
        "payment_docno_expression_unique",
        "INSERT INTO srb.payments (payment_id,bank_id,idempotency_key,direction,amount,currency_code,"
        "tx_type,transfer_method,channel,purpose_category,purpose_text,doc_no,created_at,status) VALUES "
        "(9002,1,repeat('d',64),'OUT',100,'643','P2P','SBP','SBP_APP','P2P_PERSONAL',"
        "'test purpose text','DOC-1','2024-01-02 11:00:00','NEW')",
    )

    expect_fail(
        "lce_seq_positive",
        "INSERT INTO srb.payment_lifecycle_events VALUES (9001,0,'NEW','ACCEPTED','2024-01-02 10:00:01','BANK_AUTO',NULL)",
    )

    cur.execute(
        "INSERT INTO srb.accounting_docs (doc_id,bank_id,doc_kind,doc_no,doc_date,currency_code,"
        "status,doc_basis,created_at) VALUES "
        "(11001,1,'PAYMENT_ORDER','D-1','2024-01-02','643','POSTED','basis','2024-01-02 10:00:00')"
    )
    cur.execute(
        "INSERT INTO srb.accounting_docs (doc_id,bank_id,doc_kind,doc_no,doc_date,currency_code,"
        "status,doc_basis,reversal_of_doc_id,created_at) VALUES "
        "(11002,1,'REVERSAL_DOCUMENT','D-2','2024-01-02','643','POSTED','rev',11001,'2024-01-02 10:01:00')"
    )
    expect_fail(
        "docs_reversal_unique",
        "INSERT INTO srb.accounting_docs (doc_id,bank_id,doc_kind,doc_no,doc_date,currency_code,"
        "status,doc_basis,reversal_of_doc_id,created_at) VALUES "
        "(11003,1,'REVERSAL_DOCUMENT','D-3','2024-01-02','643','POSTED','rev',11001,'2024-01-02 10:02:00')",
    )

    expect_fail(
        "posting_line_no",
        "INSERT INTO srb.postings (posting_id,doc_id,line_no,dc,amount,currency_code,gl_account_code,"
        "value_date,posted_at,posting_kind,bank_id) VALUES "
        "(12001,11001,0,'DEBIT',100,'643','40817','2024-01-02','2024-01-02 10:00:00','PAYMENT_AMOUNT',1)",
    )
    expect_fail(
        "posting_amount_positive",
        "INSERT INTO srb.postings (posting_id,doc_id,line_no,dc,amount,currency_code,gl_account_code,"
        "value_date,posted_at,posting_kind,bank_id) VALUES "
        "(12001,11001,1,'DEBIT',0,'643','40817','2024-01-02','2024-01-02 10:00:00','PAYMENT_AMOUNT',1)",
    )

    expect_fail(
        "statement_period_order",
        "INSERT INTO srb_export.statement_runs (request_id,account_id,period_start,period_end,requested_by,"
        "requested_at,generated_at,checksum,format,status,opening_balance,closing_balance) VALUES "
        "(13001,5001,'2024-06-01','2024-01-01','CLIENT_APP','2024-06-02','2024-06-02',repeat('e',64),'CSV','READY',0,0)",
    )
    expect_fail(
        "statement_period_len",
        "INSERT INTO srb_export.statement_runs (request_id,account_id,period_start,period_end,requested_by,"
        "requested_at,generated_at,checksum,format,status,opening_balance,closing_balance) VALUES "
        "(13001,5001,'2024-01-01','2025-01-01','CLIENT_APP','2024-06-02','2024-06-02',repeat('e',64),'CSV','READY',0,0)",
    )

    cur.execute(
        "INSERT INTO srb.postings (posting_id,doc_id,line_no,account_id,dc,amount,currency_code,"
        "gl_account_code,value_date,posted_at,posting_kind,bank_id) VALUES "
        "(12002,11001,2,5001,'CREDIT',100,'643','40817','2024-01-02','2024-01-02 10:00:00','PAYMENT_AMOUNT',1)"
    )
    cur.execute(
        "INSERT INTO srb_export.statement_runs (request_id,account_id,period_start,period_end,requested_by,"
        "requested_at,generated_at,checksum,format,status,opening_balance,closing_balance) VALUES "
        "(13002,5001,'2024-01-01','2024-12-31','CLIENT_APP','2024-06-02','2024-06-02',repeat('e',64),'CSV','READY',0,100)"
    )
    expect_fail(
        "statement_row_both_sides",
        "INSERT INTO srb_export.statement_rows (request_id,line_no,source_posting_id,posted_at,value_date,"
        "doc_no,doc_kind,debit,credit,balance_after) VALUES "
        "(13002,1,12002,'2024-01-02 10:00:00','2024-01-02','D-1','PAYMENT_ORDER',100,100,200)",
    )

    cur.execute(
        "INSERT INTO srb_meta.generation_runs VALUES "
        "(1,42,'2.1.2','mixed','full','2024-01-01 00:00:00',"
        "'2024-01-01','2025-12-31','{}'::jsonb,repeat('f',64),NULL)"
    )
    ok("generation_runs_valid", "valid run row accepted")
    expect_fail(
        "chunk_status_enum",
        "INSERT INTO srb_meta.generation_run_chunks (run_id,chunk_day,rows_written,status) VALUES "
        "(1,'2024-01-01',0,'INVALID')",
    )

    # --- summary -------------------------------------------------------------
    print(f"\n=== DDL/constraint tests: {len(PASS)} PASS, {len(FAIL)} FAIL ===")
    for name, detail in FAIL:
        print(f"  FAIL  {name}: {detail}")
    for name, detail in PASS:
        print(f"  pass  {name}: {detail}")
    conn.close()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
