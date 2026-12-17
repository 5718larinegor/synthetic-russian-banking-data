-- For a new PostgreSQL 16 database. Do not mix with generator DDL.
CREATE SCHEMA srb_public;

CREATE TYPE srb_public.account_instrument_source AS ENUM ('ONBOARDING', 'PHONE_CHANGE', 'CARD_REISSUE', 'LINK');
CREATE TYPE srb_public.account_kind AS ENUM ('CURRENT', 'SETTLEMENT', 'SAVINGS', 'DEPOSIT', 'TRANSIT', 'SPECIAL');
CREATE TYPE srb_public.account_status AS ENUM ('ACTIVE', 'BLOCKED', 'FROZEN', 'CLOSED');
CREATE TYPE srb_public.beneficial_owner_known AS ENUM ('YES', 'NO', 'UNKNOWN');
CREATE TYPE srb_public.channel AS ENUM ('SBP_APP', 'APP_MOBILE', 'WEB', 'BRANCH', 'ATM', 'POS_TERMINAL', 'ACQUIRING_DAY', 'RECONCILIATION', 'API');
CREATE TYPE srb_public.chunk_status AS ENUM ('PENDING', 'RUNNING', 'COMMITTED', 'FAILED');
CREATE TYPE srb_public.client_type AS ENUM ('FL', 'IP', 'UL');
CREATE TYPE srb_public.currency_rule AS ENUM ('ANY', 'RUB_ONLY');
CREATE TYPE srb_public.dc AS ENUM ('DEBIT', 'CREDIT');
CREATE TYPE srb_public.doc_kind AS ENUM ('PAYMENT_ORDER', 'MEMORIAL_ORDER', 'COLLECTION_ORDER', 'PAYMENT_DEMAND', 'ACQUIRING_BATCH', 'REVERSAL_DOCUMENT', 'REFUND_DOCUMENT', 'TECHNICAL_DOCUMENT');
CREATE TYPE srb_public.doc_role AS ENUM ('PAYMENT_AMOUNT', 'FEE', 'ACQUIRING_SETTLEMENT', 'REVERSAL_PAIR', 'REFUND_SOURCE');
CREATE TYPE srb_public.doc_status AS ENUM ('POSTED', 'REVERSED', 'TECH');
CREATE TYPE srb_public.gl_type AS ENUM ('CLIENT_FUNDS', 'NOSTRO', 'CASH', 'INCOME', 'EXPENSE', 'ACCRUAL', 'CLEARING');
CREATE TYPE srb_public.instrument_kind AS ENUM ('CARD', 'PHONE', 'ACCOUNT_NUMBER', 'MERCHANT_NAME');
CREATE TYPE srb_public.kyc_level AS ENUM ('NONE', 'SIMPLIFIED', 'FULL');
CREATE TYPE srb_public.lifecycle_actor AS ENUM ('CLIENT_APP', 'BRANCH', 'BANK_AUTO', 'RECONCILIATION');
CREATE TYPE srb_public.occupation_category AS ENUM ('WAGE_EMPLOYEE', 'PENSIONER', 'SELF_EMPLOYED', 'STUDENT', 'INTENSIVE_P2P', 'GIFT_COLLECTION', 'LARGE_RARE_EVENT', 'IP_TRADE', 'IP_SERVICES', 'UL_TRADE', 'UL_SERVICES', 'UL_PRODUCTION', 'UL_PAYROLL', 'MANY_COUNTERPARTIES_ORG');
CREATE TYPE srb_public.opening_balance_source AS ENUM ('SEED');
CREATE TYPE srb_public.payment_direction AS ENUM ('OUT', 'IN', 'INT');
CREATE TYPE srb_public.payment_scenario AS ENUM ('OWN_ACCOUNT_TRANSFER', 'INTRABANK_TRANSFER', 'INTERBANK_TRANSFER');
CREATE TYPE srb_public.payment_status AS ENUM ('NEW', 'ACCEPTED', 'SUSPENDED', 'DECLINED', 'POSTED', 'REVERSED', 'PARTIALLY_REFUNDED', 'REFUNDED');
CREATE TYPE srb_public.posting_kind AS ENUM ('PAYMENT_AMOUNT', 'FEE', 'ACQUIRING_SETTLEMENT', 'ACQUIRING_FEE', 'INTEREST', 'BANK_FEE', 'TAX_WITHHOLDING', 'REVERSAL_PAIR', 'REVERSAL_FEE', 'OTHER_TECH');
CREATE TYPE srb_public.purpose_category AS ENUM ('P2P_PERSONAL', 'OWN_TRANSFER', 'SALARY', 'ADVANCE', 'PENSION', 'GOODS', 'SERVICES', 'UTILITIES', 'SUBSCRIPTION', 'RENT', 'TAX_FZL', 'TAX_BUSINESS', 'FINE', 'CHARITY_DONATION', 'CASH', 'ACQUIRING', 'FX', 'REFUND', 'FEE', 'INTEREST', 'OTHER');
CREATE TYPE srb_public.statement_format AS ENUM ('CSV', 'PDF', '1C_EXPORT');
CREATE TYPE srb_public.statement_requested_by AS ENUM ('CLIENT_APP', 'COMPLIANCE', 'API');
CREATE TYPE srb_public.statement_status AS ENUM ('READY', 'PARTIAL');
CREATE TYPE srb_public.transfer_method AS ENUM ('SBP', 'CARD_TO_CARD', 'INTERNAL', 'REKVIZITY', 'ACQUIRING', 'CASH', 'SWIFT');
CREATE TYPE srb_public.tx_type AS ENUM ('P2P', 'POS', 'CASH_OUT', 'CASH_IN', 'PAYMENT', 'BUDGET', 'FOREIGN');

