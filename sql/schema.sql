-- ============================================================================
-- Synthetic Russian Banking Data v2.1.2 — canonical schema (PostgreSQL 16)
-- Source of truth: spec/04_data_dictionary.md, spec/03_logical_data_model.md
-- Apply once to an empty dedicated database. Existing schemas stop the transaction.
-- Apply with:  psql -v ON_ERROR_STOP=1 -f sql/schema.sql
-- ============================================================================

BEGIN;

-- ---------------------------------------------------------------------------
-- Schemas
-- ---------------------------------------------------------------------------

CREATE SCHEMA srb;
CREATE SCHEMA srb_export;
CREATE SCHEMA srb_meta;

-- ---------------------------------------------------------------------------
-- Enum types (canonical value sets from spec/04 and spec/06)
-- ---------------------------------------------------------------------------
CREATE TYPE srb.client_type               AS ENUM ('FL','IP','UL');
CREATE TYPE srb.occupation_category       AS ENUM ('WAGE_EMPLOYEE','PENSIONER','SELF_EMPLOYED','STUDENT','INTENSIVE_P2P','GIFT_COLLECTION','LARGE_RARE_EVENT','IP_TRADE','IP_SERVICES','UL_TRADE','UL_SERVICES','UL_PRODUCTION','UL_PAYROLL','MANY_COUNTERPARTIES_ORG');
CREATE TYPE srb.kyc_level                 AS ENUM ('NONE','SIMPLIFIED','FULL');
CREATE TYPE srb.beneficial_owner_known    AS ENUM ('YES','NO','UNKNOWN');
CREATE TYPE srb.account_kind              AS ENUM ('CURRENT','SETTLEMENT','SAVINGS','DEPOSIT','TRANSIT','SPECIAL');
CREATE TYPE srb.account_status            AS ENUM ('ACTIVE','BLOCKED','FROZEN','CLOSED');
CREATE TYPE srb.instrument_kind           AS ENUM ('CARD','PHONE','ACCOUNT_NUMBER','MERCHANT_NAME');
CREATE TYPE srb.account_instrument_source AS ENUM ('ONBOARDING','PHONE_CHANGE','CARD_REISSUE','LINK');
CREATE TYPE srb.gl_type                   AS ENUM ('CLIENT_FUNDS','NOSTRO','CASH','INCOME','EXPENSE','ACCRUAL','CLEARING');
CREATE TYPE srb.currency_rule             AS ENUM ('ANY','RUB_ONLY');
CREATE TYPE srb.payment_direction         AS ENUM ('OUT','IN','INT');
CREATE TYPE srb.tx_type                   AS ENUM ('P2P','POS','CASH_OUT','CASH_IN','PAYMENT','BUDGET','FOREIGN');
CREATE TYPE srb.transfer_method           AS ENUM ('SBP','CARD_TO_CARD','INTERNAL','REKVIZITY','ACQUIRING','CASH','SWIFT');
CREATE TYPE srb.channel                   AS ENUM ('SBP_APP','APP_MOBILE','WEB','BRANCH','ATM','POS_TERMINAL','ACQUIRING_DAY','RECONCILIATION','API');
CREATE TYPE srb.payment_scenario          AS ENUM ('OWN_ACCOUNT_TRANSFER','INTRABANK_TRANSFER','INTERBANK_TRANSFER');
CREATE TYPE srb.purpose_category          AS ENUM ('P2P_PERSONAL','OWN_TRANSFER','SALARY','ADVANCE','PENSION','GOODS','SERVICES','UTILITIES','SUBSCRIPTION','RENT','TAX_FZL','TAX_BUSINESS','FINE','CHARITY_DONATION','CASH','ACQUIRING','FX','REFUND','FEE','INTEREST','OTHER');
CREATE TYPE srb.payment_status            AS ENUM ('NEW','ACCEPTED','SUSPENDED','DECLINED','POSTED','REVERSED','PARTIALLY_REFUNDED','REFUNDED');
CREATE TYPE srb.lifecycle_actor           AS ENUM ('CLIENT_APP','BRANCH','BANK_AUTO','RECONCILIATION');
CREATE TYPE srb.doc_kind                  AS ENUM ('PAYMENT_ORDER','MEMORIAL_ORDER','COLLECTION_ORDER','PAYMENT_DEMAND','ACQUIRING_BATCH','REVERSAL_DOCUMENT','REFUND_DOCUMENT','TECHNICAL_DOCUMENT');
CREATE TYPE srb.doc_status                AS ENUM ('POSTED','REVERSED','TECH');
CREATE TYPE srb.doc_role                  AS ENUM ('PAYMENT_AMOUNT','FEE','ACQUIRING_SETTLEMENT','REVERSAL_PAIR','REFUND_SOURCE');
CREATE TYPE srb.dc                        AS ENUM ('DEBIT','CREDIT');
CREATE TYPE srb.posting_kind              AS ENUM ('PAYMENT_AMOUNT','FEE','ACQUIRING_SETTLEMENT','ACQUIRING_FEE','INTEREST','BANK_FEE','TAX_WITHHOLDING','REVERSAL_PAIR','REVERSAL_FEE','OTHER_TECH');
CREATE TYPE srb.opening_balance_source    AS ENUM ('SEED');
CREATE TYPE srb.statement_requested_by    AS ENUM ('CLIENT_APP','COMPLIANCE','API');
CREATE TYPE srb.statement_format          AS ENUM ('CSV','PDF','1C_EXPORT');
CREATE TYPE srb.statement_status          AS ENUM ('READY','PARTIAL');
CREATE TYPE srb.chunk_status              AS ENUM ('PENDING','RUNNING','COMMITTED','FAILED');

