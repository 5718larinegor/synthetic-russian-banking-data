"""A3 — seed_static: clients generation (deterministic, conditional synthetic requisites).

INN/KPP/OKVED/name parts are clearly conditional synthetic values (spec/12 Q02/Q06);
formats are NOT claimed normatively verified.
"""

from __future__ import annotations

from datetime import date, timedelta

from ..config import Params
from ..rng import rng_for

GIVEN_M = [
    "Александр",
    "Дмитрий",
    "Сергей",
    "Андрей",
    "Михаил",
    "Иван",
    "Николай",
    "Павел",
    "Виктор",
    "Олег",
    "Владимир",
    "Евгений",
]
GIVEN_F = [
    "Анна",
    "Мария",
    "Елена",
    "Ольга",
    "Наталья",
    "Татьяна",
    "Ирина",
    "Светлана",
    "Юлия",
    "Екатерина",
    "Вера",
    "Людмила",
]
PATRONYMIC_M = [
    "Александрович",
    "Дмитриевич",
    "Сергеевич",
    "Андреевич",
    "Михайлович",
    "Иванович",
    "Николаевич",
    "Павлович",
    "Викторович",
    "Олегович",
]
PATRONYMIC_F = [
    "Александровна",
    "Дмитриевна",
    "Сергеевна",
    "Андреевна",
    "Михайловна",
    "Ивановна",
    "Николаевна",
    "Павловна",
    "Викторовна",
    "Олеговна",
]
SURNAMES = [
    "Соколов",
    "Орлов",
    "Кузнецов",
    "Морозов",
    "Волков",
    "Лебедев",
    "Козлов",
    "Новиков",
    "Фёдоров",
    "Петухов",
    "Гусев",
    "Виноградов",
    "Киселёв",
    "Титов",
    "Беляев",
    "Комаров",
    "Фомин",
    "Крылов",
    "Щукин",
    "Богданов",
]
ORG_A = [
    "Техно",
    "Строй",
    "Агро",
    "Транс",
    "Сфера",
    "Вектор",
    "Гранит",
    "Меридиан",
    "Альфа-Синтез",
    "Норд",
    "Юнит",
    "Логика",
    "Прима",
    "Квант",
    "Орбита",
    "Дельта",
]
ORG_B = [
    "Логистика",
    "Сервис",
    "Групп",
    "Трейд",
    "Инжиниринг",
    "Ресурс",
    "Капитал",
    "Проект",
    "Системы",
    "Комплект",
]

NONRES_COUNTRIES = ["US", "DE", "CN", "KZ", "BY", "TR", "AM", "UZ"]

# Occupation shares (spec/07): canonical.
FL_OCC = [
    ("WAGE_EMPLOYEE", 50),
    ("PENSIONER", 18),
    ("SELF_EMPLOYED", 10),
    ("STUDENT", 10),
    ("INTENSIVE_P2P", 6),
    ("GIFT_COLLECTION", 2),
    ("LARGE_RARE_EVENT", 4),
]
IP_OCC = [("IP_TRADE", 55), ("IP_SERVICES", 45)]
UL_OCC = [
    ("UL_TRADE", 35),
    ("UL_SERVICES", 30),
    ("UL_PRODUCTION", 20),
    ("UL_PAYROLL", 10),
    ("MANY_COUNTERPARTIES_ORG", 5),
]

OKVED_FL_IP = ["47.11", "47.19", "49.41", "62.01", "68.20", "69.10", "74.10", "85.41"]
OKVED_UL = ["46.90", "47.11", "49.41", "62.01", "41.20", "10.71", "25.11", "68.20"]


def _weighted(rng, pairs, n):
    keys = [k for k, _ in pairs]
    weights = [w for _, w in pairs]
    return [str(x) for x in rng.choice(keys, size=n, p=[w / 100.0 for w in weights])]


def _rand_date(rng, start: date, end: date) -> date:
    days = (end - start).days
    return start + timedelta(days=int(rng.integers(0, days + 1)))


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        # Feb 29 -> Feb 28 on non-leap years
        return d.replace(year=d.year + years, day=28)


def _inn_fl(idx: int) -> str:
    head = f"77{idx:08d}"
    chk = sum(int(c) for c in head) % 97
    return head + f"{chk:02d}"


def _inn_ul(idx: int) -> str:
    head = f"77{idx:06d}"
    chk = sum(int(c) for c in head) % 97
    return head + f"{chk:02d}"


