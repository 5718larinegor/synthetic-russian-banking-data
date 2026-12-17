"""B1 — scaled payment quotas mirroring spec/09 exactly.

Full-scale values reproduce the spec's arithmetic; demo/50k scale proportionally
(round), with identities re-forced onto the last category so every count is exact.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from ..config import PROJECT_ROOT, SCALE_PRESETS


def _round(n: float) -> int:
    return int(round(n))


def _load() -> dict:
    with open(os.path.join(PROJECT_ROOT, "schema", "params.json"), encoding="utf-8") as fh:
        return json.load(fh)


@dataclass
class Quotas:
    P: int
    S: int
    new_declined: int
    suspended_final: int
    suspended_declined: int
    suspended_posted: int
    F: int
    Q: int
    R: int
    A: int
    X: int
    D: int
    B: int
    # direct pool
    own: int
    intrabank: int
    out_p2p: int
    out_pos: int
    out_budget: int
    cash_out: int
    swift_out: int
    in_p2p: int
    cash_in: int
    # derived
    int_d: int
    out_d: int
    in_d: int
    # refund structure
    refund_chains_two: int
    refund_single: int
    unique_originals: int
    # commissions
    eligible_E: int
    fold_count: int
    standalone_count: int
    # technical docs
    tech_T: int
    tech_gl_only: int
    # sessions
    sessions_total: int
    events_total: int

    @property
    def direct_categories(self):
        return [
            ("OWN", self.own),
            ("INTRABANK", self.intrabank),
            ("OUT_P2P", self.out_p2p),
            ("OUT_POS", self.out_pos),
            ("OUT_BUDGET", self.out_budget),
            ("CASH_OUT", self.cash_out),
            ("SWIFT_OUT", self.swift_out),
            ("IN_P2P", self.in_p2p),
            ("CASH_IN", self.cash_in),
        ]


def compute(scale_preset: str = "full") -> Quotas:
    p = _load()
    target = SCALE_PRESETS[scale_preset]
    s = target / 200000.0

    P = _round(p["payment_totals"]["P"] * s)
    S = _round(p["payment_trajectories"]["S_ever_posted"] * s)
    new_declined = _round(p["payment_trajectories"]["new_declined"] * s)
    suspended_final = _round(p["payment_trajectories"]["suspended_final"] * s)
    suspended_posted = _round(p["payment_trajectories"]["suspended_then_posted"] * s)
    # re-force identity P = S + new_declined + suspended_final + suspended_declined
    suspended_declined = P - S - new_declined - suspended_final

    # refund structure first, then F derived from it so F == 2*chains_two + single exactly
    unique_originals = _round(p["payment_trajectories"]["unique_refund_originals"] * s)
    refund_chains_two = _round(p["payment_trajectories"]["refund_chains_two"] * s)
    refund_single = unique_originals - refund_chains_two
    F = unique_originals + refund_chains_two  # = 2*chains_two + single

    Q = S - F
    R = _round(p["payment_trajectories"]["reversal_R"] * s)
    A = _round(p["primary_payment_type_quotas"]["A_acquiring_in"] * s)
    X = _round(p["primary_payment_type_quotas"]["X_conversion"] * s)
    D = Q - A - X
    B = -(-A // 5)  # ceil(A/5)

    own = _round(p["direct_pool_D_quotas"]["OWN_single_currency"] * s)
    intrabank = _round(p["direct_pool_D_quotas"]["INTRABANK_incl_salary"] * s)
    out_p2p = _round(p["direct_pool_D_quotas"]["OUT_p2p_rekvizity"] * s)
    out_pos = _round(p["direct_pool_D_quotas"]["OUT_POS_external_merchant"] * s)
    out_budget = _round(p["direct_pool_D_quotas"]["OUT_budget"] * s)
    cash_out = _round(p["direct_pool_D_quotas"]["CASH_OUT"] * s)
    swift_out = _round(p["direct_pool_D_quotas"]["SWIFT_OUT"] * s)
    in_p2p = _round(p["direct_pool_D_quotas"]["IN_p2p_rekvizity"] * s)
    # remainder to last category
    cash_in = D - (own + intrabank + out_p2p + out_pos + out_budget + cash_out + swift_out + in_p2p)

    int_d = own + intrabank
    out_d = out_p2p + out_pos + out_budget + cash_out + swift_out
    in_d = in_p2p + cash_in

    eligible_E = int_d + out_d - R - unique_originals
    fold_count = int(eligible_E * p["commissions"]["fold_share"])  # floor per spec/09
    standalone_count = int(eligible_E * p["commissions"]["standalone_share"])  # floor per spec/09

    tech_T = _round(p["technical_docs"]["T_total"] * s)
    tech_gl_only = _round(p["technical_docs"]["gl_only_count"] * s)

    sessions_total = _round(p["sessions"]["total"] * s)

    # events = 2S + suspended_posted + new_declined + 2*suspended_final + 3*suspended_declined + R + F
    events_total = (
        2 * S + suspended_posted + new_declined + 2 * suspended_final + 3 * suspended_declined + R + F
    )

    return Quotas(
        P=P,
        S=S,
        new_declined=new_declined,
        suspended_final=suspended_final,
        suspended_declined=suspended_declined,
        suspended_posted=suspended_posted,
        F=F,
        Q=Q,
        R=R,
        A=A,
        X=X,
        D=D,
        B=B,
        own=own,
        intrabank=intrabank,
        out_p2p=out_p2p,
        out_pos=out_pos,
        out_budget=out_budget,
        cash_out=cash_out,
        swift_out=swift_out,
        in_p2p=in_p2p,
        cash_in=cash_in,
        int_d=int_d,
        out_d=out_d,
        in_d=in_d,
        refund_chains_two=refund_chains_two,
        refund_single=refund_single,
        unique_originals=unique_originals,
        eligible_E=eligible_E,
        fold_count=fold_count,
        standalone_count=standalone_count,
        tech_T=tech_T,
        tech_gl_only=tech_gl_only,
        sessions_total=sessions_total,
        events_total=events_total,
    )