-- ---------------------------------------------------------------------------
-- Reference tables (srb)
-- ---------------------------------------------------------------------------
CREATE TABLE srb.banks (
    bank_id              bigint        NOT NULL CONSTRAINT banks_pk PRIMARY KEY
                         CONSTRAINT banks_bank_id_positive CHECK (bank_id > 0),
    name                 text          NOT NULL,
    bic                  char(9),
    correspondent_account char(20),
    country              char(2)       NOT NULL
);
COMMENT ON TABLE srb.banks IS '1 own bank (bank_id=1) + 120 external banks; bic is an attribute, not an FK';

CREATE TABLE srb.currencies (
    currency_code        char(3)       NOT NULL CONSTRAINT currencies_pk PRIMARY KEY
                         CONSTRAINT currencies_code_set CHECK (currency_code IN ('643','840','978')),
    name                 varchar(32)   NOT NULL,
    symbol               varchar(8)    NOT NULL,
    decimals             smallint      NOT NULL DEFAULT 2
                         CONSTRAINT currencies_decimals CHECK (decimals = 2)
);
COMMENT ON TABLE srb.currencies IS '643 RUB / 840 USD / 978 EUR';

CREATE TABLE srb.calendar (
    date                 date          NOT NULL CONSTRAINT calendar_pk PRIMARY KEY,
    is_working           boolean       NOT NULL,
    day_of_week          smallint      NOT NULL CONSTRAINT calendar_dow CHECK (day_of_week BETWEEN 1 AND 7),
    holiday_name         varchar(80)
);
COMMENT ON TABLE srb.calendar IS 'working-day calendar over the modeled period';

CREATE TABLE srb.chart_of_accounts (
    gl_account_code      char(5)       NOT NULL CONSTRAINT chart_pk PRIMARY KEY,
    name                 text          NOT NULL,
    gl_type              srb.gl_type   NOT NULL,
    currency_rule        srb.currency_rule NOT NULL
);
COMMENT ON TABLE srb.chart_of_accounts IS 'minimal model chart, 10 codes; not a normative plan of accounts';

-- ---------------------------------------------------------------------------
-- Participants (srb)
-- ---------------------------------------------------------------------------
CREATE TABLE srb.clients (
    client_id            bigint        NOT NULL CONSTRAINT clients_pk PRIMARY KEY
                         CONSTRAINT clients_id_positive CHECK (client_id > 0),
    client_type          srb.client_type NOT NULL,
    full_name            varchar(160)  NOT NULL,
    inn                  varchar(12),
    kpp                  char(9),
    okved                varchar(12),
    occupation_category  srb.occupation_category NOT NULL,
    birth_or_reg_date    date          NOT NULL,
    country              char(2)       NOT NULL,
    residence            boolean       NOT NULL,
    relationship_started_at date        NOT NULL,
    kyc_level            srb.kyc_level NOT NULL,
    kyc_updated_at       date,
    beneficial_owner_known srb.beneficial_owner_known NOT NULL,
    pep                  boolean,
    sanctions_match      boolean,
    sanctions_match_date date
);
COMMENT ON TABLE srb.clients IS '1 client -> N accounts; INN unique when present';
CREATE UNIQUE INDEX uq_clients_inn ON srb.clients (inn) WHERE inn IS NOT NULL;

