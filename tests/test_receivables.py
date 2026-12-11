import os
import sqlite3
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
        self.path = os.path.join(self.tmp.name, "r.db")
        self.db = Database(self.path)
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

    def test_fee_is_total_billed(self):
        rows = R.build_month(self.db, "2026-12")
        self.assertEqual([r.client.name for r in rows], ["가나상사", "다라상회"])
        self.assertEqual((rows[0].record.fee, rows[0].record.total), (150000, 150000))   # 부가세 안 더함
        s = R.summarize(rows)
        # 청구 전에는 집계에 넣지 않음 (이달 청구한 곳만)
        self.assertEqual((s.billed, s.paid, s.unpaid, s.not_issued, s.not_created), (0, 0, 0, 0, 2))
        R.bill_rows(self.db, rows[:1])
        s = R.summarize(R.build_month(self.db, "2026-12"))
        self.assertEqual((s.billed, s.unpaid, s.not_issued, s.not_created, s.billed_count), (150000, 150000, 1, 1, 1))
        R.create_month(self.db, "2026-12")
        s = R.summarize(R.build_month(self.db, "2026-12"))
        self.assertEqual((s.billed, s.paid, s.unpaid, s.not_issued, s.not_created), (370000, 0, 370000, 2, 0))
        # 전월 대비
        self.assertEqual(R.diff_text(370000, 300000), "전월 대비 ▲70,000원 (+23%)")
        self.assertEqual(R.diff_text(100, 200), "전월 대비 ▼100원 (-50%)")
        self.assertEqual(R.diff_text(5, 5), "전월과 같음")
        self.assertEqual(R.diff_text(5, 0), "전월 대비 ▲5원")

    def test_adjust_carried_through_year(self):
        """한 해 중 입력한 조정료는 12월까지 뒤의 달에도 보이고(입금일·입금액 포함), 청구·미수는 입력한 달에만."""
        from workdesk.core.models import Receivable as _Rv
        rec = _Rv(client_id=self.a, month="2026-01", supply=150000, adjust_amount=300000,
                  adjust_paid_amount=100000, adjust_paid_date="2026-01-20")
        self.db.save_receivable(rec)
        for m in ("2026-02", "2026-07", "2026-12"):
            row = R.find_row(R.build_month(self.db, m), self.a)
            self.assertTrue(row.adjust_carried, m)
            self.assertEqual((row.adj_record.month, row.adj_record.adjust_amount,
                              row.adj_record.adjust_paid_amount, row.adj_record.adjust_paid_date),
                             ("2026-01", 300000, 100000, "2026-01-20"))
            self.assertEqual(row.record.adjust_amount, 0)                     # 이 달 청구에는 넣지 않음
        jan = R.find_row(R.build_month(self.db, "2026-01"), self.a)
        self.assertFalse(jan.adjust_carried)
        self.assertIs(jan.adj_record, jan.record)
        R.create_month(self.db, "2026-03")
        rows = R.build_month(self.db, "2026-03")
        self.assertEqual(R.summarize(rows).billed, 370000)                     # 조정료를 두 번 세지 않음
        self.assertFalse(R.find_row(R.build_month(self.db, "2027-01"), self.a).adjust_carried)   # 해가 바뀌면 끝
        self.assertFalse(R.find_row(R.build_month(self.db, "2025-12"), self.a).adjust_carried)
        # 다른 달에 새 조정료를 넣으면 그 뒤로는 새 조정료
        may = _Rv(client_id=self.a, month="2026-05", supply=150000, adjust_amount=50000)
        self.db.save_receivable(may)
        self.assertEqual(R.find_row(R.build_month(self.db, "2026-04"), self.a).adj_record.adjust_amount, 300000)
        self.assertEqual(R.find_row(R.build_month(self.db, "2026-08"), self.a).adj_record.adjust_amount, 50000)

    def test_bill_and_unbill_rows(self):
        rows = R.build_month(self.db, "2026-12")
        self.assertEqual(R.bill_rows(self.db, [R.find_row(rows, self.a)]), 1)
        rows = R.build_month(self.db, "2026-12")
        self.assertTrue(R.find_row(rows, self.a).saved)
        self.assertFalse(R.find_row(rows, self.b).saved)
        self.assertEqual(R.bill_rows(self.db, rows), 1)                        # 이미 청구한 곳은 건너뜀
        rows = R.build_month(self.db, "2026-12")
        self.assertEqual(R.unbill_rows(self.db, [R.find_row(rows, self.b)]), 1)
        rows = R.build_month(self.db, "2026-12")
        self.assertFalse(R.find_row(rows, self.b).saved)
        self.assertEqual(R.unbill_rows(self.db, [R.find_row(rows, self.b)]), 0)
        self.assertEqual({r.client_id for r in self.db.list_receivables(month="2026-12")}, {self.a})

    def test_delete_clients_cascades(self):
        from workdesk.core.models import ClientMemo, Receivable as _Rv
        self.db.save_receivable(_Rv(client_id=self.a, month="2026-12", supply=150000))
        self.db.save_memo(ClientMemo(client_id=self.a, memo_date="2026-12-01", content="메모"))
        self.assertEqual(self.db.delete_clients([self.a, self.b]), 2)
        self.assertEqual({c.name for c in self.db.list_clients()}, {"신고대리업체", "기장료없음"})
        self.assertEqual(self.db.list_receivables(month="2026-12"), [])
        self.assertEqual(self.db.list_memos(self.a), [])
        self.assertEqual(self.db.delete_clients([]), 0)

    def test_status_groups(self):
        e = self.db.add_client(Client(code="5", biz_no=biz("100000005"), name="폐업상사", client_type="개인",
                                      rep_name="대표", vat_type="일반", status="폐업"))
        self.assertEqual(R.GROUP_NAMES, ["기장", "신고대리", "폐업/이관"])
        # 기장: 상태가 기장인 곳만 (기장료 없는 곳은 청구 기록이 없으면 안 보임)
        self.assertEqual([r.client.name for r in R.build_month(self.db, "2026-12", "기장")], ["가나상사", "다라상회"])
        # 신고대리: 청구 기록이 없으면 월 청구 목록에는 안 나옴 (내역은 직접 추가)
        self.assertEqual(R.build_month(self.db, "2026-12", "신고대리"), [])
        self.assertEqual(R.create_month(self.db, "2026-12", "신고대리"), 0)
        from workdesk.core.models import Receivable as _Rv
        rec = _Rv(client_id=self.c, month="2026-12")
        rec.supply = 330000
        self.db.save_receivable(rec)
        self.assertEqual(R.find_row(R.build_month(self.db, "2026-12", "신고대리"), self.c).record.unpaid, 330000)
        self.assertIsNone(R.find_row(R.build_month(self.db, "2026-12", "기장"), self.c))
        # 폐업/이관: 청구 기록이나 남은 미수가 있을 때만
        self.assertEqual(R.build_month(self.db, "2026-12", "폐업/이관"), [])
        from workdesk.core.models import Receivable
        self.db.save_receivable(Receivable(client_id=e, month="2026-11", supply=100000))
        rows = R.build_month(self.db, "2026-12", "폐업/이관")
        self.assertEqual([(r.client.name, r.cumulative_unpaid) for r in rows], [("폐업상사", 100000)])
        yrows, ys = R.build_year(self.db, 2026, "폐업/이관")
        self.assertEqual((len(yrows), ys.unpaid), (1, 100000))
        irows, _ = R.build_year_invoices(self.db, 2026, "신고대리")
        self.assertEqual([r.client.name for r in irows], ["신고대리업체"])
        # 전체(None)는 예전과 같음
        self.assertEqual(len(R.build_month(self.db, "2026-12")), 4)

    def test_excel_report(self):
        import openpyxl
        from workdesk.core import receivables_excel as X
        R.create_month(self.db, "2026-12")
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        rec.adjust_amount, rec.invoice_issued, rec.invoice_date = 50000, True, "2026-12-05"
        rec.paid_amount, rec.paid_date = 150000, "2026-12-10"
        self.db.save_receivable(rec)
        p = os.path.join(self.tmp.name, X.default_filename("기장", month="2026-12"))
        self.assertTrue(p.endswith("미수관리_기장_2026년12월.xlsx"))
        n = X.export_month(p, R.build_month(self.db, "2026-12", "기장"), "2026-12", "기장")
        self.assertEqual(n, 2)
        ws = openpyxl.load_workbook(p).active
        cells = [[c.value for c in r] for r in ws.iter_rows()]
        flat = [v for r in cells for v in r if v is not None]
        self.assertIn("2026년 12월 미수 관리 (기장)", flat)
        head = next(r for r in cells if r and r[0] == "No")
        self.assertEqual(head[4], "기장료")
        ga = next(r for r in cells if r[1] == "가나상사")
        self.assertEqual((ga[4], ga[5], ga[9], ga[14]), (150000, "발급", 50000, 50000))
        total = next(r for r in cells if r[1] == "합계")
        self.assertEqual(total[14], 50000 + 220000)
        self.assertFalse(any("9001" in str(v) for v in flat))       # 주민번호 같은 민감정보 없음
        # 신고대리: 금액 없는 빈 행은 빼고, 칸 이름은 수수료
        p2 = os.path.join(self.tmp.name, "s.xlsx")
        self.assertEqual(X.export_month(p2, R.build_month(self.db, "2026-12", "신고대리"), "2026-12", "신고대리"), 0)
        self.assertIn("수수료", [c.value for r in openpyxl.load_workbook(p2).active.iter_rows() for c in r])
        # 연간: 두 시트
        p3 = os.path.join(self.tmp.name, X.default_filename("폐업/이관", year=2026))
        self.assertTrue(p3.endswith("미수관리_폐업-이관_2026년_연간.xlsx"))
        X.export_year(p3, self.db, 2026, "기장")
        wb = openpyxl.load_workbook(p3)
        self.assertEqual(wb.sheetnames, ["연간 미수", "세금계산서 대조"])
        inv = [[c.value for c in r] for r in wb["세금계산서 대조"].iter_rows()]
        ga = next(r for r in inv if r[1] == "가나상사")
        self.assertEqual(ga[2 + 11], "일부")                     # 12월: 기장료만 발급
        self.assertEqual(ga[16], 50000)

    def test_agency_entries(self):
        from workdesk.core.models import AgencyFee, Receivable
        # 직접 추가: 거래처 목록에 없는 상호도 가능, 같은 거래처 같은 달 여러 건도 가능
        a1 = AgencyFee(month="2026-11", client_id=self.c, name="신고대리업체", rep_name="대표", fee=300000)
        a2 = AgencyFee(month="2026-12", name="목록에없는상회", rep_name="김", fee=100000, paid_amount=40000,
                       paid_date="2026-12-10", invoice_issued=True, invoice_date="2026-12-01", memo="종소세")
        a3 = AgencyFee(month="2026-12", client_id=self.c, name="신고대리업체", rep_name="대표", fee=50000)
        for a in (a1, a2, a3):
            self.db.save_agency_fee(a)
        self.assertIsNotNone(a2.id)
        rows, s = R.build_agency_month(self.db, "2026-12")
        self.assertEqual([r.name for r in rows], ["목록에없는상회", "신고대리업체"])
        self.assertEqual((rows[0].invoice, rows[0].unpaid, rows[1].invoice), ("발급", 60000, "미발급"))
        self.assertEqual((s.billed, s.paid, s.unpaid, s.cumulative_unpaid, s.not_issued),
                         (150000, 40000, 110000, 410000, 1))
        # 수정·삭제
        a2.paid_amount = 100000
        self.db.save_agency_fee(a2)
        self.assertEqual(R.build_agency_month(self.db, "2026-12")[1].unpaid, 50000)
        # 상태가 신고대리인 거래처의 예전 방식 기록도 함께
        self.db.save_receivable(Receivable(client_id=self.c, month="2026-12", supply=70000, adjust_amount=30000,
                                           invoice_issued=True))
        rows, s = R.build_agency_month(self.db, "2026-12")
        self.assertEqual(rows[0].legacy.client.id, self.c)
        self.assertEqual((rows[0].fee, rows[0].invoice, rows[0].unpaid), (100000, "일부", 100000))
        # 기장 페이지에는 안 나옴
        self.assertIsNone(R.find_row(R.build_month(self.db, "2026-12", "기장"), self.c))
        # 연간: 거래처와 연결된 건은 한 줄로, 상호만 있는 건 상호별로
        yrows, ys = R.build_year(self.db, 2026, "신고대리")
        self.assertEqual(sorted(y.client.name for y in yrows), ["목록에없는상회", "신고대리업체"])
        sd = next(y for y in yrows if y.client.name == "신고대리업체")
        self.assertEqual((sd.monthly_unpaid[10], sd.monthly_unpaid[11], sd.billed), (300000, 150000, 450000))
        irows, si = R.build_year_invoices(self.db, 2026, "신고대리")
        self.assertEqual((si.billed, si.issued), (550000, 170000))
        self.db.delete_agency_fee(a1.id)
        self.assertEqual(len(self.db.list_agency_fees()), 2)
        self.assertEqual(R.find_client_by_name(self.db.list_clients(), " 신고 대리업체").id, self.c)
        # 기장 페이지 연간은 신고대리 내역을 포함하지 않음
        self.assertEqual(R.build_year(self.db, 2026, "기장")[1].billed, 0)

    def test_adjustment_fee_and_separate_invoice(self):
        R.create_month(self.db, "2026-12")
        row = R.find_row(R.build_month(self.db, "2026-12"), self.a)
        rec = row.record
        rec.adjust_amount = 300000
        rec.invoice_issued, rec.invoice_date = True, "2026-12-05"
        self.db.save_receivable(rec)
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        self.assertEqual((rec.fee, rec.adjust_amount, rec.total), (150000, 300000, 450000))
        self.assertEqual(R.not_issued_count(rec), 1)          # 조정료 세금계산서만 미발급
        rec.adjust_invoice_issued, rec.adjust_invoice_date = True, "2026-12-06"
        rec.paid_amount, rec.paid_date = 150000, "2026-12-20"               # 기장료 입금
        rec.adjust_paid_amount, rec.adjust_paid_date = 100000, "2026-12-22"  # 조정료 일부 입금
        self.db.save_receivable(rec)
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        self.assertEqual((R.not_issued_count(rec), rec.fee_unpaid, rec.adjust_unpaid, rec.unpaid, rec.paid_total),
                         (0, 0, 200000, 200000, 250000))
        self.assertEqual((rec.paid_date, rec.adjust_paid_date), ("2026-12-20", "2026-12-22"))

    def test_old_combined_payment_split_on_upgrade(self):
        """예전(하나로 합친) 입금액은 업그레이드 시 기장료 입금 + 조정료 입금으로 나뉜다."""
        R.create_month(self.db, "2026-12")
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        rec.adjust_amount, rec.paid_amount, rec.paid_date = 300000, 200000, "2026-12-20"
        self.db.save_receivable(rec)
        self.db.close()
        conn = sqlite3.connect(self.path)
        conn.execute("UPDATE meta SET value='4' WHERE key='schema_version'")
        conn.commit()
        conn.close()
        self.db = Database(self.path)
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        self.assertEqual((rec.paid_amount, rec.adjust_paid_amount, rec.adjust_paid_date, rec.unpaid),
                         (150000, 50000, "2026-12-20", 250000))

    def test_create_pay_and_cumulative(self):
        self.assertEqual(R.create_month(self.db, "2026-11"), 2)
        self.assertEqual(R.create_month(self.db, "2026-11"), 0)     # 중복 생성 안 함
        nov = {r.client.name: r for r in R.build_month(self.db, "2026-11")}
        rec = nov["가나상사"].record
        rec.paid_amount, rec.paid_date = 150000, "2026-11-25"
        self.db.save_receivable(rec)
        dec = {r.client.name: r for r in R.build_month(self.db, "2026-12")}
        self.assertEqual(dec["가나상사"].prior_unpaid, 0)
        self.assertEqual(dec["다라상회"].prior_unpaid, 220000)
        self.assertEqual(dec["다라상회"].cumulative_unpaid, 440000)

    def test_saved_amount_kept_after_fee_change(self):
        R.create_month(self.db, "2026-10")
        c = self.db.get_client(self.a)
        c.bookkeeping_fee = 300000
        self.db.update_client(c)
        self.assertEqual(R.find_row(R.build_month(self.db, "2026-10"), self.a).record.fee, 150000)
        self.assertEqual(R.find_row(R.build_month(self.db, "2026-11"), self.a).record.fee, 300000)

    def test_year_totals(self):
        for m in ("2026-01", "2026-02", "2026-03"):
            R.create_month(self.db, m)
        feb = R.find_row(R.build_month(self.db, "2026-02"), self.a).record
        feb.paid_amount = 150000
        feb.adjust_amount = 500000
        self.db.save_receivable(feb)
        R.create_month(self.db, "2025-12")                       # 다른 해는 제외
        rows, s = R.build_year(self.db, 2026)
        by = {r.client.name: r for r in rows}
        self.assertEqual(by["가나상사"].monthly_unpaid[:4], [150000, 500000, 150000, None])
        self.assertEqual(by["가나상사"].unpaid, 800000)
        self.assertEqual(by["다라상회"].unpaid, 660000)
        self.assertEqual((s.billed, s.paid, s.unpaid, s.unpaid_clients), (1610000, 150000, 1460000, 2))
        self.assertEqual(s.monthly_unpaid[1], 720000)

    def test_prior_unpaid_shown_even_if_no_longer_target(self):
        R.create_month(self.db, "2026-09")
        c = self.db.get_client(self.b)
        c.status = "폐업"
        self.db.update_client(c)
        rows = {r.client.name: r for r in R.build_month(self.db, "2026-10")}
        self.assertEqual(rows["다라상회"].cumulative_unpaid, 220000)
        self.db.delete_receivable(self.b, "2026-09")
        self.assertNotIn("다라상회", {r.client.name for r in R.build_month(self.db, "2026-10")})

    def test_old_auto_vat_removed_on_upgrade(self):
        """v1.4.0에서 자동으로 더한 부가세 10%는 업그레이드 시 없어져 기장료=총 청구액이 된다."""
        R.create_month(self.db, "2026-12")
        self.db.close()
        conn = sqlite3.connect(self.path)
        conn.execute("UPDATE receivables SET vat = supply / 10")
        conn.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
        conn.commit()
        conn.close()
        self.db = Database(self.path)
        rec = R.find_row(R.build_month(self.db, "2026-12"), self.a).record
        self.assertEqual((rec.vat, rec.total), (0, 150000))

    def test_year_invoice_reconciliation(self):
        R.create_month(self.db, "2026-01")
        R.create_month(self.db, "2026-02")
        jan = R.find_row(R.build_month(self.db, "2026-01"), self.a).record
        jan.invoice_issued = True
        jan.adjust_amount = 300000            # 조정료는 미발급
        self.db.save_receivable(jan)
        rows, s = R.build_year_invoices(self.db, 2026)
        a = next(r for r in rows if r.client.id == self.a)
        self.assertEqual((a.months[0].billed, a.months[0].issued, a.months[0].unissued), (450000, 150000, 300000))
        self.assertEqual((a.billed, a.issued, a.unissued), (600000, 150000, 450000))
        self.assertIsNone(a.months[2])
        self.assertEqual((s.billed, s.issued, s.unissued, s.unissued_count), (1040000, 150000, 890000, 4))

    def test_month_helpers(self):
        self.assertEqual(R.shift_month("2026-12", 1), "2027-01")
        self.assertEqual(R.shift_month("2026-01", -1), "2025-12")


if __name__ == "__main__":
    unittest.main()
