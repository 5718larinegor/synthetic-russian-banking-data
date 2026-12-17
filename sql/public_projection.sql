-- ============================================================================
-- Public projection (spec/10, spec/12): allowlist views for release.
-- Excludes raw requisites and personal identifiers that cannot be verified safe:
--   normalized_value (cards/phones/account numbers), ip_address, device_hash,
--   user_agent, INN/KPP, BIC, account_number, bank_account, cash_out_terminal_bic.
-- Hash values and synthetic text are kept (with the caveat that a hash over a
-- small value space is NOT anonymization — see spec/10).
-- ============================================================================

BEGIN;
CREATE SCHEMA srb_public;

CREATE VIEW srb_public.banks AS
    SELECT bank_id, name, country FROM srb.banks;

CREATE VIEW srb_public.currencies AS
    SELECT currency_code, name, symbol, decimals FROM srb.currencies;

CREATE VIEW srb_public.calendar AS
    SELECT date, is_working, day_of_week, holiday_name FROM srb.calendar;

CREATE VIEW srb_public.chart_of_accounts AS
    SELECT gl_account_code, name, gl_type, currency_rule FROM srb.chart_of_accounts;

CREATE VIEW srb_public.clients AS
    SELECT client_id, client_type, occupation_category, birth_or_reg_date, country,
           residence, relationship_started_at, kyc_level, kyc_updated_at,
           beneficial_owner_known, pep, sanctions_match, sanctions_match_date
    FROM srb.clients;

CREATE VIEW srb_public.accounts AS
    SELECT account_id, client_id, bank_id, account_kind, gl_account_id, currency_code,
           open_date, close_date, status, status_reason, status_date,
           overdraft_allowed, overdraft_limit, daily_turnover_limit
    FROM srb.accounts;

CREATE VIEW srb_public.instruments AS
    SELECT instrument_id, kind, hash_value FROM srb.instruments;

CREATE VIEW srb_public.account_instruments AS
    SELECT account_instrument_id, account_id, instrument_id, valid_from, valid_to,
           event_seq, is_current, source FROM srb.account_instruments;

CREATE VIEW srb_public.external_counterparties AS
    SELECT ec_id, instrument_id, bank_id, country, first_seen_at, last_seen_at,
           tx_count, volume FROM srb.external_counterparties;

CREATE VIEW srb_public.sessions AS
    SELECT session_id, client_id, login_at FROM srb.sessions;

CREATE VIEW srb_public.payments AS
    SELECT payment_id, bank_id, idempotency_key, direction, sender_account_id,
           receiver_account_id, sender_ec_id, receiver_ec_id, receiver_instrument_id,
           amount, currency_code, receiver_amount, receiver_currency_code, fx_rate,
           tx_type, transfer_method, channel, payment_scenario, purpose_category,
           nds_flag, cash_in_source, vo_code, doc_no, created_at, posted_at, value_date,
           batch_id, related_payment_id, session_id, status
    FROM srb.payments;

CREATE VIEW srb_public.payment_lifecycle_events AS
    SELECT payment_id,seq,from_status,to_status,event_at,actor,reason FROM srb.payment_lifecycle_events;

CREATE VIEW srb_public.accounting_docs AS
    SELECT doc_id, bank_id, doc_kind, doc_no, doc_date, currency_code, status,
           doc_basis, reversal_of_doc_id, batch_id, created_at
    FROM srb.accounting_docs;

CREATE VIEW srb_public.accounting_doc_payments AS
    SELECT payment_id,doc_id,doc_role,amount FROM srb.accounting_doc_payments;

CREATE VIEW srb_public.postings AS
    SELECT posting_id, doc_id, line_no, account_id, dc, amount, currency_code,
           gl_account_code, value_date, posted_at, posting_kind,
           reversal_of_posting_id, linked_doc_id, bank_id
    FROM srb.postings;

CREATE VIEW srb_public.account_opening_balances AS
    SELECT account_id, as_of_date, balance, source, generation_run_id
    FROM srb.account_opening_balances;

CREATE VIEW srb_public.account_daily_state AS
    SELECT account_id,date,opening,credits,debits,closing,min_day,max_day FROM srb.account_daily_state;

CREATE VIEW srb_public.monthly_statements_summary AS
    SELECT account_id,month,credits,debits,closing_balance FROM srb.monthly_statements_summary;

CREATE VIEW srb_public.requisite_registry AS
    SELECT registry_id, kind, hash_value, account_count, distinct_client_count,
           first_seen_at, last_seen_at FROM srb.requisite_registry;

CREATE VIEW srb_public.statement_runs AS
    SELECT request_id,account_id,period_start,period_end,requested_by,requested_at,generated_at,row_count,checksum,format,status,opening_balance,closing_balance FROM srb_export.statement_runs;

CREATE VIEW srb_public.statement_rows AS
    SELECT request_id, line_no, source_posting_id, posted_at, value_date, doc_no,
           doc_kind, debit, credit, balance_after, counterparty_instrument_hash,
           purpose_category, nds_flag FROM srb_export.statement_rows;

CREATE VIEW srb_public.generation_runs AS
    SELECT run_id, seed, schema_version, bank_preset, scale_preset, generated_at,
           period_start, period_end, params_json, checksum_input, checksum_output
    FROM srb_meta.generation_runs;

CREATE VIEW srb_public.generation_run_chunks AS
    SELECT run_id,chunk_day,rows_written,checksum,status FROM srb_meta.generation_run_chunks;

COMMIT;
