import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import filings as F  # noqa: E402
from workdesk.core import validators as V  # noqa: E402
from workdesk.core.models import Client  # noqa: E402
from workdesk.core.repository import Database  # noqa: E402


def mk(i, name, **kw):
    base = dict(id=i, code=str(i), name=name, client_type="개인", rep_name="대표", vat_type="일반", status="기장",
                wht_type="신고안함", income_types=[], fiscal_month=None)
    base.update(kw)
    return Client(**base)


class FilingRuleTests(unittest.TestCase):
    def titles(self, clients, month, tax=None):
        return [(f.client.name, f.title, f.due.isoformat()) for f in F.filings_for_month(clients, month, tax)]

    def test_withholding_monthly_half_unset(self):
        cs = [mk(1, "월별", wht_type="당월"), mk(2, "반기", wht_type="반기"), mk(3, "미설정", wht_type="미설정"),
              mk(4, "안함", wht_type="신고안함")]
        jan = F.filings_for_month(cs, "2027-01", "원천세")
        self.assertEqual(sorted(f.client.name for f in jan), ["미설정", "반기", "월별"])
        self.assertEqual(jan[0].due, date(2027, 1, 11))                # 1/10 이 일요일 → 월요일
        mar = F.filings_for_month(cs, "2027-03", "원천세")
        self.assertEqual(sorted(f.client.name for f in mar), ["미설정", "월별"])
        self.assertIn("미설정", next(f for f in mar if f.client.name == "미설정").note)
        self.assertEqual(next(f for f in mar if f.client.name == "월별").period, "2027년 2월 지급분")

    def test_payment_statements(self):
        c = mk(1, "가", income_types=["일용", "사업", "근로(상용)", "이자배당"])
        self.assertEqual(len(F.filings_for_month([c], "2027-04", "지급명세서")), 2)      # 일용 + 사업 간이
        feb = [f.title for f in F.filings_for_month([c], "2027-02", "지급명세서")]
        self.assertIn("연간 지급명세서 (이자·배당)", feb)
        mar = [f.title for f in F.filings_for_month([c], "2027-03", "지급명세서")]
        self.assertIn("연간 지급명세서 (근로·사업·퇴직)", mar)
        jul = [f.title for f in F.filings_for_month([c], "2027-07", "지급명세서")]
        self.assertIn("간이지급명세서 (근로소득)", jul)

    def test_vat(self):
        corp = mk(1, "법인", client_type="법인")
        ind = mk(2, "개인")
        simple = mk(3, "간이", vat_type="간이")
        exempt = mk(4, "면세", vat_type="면세")
        cs = [corp, ind, simple, exempt]
        self.assertEqual(sorted(f.client.name for f in F.filings_for_month(cs, "2027-04", "부가가치세")), ["법인"])
        self.assertEqual(sorted(f.client.name for f in F.filings_for_month(cs, "2027-07", "부가가치세")),
                         ["개인", "법인"])
        self.assertEqual(sorted(f.client.name for f in F.filings_for_month(cs, "2027-01", "부가가치세")),
                         ["간이", "개인", "법인"])
        self.assertEqual([f.title for f in F.filings_for_month(cs, "2027-02", "부가가치세")],
                         ["사업장현황신고 (면세 개인)"])
        self.assertEqual(F.filings_for_month([ind], "2027-07", "부가가치세")[0].due, date(2027, 7, 26))  # 일→월

    def test_corporate_tax(self):
        dec = mk(1, "12월", client_type="법인", fiscal_month=12)
        jun = mk(2, "6월", client_type="공익법인", fiscal_month=6)
        self.assertEqual([f.client.name for f in F.filings_for_month([dec, jun], "2027-03", "법인세")], ["12월"])
        self.assertEqual(F.filings_for_month([dec], "2027-03", "법인세")[0].due, date(2027, 3, 31))
        self.assertEqual([f.title for f in F.filings_for_month([dec], "2027-08", "법인세")], ["법인세 중간예납"])
        self.assertEqual([f.client.name for f in F.filings_for_month([dec, jun], "2027-09", "법인세")], ["6월"])
        self.assertEqual(F.filings_for_month([mk(3, "개인")], "2027-03", "법인세"), [])

    def test_income_tax_and_inactive(self):
        cs = [mk(1, "개인"), mk(2, "법인", client_type="법인"), mk(3, "폐업", status="폐업"),
              mk(4, "신고대리", status="신고대리")]
        may = F.filings_for_month(cs, "2027-05", "종합소득세")
        self.assertEqual([f.client.name for f in may], ["개인", "신고대리"])
        self.assertEqual(may[0].due, date(2027, 5, 31))
        self.assertEqual(F.filings_for_month(cs, "2027-06", "종합소득세"), [])

    def test_summary_and_done_storage(self):
        tmp = tempfile.TemporaryDirectory()
        db = Database(os.path.join(tmp.name, "f.db"))
        db.set_password("pw")
        biz = next("100000000" + str(i) for i in range(10) if V.biz_no_checksum_ok("100000000" + str(i)))
        cid = db.add_client(Client(code="1", biz_no=biz, name="가나", client_type="법인", rep_name="홍",
                                   vat_type="일반", status="기장", wht_type="당월", fiscal_month=12))
        cs = db.list_clients()
        fs = F.filings_for_month(cs, "2027-01")
        self.assertEqual({f.tax for f in fs}, {"원천세", "부가가치세"})
        db.set_filing_done(cid, fs[0].key, True, "2027-01-05")
        done = db.done_filings()
        self.assertEqual(done[(cid, fs[0].key)], "2027-01-05")
        s = F.summarize(fs, set(done), today=date(2027, 1, 1))
        self.assertEqual((s[fs[0].tax].total, s[fs[0].tax].done, s[fs[0].tax].left), (1, 1, 0))
        db.set_filing_done(cid, fs[0].key, False)
        self.assertEqual(db.done_filings(), {})
        db.close()
        tmp.cleanup()


