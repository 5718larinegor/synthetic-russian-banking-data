"""Beta acceptance tests on a completed demo. Mutations always roll back."""

import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from exports.export import CONTRACT
from exports.statements import generate_statement
from generator.db import connect
from generator.payments.plan import convert, split_refund
from validation.independent_checks import CHECKS


class Units(unittest.TestCase):
    def test_refund_remainder(self):
        self.assertEqual(split_refund(10001), (4000, 6001))

    def test_fx_half_kopeck(self):
        self.assertEqual(convert(101, 8050), 8131)

    def test_wrong_db_rejected(self):
        for db in ("", "postgres", "template1", "srb_beta_x dbname=postgres", "srb_repro"):
            with patch.dict(os.environ, SRB_DB=db), self.assertRaises(ValueError):
                connect()

    def test_public_columns(self):
        forbidden = set(
            "inn kpp bic bank_bic bank_account correspondent_account account_number full_name normalized_value ip_address user_agent device_hash cash_out_terminal_bic purpose_text".split()
        )
        self.assertEqual(len(CONTRACT), 23)
        for cols in CONTRACT.values():
            self.assertFalse(forbidden.intersection(cols))


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = connect()
        if cls.db.execute(
            "SELECT scale_preset FROM srb_meta.generation_runs WHERE run_id=1"
        ).fetchone() != ("demo",):
            cls.db.close()
            raise ValueError("These tests require demo")
        cls.checks = {code: q for code, title, q, sample in CHECKS}

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_bad_time_detected(self):
        with self.db.transaction(force_rollback=True):
            self.db.execute(
                "UPDATE srb.payments SET posted_at=created_at-interval '1 second' WHERE payment_id=1"
            )
            self.assertEqual(self.db.execute(self.checks["A1"]).fetchone()[0], 1)

    def test_refund_event_detected(self):
        with self.db.transaction(force_rollback=True):
            self.db.execute("""UPDATE srb.payment_lifecycle_events SET event_at=event_at-interval '1 second'
                WHERE (payment_id,seq)=(SELECT payment_id,seq FROM srb.payment_lifecycle_events
                 WHERE to_status='REFUNDED' ORDER BY payment_id LIMIT 1)""")
            self.assertEqual(self.db.execute(self.checks["A7"]).fetchone()[0], 1)

    def test_statement_before_open(self):
        (aid,) = self.db.execute(
            "SELECT account_id FROM srb.accounts WHERE open_date>'2024-01-02' LIMIT 1"
        ).fetchone()
        with self.db.transaction(force_rollback=True), self.assertRaises(ValueError):
            generate_statement(self.db, aid, date(2024, 1, 1), date(2024, 1, 2))

    def test_exact_acquiring_allocation(self):
        # Independent reconstruction from payment links, in order of ledger lines.
        rows = self.db.execute("""
          WITH sample AS (
            SELECT doc_id,sum(amount) AS gross FROM srb.accounting_doc_payments
            WHERE doc_role='ACQUIRING_SETTLEMENT' GROUP BY doc_id HAVING count(*)=5 ORDER BY doc_id LIMIT 1)
          SELECT dc,amount,gl_account_code,account_id,gross FROM sample JOIN srb.postings USING(doc_id)
          ORDER BY line_no""").fetchall()
        self.assertEqual(len(rows), 3)
        gross = rows[0][4]
        fee = (gross * Decimal("0.02")).quantize(Decimal("0.01"))
        self.assertEqual(
            [(r[0], r[1]) for r in rows], [("DEBIT", gross), ("CREDIT", gross - fee), ("CREDIT", fee)]
        )
        self.assertEqual(rows[0][2], "40911")
        self.assertIsNotNone(rows[1][3])
        self.assertEqual(rows[2][2], "70601")

    def test_internal_fold(self):
        rows = self.db.execute("""
          WITH sample AS (
             SELECT j.doc_id,p.amount AS principal,j.amount AS fee,sender_account_id,receiver_account_id
             FROM srb.accounting_doc_payments j JOIN srb.payments p USING(payment_id)
             JOIN srb.accounting_docs d USING(doc_id)
             WHERE doc_role='FEE' AND d.doc_kind='PAYMENT_ORDER' AND direction='INT' ORDER BY payment_id LIMIT 1)
          SELECT dc,amount,account_id,gl_account_code,principal,fee,sender_account_id,receiver_account_id
          FROM sample JOIN srb.postings USING(doc_id) ORDER BY line_no""").fetchall()
        self.assertEqual(len(rows), 3)
        amount, fee, sender, receiver = rows[0][4:]
        self.assertEqual(
            [r[:3] for r in rows],
            [("DEBIT", amount + fee, sender), ("CREDIT", amount, receiver), ("CREDIT", fee, None)],
        )
        self.assertEqual(rows[2][3], "70601")


if __name__ == "__main__":
    unittest.main()
