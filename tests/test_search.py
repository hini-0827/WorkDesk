import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import search as S  # noqa: E402
from workdesk.core import validators as V  # noqa: E402
from workdesk.core.models import AgencyFee, Client, ClientMemo, Event, Task, WhtRecord  # noqa: E402
from workdesk.core.repository import Database  # noqa: E402


class GlobalSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "s.db"))
        self.db.set_password("pw")
        b = next("1" * 9 + str(i) for i in range(10) if V.biz_no_checksum_ok("1" * 9 + str(i)))
        self.c = self.db.add_client(Client(code="1", biz_no=b, name="한빛 산업", client_type="법인", rep_name="김대표",
                                           vat_type="일반", status="기장", memo="부가세 자료 늦음"))
        self.db.save_event(Event(date="2026-12-10", title="한빛 미팅", client_id=self.c))
        self.db.save_task(Task(title="부가세 자료 받기", due_date="2026-12-11", client_id=self.c))
        self.db.save_memo(ClientMemo(client_id=self.c, memo_date="2026-12-01", content="부가세 예정고지 안내함"))
        self.db.save_agency_fee(AgencyFee(month="2026-12", name="목록밖상회", fee=100000, memo="부가세 신고"))
        self.db.save_wht_record(WhtRecord(client_id=self.c, month="2026-12", memo="부가세 말고 원천세 확인"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_search_everywhere(self):
        hits = S.search(self.db, "부가세")
        kinds = S.count_by_kind(hits)
        self.assertEqual(kinds, {"거래처": 1, "일정": 0, "할 일": 1, "메모": 1, "신고대리 미수": 1, "원천세": 1})
        self.assertEqual(S.first(hits, "메모").target["client_id"], self.c)
        self.assertEqual(S.first(hits, "신고대리 미수").target["month"], "2026-12")

    def test_names_spaces_and_words(self):
        self.assertEqual(S.first(S.search(self.db, "한빛산업"), "거래처").title, "한빛 산업")   # 띄어쓰기 무시
        hits = S.search(self.db, "한빛")
        self.assertEqual(S.count_by_kind(hits)["일정"], 1)                 # 일정 제목
        self.assertEqual(S.count_by_kind(hits)["할 일"], 1)                # 거래처 이름으로도
        self.assertEqual(S.search(self.db, "부가세 예정"), [h for h in S.search(self.db, "부가세 예정")])
        self.assertEqual(len(S.search(self.db, "부가세 예정고지")), 1)     # 모든 단어
        self.assertEqual(S.search(self.db, "   "), [])
        self.assertEqual(S.first(S.search(self.db, "1111"), "거래처").target["client_id"], self.c)   # 사업자번호


if __name__ == "__main__":
    unittest.main()
