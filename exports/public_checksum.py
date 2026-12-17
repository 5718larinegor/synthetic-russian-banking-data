"""Verify the public schema on either the generator DB or the imported snapshot."""

import argparse
import hashlib

from psycopg import sql

from generator.db import connect

from .export import CONTRACT, KEYS


def public_checksum(db):
    h = hashlib.sha256()
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table, columns in CONTRACT.items():
            h.update((table + "\n").encode())
            keys = KEYS.get(table, columns[:1])
            query = sql.SQL(
                "COPY (SELECT {} FROM srb_public.{} ORDER BY {}) TO STDOUT WITH (ENCODING 'UTF8')"
            ).format(
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.Identifier(table),
                sql.SQL(",").join(map(sql.Identifier, keys)),
            )
            with db.cursor().copy(query) as rows:
                for row in rows:
                    h.update(row)
    return h.hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", help="Expected SHA-256 from the release report")
    args = parser.parse_args()
    with connect() as db:
        actual = public_checksum(db)
        print(actual)
        if args.expected and args.expected.lower() != actual:
            raise SystemExit("Public checksum mismatch")