def generate(params: Params) -> tuple[list[tuple], list[bool]]:
    """Return (rows, residence_list). residence_list[i] corresponds to client_id=i+1."""
    fl, ip, ul = params.clients_fl, params.clients_ip, params.clients_ul
    n = params.clients_total
    rng = rng_for("seed_static", params.seed, "clients", params.period_start)

    # per-client identity: type by dense id, gender, occupation, residence, country
    types = ["FL"] * fl + ["IP"] * ip + ["UL"] * ul
    occ = _weighted(rng, FL_OCC, fl) + _weighted(rng, IP_OCC, ip) + _weighted(rng, UL_OCC, ul)
    residence = [bool(x) for x in rng.random(n) >= 0.015]
    country = [
        "RU" if r else NONRES_COUNTRIES[int(rng.integers(0, len(NONRES_COUNTRIES)))] for r in residence
    ]

    # name indices (vectorized)
    male = rng.integers(0, 2, size=fl).astype(bool)
    gi = rng.integers(0, len(GIVEN_M), size=fl)
    pi = rng.integers(0, len(PATRONYMIC_M), size=fl)
    ip_given = rng.integers(0, len(GIVEN_M), size=ip)
    si = rng.integers(0, len(SURNAMES), size=n)
    org_a = rng.integers(0, len(ORG_A), size=ul)
    org_b = rng.integers(0, len(ORG_B), size=ul)

    # other fields (vectorized)
    kyc = rng.choice(["FULL", "SIMPLIFIED", "NONE"], size=n, p=[0.70, 0.25, 0.05])
    bo = rng.choice(["YES", "NO", "UNKNOWN"], size=n, p=[0.90, 0.05, 0.05])
    pep = rng.choice([None, "f", "t"], size=n, p=[0.80, 0.18, 0.02])
    sanc = rng.choice([None, "f", "t"], size=n, p=[0.90, 0.08, 0.02])

    rows = []
    for i in range(n):
        t = types[i]
        if t == "FL":
            if occ[i] == "PENSIONER":
                birth = _rand_date(rng, date(1935, 1, 1), date(1965, 12, 31))
            elif occ[i] == "STUDENT":
                birth = _rand_date(rng, date(1998, 1, 1), date(2006, 12, 31))
            else:
                birth = _rand_date(rng, date(1960, 1, 1), date(2006, 12, 31))
        else:
            birth = _rand_date(rng, date(2000, 1, 1), date(2023, 12, 31))

        if rng.random() < 0.85:
            rel = _rand_date(rng, date(2015, 1, 1), date(2023, 12, 31))
        else:
            rel = _rand_date(rng, date(2024, 1, 1), date(2025, 12, 31))
        if t == "FL":
            adult = _add_years(birth, 18)
            if rel < adult:
                rel = adult

        else:
            rel = max(rel, birth + timedelta(days=1))

        kyc_upd = min(rel + timedelta(days=int(rng.integers(0, 90))), date(2025, 12, 31))

        # name
        if t == "FL":
            g = GIVEN_M[gi[i]] if male[i] else GIVEN_F[gi[i]]
            p = PATRONYMIC_M[pi[i]] if male[i] else PATRONYMIC_F[pi[i]]
            full_name = f"{SURNAMES[si[i]]} {g} {p}"
        elif t == "IP":
            g = GIVEN_M[ip_given[i - fl]] if (i % 2) else GIVEN_F[ip_given[i - fl]]
            full_name = f"ИП {SURNAMES[si[i]]} {g}"
        else:
            full_name = f"ООО «{ORG_A[org_a[i - fl - ip]]} {ORG_B[org_b[i - fl - ip]]}»"

        is_res = residence[i]
        inn = None if (not is_res) else (_inn_ul(i - fl - ip + 1) if t == "UL" else _inn_fl(i + 1))
        kpp = f"7700{i - fl - ip + 1:05d}" if t == "UL" and is_res else None
        okved = None
        if t in ("IP", "UL"):
            okved = (
                OKVED_UL[int(rng.integers(0, len(OKVED_UL)))]
                if t == "UL"
                else OKVED_FL_IP[int(rng.integers(0, len(OKVED_FL_IP)))]
            )

        sanc_date = None
        if sanc[i] == "t":
            sanc_date = _rand_date(rng, date(2020, 1, 1), date(2025, 12, 31)).isoformat()

        rows.append(
            (
                str(i + 1),  # client_id
                t,
                full_name,
                inn,
                kpp,
                okved,
                occ[i],
                birth.isoformat(),
                country[i],
                "t" if is_res else "f",
                rel.isoformat(),
                str(kyc[i]),
                kyc_upd.isoformat(),
                str(bo[i]),
                pep[i],
                sanc[i],
                sanc_date,
            )
        )
    return rows, residence