CREATE TABLE srb.accounts (
    account_id           bigint        NOT NULL CONSTRAINT accounts_pk PRIMARY KEY
                         CONSTRAINT accounts_id_positive CHECK (account_id > 0),
    client_id            bigint        NOT NULL REFERENCES srb.clients (client_id),
    bank_id              bigint        NOT NULL REFERENCES srb.banks (bank_id)
                         CONSTRAINT accounts_own_bank CHECK (bank_id = 1),
    account_number       char(20)      NOT NULL CONSTRAINT accounts_number_unique UNIQUE,
    account_kind         srb.account_kind NOT NULL,
    gl_account_id        char(5)       NOT NULL REFERENCES srb.chart_of_accounts (gl_account_code),
    currency_code        char(3)       NOT NULL REFERENCES srb.currencies (currency_code),
    open_date            date          NOT NULL,
    close_date           date,
    status               srb.account_status NOT NULL,
    status_reason        varchar(160),
    status_date          date          NOT NULL,
    overdraft_allowed    boolean       NOT NULL DEFAULT false,
    overdraft_limit      numeric(18,2) NOT NULL DEFAULT 0
                         CONSTRAINT accounts_overdraft_limit CHECK (overdraft_limit >= 0),
    daily_turnover_limit numeric(18,2) CONSTRAINT accounts_turnover_limit CHECK (daily_turnover_limit IS NULL OR daily_turnover_limit >= 0),
    CONSTRAINT accounts_close_date CHECK (close_date IS NULL OR close_date >= open_date)
);
COMMENT ON TABLE srb.accounts IS 'account_kind -> model GL mapping: 40817/40702/40820/42301/40911';
CREATE INDEX ix_accounts_client ON srb.accounts (client_id);

CREATE TABLE srb.instruments (
    instrument_id        bigint        NOT NULL CONSTRAINT instruments_pk PRIMARY KEY
                         CONSTRAINT instruments_id_positive CHECK (instrument_id > 0),
    kind                 srb.instrument_kind NOT NULL,
    normalized_value     varchar(32)   NOT NULL,
    hash_value           char(64)      NOT NULL,
    CONSTRAINT instruments_kind_value_unique UNIQUE (kind, normalized_value)
);
COMMENT ON TABLE srb.instruments IS 'registry of requisites; identity by (kind, normalized_value)';
CREATE INDEX ix_instruments_hash ON srb.instruments (hash_value);

CREATE TABLE srb.account_instruments (
    account_instrument_id bigint       NOT NULL CONSTRAINT account_instruments_pk PRIMARY KEY
                         CONSTRAINT account_instruments_id_positive CHECK (account_instrument_id > 0),
    account_id           bigint        NOT NULL REFERENCES srb.accounts (account_id),
    instrument_id        bigint        NOT NULL REFERENCES srb.instruments (instrument_id),
    valid_from           timestamp     NOT NULL,
    valid_to             timestamp,
    event_seq            integer       NOT NULL CONSTRAINT account_instruments_event_seq CHECK (event_seq >= 1),
    is_current           boolean       NOT NULL,
    source               srb.account_instrument_source NOT NULL,
    CONSTRAINT account_instruments_interval CHECK (valid_to IS NULL OR valid_to > valid_from),
    CONSTRAINT account_instruments_unique_link UNIQUE (account_id, instrument_id, valid_from)
);
COMMENT ON TABLE srb.account_instruments IS 'M:N account<->instrument with validity history; current iff valid_to NULL';
CREATE UNIQUE INDEX uq_account_instruments_current ON srb.account_instruments (account_id, instrument_id) WHERE is_current;
CREATE INDEX ix_account_instruments_instr ON srb.account_instruments (instrument_id, valid_from);
CREATE INDEX ix_account_instruments_acc ON srb.account_instruments (account_id, valid_from);

