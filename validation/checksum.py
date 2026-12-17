"""Stable PostgreSQL COPY text, sorted by primary key, all core data columns."""

import hashlib

from generator.db import connect


def logical_checksum(conn):
    h = hashlib.sha256()
    tables = conn.execute("""
      SELECT n.nspname||'.'||c.relname,string_agg(quote_ident(a.attname),',' ORDER BY k.ord)
      FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
      CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(num,ord)
      JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.num
      WHERE i.indisprimary AND n.nspname IN ('srb','srb_export','srb_meta')
      GROUP BY 1
    """).fetchall()
    if len(tables) != 23:
        raise ValueError("Expected 23 core tables")
    from psycopg import sql

    for table, keys in sorted(tables):
        cols = (
            "*"
            if table != "srb_meta.generation_runs"
            else (
                "run_id,seed,schema_version,bank_preset,scale_preset,period_start,period_end,params_json,checksum_input"
            )
        )
        h.update((table + "\\n").encode())
        q = sql.SQL("COPY (SELECT {} FROM {} ORDER BY {}) TO STDOUT WITH (ENCODING 'UTF8')").format(
            sql.SQL(cols), sql.Identifier(*table.split(".")), sql.SQL(keys)
        )
        with conn.cursor().copy(q) as rows:
            for row in rows:
                h.update(row)
    return h.hexdigest()


def compute_and_store(conn):
    checksum = logical_checksum(conn)
    conn.execute("UPDATE srb_meta.generation_runs SET checksum_output=%s WHERE run_id=1", (checksum,))
    return checksum


if __name__ == "__main__":
    with connect() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        actual = logical_checksum(db)
        print(actual)
        if (
            actual
            != db.execute(
                "SELECT checksum_output FROM srb_meta.generation_runs WHERE run_id=1"
            ).fetchone()[0]
        ):
            raise SystemExit("Logical checksum mismatch")
