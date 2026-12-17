"""Import one full public format into a new srb_public schema. No generator tables required."""

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from psycopg import sql
from pyarrow import csv

from generator.db import connect, guard

from .export import CONTRACT, digest

SQL = Path(__file__).resolve().parents[1] / "sql"


def copy_file(cur, path, table, fmt):
    name = table["table"]
    cols = CONTRACT[name]
    stmt = sql.SQL(
        "COPY srb_public.{} ({}) FROM STDIN WITH (FORMAT CSV, HEADER MATCH, ENCODING 'UTF8')"
    ).format(sql.Identifier(name), sql.SQL(", ").join(map(sql.Identifier, cols)))
    expected = table["files"][fmt]["sha256"]
    if fmt == "csv":
        checksum = hashlib.sha256()
        with cur.copy(stmt) as writer, path.open("rb") as stream:
            while chunk := stream.read(4 << 20):
                guard()
                checksum.update(chunk)
                writer.write(chunk)
        actual = checksum.hexdigest()
    else:
        actual = digest(path)
        if expected != actual:
            raise ValueError(f"{name}: checksum mismatch")
        with pq.ParquetFile(path) as src, cur.copy(stmt) as writer:
            if src.schema_arrow.names != cols:
                raise ValueError(f"{name}: columns mismatch")
            header = True
            for batch in src.iter_batches(batch_size=20000):
                guard()
                buf = pa.BufferOutputStream()
                csv.write_csv(
                    batch, buf, write_options=csv.WriteOptions(include_header=header)
                )
                writer.write(buf.getvalue().to_pybytes())
                header = False
    if actual != expected or cur.rowcount != table["rows"]:
        raise ValueError(f"{name}: checksum or row count mismatch")
    print(f"{name}: {cur.rowcount}", flush=True)


def restore(root, fmt):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    tables = manifest["tables"]
    if [t["table"] for t in tables] != list(CONTRACT):
        raise ValueError("Unexpected table list")
    if sum(t["rows"] for t in tables) != manifest["total_rows"]:
        raise ValueError("Unexpected total")
    for t in tables:
        name = t["table"]
        if list(t["columns"]) != CONTRACT[name] or fmt not in t["files"]:
            raise ValueError(f"{name}: invalid manifest or missing format")
        if not (root / f"{name}.{fmt}").is_file():
            raise FileNotFoundError(
                f"Missing {name}.{fmt}. Extract both parts to one folder."
            )
    guard()
    with connect() as db, db.transaction(), db.cursor() as cur:
        cur.execute("SET LOCAL search_path TO pg_catalog")
        cur.execute((SQL / "import_public.sql").read_text(encoding="utf-8"))
        for t in tables:
            copy_file(cur, root / f"{t['table']}.{fmt}", t, fmt)
        print("Building keys and indexes", flush=True)
        for command in (
            (SQL / "import_keys.sql").read_text(encoding="utf-8").splitlines()
        ):
            if command.strip():
                guard()
                cur.execute(command)
        for name in CONTRACT:
            cur.execute(sql.SQL("ANALYZE srb_public.{}").format(sql.Identifier(name)))
        cur.execute(
            "SELECT scale_preset,seed,checksum_output FROM srb_public.generation_runs"
        )
        if cur.fetchall() != [
            (manifest["profile"], manifest["seed"], manifest["checksum_output"])
        ]:
            raise ValueError("Wrong generation metadata")
    print(f"PASS: {len(tables)} tables, {manifest['total_rows']} rows in srb_public")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--format", choices=("csv", "parquet"), default="csv")
    args = parser.parse_args()
    restore(args.directory, args.format)
