"""One immutable dataset per dedicated DB. A restart continues at the last committed day."""

import argparse
import time

from exports.statements import generate as statements
from validation.checksum import compute_and_store, logical_checksum

from ..accounting.build import run as accounting
from ..config import Params
from ..db import connect, guard
from ..payments.build import run as payments
from ..seed_static.build import generation_run_row
from ..seed_static.build import run as seed
from ..state.build import run as state


def run_pipeline(params, conn, echo=True):
    started = time.monotonic()
    if not conn.execute("SELECT pg_try_advisory_lock(2102002)").fetchone()[0]:
        raise RuntimeError("Generation already running in this database")
    try:
        guard()
        existing = conn.execute(
            "SELECT checksum_input,checksum_output FROM srb_meta.generation_runs WHERE run_id=1"
        ).fetchone()
        stats = {}
        if existing:
            if existing[0] != generation_run_row(params)[-2]:
                raise RuntimeError("Parameters differ. Choose a new empty database.")
            if existing[1]:
                with conn.transaction():
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    if logical_checksum(conn) != existing[1]:
                        raise RuntimeError("Data changed since generation")
                return {"verified": existing[1]}
        else:
            with conn.transaction():
                stats.update(seed(params, conn, echo))
        # A committed seed can be reused after a failed payment load. This is safe
        # only for the same parameter hash, with no partially written payment set.
        if not conn.execute("SELECT EXISTS(SELECT FROM srb.payments)").fetchone()[0]:
            with conn.transaction():
                stats.update(payments(params, conn, echo))
                conn.execute("ANALYZE srb.payments")
        stats.update(accounting(params, conn, echo))
        with conn.transaction():
            conn.execute("ANALYZE srb.postings")
            stats.update(state(params, conn, echo))
            stats.update(statements(params, conn, echo))
            stats["checksum"] = compute_and_store(conn)
        stats["seconds"] = round(time.monotonic() - started, 2)
        return stats
    finally:
        conn.execute("SELECT pg_advisory_unlock(2102002)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default="demo", choices=("demo", "50k", "full", "500k"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.seed < 0:
        parser.error("seed must be nonnegative")
    with connect() as db:
        print(run_pipeline(Params(scale_preset=args.profile, seed=args.seed), db))


if __name__ == "__main__":
    main()
