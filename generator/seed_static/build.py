"""A3 — seed_static build orchestration: generate and COPY-load reference data,
clients, accounts, instruments, account_instruments, external counterparties and
opening balances into a clean core schema.
"""

from __future__ import annotations

import datetime as _dt
import json

from ..config import Params, _load_params
from ..db import connect, copy_rows
from ..hash_utils import canonical_json, sha256_hex
from . import accounts, clients, counterparties, instruments, reference

SCHEMA_VERSION = "2.1.2"


def generation_run_row(params: Params) -> tuple:
    params_dict = {
        "schema_version": SCHEMA_VERSION,
        "bank_preset": params.bank_preset,
        "scale_preset": params.scale_preset,
        "seed": params.seed,
        "period_start": params.period_start,
        "period_end": params.period_end,
        "scale": params.scale,
        "algorithm": "0.2.0-beta.2",
        "config": _load_params(),
        "clients": params.clients_total,
        "accounts": params.accounts_total,
    }
    params_json = canonical_json(params_dict)
    checksum_input = sha256_hex(params_json)
    return (
        "1",
        str(params.seed),
        SCHEMA_VERSION,
        params.bank_preset,
        params.scale_preset,
        _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        params.period_start,
        params.period_end,
        params_json,
        checksum_input,
        None,
    )


def run(params: Params, conn=None, echo: bool = True) -> dict:
    conn = conn or connect()
    if conn.execute("SELECT EXISTS(SELECT FROM srb_meta.generation_runs)").fetchone()[0]:
        raise RuntimeError("Use a new empty database or resume the existing run")
    if echo:
        print("[seed_static] generation_runs ...")
    copy_rows(
        conn,
        "srb_meta.generation_runs",
        [
            "run_id",
            "seed",
            "schema_version",
            "bank_preset",
            "scale_preset",
            "generated_at",
            "period_start",
            "period_end",
            "params_json",
            "checksum_input",
            "checksum_output",
        ],
        [generation_run_row(params)],
    )

    if echo:
        print("[seed_static] reference ...")
    copy_rows(
        conn,
        "srb.banks",
        ["bank_id", "name", "bic", "correspondent_account", "country"],
        reference.banks_rows(params),
    )
    copy_rows(
        conn,
        "srb.currencies",
        ["currency_code", "name", "symbol", "decimals"],
        reference.currencies_rows(params),
    )
    copy_rows(
        conn,
        "srb.calendar",
        ["date", "is_working", "day_of_week", "holiday_name"],
        reference.calendar_rows(params),
    )
    copy_rows(
        conn,
        "srb.chart_of_accounts",
        ["gl_account_code", "name", "gl_type", "currency_rule"],
        reference.chart_rows(params),
    )

    if echo:
        print("[seed_static] clients ...")
    client_rows, residence_list = clients.generate(params)
    copy_rows(
        conn,
        "srb.clients",
        [
            "client_id",
            "client_type",
            "full_name",
            "inn",
            "kpp",
            "okved",
            "occupation_category",
            "birth_or_reg_date",
            "country",
            "residence",
            "relationship_started_at",
            "kyc_level",
            "kyc_updated_at",
            "beneficial_owner_known",
            "pep",
            "sanctions_match",
            "sanctions_match_date",
        ],
        client_rows,
    )

    if echo:
        print("[seed_static] accounts + opening balances ...")
    account_rows, opening_rows, account_meta = accounts.generate(params, residence_list, client_rows)
    copy_rows(
        conn,
        "srb.accounts",
        [
            "account_id",
            "client_id",
            "bank_id",
            "account_number",
            "account_kind",
            "gl_account_id",
            "currency_code",
            "open_date",
            "close_date",
            "status",
            "status_reason",
            "status_date",
            "overdraft_allowed",
            "overdraft_limit",
            "daily_turnover_limit",
        ],
        account_rows,
    )
    copy_rows(
        conn,
        "srb.account_opening_balances",
        ["account_id", "as_of_date", "balance", "source", "generation_run_id"],
        opening_rows,
    )

    if echo:
        print("[seed_static] instruments + account_instruments ...")
    instrument_rows, account_instrument_rows, merchant_meta = instruments.generate(params, account_rows)
    copy_rows(
        conn,
        "srb.instruments",
        ["instrument_id", "kind", "normalized_value", "hash_value"],
        instrument_rows,
    )
    copy_rows(
        conn,
        "srb.account_instruments",
        [
            "account_instrument_id",
            "account_id",
            "instrument_id",
            "valid_from",
            "valid_to",
            "event_seq",
            "is_current",
            "source",
        ],
        account_instrument_rows,
    )

    if echo:
        print("[seed_static] external counterparties ...")
    acct_num = [
        (r[0], r[2]) for r in instrument_rows if r[1] == "ACCOUNT_NUMBER" and r[2].startswith("40702000")
    ]
    ec_rows = counterparties.generate(params, acct_num)
    copy_rows(
        conn,
        "srb.external_counterparties",
        [
            "ec_id",
            "instrument_id",
            "inn",
            "kpp",
            "bank_bic",
            "bank_account",
            "bank_id",
            "country",
            "first_seen_at",
            "last_seen_at",
            "tx_count",
            "volume",
        ],
        ec_rows,
    )

    stats = {
        "banks": params.n_banks,
        "currencies": params.n_currencies,
        "calendar": params.n_calendar,
        "chart": params.n_chart,
        "clients": len(client_rows),
        "accounts": len(account_rows),
        "opening_balances": len(opening_rows),
        "instruments": len(instrument_rows),
        "account_instruments": len(account_instrument_rows),
        "external_counterparties": len(ec_rows),
        "merchants": len(merchant_meta),
    }
    if echo:
        print("[seed_static] done. counts:", json.dumps(stats, ensure_ascii=False))
    return stats