CREATE TABLE srb.external_counterparties (
    ec_id                bigint        NOT NULL CONSTRAINT ec_pk PRIMARY KEY
                         CONSTRAINT ec_id_positive CHECK (ec_id > 0),
    instrument_id        bigint        REFERENCES srb.instruments (instrument_id),
    inn                  varchar(12),
    kpp                  char(9),
    bank_bic             char(9),
    bank_account         char(20),
    bank_id              bigint        REFERENCES srb.banks (bank_id),
    country              char(2)       NOT NULL,
    first_seen_at        timestamp,
    last_seen_at         timestamp,
    tx_count             bigint        NOT NULL DEFAULT 0 CONSTRAINT ec_tx_count CHECK (tx_count >= 0),
    volume               numeric(18,2) NOT NULL DEFAULT 0 CONSTRAINT ec_volume CHECK (volume >= 0)
);
COMMENT ON TABLE srb.external_counterparties IS 'external and technical counterparties; nullable bank_id/instrument_id';

CREATE TABLE srb.sessions (
    session_id           bigint        NOT NULL CONSTRAINT sessions_pk PRIMARY KEY
                         CONSTRAINT sessions_id_positive CHECK (session_id > 0),
    client_id            bigint        NOT NULL REFERENCES srb.clients (client_id),
    ip_address           inet,
    device_hash          char(64),
    user_agent           varchar(200),
    login_at             timestamp     NOT NULL
);
COMMENT ON TABLE srb.sessions IS 'client sessions; public projection keeps session_id/client_id/login_at only';

-- ---------------------------------------------------------------------------
-- Metadata (srb_meta) — created before account_opening_balances FK
-- ---------------------------------------------------------------------------
CREATE TABLE srb_meta.generation_runs (
    run_id               bigint        NOT NULL CONSTRAINT generation_runs_pk PRIMARY KEY
                         CONSTRAINT generation_runs_id_positive CHECK (run_id > 0),
    seed                 bigint        NOT NULL,
    schema_version       varchar(24)   NOT NULL,
    bank_preset          varchar(24)   NOT NULL,
    scale_preset         varchar(24)   NOT NULL,
    generated_at         timestamp     NOT NULL,
    period_start         date          NOT NULL,
    period_end           date          NOT NULL,
    params_json          jsonb         NOT NULL,
    checksum_input       char(64)      NOT NULL,
    checksum_output      char(64)
);
COMMENT ON TABLE srb_meta.generation_runs IS 'one params/seed -> one run';

CREATE TABLE srb_meta.generation_run_chunks (
    run_id               bigint        NOT NULL REFERENCES srb_meta.generation_runs (run_id),
    chunk_day            date          NOT NULL,
    rows_written         bigint        NOT NULL DEFAULT 0 CONSTRAINT chunks_rows CHECK (rows_written >= 0),
    checksum             char(64),
    status               srb.chunk_status NOT NULL,
    CONSTRAINT generation_run_chunks_pk PRIMARY KEY (run_id, chunk_day)
);
COMMENT ON TABLE srb_meta.generation_run_chunks IS 'idempotent per-day chunk state';

