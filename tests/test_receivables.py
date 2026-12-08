import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import receivables as R  # noqa: E402
from workdesk.core import validators as V  # noqa: E402
from workdesk.core.models import Client  # noqa: E402
from workdesk.core.repository import Database  # noqa: E402


def biz(p):
    return next(p + str(i) for i in range(10) if V.biz_no_checksum_ok(p + str(i)))


class ReceivableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "r.db"))
        self.db.set_password("pw")
        mk = lambda code, name, status="기장", fee=None: self.db.add_client(Client(  # noqa: E731
            code=code, biz_no=biz(f"1{code:0>8}"), name=name, client_type="개인", rep_name="대표",
            vat_type="일반", status=status, bookkeeping_fee=fee))
        self.a = mk("1", "가나상사", fee=150000)
        self.b = mk("2", "다라상회", fee=220000)
        self.c = mk("3", "신고대리업체", status="신고대리")
        self.d = mk("4", "기장료없음")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_month_rows_targets_bookkeeping_with_fee(self):
        rows = R.build_month(self.db, "2026-12", vat_on=True)
        self.assertEqual([r.client.name for r in rows], ["가나상사", "다라상회"])
        self.assertEqual((rows[0].record.supply, rows[0].record.vat, rows[0].record.total), (150000, 15000, 165000))
        self.assertFalse(rows[0].saved)
        no_vat = R.build_month(self.db, "2026-12", vat_on=False)
        self.assertEqual(no_vat[0].record.total, 150000)
        s = R.summarize(rows)
        self.assertEqual((s.billed, s.paid, s.unpaid, s.not_issued, s.not_created), (407000, 0, 407000, 2, 2))

    def test_create_pay_and_cumulative(self):
        self.assertEqual(R.create_month(self.db, "2026-11", True), 2)
        self.assertEqual(R.create_month(self.db, "2026-11", True), 0)     # 중복 생성 안 함
        nov = {r.client.name: r for r in R.build_month(self.db, "2026-11", True)}
        rec = nov["가나상사"].record
        rec.paid_amount, rec.paid_date = 165000, "2026-11-25"
        rec.invoice_issued, rec.invoice_date = True, "2026-11-10"
        self.db.save_receivable(rec)
        # 12월: 다라상회는 11월 미수가 누적
        dec = {r.client.name: r for r in R.build_month(self.db, "2026-12", True)}
        self.assertEqual(dec["가나상사"].prior_unpaid, 0)
        self.assertEqual(dec["다라상회"].prior_unpaid, 242000)
        self.assertEqual(dec["다라상회"].cumulative_unpaid, 242000 + 242000)

    def test_saved_amount_kept_after_fee_change(self):
        R.create_month(self.db, "2026-10", True)
        c = self.db.get_client(self.a)
        c.bookkeeping_fee = 300000
        self.db.update_client(c)
        oct_rows = {r.client.name: r for r in R.build_month(self.db, "2026-10", True)}
        self.assertEqual(oct_rows["가나상사"].record.supply, 150000)        # 지난 달 금액 유지
        nov_rows = {r.client.name: r for r in R.build_month(self.db, "2026-11", True)}
        self.assertEqual(nov_rows["가나상사"].record.supply, 300000)        # 새 달은 새 기장료

    def test_prior_unpaid_shown_even_if_no_longer_target(self):
        R.create_month(self.db, "2026-09", True)
        c = self.db.get_client(self.b)
        c.status = "폐업"
        self.db.update_client(c)
        rows = {r.client.name: r for r in R.build_month(self.db, "2026-10", True)}
        self.assertIn("다라상회", rows)                                  # 폐업했어도 미수가 남아 표시
        self.assertEqual(rows["다라상회"].cumulative_unpaid, 242000)
        self.db.delete_receivable(self.b, "2026-09")
        self.assertNotIn("다라상회", {r.client.name for r in R.build_month(self.db, "2026-10", True)})

    def test_month_helpers(self):
        self.assertEqual(R.shift_month("2026-12", 1), "2027-01")
        self.assertEqual(R.shift_month("2026-01", -1), "2025-12")
        self.assertEqual(R.vat_of(155555, True), 15555)


if __name__ == "__main__":
    unittest.main()
