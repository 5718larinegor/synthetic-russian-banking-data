"""Pack a verified public export into pairs of ordinary ZIP files with complete tables."""

import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from generator.db import guard

from .export import CONTRACT, digest

ACCOUNTING = {
    "accounting_doc_payments",
    "accounting_docs",
    "postings",
    "account_daily_state",
    "monthly_statements_summary",
    "statement_rows",
    "statement_runs",
}
LICENSE = Path(__file__).resolve().parents[1] / "DATA-LICENSE.md"


def put(z, name, src):
    item = zipfile.ZipInfo(name)
    item.compress_type = zipfile.ZIP_DEFLATED
    item.file_size = src.stat().st_size
    with src.open("rb") as stream, z.open(item, "w") as dest:
        shutil.copyfileobj(stream, dest, length=1 << 20)


def pack(root, dest, release, fmt):
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", release):
        raise ValueError("Invalid version")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    tables = manifest["tables"]
    if [t["table"] for t in tables] != list(CONTRACT) or manifest["profile"] != "full":
        raise ValueError("Expected complete full export")
    if manifest["total_rows"] != sum(t["rows"] for t in tables):
        raise ValueError("Unexpected row count")
    for t in tables:
        name = t["table"]
        if list(t["columns"]) != CONTRACT[name] or fmt not in t["files"]:
            raise ValueError(name)
    dest.mkdir(parents=True, exist_ok=True)
    for part in (1, 2):
        path = dest / f"SRB-{release}-full-{fmt}-{part}of2.zip"
        files = {
            f"{t['table']}.{fmt}": t["files"][fmt]["sha256"]
            for t in tables
            if (t["table"] in ACCOUNTING) == (part == 2)
        }
        note = (
            f"Synthetic Russian Banking Data {release} / FULL / {fmt.upper()} / {part} of 2\n"
            f"{manifest['total_rows']} rows across 23 public tables. Synthetic data only. CC BY 4.0.\n"
            f"Extract both {fmt.upper()} archives into the same empty folder. No concatenation.\n"
            f"Use the matching source release. Set SRB_DB to the name of a new empty PostgreSQL 16\n"
            f"database (srb_beta_public). From the source folder run:\n"
            f"python -m exports.restore PATH_TO_EXTRACTED_DATA --format {fmt}\n"
            f"See docs/release.md and the manifest in part 1. Both formats hold the same rows.\n"
            "No real transactions. Do not use hashes as a guarantee of anonymity.\n"
        )
        with zipfile.ZipFile(path, "x", allowZip64=True) as z:
            z.writestr(zipfile.ZipInfo(f"README-{part}.txt"), note)
            put(z, f"DATA-LICENSE-{part}.md", LICENSE)
            if part == 1:
                put(z, "manifest.json", root / "manifest.json")
            for filename in files:
                guard(path=dest)
                print("pack", filename, flush=True)
                put(z, filename, root / filename)
        if path.stat().st_size >= 2**31:
            raise ValueError(f"{path.name} too large for GitHub Releases")
        with zipfile.ZipFile(path) as z:
            if (
                z.read(f"README-{part}.txt").decode() != note
                or z.read(f"DATA-LICENSE-{part}.md") != LICENSE.read_bytes()
            ):
                raise ValueError("Invalid documentation")
            if (
                part == 1
                and z.read("manifest.json") != (root / "manifest.json").read_bytes()
            ):
                raise ValueError("Invalid manifest")
            for filename, expected in files.items():
                checksum = hashlib.sha256()
                with z.open(filename) as stream:
                    for chunk in iter(lambda: stream.read(1 << 20), b""):
                        checksum.update(chunk)
                if checksum.hexdigest() != expected:
                    raise ValueError(f"{filename}: archive verification failed")
        print(
            f"PASS {path.name} {path.stat().st_size} bytes SHA256 {digest(path)}",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--format", choices=("csv", "parquet"), required=True)
    args = parser.parse_args()
    pack(args.directory, args.out, args.release, args.format)
