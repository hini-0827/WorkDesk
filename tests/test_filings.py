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
        self.assertEqual(F.filings_for_month(cs, "2027-02", "부가가치세"), [])
        self.assertEqual([f.title for f in F.filings_for_month(cs, "2027-02", "면세")],      # 면세는 따로
                         ["사업장현황신고 (면세 개인)"])
        self.assertEqual(F.filings_for_month([mk(5, "면세법인", client_type="법인", vat_type="면세")], "2027-02", "면세"), [])
        self.assertEqual(F.TAXES, ["원천세", "지급명세서", "부가가치세", "면세", "법인세", "종합소득세"])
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

    def test_list_from_client_info_and_manual(self):
        """거래처 정보로 자동: 원천세는 신고안함이 아니면(반기는 1·7월만 집계), 폐업·이관은 제외 + 직접 추가."""
        W = self.W
        from workdesk.core.models import FilingTarget
        rows = W.rows_for_month(self.db, "2027-01")
        self.assertEqual([r.name for r in rows], ["가나", "다라"])                # 마바(신고안함)·사아(폐업) 제외
        tid = self.db.save_filing_target(FilingTarget(tax="원천세", name="수동상회", rep_name="박"))   # 직접 추가
        rows = W.rows_for_month(self.db, "2027-01")
        self.assertEqual([r.name for r in rows], ["가나", "다라", "수동상회"])
        self.assertEqual(rows[0].record.kinds, [])                             # 거래처 소득 종류와 연동 안 함 (직접 체크)
        self.assertTrue(rows[2].manual and rows[2].rep_name == "박")
        # 반기 업체(다라)는 매달 리스트에 보이지만 1월·7월 신고분이 아니면 신고·전달·납부 없음 · 집계 안 함 (아래로)
        jul = W.rows_for_month(self.db, "2027-07")
        self.assertEqual([(r.name, r.half_off) for r in jul], [("가나", False), ("다라", False), ("수동상회", False)])
        apr = W.rows_for_month(self.db, "2027-04")
        self.assertEqual([(r.name, r.half_off) for r in apr], [("가나", False), ("수동상회", False), ("다라", True)])
        s = W.summarize(apr)
        self.assertEqual((s.total, s.half_off), (2, 1))
        self.assertEqual(W.summarize(jul).total, 3)
        self.assertEqual(len(W.rows_for_month(self.db, "2027-04", half_filter=False)), 3)
        self.assertEqual(len(self.db.list_filing_targets("원천세")), 3)          # 여러 번 불러도 대상은 한 번만
        # 기록 · 급여일 · 집계 제외
        r = rows[0]
        r.target.pay_day = "25"
        self.db.save_filing_target(r.target)
        r.record.filed = True
        self.db.save_filing_record(r.record)
        man = rows[2]
        man.record.excluded = True
        self.db.save_filing_record(man.record)
        rows = W.rows_for_month(self.db, "2027-01")
        self.assertEqual((rows[0].payday, rows[0].record.filed, rows[0].saved), ("25", True, True))
        self.assertTrue(rows[2].excluded)
        s = W.summarize(rows)
        self.assertEqual((s.total, s.filed, s.excluded), (2, 1, 1))             # 제외한 줄은 세지 않음
        self.assertFalse(W.rows_for_month(self.db, "2027-02")[0].record.filed)   # 달마다 따로
        # 거래처 정보를 신고안함으로 바꾸면 빠지고, 되돌리면 급여일·기록 그대로 다시
        gana = self.db.get_client(self.a)
        gana.wht_type = "신고안함"
        self.db.update_client(gana)
        self.assertNotIn("가나", [r.name for r in W.rows_for_month(self.db, "2027-01")])
        gana.wht_type = "미설정"                                                # 미설정도 올라옴
        self.db.update_client(gana)
        back = next(r for r in W.rows_for_month(self.db, "2027-01") if r.name == "가나")
        self.assertEqual((back.payday, back.record.filed), ("25", True))
        self.db.delete_filing_target(tid)
        self.assertEqual([r.name for r in W.rows_for_month(self.db, "2027-01")], ["가나", "다라"])
        self.assertEqual((W.payday_text("25"), W.payday_text("말일"), W.payday_text("")), ("25일", "말일", ""))

    def test_auto_rules_other_taxes(self):
        """법인 → 법인세, 개인 → 종합소득세, 부가세는 면세·공익법인 제외."""
        W = self.W
        from workdesk.core.models import Client
        import workdesk.core.validators as V

        def add(code, name, **kw):
            b = next(f"3{code:0>8}" + str(i) for i in range(10) if V.biz_no_checksum_ok(f"3{code:0>8}" + str(i)))
            base = dict(code=code, biz_no=b, name=name, client_type="법인", rep_name="대표", vat_type="일반",
                        status="기장", fiscal_month=12)
            base.update(kw)
            return self.db.add_client(Client(**base))
        add("11", "법인상사")
        add("12", "면세법인", vat_type="면세")
        add("13", "공익재단", client_type="공익법인", vat_type="일반")
        add("14", "개인면세", client_type="개인", vat_type="면세", fiscal_month=None)
        names = lambda tax: [r.name for r in W.rows_for_month(self.db, "2027-03", tax)]
        self.assertEqual(names("법인세"), ["공익재단", "면세법인", "법인상사"])
        self.assertEqual(names("종합소득세"), ["가나", "개인면세", "다라", "마바"])     # 개인 (폐업 사아 제외)
        self.assertEqual(names("부가가치세"), ["가나", "다라", "마바", "법인상사"])     # 면세 · 공익법인 제외
        self.assertEqual(names("면세"), ["개인면세"])                                  # 면세 개인사업자만
        self.assertEqual(W.default_period("면세", "2027-02"), (2026, "REG"))
        self.assertEqual(W.default_period("면세", "2027-09"), (2027, "REG"))
        self.assertEqual([r.name for r in W.rows_for_month(self.db, W.period_key(2026, "REG"), "면세")], ["개인면세"])
        c = next(x for x in self.db.list_clients() if x.name == "면세법인")
        self.assertEqual(W.auto_reason(c, "부가가치세"), "부가세 구분이 면세")
        self.assertFalse(W.auto_eligible(c, "지급명세서"))

    def test_migration_from_v117(self):
        """v1.17 에서 쓰던 원천세 대상(신고유형)·급여일·체크가 새 신고 리스트로 옮겨짐."""
        W = self.W
        from workdesk.core.models import WhtRecord
        self.db.set_wht_payday(self.a, "10")
        self.db.save_wht_record(WhtRecord(client_id=self.a, month="2027-01", kinds=["근로"], filed=True, memo="m"))
        self.db._set_meta("schema_version", "10")
        self.db.conn.execute("DELETE FROM filing_targets")
        self.db.conn.commit()
        path = self.db.path
        self.db.close()
        self.db = Database(path)
        self.db.unlock("pw")
        rows = W.rows_for_month(self.db, "2027-01")
        self.assertEqual(sorted(r.name for r in rows), ["가나", "다라"])          # 신고안함·폐업 제외
        a = next(r for r in rows if r.name == "가나")
        self.assertEqual((a.payday, a.record.kinds, a.record.filed, a.record.memo), ("10", ["근로"], True, "m"))
        self.db.close()
        self.db = Database(path)                                                  # 다시 열어도 두 번 옮기지 않음
        self.assertEqual(len(self.db.list_filing_targets("원천세")), 2)

    def test_payment_statements_follow_wht(self):
        W = self.W
        from workdesk.core.models import FilingTarget
        self.assertEqual(W.KINDS, ["근로", "일용", "사업", "퇴직", "기타", "이자배당"])
        self.db.set_client_filing_taxes(self.a, ["원천세"])           # 가나: 근로·사업 (거래처 소득 종류)
        self.db.set_client_filing_taxes(self.b, ["원천세"])           # 다라: 소득 종류 없음
        self.assertEqual(W.ps_rows_for_month(self.db, "2027-01"), [])   # 거래처 소득 종류만으로는 안 올라옴
        gana = next(r for r in W.rows_for_month(self.db, "2027-01") if r.name == "가나")
        gana.record.kinds = ["근로", "사업"]                            # 원천세에서 직접 체크
        self.db.save_filing_record(gana.record)
        ps = W.ps_rows_for_month(self.db, "2027-01")
        self.assertEqual([(r.name, r.kinds, r.derived) for r in ps], [("가나", ["근로", "사업"], True)])
        # 원천세에서 다라에 일용 체크 → 지급명세서에도 자동
        dara = next(r for r in W.rows_for_month(self.db, "2027-01") if r.name == "다라")
        dara.record.kinds = ["일용", "퇴직"]
        self.db.save_filing_record(dara.record)
        ps = W.ps_rows_for_month(self.db, "2027-01")
        self.assertEqual([(r.name, r.kinds) for r in ps], [("가나", ["근로", "사업"]), ("다라", ["일용"])])
        self.assertEqual(W.ps_rows_for_month(self.db, "2027-02")[1:], [])           # 2월 다라는 아직 체크 없음
        # 자동 줄을 제출 체크 → 지급명세서 대상이 만들어지고 기록 저장
        row = ps[1]
        self.assertIsNone(row.target)
        W.ensure_ps_target(self.db, row)
        row.record.filed = True
        self.db.save_filing_record(row.record)
        ps = W.ps_rows_for_month(self.db, "2027-01")
        self.assertTrue(next(r for r in ps if r.name == "다라").record.filed)
        self.assertEqual(len([r for r in ps if r.name == "다라"]), 1)               # 중복 없음
        s = W.ps_summarize(ps)
        self.assertEqual((s.total, s.filed), (2, 1))
        # 신고 대상은 소득별로 센다 (가나: 근로·사업, 다라: 일용), 제출 체크는 원천세에서 체크한 소득에만
        self.assertEqual(s.kind_total, {"근로": 1, "일용": 1, "사업": 1, "기타": 0})
        self.assertEqual((s.targets, s.submitted), (3, 0))
        dara_ps = next(r for r in ps if r.name == "다라")
        self.assertFalse(dara_ps.done)
        dara_ps.record.kinds = ["일용", "근로"]                                       # 근로는 원천세에 없음
        self.db.save_filing_record(dara_ps.record)
        ps = W.ps_rows_for_month(self.db, "2027-01")
        dara_ps = next(r for r in ps if r.name == "다라")
        self.assertEqual((dara_ps.kinds, dara_ps.submitted, dara_ps.done), (["일용"], ["일용"], True))
        s = W.ps_summarize(ps)
        self.assertEqual((s.kind_done["일용"], s.kind_done["근로"], s.submitted), (1, 0, 1))
        # 직접 추가(원천세 없음)
        self.db.save_filing_target(FilingTarget(tax="지급명세서", name="지급만상회", rep_name="최"))
        ps = W.ps_rows_for_month(self.db, "2027-01")
        man = next(r for r in ps if r.name == "지급만상회")
        self.assertFalse(man.derived)
        # 원천세 체크를 풀면 자동 줄은 빠짐 (대상이 만들어진 경우엔 지급명세서 리스트에 남음)
        gana = next(r for r in W.rows_for_month(self.db, "2027-01") if r.name == "가나")
        gana.record.kinds = ["퇴직"]
        self.db.save_filing_record(gana.record)
        self.assertNotIn("가나", [r.name for r in W.ps_rows_for_month(self.db, "2027-01")])

    def test_payment_statements_annual(self):
        """월별에 한 번이라도 신고내역이 있으면 연간에, 연간 체크는 소득별로 저장."""
        W = self.W
        self.assertEqual(W.PS_ANNUAL_KINDS, ["근로", "의료비", "사업", "기타", "퇴직", "이자배당"])
        self.assertEqual(W.annual_months(2027)[0], "2027-02")
        self.assertEqual(W.annual_months(2027)[-1], "2028-01")
        self.assertEqual((W.default_annual_year("2028-02"), W.default_annual_year("2027-08")), (2027, 2027))
        gana = self.db.get_client(self.a)
        gana.wht_type = "신고안함"                                    # 가나는 빼고 다라만 본다
        self.db.update_client(gana)
        self.assertEqual(W.ps_annual_rows(self.db, 2027, upto="2028-01"), [])   # 다라: 소득 종류 없음 → 월별에 안 나옴
        dara = next(r for r in W.rows_for_month(self.db, "2027-05", half_filter=False) if r.name == "다라")
        dara.record.kinds = ["일용"]                                  # 5월 신고분(4월 지급)에만 일용
        self.db.save_filing_record(dara.record)
        rows = W.ps_annual_rows(self.db, 2027, upto="2028-01")
        self.assertEqual([(r.name, r.months, r.monthly_kinds) for r in rows], [("다라", ["2027-05"], ["일용"])])
        self.assertEqual(W.ps_annual_rows(self.db, 2027, upto="2027-04"), [])     # 아직 오지 않은 달은 안 셈
        self.assertEqual(W.ps_annual_rows(self.db, 2026, upto="2028-01"), [])     # 다른 귀속연도
        row = rows[0]
        row.record.kinds = ["퇴직", "근로"]
        W.save_annual(self.db, row)
        again = W.ps_annual_rows(self.db, 2027, upto="2028-01")[0]
        self.assertEqual(again.record.kinds, ["근로", "퇴직"])
        self.assertEqual(again.record.month, "2027-AN")
        self.assertEqual(len([r for r in W.ps_annual_rows(self.db, 2027, upto="2028-01") if r.name == "다라"]), 1)
        self.assertEqual(W.ps_rows_for_month(self.db, "2027-05")[0].record.kinds, [])   # 월별 기록은 그대로

    def test_periods_amounts_and_prepaid(self):
        """부가세 1기 예정~2기 확정 · 법인세/종소세 중간예납 · 정기신고, 납부 금액 · 기납부 불러오기."""
        W = self.W
        self.assertEqual([n for _c, n in W.PERIODS["부가가치세"]], ["1기 예정", "1기 확정", "2기 예정", "2기 확정"])
        self.assertEqual([n for _c, n in W.PERIODS["법인세"]], ["중간예납", "정기신고"])
        self.assertEqual(W.default_period("부가가치세", "2027-01"), (2026, "V2F"))
        self.assertEqual(W.default_period("부가가치세", "2027-04"), (2027, "V1P"))
        self.assertEqual(W.default_period("부가가치세", "2027-07"), (2027, "V1F"))
        self.assertEqual(W.default_period("부가가치세", "2027-10"), (2027, "V2P"))
        self.assertEqual(W.default_period("법인세", "2027-03"), (2026, "REG"))
        self.assertEqual(W.default_period("법인세", "2027-08"), (2027, "MID"))
        self.assertEqual(W.default_period("종합소득세", "2027-05"), (2026, "REG"))
        self.assertEqual(W.default_period("종합소득세", "2027-11"), (2027, "MID"))
        self.assertEqual((W.parse_amount("1,234,000원"), W.parse_amount(""), W.parse_amount("-500")), (1234000, 0, -500))
        # 1기 예정에 납부 금액(예정고지) → 1기 확정 기납부로 불러오기
        pk = W.period_key(2027, "V1P")
        rows = W.rows_for_month(self.db, pk, "부가가치세")
        gana = next(r for r in rows if r.name == "가나")
        gana.record.pay_amount = 1_500_000
        self.db.save_filing_record(gana.record)
        again = next(r for r in W.rows_for_month(self.db, pk, "부가가치세") if r.name == "가나")
        self.assertEqual(again.record.pay_amount, 1_500_000)                    # 저장됨
        self.assertEqual(W.amount_totals(W.rows_for_month(self.db, pk, "부가가치세")), (1_500_000, 0))
        self.assertEqual(W.pull_prepaid(self.db, "부가가치세", 2027, "V1F"), 1)
        fk = W.period_key(2027, "V1F")
        conf = next(r for r in W.rows_for_month(self.db, fk, "부가가치세") if r.name == "가나")
        self.assertEqual((conf.record.prepaid_amount, conf.record.pay_amount), (1_500_000, 0))
        # 이미 적은 기납부는 그대로 (덮어쓰기는 overwrite=True)
        conf.record.prepaid_amount = 999
        self.db.save_filing_record(conf.record)
        self.assertEqual(W.pull_prepaid(self.db, "부가가치세", 2027, "V1F"), 0)
        self.assertEqual(W.pull_prepaid(self.db, "부가가치세", 2027, "V1F", overwrite=True), 1)
        self.assertEqual(W.pull_prepaid(self.db, "부가가치세", 2027, "V1P"), 0)  # 예정은 불러올 곳 없음
        # 종합소득세: 중간예납 → 정기신고
        mid = next(r for r in W.rows_for_month(self.db, W.period_key(2026, "MID"), "종합소득세") if r.name == "가나")
        mid.record.pay_amount = 300_000
        self.db.save_filing_record(mid.record)
        self.assertEqual(W.pull_prepaid(self.db, "종합소득세", 2026, "REG"), 1)
        reg = next(r for r in W.rows_for_month(self.db, W.period_key(2026, "REG"), "종합소득세") if r.name == "가나")
        self.assertEqual(reg.record.prepaid_amount, 300_000)

    def test_amount_columns_added_to_old_file(self):
        """예전 데이터 파일(금액 칸 없음)을 열면 칸이 더해지고 기존 기록은 그대로."""
        path = self.db.path
        self.db.close()
        import sqlite3
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE fr_old AS SELECT target_id, month, kinds, filed, delivered, paid, skipped, memo,"
                    " updated_at FROM filing_records")
        con.execute("DROP TABLE filing_records")
        con.execute("ALTER TABLE fr_old RENAME TO filing_records")
        con.commit()
        con.close()
        self.db = Database(path)
        cols = {r["name"] for r in self.db.conn.execute("PRAGMA table_info(filing_records)")}
        self.assertTrue({"pay_amount", "prepaid_amount"} <= cols)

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
        self.assertEqual(W.deadlines("2027-02")["면세"], [(date(2027, 2, 10), "사업장현황신고")])
        self.assertEqual(W.deadlines("2027-02")["부가가치세"], [])



class PaydayTests(unittest.TestCase):
    def test_next_month_payday(self):
        from workdesk.core import wht as W
        self.assertEqual(W.payday_text("25"), "25일")
        self.assertEqual(W.payday_text("말일"), "말일")
        self.assertEqual(W.payday_text("익10"), "익월 10일")
        self.assertEqual(W.payday_text("익말일"), "익월 말일")
        self.assertEqual(W.payday_text(""), "")
        self.assertEqual(W.split_payday("익말일"), (True, "말일"))
        self.assertEqual(W.split_payday("5"), (False, "5"))
        self.assertEqual(W.join_payday(True, "10"), "익10")
        self.assertEqual(W.join_payday(True, ""), "")
        self.assertIn("익31", W.PAYDAY_CHOICES)


if __name__ == "__main__":
    unittest.main()
