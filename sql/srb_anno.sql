-- ============================================================================
-- Synthetic Russian Banking Data v2.1.2 — optional annotation pack (srb_anno)
-- Shipped separately from core. FK only srb_anno -> srb (never the reverse).
-- Base install does NOT require this schema. Apply separately if desired.
-- ============================================================================

BEGIN;

CREATE SCHEMA srb_anno;

CREATE TABLE srb_anno.behavior_scenarios (
    scenario_id  bigint      NOT NULL CONSTRAINT behavior_scenarios_pk PRIMARY KEY
                 CONSTRAINT behavior_scenarios_id_positive CHECK (scenario_id > 0),
    profile      varchar(40) NOT NULL,
    curve        varchar(40) NOT NULL,
    params_json  jsonb       NOT NULL,
    start_at     timestamp   NOT NULL,
    end_at       timestamp   NOT NULL
);

CREATE TABLE srb_anno.scenario_participants (
    participant_id bigint    NOT NULL CONSTRAINT scenario_participants_pk PRIMARY KEY
                 CONSTRAINT scenario_participants_id_positive CHECK (participant_id > 0),
    scenario_id  bigint      NOT NULL REFERENCES srb_anno.behavior_scenarios (scenario_id),
    client_id    bigint      NOT NULL REFERENCES srb.clients (client_id),
    account_id   bigint      REFERENCES srb.accounts (account_id),
    role         varchar(40) NOT NULL
);

CREATE TABLE srb_anno.scenario_events (
    event_id     bigint      NOT NULL CONSTRAINT scenario_events_pk PRIMARY KEY
                 CONSTRAINT scenario_events_id_positive CHECK (event_id > 0),
    scenario_id  bigint      NOT NULL REFERENCES srb_anno.behavior_scenarios (scenario_id),
    event_at     timestamp   NOT NULL,
    event_kind   varchar(40) NOT NULL
);

CREATE TABLE srb_anno.scenario_links (
    link_id      bigint      NOT NULL CONSTRAINT scenario_links_pk PRIMARY KEY
                 CONSTRAINT scenario_links_id_positive CHECK (link_id > 0),
    event_id     bigint      NOT NULL REFERENCES srb_anno.scenario_events (event_id),
    payment_id   bigint      REFERENCES srb.payments (payment_id),
    posting_id   bigint      REFERENCES srb.postings (posting_id),
    CONSTRAINT scenario_links_exactly_one CHECK ((payment_id IS NOT NULL) <> (posting_id IS NOT NULL))
);

CREATE TABLE srb_anno.scenario_registry (
    scenario_id  bigint      NOT NULL REFERENCES srb_anno.behavior_scenarios (scenario_id),
    instrument_id bigint     NOT NULL REFERENCES srb.instruments (instrument_id),
    CONSTRAINT scenario_registry_pk PRIMARY KEY (scenario_id, instrument_id)
);

COMMIT;
