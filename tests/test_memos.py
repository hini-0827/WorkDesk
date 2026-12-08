import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core import memos as M  # noqa: E402
from workdesk.core import validators as V  # noqa: E402
from workdesk.core.models import Client, ClientMemo  # noqa: E402
from workdesk.core.repository import Database  # noqa: E402


def biz(p):
    return next(p + str(i) for i in range(10) if V.biz_no_checksum_ok(p + str(i)))


class MemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "m.db"))
        self.db.set_password("pw")
        mk = lambda code, name: self.db.add_client(Client(  # noqa: E731
            code=code, biz_no=biz(f"3{code:0>8}"), name=name, client_type="개인", rep_name="대표" + code,
            vat_type="일반", status="기장", bookkeeping_fee=100000))
        self.a = mk("1", "가나상사")
        self.b = mk("2", "다라상회")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def add(self, cid, d, text, pinned=False, important=False):
        m = ClientMemo(client_id=cid, memo_date=d, content=text, pinned=pinned, important=important)
        self.db.save_memo(m)
        return m

    def test_order_pinned_important_then_date_desc(self):
        n1 = self.add(self.a, "2026-11-01", "일반 오래된")
        n2 = self.add(self.a, "2026-12-05", "일반 최신")
        i1 = self.add(self.a, "2026-10-01", "중요 오래된", important=True)
        i2 = self.add(self.a, "2026-12-01", "중요 최신", important=True)
        p = self.add(self.a, "2026-01-01", "고정", pinned=True)
        order = [m.id for m in M.sort_memos(self.db.list_memos(self.a))]
        self.assertEqual(order, [p.id, i2.id, i1.id, n2.id, n1.id])
        self.assertEqual([M.section(m) for m in M.sort_memos(self.db.list_memos(self.a))],
                         ["고정", "중요", "중요", "메모", "메모"])

    def test_only_one_pinned_per_client(self):
        p1 = self.add(self.a, "2026-12-01", "첫 고정", pinned=True)
        other = self.add(self.b, "2026-12-01", "다른 거래처 고정", pinned=True)
        p2 = self.add(self.a, "2026-12-02", "새 고정", pinned=True)
        pinned = [m.id for m in self.db.list_memos(self.a) if m.pinned]
        self.assertEqual(pinned, [p2.id])
        self.assertTrue(next(m for m in self.db.list_memos(self.b) if m.id == other.id).pinned)
        p1.pinned = True                       # 예전 것을 다시 고정하면 새 것은 해제
        self.db.save_memo(p1)
        self.assertEqual([m.id for m in self.db.list_memos(self.a) if m.pinned], [p1.id])
        self.assertEqual(self.db.memo_counts(), {self.a: 2, self.b: 1})

    def test_search(self):
        self.add(self.a, "2026-12-01", "부가세 신고 자료 요청함")
        self.add(self.a, "2026-11-01", "종소세 상담", important=True)
        self.add(self.b, "2026-12-03", "부가세  예정고지 안내")
        hits = M.search(self.db, M.SearchQuery(keyword="부가세"))
        self.assertEqual([h.client.name for h in hits], ["다라상회", "가나상사"])          # 최신순
        self.assertEqual(len(M.search(self.db, M.SearchQuery(keyword="부가세", client_id=self.a))), 1)
        self.assertEqual(len(M.search(self.db, M.SearchQuery(keyword="부가세 안내"))), 1)    # 모든 단어
        self.assertEqual(len(M.search(self.db, M.SearchQuery(client_name="다라"))), 1)
        self.assertEqual(len(M.search(self.db, M.SearchQuery(date_from="2026-12-01"))), 2)
        self.assertEqual(len(M.search(self.db, M.SearchQuery(important_only=True))), 1)
        self.assertTrue(M.SearchQuery().empty)
        self.assertEqual(M.preview("가" * 100, 10), "가" * 9 + "…")

    def test_cascade_on_client_delete(self):
        self.add(self.b, "2026-12-01", "지울 거래처 메모")
        with self.db.conn:
            self.db.conn.execute("DELETE FROM clients WHERE id=?", (self.b,))
        self.assertEqual(self.db.list_memos(self.b), [])


if __name__ == "__main__":
    unittest.main()