-- ---------------------------------------------------------------------------
-- Payment contract (srb)
-- ---------------------------------------------------------------------------
CREATE TABLE srb.payments (
    payment_id           bigint        NOT NULL CONSTRAINT payments_pk PRIMARY KEY
                         CONSTRAINT payments_id_positive CHECK (payment_id > 0),
    bank_id              bigint        NOT NULL REFERENCES srb.banks (bank_id)
                         CONSTRAINT payments_own_bank CHECK (bank_id = 1),
    idempotency_key      char(64)      NOT NULL CONSTRAINT payments_idem_unique UNIQUE,
    direction            srb.payment_direction NOT NULL,
    sender_account_id    bigint        REFERENCES srb.accounts (account_id),
    receiver_account_id  bigint        REFERENCES srb.accounts (account_id),
    sender_ec_id         bigint        REFERENCES srb.external_counterparties (ec_id),
    receiver_ec_id       bigint        REFERENCES srb.external_counterparties (ec_id),
    receiver_instrument_id bigint      REFERENCES srb.instruments (instrument_id),
    amount               numeric(18,2) NOT NULL CONSTRAINT payments_amount CHECK (amount > 0),
    currency_code        char(3)       NOT NULL REFERENCES srb.currencies (currency_code),
    receiver_amount      numeric(18,2) CONSTRAINT payments_receiver_amount CHECK (receiver_amount IS NULL OR receiver_amount > 0),
    receiver_currency_code char(3)     REFERENCES srb.currencies (currency_code),
    fx_rate              numeric(18,8) CONSTRAINT payments_fx_rate CHECK (fx_rate IS NULL OR fx_rate > 0),
    tx_type              srb.tx_type   NOT NULL,
    transfer_method      srb.transfer_method NOT NULL,
    channel              srb.channel   NOT NULL,
    payment_scenario     srb.payment_scenario,
    purpose_category     srb.purpose_category NOT NULL,
    purpose_text         varchar(160)  NOT NULL CONSTRAINT payments_purpose_len CHECK (char_length(purpose_text) BETWEEN 12 AND 160),
    nds_flag             boolean,
    cash_in_source       varchar(32),
    cash_out_terminal_bic char(9),
    vo_code              char(4),
    doc_no               varchar(24)   NOT NULL,
    created_at           timestamp     NOT NULL,
    posted_at            timestamp,
    value_date           date,
    batch_id             bigint        CONSTRAINT payments_batch_positive CHECK (batch_id IS NULL OR batch_id > 0),
    related_payment_id   bigint        REFERENCES srb.payments (payment_id),
    session_id           bigint        REFERENCES srb.sessions (session_id),
    status               srb.payment_status NOT NULL
);
COMMENT ON TABLE srb.payments IS 'payment intention; exactly one side account or ec at each end; at least one own account';
CREATE UNIQUE INDEX uq_payments_bank_date_docno ON srb.payments (bank_id, (created_at::date), doc_no);
CREATE INDEX ix_payments_sender ON srb.payments (sender_account_id, posted_at);
CREATE INDEX ix_payments_receiver ON srb.payments (receiver_account_id, posted_at);
CREATE INDEX ix_payments_batch ON srb.payments (batch_id);
CREATE INDEX ix_payments_receiver_instr ON srb.payments (receiver_instrument_id);
CREATE INDEX ix_payments_posted_pid ON srb.payments (posted_at, payment_id);

CREATE TABLE srb.payment_lifecycle_events (
    payment_id           bigint        NOT NULL REFERENCES srb.payments (payment_id),
    seq                  integer       NOT NULL CONSTRAINT lce_seq CHECK (seq >= 1),
    from_status          srb.payment_status NOT NULL,
    to_status            srb.payment_status NOT NULL,
    event_at             timestamp     NOT NULL,
    actor                srb.lifecycle_actor NOT NULL,
    reason               varchar(160),
    CONSTRAINT payment_lifecycle_events_pk PRIMARY KEY (payment_id, seq)
);
COMMENT ON TABLE srb.payment_lifecycle_events IS 'status transitions only; creation NEW is not a separate row';

-- ---------------------------------------------------------------------------
-- Accounting (srb)
-- ---------------------------------------------------------------------------
CREATE TABLE srb.accounting_docs (
    doc_id               bigint        NOT NULL CONSTRAINT accounting_docs_pk PRIMARY KEY
                         CONSTRAINT accounting_docs_id_positive CHECK (doc_id > 0),
    bank_id              bigint        NOT NULL REFERENCES srb.banks (bank_id)
                         CONSTRAINT accounting_docs_own_bank CHECK (bank_id = 1),
    doc_kind             srb.doc_kind  NOT NULL,
    doc_no               varchar(24)   NOT NULL,
    doc_date             date          NOT NULL,
    currency_code        char(3)       NOT NULL REFERENCES srb.currencies (currency_code),
    status               srb.doc_status NOT NULL,
    doc_basis            text          NOT NULL,
    reversal_of_doc_id   bigint        REFERENCES srb.accounting_docs (doc_id),
    batch_id             bigint        CONSTRAINT accounting_docs_batch_positive CHECK (batch_id IS NULL OR batch_id > 0),
    created_at           timestamp     NOT NULL,
    CONSTRAINT accounting_docs_bank_kind_date_no_unique UNIQUE (bank_id, doc_kind, doc_date, doc_no)
);
COMMENT ON TABLE srb.accounting_docs IS 'single-currency accounting document; no payment_id';
CREATE UNIQUE INDEX uq_accounting_docs_reversal ON srb.accounting_docs (reversal_of_doc_id) WHERE reversal_of_doc_id IS NOT NULL;

