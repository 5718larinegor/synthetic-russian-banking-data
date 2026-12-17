"""PostgreSQL access: connection and COPY bulk loading (spec/05, spec/07).

copy_rows contract: `rows` is an iterable of tuples where every element is a psycopg-adaptable value or None (NULL). All values are written via the
PostgreSQL COPY text protocol for speed and determinism.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterable

import psycopg


def connect() -> psycopg.Connection:
    name = os.environ.get("SRB_DB", "")
    if not re.fullmatch(r"srb_beta_[a-z0-9_]{1,48}", name):
        raise ValueError("Set SRB_DB to a dedicated database named srb_beta_<name>")
    db = psycopg.connect(
        host=os.getenv("PGHOST", "127.0.0.1"),
        port=os.getenv("PGPORT", "5433"),
        dbname=name,
        user=os.getenv("PGUSER", "postgres"),
        autocommit=True,
        options="-c timezone=UTC -c datestyle=ISO,YMD -c synchronous_commit=on",
    )
    if (
        db.info.server_version // 10000 != 16
        or db.execute("SELECT current_database()").fetchone()[0] != name
    ):
        db.close()
        raise RuntimeError("Expected the selected PostgreSQL 16 database")
    return db


def guard(reserve=512 * 1024**2, path=None):
    target = path or os.getenv("SRB_DISK_PATH", ".")
    if shutil.disk_usage(target).free < 15 * 1024**3 + reserve:
        raise RuntimeError("Less than 15 GiB free after the next batch")


def copy_rows(conn: psycopg.Connection, table: str, columns: list[str], rows: Iterable[tuple]) -> int:
    """Bulk-load rows into `table` (schema-qualified) via COPY FROM STDIN.

    Returns the number of rows written.
    """
    guard()
    col_list = ",".join(columns)
    sql = f"COPY {table} ({col_list}) FROM STDIN"
    count = 0
    with conn.cursor() as cur:
        with cur.copy(sql) as copier:
            for row in rows:
                copier.write_row(row)
                count += 1
    return count
