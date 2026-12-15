"""세무일정 → 캘린더 신고기한."""
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import taxcal as T  # noqa: E402
from workdesk.core.repository import Database  # noqa: E402

HTML = """<html><body><table><thead><tr><th>월</th><th>일</th><th>일정</th><th>비고</th><th>보내기</th></tr></thead>
<tbody>
<tr><td rowspan="4">12</td><td>10</td><td>원천세 신고 납부</td><td>2026년 11월분</td><td><a>구글캘린더 일정 보내기</a></td></tr>
<tr><td>15</td><td>종합부동산세 납부</td><td>2026년 귀속분</td><td><a>구글캘린더</a></td></tr>
<tr><td>31</td><td>9월 결산법인 법인세 신고 납부</td><td>2025년10월~2026년9월</td><td></td></tr>
<tr><td>31</td><td>금융보험업자 교육세 정기신고</td><td>…</td><td></td></tr>
<tr><td>31</td><td>일용근로소득 지급명세서 제출</td><td>2026년 11월분</td><td></td></tr>
</tbody></table></body></html>"""


class TaxCalTest(unittest.TestCase):
    def test_parse_and_filter(self):
        items = T.parse_nts(HTML, 2026, 12)
        self.assertEqual([(i.day.day, i.title) for i in items][:2],
                         [(10, "원천세 신고 납부"), (15, "종합부동산세 납부")])
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0].note, "2026년 11월분")
        cats = [T.category_of(i.title) for i in items]
        self.assertEqual(cats, ["원천세", "종합부동산세", None, None, "지급명세서"])   # 9월 결산 · 교육세 빼기
        self.assertEqual(T.category_of("법인세 신고 납부 (12월 결산법인)"), "법인세")

    def test_rules_holidays(self):
        items = T.rule_items(2026)
        d = {(i.title, i.note): i.day for i in items}
        self.assertEqual(d[("부가가치세 확정 신고 · 납부", "2026년 1기")], date(2026, 7, 27))      # 7/25 토 → 월
        self.assertEqual(d[("종합소득세 · 개인지방소득세 확정 신고 · 납부", "2025년 귀속")], date(2026, 6, 1))
        self.assertEqual(d[("부가가치세 예정 신고 · 납부", "2026년 2기")], date(2026, 10, 26))
        self.assertEqual(d[("원천세 신고 · 납부", "2026년 1월분")], date(2026, 2, 10))
        self.assertEqual(T.next_business(date(2027, 2, 6)), date(2027, 2, 10))                 # 설 · 대체공휴일
        self.assertEqual(T.next_business(date(2026, 5, 1)), date(2026, 5, 4))                  # 노동절 · 주말

    def test_add_once_and_remove(self):
        tmp = tempfile.TemporaryDirectory()
        db = Database(os.path.join(tmp.name, "a.db"))
        db.set_password("pw")
        try:
            items = T.parse_nts(HTML, 2026, 12)
            n = T.add_to_calendar(db, items, T.default_categories())
            self.assertEqual(n, 2)                                          # 원천세 · 지급명세서 (종부세는 기본 꺼짐)
            self.assertEqual(T.add_to_calendar(db, items, T.default_categories()), 0)   # 두 번 넣지 않음
            evs = db.list_events("2026-12-01", "2026-12-31")
            self.assertTrue(all(e.kind == "deadline" for e in evs))
            self.assertIn("원천세 신고 납부 (2026년 11월분)", [e.title for e in evs])
            self.assertEqual(T.years_to_auto_import(db, date(2026, 12, 15)), [2026, 2027])
            T.mark_imported(db, 2026)
            self.assertEqual(T.years_to_auto_import(db, date(2026, 12, 15)), [2027])
            self.assertEqual(T.remove_year(db, 2026), 2)
            self.assertEqual(T.saved_categories(db), T.default_categories())
        finally:
            db.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