class WhtTests(unittest.TestCase):
    def setUp(self):
        from workdesk.core import wht as W
        self.W = W
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "w.db"))
        self.db.set_password("pw")

        def add(code, name, **kw):
            b = next(f"2{code:0>8}" + str(i) for i in range(10) if V.biz_no_checksum_ok(f"2{code:0>8}" + str(i)))
            base = dict(code=code, biz_no=b, name=name, client_type="개인", rep_name="대표", vat_type="일반",
                        status="기장")
            base.update(kw)
            return self.db.add_client(Client(**base))
        self.a = add("1", "가나", wht_type="당월", income_types=["근로(상용)", "사업"])
        self.b = add("2", "다라", wht_type="반기")
        self.c = add("3", "마바", wht_type="신고안함")
        self.d = add("4", "사아", wht_type="당월", status="폐업")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_rows_records_paydays(self):
        W = self.W
        rows = W.rows_for_month(self.db, "2027-03")
        self.assertEqual([r.client.name for r in rows], ["가나"])             # 반기·신고안함·폐업 제외
        self.assertEqual(rows[0].record.kinds, ["근로", "사업"])              # 거래처 소득 종류로 미리 체크
        self.assertFalse(rows[0].saved)
        self.assertEqual(len(W.rows_for_month(self.db, "2027-07")), 2)       # 7월엔 반기도
        self.db.set_wht_payday(self.a, "25")
        rec = rows[0].record
        rec.kinds = ["근로", "퇴직"]
        rec.filed, rec.delivered, rec.memo = True, True, "3월 신고 완료"
        self.db.save_wht_record(rec)
        rows = W.rows_for_month(self.db, "2027-03")
        r = rows[0]
        self.assertTrue(r.saved)
        self.assertEqual((r.payday, r.record.kinds, r.record.filed, r.record.paid, r.record.memo),
                         ("25", ["근로", "퇴직"], True, False, "3월 신고 완료"))
        self.assertFalse(r.done)
        s = W.summarize(rows)
        self.assertEqual((s.total, s.filed, s.delivered, s.paid, s.done), (1, 1, 1, 0, 0))
        self.assertEqual(W.rows_for_month(self.db, "2027-04")[0].record.filed, False)   # 달마다 따로
        self.db.set_wht_payday(self.a, "")
        self.assertEqual(self.db.wht_paydays(), {})
        self.assertEqual((W.payday_text("25"), W.payday_text("말일"), W.payday_text("")), ("25일", "말일", ""))

    def test_board_deadlines(self):
        W = self.W
        dl = W.deadlines("2027-03")
        self.assertEqual(dl["원천세"][0][0], date(2027, 3, 10))
        self.assertEqual([d for d, _ in dl["지급명세서"]], [date(2027, 3, 10), date(2027, 3, 31)])
        self.assertEqual(dl["법인세"][0][0], date(2027, 3, 31))
        self.assertEqual(dl["부가가치세"], [])
        self.assertEqual(W.deadlines("2027-07")["부가가치세"][0][0], date(2027, 7, 26))   # 25일 일요일 → 26일
        self.assertEqual(W.first_deadline("2027-05", "종합소득세")[0], date(2027, 5, 31))
        self.assertIsNone(W.first_deadline("2027-06", "부가가치세"))

if __name__ == "__main__":
    unittest.main()
