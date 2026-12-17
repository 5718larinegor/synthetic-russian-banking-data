"""Plan session keys before COPY. Only outgoing/internal user instructions qualify."""

from datetime import datetime, timedelta

from .db import copy_rows
from .payments.quotas import compute
from .rng import rng_for

USER_CHANNELS = ("SBP_APP", "APP_MOBILE", "WEB", "BRANCH", "ATM")
COLS = ["session_id", "client_id", "login_at"]


class Sessions:
    def __init__(self, params, db):
        self.db = db
        self.rng = rng_for("sessions", params.seed, params.period_start)
        self.total = compute(params.scale_preset).sessions_total
        self.owners = dict(db.execute("SELECT account_id,client_id FROM srb.accounts"))
        self.linked = self.eligible = 0
        self.rows = []
        self.params = params

    def assign(self, sender, channel, created):
        if not sender or channel not in USER_CHANNELS:
            return None
        self.eligible += 1
        if self.eligible * 7 // 10 == self.linked:
            return None
        self.linked += 1
        login = datetime.fromisoformat(created) - timedelta(minutes=int(self.rng.integers(1, 60)))
        self.rows.append((self.linked, self.owners[int(sender)], login))
        return self.linked

    def flush(self):
        if self.rows:
            copy_rows(self.db, "srb.sessions", COLS, self.rows)
            self.rows.clear()

    def finish(self):
        if self.linked > self.total:
            raise ValueError("Too many linked sessions")
        self.flush()
        # Stable login-only sample within each customer's relationship.
        self.db.execute(
            """
            INSERT INTO srb.sessions(session_id,client_id,login_at)
            SELECT n, client_id, greatest(relationship_started_at, date '2024-01-01')
                + ((n*103+%s) %% (date '2025-12-31'-greatest(relationship_started_at,date '2024-01-01')+1))::int
                + make_time((7+n%%15)::int,(n%%60)::int,0)
            FROM generate_series(%s::bigint,%s::bigint) n
            JOIN srb.clients ON client_id=1+(n*7919 %% %s)
            ORDER BY n""",
            (self.params.seed, self.linked + 1, self.total, self.params.clients_total),
        )