CREATE TABLE srb_public.account_daily_state (
    account_id bigint NOT NULL,
    date date NOT NULL,
    opening numeric(18,2) NOT NULL,
    credits numeric(18,2) NOT NULL,
    debits numeric(18,2) NOT NULL,
    closing numeric(18,2) NOT NULL,
    min_day numeric(18,2) NOT NULL,
    max_day numeric(18,2) NOT NULL
);

CREATE TABLE srb_public.account_instruments (
    account_instrument_id bigint NOT NULL,
    account_id bigint NOT NULL,
    instrument_id bigint NOT NULL,
    valid_from timestamp without time zone NOT NULL,
    valid_to timestamp without time zone,
    event_seq integer NOT NULL,
    is_current boolean NOT NULL,
    source srb_public.account_instrument_source NOT NULL
);

CREATE TABLE srb_public.account_opening_balances (
    account_id bigint NOT NULL,
    as_of_date date NOT NULL,
    balance numeric(18,2) NOT NULL,
    source srb_public.opening_balance_source NOT NULL,
    generation_run_id bigint NOT NULL
);

CREATE TABLE srb_public.accounting_doc_payments (
    payment_id bigint NOT NULL,
    doc_id bigint NOT NULL,
    doc_role srb_public.doc_role NOT NULL,
    amount numeric(18,2) NOT NULL
);

CREATE TABLE srb_public.accounting_docs (
    doc_id bigint NOT NULL,
    bank_id bigint NOT NULL,
    doc_kind srb_public.doc_kind NOT NULL,
    doc_no character varying(24) NOT NULL,
    doc_date date NOT NULL,
    currency_code character(3) NOT NULL,
    status srb_public.doc_status NOT NULL,
    doc_basis text NOT NULL,
    reversal_of_doc_id bigint,
    batch_id bigint,
    created_at timestamp without time zone NOT NULL
);

CREATE TABLE srb_public.accounts (
    account_id bigint NOT NULL,
    client_id bigint NOT NULL,
    bank_id bigint NOT NULL,
    account_kind srb_public.account_kind NOT NULL,
    gl_account_id character(5) NOT NULL,
    currency_code character(3) NOT NULL,
    open_date date NOT NULL,
    close_date date,
    status srb_public.account_status NOT NULL,
    status_reason character varying(160),
    status_date date NOT NULL,
    overdraft_allowed boolean NOT NULL,
    overdraft_limit numeric(18,2) NOT NULL,
    daily_turnover_limit numeric(18,2)
);

CREATE TABLE srb_public.banks (
    bank_id bigint NOT NULL,
    name text NOT NULL,
    country character(2) NOT NULL
);

CREATE TABLE srb_public.calendar (
    date date NOT NULL,
    is_working boolean NOT NULL,
    day_of_week smallint NOT NULL,
    holiday_name character varying(80)
);

CREATE TABLE srb_public.chart_of_accounts (
    gl_account_code character(5) NOT NULL,
    name text NOT NULL,
    gl_type srb_public.gl_type NOT NULL,
    currency_rule srb_public.currency_rule NOT NULL
);

CREATE TABLE srb_public.clients (
    client_id bigint NOT NULL,
    client_type srb_public.client_type NOT NULL,
    occupation_category srb_public.occupation_category NOT NULL,
    birth_or_reg_date date NOT NULL,
    country character(2) NOT NULL,
    residence boolean NOT NULL,
    relationship_started_at date NOT NULL,
    kyc_level srb_public.kyc_level NOT NULL,
    kyc_updated_at date,
    beneficial_owner_known srb_public.beneficial_owner_known NOT NULL,
    pep boolean,
    sanctions_match boolean,
    sanctions_match_date date
);

CREATE TABLE srb_public.currencies (
    currency_code character(3) NOT NULL,
    name character varying(32) NOT NULL,
    symbol character varying(8) NOT NULL,
    decimals smallint NOT NULL
);

CREATE TABLE srb_public.external_counterparties (
    ec_id bigint NOT NULL,
    instrument_id bigint,
    bank_id bigint,
    country character(2) NOT NULL,
    first_seen_at timestamp without time zone,
    last_seen_at timestamp without time zone,
    tx_count bigint NOT NULL,
    volume numeric(18,2) NOT NULL
);

