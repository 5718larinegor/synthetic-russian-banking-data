"""Verify checksums, types and row-by-row CSV/Parquet parity for a dual export."""

import argparse
import json
from pathlib import Path

import pyarrow.csv as csv
import pyarrow.parquet as pq

from .export import CONTRACT, digest


def verify(root):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if [t["table"] for t in manifest["tables"]] != list(CONTRACT):
        raise ValueError("Unexpected public table list")
    total = 0
    for table in manifest["tables"]:
        name = table["table"]
        for fmt in ("csv", "parquet"):
            if digest(root / f"{name}.{fmt}") != table["files"][fmt]["sha256"]:
                raise ValueError(f"{name}.{fmt}: checksum mismatch")
        with pq.ParquetFile(root / f"{name}.parquet") as parquet:
            schema = parquet.schema_arrow
            if (
                schema.names != CONTRACT[name]
                or {f.name: str(f.type) for f in schema} != table["columns"]
            ):
                raise ValueError(f"{name}: unexpected columns or types")
            options = csv.ConvertOptions(
                column_types=schema,
                strings_can_be_null=True,
                null_values=[""],
                quoted_strings_can_be_null=False,
            )
            reader = iter(csv.open_csv(root / f"{name}.csv", convert_options=options))
            count, block = 0, None
            for batch in parquet.iter_batches(batch_size=20000):
                pos = 0
                while pos < len(batch):
                    if block is None or not len(block):
                        block = next(reader, None)
                    if block is None or not len(block):
                        raise ValueError(f"{name}: short CSV")
                    n = min(len(batch) - pos, len(block))
                    if not batch.slice(pos, n).equals(block.slice(0, n)):
                        raise ValueError(f"{name}: content differs at offset {count}")
                    block = block.slice(n)
                    count += n
                    pos += n
            if (
                (block is not None and len(block))
                or next(reader, None) is not None
                or count != table["rows"]
            ):
                raise ValueError(f"{name}: row count mismatch")
            total += count
    if total != manifest["total_rows"]:
        raise ValueError("Total row count mismatch")
    print(f"PASS: {len(CONTRACT)} public tables, {total} rows, identical CSV/Parquet values")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    verify(parser.parse_args().directory)
