"""A3 — seed_static: reference data (banks, currencies, calendar, chart of accounts)."""

from __future__ import annotations

from datetime import date, timedelta

from ..config import Params

# Minimal model chart of accounts (spec/04, spec/09): 10 codes.
CHART = [
    ("40817", "Текущие и сберегательные счета ФЛ/ИП", "CLIENT_FUNDS", "ANY"),
    ("40702", "Расчётные счета ЮЛ/ИП (модельный)", "CLIENT_FUNDS", "ANY"),
    ("40820", "Специальные счета нерезидентов", "CLIENT_FUNDS", "ANY"),
    ("42301", "Депозиты", "CLIENT_FUNDS", "ANY"),
    ("40911", "Транзитный/расчётный модельный класс", "CLEARING", "RUB_ONLY"),
    ("30102", "Корреспондентские счета (ностро)", "NOSTRO", "ANY"),
    ("20202", "Касса", "CASH", "RUB_ONLY"),
    ("70601", "Доходы", "INCOME", "ANY"),
    ("70606", "Расходы", "EXPENSE", "ANY"),
    ("47423", "Начисления", "ACCRUAL", "RUB_ONLY"),
]

# Currencies: 643 RUB / 840 USD / 978 EUR.
CURRENCIES = [
    ("643", "Российский рубль", "₽", 2),
    ("840", "Доллар США", "$", 2),
    ("978", "Евро", "€", 2),
]

# Conditional (non-normative) holiday set for 2024-2025, plus weekends.
_HOLIDAYS = {
    # 2024
    *(date(2024, 1, d).isoformat() for d in range(1, 9)),
    "2024-02-23",
    "2024-03-08",
    "2024-05-01",
    "2024-05-09",
    "2024-06-12",
    "2024-11-04",
    "2024-12-31",
    # 2025
    *(date(2025, 1, d).isoformat() for d in range(1, 9)),
    "2025-02-23",
    "2025-03-08",
    "2025-05-01",
    "2025-05-09",
    "2025-06-12",
    "2025-11-04",
    "2025-12-31",
}


def banks_rows(params: Params) -> list[tuple]:
    rows = []
    for i in range(params.n_banks):  # 121
        bank_id = i + 1
        if bank_id == 1:
            name = "МОДЕЛЬНЫЙ БАНК (СИНТЕТИКА)"
        else:
            name = f"Банк Синтез {i:03d}"
        bic = f"04{800000 + i:07d}"  # conditional synthetic BIC (mask 04+7)
        corr = f"30102{810000000000000 + i:015d}"  # conditional synthetic correspondent account
        rows.append((str(bank_id), name, bic, corr, "RU"))
    return rows


def currencies_rows(params: Params) -> list[tuple]:
    return [(c, n, s, str(d)) for (c, n, s, d) in CURRENCIES]


def calendar_rows(params: Params) -> list[tuple]:
    start = date.fromisoformat(params.period_start)
    end = date.fromisoformat(params.period_end)
    rows = []
    d = start
    while d <= end:
        dow = d.isoweekday()  # 1..7 (Mon..Sun)
        weekend = dow >= 6
        is_holiday = d.isoformat() in _HOLIDAYS
        is_working = (not weekend) and (not is_holiday)
        holiday_name = "праздничный день (условный)" if is_holiday else None
        rows.append((d.isoformat(), "t" if is_working else "f", str(dow), holiday_name))
        d += timedelta(days=1)
    return rows


def chart_rows(params: Params) -> list[tuple]:
    return [(code, name, gl_type, rule) for (code, name, gl_type, rule) in CHART]