CREATE TABLE srb.accounting_doc_payments (
    payment_id           bigint        NOT NULL REFERENCES srb.payments (payment_id),
    doc_id               bigint        NOT NULL REFERENCES srb.accounting_docs (doc_id),
    doc_role             srb.doc_role  NOT NULL,
    amount               numeric(18,2) NOT NULL CONSTRAINT adp_amount CHECK (amount > 0),
    CONSTRAINT accounting_doc_payments_pk PRIMARY KEY (payment_id, doc_id, doc_role)
);
COMMENT ON TABLE srb.accounting_doc_payments IS 'M:N payment<->doc bridge with role and component amount';
CREATE INDEX ix_adp_doc ON srb.accounting_doc_payments (doc_id);

CREATE TABLE srb.postings (
    posting_id           bigint        NOT NULL CONSTRAINT postings_pk PRIMARY KEY
                         CONSTRAINT postings_id_positive CHECK (posting_id > 0),
    doc_id               bigint        NOT NULL REFERENCES srb.accounting_docs (doc_id),
    line_no              integer       NOT NULL CONSTRAINT postings_line_no CHECK (line_no >= 1),
    account_id           bigint        REFERENCES srb.accounts (account_id),
    dc                   srb.dc        NOT NULL,
    amount               numeric(18,2) NOT NULL CONSTRAINT postings_amount CHECK (amount > 0),
    currency_code        char(3)       NOT NULL REFERENCES srb.currencies (currency_code),
    gl_account_code      char(5)       NOT NULL REFERENCES srb.chart_of_accounts (gl_account_code),
    value_date           date          NOT NULL,
    posted_at            timestamp     NOT NULL,
    posting_kind         srb.posting_kind NOT NULL,
    reversal_of_posting_id bigint      REFERENCES srb.postings (posting_id),
    linked_doc_id        bigint        REFERENCES srb.accounting_docs (doc_id),
    bank_id              bigint        NOT NULL REFERENCES srb.banks (bank_id)
                         CONSTRAINT postings_own_bank CHECK (bank_id = 1),
    CONSTRAINT postings_doc_line_unique UNIQUE (doc_id, line_no)
);
COMMENT ON TABLE srb.postings IS 'one side of a double-entry posting; NULL account_id means bank side';
CREATE UNIQUE INDEX uq_postings_reversal ON srb.postings (reversal_of_posting_id) WHERE reversal_of_posting_id IS NOT NULL;
CREATE INDEX ix_postings_account ON srb.postings (account_id, posted_at, doc_id, line_no);

CREATE TABLE srb.account_opening_balances (
    account_id           bigint        NOT NULL CONSTRAINT aob_pk PRIMARY KEY REFERENCES srb.accounts (account_id),
    as_of_date           date          NOT NULL,
    balance              numeric(18,2) NOT NULL,
    source               srb.opening_balance_source NOT NULL,
    generation_run_id    bigint        NOT NULL REFERENCES srb_meta.generation_runs (run_id)
);
COMMENT ON TABLE srb.account_opening_balances IS 'one seed row per account';

CREATE TABLE srb.account_daily_state (
    account_id           bigint        NOT NULL REFERENCES srb.accounts (account_id),
    date                 date          NOT NULL,
    opening              numeric(18,2) NOT NULL,
    credits              numeric(18,2) NOT NULL CONSTRAINT daily_credits CHECK (credits >= 0),
    debits               numeric(18,2) NOT NULL CONSTRAINT daily_debits CHECK (debits >= 0),
    closing              numeric(18,2) NOT NULL,
    min_day              numeric(18,2) NOT NULL,
    max_day              numeric(18,2) NOT NULL,
    CONSTRAINT account_daily_state_pk PRIMARY KEY (account_id, date)
);
COMMENT ON TABLE srb.account_daily_state IS 'sparse: only days with movement; closing = opening + credits - debits';

CREATE TABLE srb.monthly_statements_summary (
    account_id           bigint        NOT NULL REFERENCES srb.accounts (account_id),
    month                date          NOT NULL,
    credits              numeric(18,2) NOT NULL CONSTRAINT monthly_credits CHECK (credits >= 0),
    debits               numeric(18,2) NOT NULL CONSTRAINT monthly_debits CHECK (debits >= 0),
    closing_balance      numeric(18,2) NOT NULL,
    CONSTRAINT monthly_statements_summary_pk PRIMARY KEY (account_id, month)
);
COMMENT ON TABLE srb.monthly_statements_summary IS 'sparse: only months with movement; month = first day of month';

