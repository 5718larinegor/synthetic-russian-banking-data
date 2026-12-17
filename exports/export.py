"""Deterministic bounded export of the public views, never the source tables."""

import argparse
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as csv
import pyarrow.parquet as pq
from psycopg import sql

from generator.db import connect, guard
from generator.hash_utils import canonical_json

CONTRACT = json.loads((Path(__file__).resolve().parents[1] / "schema/public_columns.json").read_text())
KEYS = {
    "payment_lifecycle_events": ["payment_id", "seq"],
    "accounting_doc_payments": ["payment_id", "doc_id", "doc_role"],
    "account_daily_state": ["account_id", "date"],
    "monthly_statements_summary": ["account_id", "month"],
    "statement_rows": ["request_id", "line_no"],
    "generation_run_chunks": ["run_id", "chunk_day"],
}
TYPES = {
    "smallint": pa.int16(),
    "integer": pa.int32(),
    "bigint": pa.int64(),
    "date": pa.date32(),
    "boolean": pa.bool_(),
    "timestamp without time zone": pa.timestamp("us"),
    "USER-DEFINED": pa.string(),
    "character": pa.string(),
    "character varying": pa.string(),
    "text": pa.string(),
    "jsonb": pa.string(),
}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def export_table(db, name, out, formats):
    cols = CONTRACT[name]
    keys = KEYS.get(name, [cols[0]])
    types = {
        c: pa.decimal128(p, s) if kind == "numeric" else TYPES[kind]
        for c, kind, p, s in db.execute(
            """SELECT column_name,data_type,numeric_precision,numeric_scale
                FROM information_schema.columns WHERE table_schema='srb_public' AND table_name=%s""",
            (name,),
        )
    }
    schema = pa.schema([(c, types[c]) for c in cols])
    fields = sql.SQL(",").join(map(sql.Identifier, cols))
    order = sql.SQL(",").join(map(sql.Identifier, keys))
    query = sql.SQL("SELECT {} FROM srb_public.{} ORDER BY {}").format(
        fields, sql.Identifier(name), order
    )
    files = {f: out / f"{name}.{f}" for f in formats}
    count = 0
    with ExitStack() as stack:
        writers = []
        if "csv" in formats:
            writers.append(stack.enter_context(csv.CSVWriter(str(files["csv"]), schema)))
        if "parquet" in formats:
            writers.append(
                stack.enter_context(pq.ParquetWriter(str(files["parquet"]), schema, compression="zstd"))
            )
        cur = stack.enter_context(db.cursor(name="export_rows"))
        cur.execute(query)
        while rows := cur.fetchmany(20000):
            guard(path=out)
            vectors = []
            for field, values in zip(schema, zip(*rows)):
                if field.name == "params_json":
                    values = [canonical_json(v) for v in values]
                vectors.append(pa.array(values, type=field.type))
            batch = pa.Table.from_arrays(vectors, schema=schema)
            for writer in writers:
                writer.write_table(batch)
            count += len(rows)
    return {
        "table": name,
        "key": keys,
        "rows": count,
        "columns": {f.name: str(f.type) for f in schema},
        "files": {f: {"file": path.name, "sha256": digest(path)} for f, path in files.items()},
    }


def run(db, out, profile, fmt):
    formats = ["csv", "parquet"] if fmt == "both" else [fmt]
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        meta = db.execute("""SELECT schema_version,scale_preset,seed,params_json,checksum_input,checksum_output
                             FROM srb_public.generation_runs WHERE run_id=1""").fetchone()
        if not meta or profile != meta[1] or not meta[5]:
            raise RuntimeError("Missing or incomplete generation, or profile mismatch")
        out.mkdir(parents=True, exist_ok=False)
        tables = []
        for name in CONTRACT:
            info = export_table(db, name, out, formats)
            tables.append(info)
            print(name, info["rows"], flush=True)
        manifest = {
            "schema": meta[0],
            "profile": profile,
            "seed": meta[2],
            "params": meta[3],
            "checksum_input": meta[4],
            "checksum_output": meta[5],
            "tables": tables,
            "total_rows": sum(t["rows"] for t in tables),
            "pyarrow": pa.__version__,
            "model_timezone": "Europe/Moscow",
            "csv_null": "unquoted empty field",
            "note": "Synthetic data. Internal keys and hashes are not proof of anonymity. Review before sharing.",
        }
        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", default="demo", choices=("demo", "50k", "full", "500k"))
    parser.add_argument("--format", default="both", choices=("csv", "parquet", "both"))
    args = parser.parse_args()
    with connect() as db:
        run(db, args.out, args.profile, args.format)