CREATE TABLE srb_public.generation_run_chunks (
    run_id bigint NOT NULL,
    chunk_day date NOT NULL,
    rows_written bigint NOT NULL,
    checksum character(64),
    status srb_public.chunk_status NOT NULL
);

CREATE TABLE srb_public.generation_runs (
    run_id bigint NOT NULL,
    seed bigint NOT NULL,
    schema_version character varying(24) NOT NULL,
    bank_preset character varying(24) NOT NULL,
    scale_preset character varying(24) NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    params_json jsonb NOT NULL,
    checksum_input character(64) NOT NULL,
    checksum_output character(64)
);

CREATE TABLE srb_public.instruments (
    instrument_id bigint NOT NULL,
    kind srb_public.instrument_kind NOT NULL,
    hash_value character(64) NOT NULL
);

CREATE TABLE srb_public.monthly_statements_summary (
    account_id bigint NOT NULL,
    month date NOT NULL,
    credits numeric(18,2) NOT NULL,
    debits numeric(18,2) NOT NULL,
    closing_balance numeric(18,2) NOT NULL
);

CREATE TABLE srb_public.payment_lifecycle_events (
    payment_id bigint NOT NULL,
    seq integer NOT NULL,
    from_status srb_public.payment_status NOT NULL,
    to_status srb_public.payment_status NOT NULL,
    event_at timestamp without time zone NOT NULL,
    actor srb_public.lifecycle_actor NOT NULL,
    reason character varying(160)
);

CREATE TABLE srb_public.payments (
    payment_id bigint NOT NULL,
    bank_id bigint NOT NULL,
    idempotency_key character(64) NOT NULL,
    direction srb_public.payment_direction NOT NULL,
    sender_account_id bigint,
    receiver_account_id bigint,
    sender_ec_id bigint,
    receiver_ec_id bigint,
    receiver_instrument_id bigint,
    amount numeric(18,2) NOT NULL,
    currency_code character(3) NOT NULL,
    receiver_amount numeric(18,2),
    receiver_currency_code character(3),
    fx_rate numeric(18,8),
    tx_type srb_public.tx_type NOT NULL,
    transfer_method srb_public.transfer_method NOT NULL,
    channel srb_public.channel NOT NULL,
    payment_scenario srb_public.payment_scenario,
    purpose_category srb_public.purpose_category NOT NULL,
    nds_flag boolean,
    cash_in_source character varying(32),
    vo_code character(4),
    doc_no character varying(24) NOT NULL,
    created_at timestamp without time zone NOT NULL,
    posted_at timestamp without time zone,
    value_date date,
    batch_id bigint,
    related_payment_id bigint,
    session_id bigint,
    status srb_public.payment_status NOT NULL
);

CREATE TABLE srb_public.postings (
    posting_id bigint NOT NULL,
    doc_id bigint NOT NULL,
    line_no integer NOT NULL,
    account_id bigint,
    dc srb_public.dc NOT NULL,
    amount numeric(18,2) NOT NULL,
    currency_code character(3) NOT NULL,
    gl_account_code character(5) NOT NULL,
    value_date date NOT NULL,
    posted_at timestamp without time zone NOT NULL,
    posting_kind srb_public.posting_kind NOT NULL,
    reversal_of_posting_id bigint,
    linked_doc_id bigint,
    bank_id bigint NOT NULL
);

CREATE TABLE srb_public.requisite_registry (
    registry_id bigint NOT NULL,
    kind srb_public.instrument_kind NOT NULL,
    hash_value character(64) NOT NULL,
    account_count bigint NOT NULL,
    distinct_client_count bigint NOT NULL,
    first_seen_at timestamp without time zone,
    last_seen_at timestamp without time zone
);

CREATE TABLE srb_public.sessions (
    session_id bigint NOT NULL,
    client_id bigint NOT NULL,
    login_at timestamp without time zone NOT NULL
);

CREATE TABLE srb_public.statement_rows (
    request_id bigint NOT NULL,
    line_no integer NOT NULL,
    source_posting_id bigint NOT NULL,
    posted_at timestamp without time zone NOT NULL,
    value_date date NOT NULL,
    doc_no character varying(24) NOT NULL,
    doc_kind srb_public.doc_kind NOT NULL,
    debit numeric(18,2) NOT NULL,
    credit numeric(18,2) NOT NULL,
    balance_after numeric(18,2) NOT NULL,
    counterparty_instrument_hash character(64),
    purpose_category srb_public.purpose_category,
    nds_flag boolean
);

CREATE TABLE srb_public.statement_runs (
    request_id bigint NOT NULL,
    account_id bigint NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    requested_by srb_public.statement_requested_by NOT NULL,
    requested_at timestamp without time zone NOT NULL,
    generated_at timestamp without time zone NOT NULL,
    row_count bigint NOT NULL,
    checksum character(64) NOT NULL,
    format srb_public.statement_format NOT NULL,
    status srb_public.statement_status NOT NULL,
    opening_balance numeric(18,2) NOT NULL,
    closing_balance numeric(18,2) NOT NULL
);