CREATE TABLE srb.requisite_registry (
    registry_id          bigint        NOT NULL CONSTRAINT requisite_registry_pk PRIMARY KEY
                         CONSTRAINT requisite_registry_id_positive CHECK (registry_id > 0),
    kind                 srb.instrument_kind NOT NULL,
    normalized_value     varchar(32)   NOT NULL,
    hash_value           char(64)      NOT NULL,
    account_count        bigint        NOT NULL CONSTRAINT rr_account_count CHECK (account_count >= 0),
    distinct_client_count bigint       NOT NULL CONSTRAINT rr_client_count CHECK (distinct_client_count >= 0),
    first_seen_at        timestamp,
    last_seen_at         timestamp,
    CONSTRAINT requisite_registry_kind_value_unique UNIQUE (kind, normalized_value)
);
COMMENT ON TABLE srb.requisite_registry IS 'derived aggregation over instrument identity; normalized_value not in public projection';

-- ---------------------------------------------------------------------------
-- Export (srb_export)
-- ---------------------------------------------------------------------------
CREATE TABLE srb_export.statement_runs (
    request_id           bigint        NOT NULL CONSTRAINT statement_runs_pk PRIMARY KEY
                         CONSTRAINT statement_runs_id_positive CHECK (request_id > 0),
    account_id           bigint        NOT NULL REFERENCES srb.accounts (account_id),
    period_start         date          NOT NULL,
    period_end           date          NOT NULL,
    requested_by         srb.statement_requested_by NOT NULL,
    requested_at         timestamp     NOT NULL,
    generated_at         timestamp     NOT NULL,
    row_count            bigint        NOT NULL DEFAULT 0 CONSTRAINT statement_runs_row_count CHECK (row_count >= 0),
    checksum             char(64)      NOT NULL,
    format               srb.statement_format NOT NULL,
    status               srb.statement_status NOT NULL,
    opening_balance      numeric(18,2) NOT NULL,
    closing_balance      numeric(18,2) NOT NULL,
    CONSTRAINT statement_runs_period CHECK (period_start <= period_end),
    CONSTRAINT statement_runs_period_len CHECK (period_end < period_start + interval '12 months')
);
COMMENT ON TABLE srb_export.statement_runs IS 'statement request; period <= 12 calendar months';
CREATE INDEX ix_statement_runs_account ON srb_export.statement_runs (account_id, period_start, period_end);

CREATE TABLE srb_export.statement_rows (
    request_id           bigint        NOT NULL REFERENCES srb_export.statement_runs (request_id),
    line_no              integer       NOT NULL CONSTRAINT statement_rows_line CHECK (line_no >= 1),
    source_posting_id    bigint        NOT NULL REFERENCES srb.postings (posting_id),
    posted_at            timestamp     NOT NULL,
    value_date           date          NOT NULL,
    doc_no               varchar(24)   NOT NULL,
    doc_kind             srb.doc_kind  NOT NULL,
    debit                numeric(18,2) NOT NULL CONSTRAINT statement_rows_debit CHECK (debit >= 0),
    credit               numeric(18,2) NOT NULL CONSTRAINT statement_rows_credit CHECK (credit >= 0),
    balance_after        numeric(18,2) NOT NULL,
    counterparty_instrument_hash char(64),
    purpose_text         varchar(160),
    purpose_category     srb.purpose_category,
    nds_flag             boolean,
    CONSTRAINT statement_rows_pk PRIMARY KEY (request_id, line_no),
    CONSTRAINT statement_rows_source_unique UNIQUE (request_id, source_posting_id),
    CONSTRAINT statement_rows_one_side CHECK ((debit > 0)::integer + (credit > 0)::integer = 1)
);
COMMENT ON TABLE srb_export.statement_rows IS 'one client posting -> one statement row; exactly one of debit/credit > 0';

-- ---------------------------------------------------------------------------
-- Views (srb)
-- ---------------------------------------------------------------------------
-- account_monthly_movement is a VIEW over monthly_statements_summary, not another table.
CREATE VIEW srb.account_monthly_movement AS
SELECT account_id, month, credits, debits, closing_balance
FROM srb.monthly_statements_summary;

COMMIT;
