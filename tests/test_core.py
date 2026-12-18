import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from openpyxl import Workbook, load_workbook  # noqa: E402

from workdesk.core import excel_io, query, recurrence, validators as V  # noqa: E402
from workdesk.core.models import Client, Event, Task  # noqa: E402
from workdesk.core.repository import Database, DuplicateError, LockedError  # noqa: E402


def make_biz(prefix9: str) -> str:
    """앞 9자리에 맞는 검증번호를 붙여 유효한 사업자번호를 만든다."""
    for last in range(10):
        d = prefix9 + str(last)
        if V.biz_no_checksum_ok(d):
            return d
    raise AssertionError


def client(**kw) -> Client:
    base = dict(code="A001", biz_no=make_biz("123456789"), name="가나상사", client_type="개인",
                rep_name="홍길동", vat_type="일반", status="기장")
    base.update(kw)
    return Client(**base)


class ValidatorTests(unittest.TestCase):
    def test_known_valid_biz_no(self):
        # 공개된 대기업 사업자번호
        self.assertTrue(V.biz_no_checksum_ok("1248100998"))
        self.assertFalse(V.biz_no_checksum_ok("1248100997"))

    def test_biz_no_format(self):
        self.assertEqual(V.check_biz_no("124-81-00998"), ("1248100998", None))
        self.assertIsNotNone(V.check_biz_no("12345")[1])
        self.assertEqual(V.format_biz_no("1248100998"), "124-81-00998")

    def test_rrn(self):
        self.assertIsNone(V.check_rrn("900101-1234567")[1])
        self.assertIsNotNone(V.check_rrn("901301-1234567")[1])
        self.assertEqual(V.mask_rrn("9001011234567"), "900101-1******")

    def test_corp_only_fields_cleared_for_individual(self):
        c = client(corp_reg_no="1101111234567", fiscal_month=12)
        self.assertEqual(V.validate_client(c), [])
        self.assertEqual(c.corp_reg_no, "")
        self.assertIsNone(c.fiscal_month)

    def test_corp_cannot_be_simplified_vat(self):
        c = client(client_type="법인", vat_type="간이")
        self.assertIn("vat_type", [f for f, _ in V.validate_client(c)])

    def test_bookkeeping_fee(self):
        c = client(status="기장", bookkeeping_fee=150000)
        self.assertEqual(V.validate_client(c), [])
        self.assertEqual(c.bookkeeping_fee, 150000)
        c = client(status="신고대리", bookkeeping_fee=150000)
        self.assertEqual(V.validate_client(c), [])
        self.assertIsNone(c.bookkeeping_fee)          # 기장이 아니면 저장 안 함
        c = client(status="기장", bookkeeping_fee="15만")
        self.assertIn("bookkeeping_fee", [f for f, _ in V.validate_client(c)])
        self.assertEqual(V.parse_fee("150,000원"), (150000, None))
        self.assertEqual(V.parse_fee(""), (None, None))
        self.assertIsNotNone(V.parse_fee("abc")[1])
        self.assertEqual(V.format_fee(1500000), "1,500,000")

    def test_public_corp_uses_corp_fields(self):
        c = client(client_type="공익법인", vat_type="면세", corp_reg_no="1101111234567", fiscal_month=12)
        self.assertEqual(V.validate_client(c), [])
        self.assertEqual((c.corp_reg_no, c.fiscal_month), ("1101111234567", 12))

    def test_required(self):
        errs = {f for f, _ in V.validate_client(Client())}
        self.assertTrue({"code", "biz_no", "name", "client_type", "rep_name"} <= errs)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")
        self.db = Database(self.path)
        self.db.set_password("pw-1234!")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_rrn_encrypted_at_rest_and_persisted(self):
        c = client(rrn="9001011234567")
        V.validate_client(c)
        cid = self.db.add_client(c)
        self.db.close()
        raw_conn = sqlite3.connect(self.path)
        raw = raw_conn.execute("SELECT rrn_enc FROM clients").fetchone()[0]
        raw_conn.close()  # Windows는 열린 파일을 지울 수 없으므로 반드시 닫는다
        self.assertNotIn("900101", raw)
        with open(self.path, "rb") as f:
            self.assertNotIn(b"9001011234567", f.read())
        # 재실행 시 잘못된 비밀번호 거부, 올바른 비밀번호로 복호화
        db2 = Database(self.path)
        self.assertFalse(db2.unlock("wrong"))
        with self.assertRaises(LockedError):
            db2.get_rrn(cid)
        self.assertTrue(db2.unlock("pw-1234!"))
        self.assertEqual(db2.get_rrn(cid), "9001011234567")
        self.assertTrue(db2.get_client(cid).has_rrn)
        self.db = db2

    def test_duplicate_biz_no_blocked(self):
        self.db.add_client(client())
        with self.assertRaises(DuplicateError) as cm:
            self.db.add_client(client(code="A002"))
        self.assertEqual(cm.exception.field, "biz_no")
        with self.assertRaises(DuplicateError) as cm:
            self.db.add_client(client(biz_no=make_biz("222222222")))
        self.assertEqual(cm.exception.field, "code")

    def test_update_keeps_or_clears_rrn(self):
        c = client(rrn="9001011234567")
        cid = self.db.add_client(c)
        c2 = self.db.get_client(cid)
        c2.name = "가나상사(변경)"
        c2.wht_type = "반기"
        c2.income_types = ["근로(상용)", "사업"]
        c2.memo = "메모"
        self.db.update_client(c2)  # rrn=None → 유지
        got = self.db.get_client(cid)
        self.assertEqual((got.name, got.wht_type, got.income_types, got.memo),
                         ("가나상사(변경)", "반기", ["근로(상용)", "사업"], "메모"))
        self.assertEqual(self.db.get_rrn(cid), "9001011234567")
        got.rrn = ""
        self.db.update_client(got)
        self.assertEqual(self.db.get_rrn(cid), "")
        self.assertFalse(self.db.get_client(cid).has_rrn)

    def test_bookkeeping_fee_persisted(self):
        cid = self.db.add_client(client(status="기장", bookkeeping_fee=200000))
        self.assertEqual(self.db.get_client(cid).bookkeeping_fee, 200000)
        c = self.db.get_client(cid)
        c.bookkeeping_fee = 250000
        self.db.update_client(c)
        self.assertEqual(self.db.get_client(cid).bookkeeping_fee, 250000)

    def test_joint_persisted(self):
        cid = self.db.add_client(client(joint=True))
        self.assertTrue(self.db.get_client(cid).joint)
        c = self.db.get_client(cid)
        c.joint = False
        self.db.update_client(c)
        self.assertFalse(self.db.get_client(cid).joint)

    def test_upgrade_old_data_file(self):
        """기장료 열이 없던 이전 버전 데이터 파일도 그대로 열리고 기존 데이터가 유지된다."""
        old = os.path.join(self.tmp.name, "old.db")
        conn = sqlite3.connect(old)
        conn.executescript("""
            CREATE TABLE clients (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
              biz_no TEXT NOT NULL UNIQUE, name TEXT NOT NULL, client_type TEXT NOT NULL,
              address TEXT NOT NULL DEFAULT '', rep_name TEXT NOT NULL, vat_type TEXT NOT NULL,
              status TEXT NOT NULL, rrn_enc TEXT, corp_reg_no TEXT NOT NULL DEFAULT '', fiscal_month INTEGER,
              wht_type TEXT NOT NULL, income_types TEXT NOT NULL DEFAULT '[]', memo TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO clients(code, biz_no, name, client_type, rep_name, vat_type, status, wht_type,
              created_at, updated_at) VALUES('X','1248100998','옛거래처','개인','김','일반','기장','미설정','t','t');
        """)
        conn.commit()
        conn.close()
        db = Database(old)
        try:
            got = db.list_clients()
            self.assertEqual([(c.name, c.bookkeeping_fee) for c in got], [("옛거래처", None)])
            c = got[0]
            c.bookkeeping_fee = 100000
            db.update_client(c)
            self.assertEqual(db.get_client(c.id).bookkeeping_fee, 100000)
        finally:
            db.close()

    def test_update_duplicate(self):
        self.db.add_client(client())
        cid = self.db.add_client(client(code="B", biz_no=make_biz("222222222")))
        c = self.db.get_client(cid)
        c.biz_no = make_biz("123456789")
        with self.assertRaises(DuplicateError):
            self.db.update_client(c)
        self.assertTrue(self.db.biz_no_exists(make_biz("123456789"), exclude_id=cid))
        self.assertFalse(self.db.biz_no_exists(make_biz("222222222"), exclude_id=cid))

    def test_events_tasks(self):
        cid = self.db.add_client(client())
        eid = self.db.save_event(Event(date="2026-12-10", title="원천세", client_id=cid))
        self.db.save_event(Event(date="2026-12-31", time="14:00", title="미팅"))
        self.assertEqual(len(self.db.list_events("2026-12-01", "2026-12-31")), 2)
        self.db.delete_event(eid)
        self.assertEqual(len(self.db.list_events("2026-12-01", "2026-12-31")), 1)
        tid = self.db.save_task(Task(title="장부 마감", due_date="2026-12-09", client_id=cid))
        self.db.save_task(Task(title="날짜없음"))
        self.db.set_task_done(tid, True)
        tasks = self.db.list_tasks()
        self.assertEqual(tasks[-1].title, "장부 마감")
        self.assertTrue(tasks[-1].done)
        self.db.delete_task(tid)
        self.assertEqual(len(self.db.list_tasks()), 1)


class InUseMarkerTests(unittest.TestCase):
    """'다른 컴퓨터에서 사용 중' 표시는 데이터 파일 안에 기록되고 .lock 파일은 생기지 않는다."""

    def test_marker_in_db_and_no_lock_file(self):
        from workdesk.core.storage import LockFile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.db")
            open(path + ".lock", "w").write("{}")          # 예전 버전이 남긴 잠금 파일
            db = Database(path)
            lock = LockFile(db)
            self.assertFalse(os.path.exists(path + ".lock"))  # 열 때 지움
            self.assertIsNone(lock.other_holder())
            lock.acquire()
            self.assertEqual(sorted(os.listdir(tmp)), ["d.db"])
            other = LockFile(db)
            other.host = "다른PC"
            self.assertEqual(other.other_holder()["host"], lock.host)
            lock.release()
            self.assertIsNone(other.other_holder())
            db.close()


class QueryTests(unittest.TestCase):
    def setUp(self):
        mk = lambda i, name, rep, t="개인", **kw: client(id=i, code=f"C{i}", name=name, rep_name=rep,  # noqa
                                                        client_type=t, biz_no=make_biz(f"{i:09d}"), **kw)
        self.cs = [
            mk(1, "다라상회", "김철수"),
            mk(2, "가나상사", "이영희"),
            mk(3, "하늘마트", "김철수"),
            mk(4, "나무식당", "박민수"),
            mk(5, "가람(주)", "김철수", "법인", status="폐업"),
            mk(6, "바다재단", "최", "공익법인", vat_type="면세", wht_type="반기"),
        ]

    def test_sidebar_order_by_code(self):
        order = query.sidebar_order(self.cs)
        names = [[c.name for c in cl] for cl in order["개인"]]
        # 거래처코드 오름차순 C1 → C2 → C3 → C4 (바로 이어지는 같은 대표자만 묶음)
        self.assertEqual(names, [["다라상회"], ["가나상사"], ["하늘마트"], ["나무식당"]])
        mk = lambda i, code, rep: client(id=i, code=code, name=f"상호{i}", rep_name=rep,  # noqa
                                         client_type="개인", biz_no=make_biz(f"{i + 100:09d}"))
        cs = [mk(1, "10", "갑"), mk(2, "2", "을"), mk(3, "3", "을"), mk(4, "A10", "병"), mk(5, "A2", "정")]
        order2 = query.sidebar_order(cs)
        self.assertEqual([[c.code for c in cl] for cl in order2["개인"]], [["2", "3"], ["10"], ["A2"], ["A10"]])
        self.assertEqual([c.name for c in query.flat_sidebar_order(self.cs)][:1], ["가람(주)"])
        # 공익법인은 따로 분류하지 않고 법인 그룹에 들어간다
        self.assertEqual(set(order), {"법인", "개인", "이관"})
        self.assertEqual([[c.name for c in cl] for cl in order["법인"]], [["가람(주)"], ["바다재단"]])
        # 이관한 거래처는 법인/개인에서 빠지고 '이관' 묶음으로
        cs3 = [client(id=1, code="1", name="갑", rep_name="a", client_type="법인", status="이관",
                      biz_no=make_biz("000000101")),
               client(id=2, code="2", name="을", rep_name="b", client_type="법인", biz_no=make_biz("000000102"))]
        o3 = query.sidebar_order(cs3)
        self.assertEqual([[c.name for c in cl] for cl in o3["법인"]], [["을"]])
        self.assertEqual([[c.name for c in cl] for cl in o3["이관"]], [["갑"]])
        self.assertEqual([c.name for c in query.flat_sidebar_order(cs3)], ["을", "갑"])

    def test_search(self):
        f = query.ClientFilter()
        self.assertEqual({c.id for c in query.apply(self.cs, "김철수", f)}, {1, 3, 5})
        self.assertEqual({c.id for c in query.apply(self.cs, "상사", f)}, {2})
        biz = V.format_biz_no(self.cs[3].biz_no)
        self.assertEqual({c.id for c in query.apply(self.cs, biz, f)}, {4})
        self.assertEqual({c.id for c in query.apply(self.cs, "c6", f)}, {6})

    def test_filter_combination(self):
        f = query.ClientFilter(types={"법인", "공익법인"})
        self.assertEqual({c.id for c in query.apply(self.cs, "", f)}, {5, 6})
        f.statuses = {"기장"}
        self.assertEqual({c.id for c in query.apply(self.cs, "", f)}, {6})
        f.whts = {"반기"}
        f.vats = {"면세"}
        self.assertEqual({c.id for c in query.apply(self.cs, "", f)}, {6})
        f.vats = {"일반"}
        self.assertEqual(query.apply(self.cs, "", f), [])


class ExcelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def p(self, name):
        return os.path.join(self.tmp.name, name)

    def test_template_has_all_columns(self):
        excel_io.write_template(self.p("t.xlsx"))
        ws = load_workbook(self.p("t.xlsx"))["거래처"]
        headers = [c.value for c in ws[1]]
        self.assertEqual(headers[:4], ["거래처코드*", "사업자번호*", "상호명*", "구분*"])
        for h in ["기장료", "원천세신고유형", "소득_근로(상용)", "소득_이자배당", "대표자주민번호", "결산월", "메모"]:
            self.assertIn(h, headers)

    def _write(self, rows, header=None):
        wb = Workbook()
        ws = wb.active
        ws.title = "거래처"
        ws.append(header or [c.header for c in excel_io.COLUMNS])
        for r in rows:
            ws.append(r)
        wb.save(self.p("u.xlsx"))
        return self.p("u.xlsx")

    def row(self, **kw):
        d = {c.key: "" for c in excel_io.COLUMNS}
        d.update(kw)
        return [d[c.key] for c in excel_io.COLUMNS]

    def test_parse_and_validate(self):
        good = make_biz("111111111")
        dup_existing = make_biz("333333333")
        path = self._write([
            self.row(code="X1", biz_no=V.format_biz_no(good), name="좋은상사", client_type="법인",
                     rep_name="대표", rrn="900101-1234567", corp_reg_no="110111-1234567",
                     wht_type="반기", **{"income:근로(상용)": "O", "income:사업": "o"}),
            self.row(code="X2", biz_no="1234567890", name="잘못", client_type="개인", rep_name="a"),
            self.row(code="X3", biz_no=good, name="파일중복", client_type="개인", rep_name="b"),
            self.row(code="X4", biz_no=dup_existing, name="기존중복", client_type="개인", rep_name="c"),
            self.row(code="X5", biz_no=make_biz("444444444"), name="", client_type="모름", rep_name=""),
            self.row(),  # 빈 행 무시
            self.row(code="X6", biz_no=int(make_biz("555555555")), name="숫자셀", client_type="개인",
                     rep_name="d", corp_reg_no="1101111234567"),
            self.row(code="X7", biz_no=make_biz("666666660"), name="기장료", client_type="개인", rep_name="e",
                     status="기장", bookkeeping_fee="150,000"),
            self.row(code="X8", biz_no=make_biz("666666661"), name="기장아님", client_type="개인", rep_name="f",
                     status="신고대리", bookkeeping_fee=100000),
        ])
        res = excel_io.parse_upload(path, existing_biz={dup_existing}, existing_codes=set())
        by = {r.row_no: r for r in res.rows}
        self.assertEqual(len(res.rows), 8)
        self.assertTrue(by[9].ok, by[9].errors)
        self.assertEqual(by[9].client.bookkeeping_fee, 150000)
        self.assertEqual(by[9].display("bookkeeping_fee"), "150,000")
        self.assertIn("기장’일 때만".replace("’", "'"), " ".join(by[10].errors))
        self.assertTrue(by[2].ok, by[2].errors)
        c = by[2].client
        self.assertEqual((c.fiscal_month, c.wht_type, c.income_types), (12, "반기", ["근로(상용)", "사업"]))
        self.assertEqual(by[2].display("rrn"), "900101-1******")
        self.assertIn("검증번호", " ".join(by[3].errors))
        self.assertIn("파일 안에서 사업자번호가 중복", " ".join(by[4].errors))
        self.assertIn("이미 등록된 사업자번호", " ".join(by[5].errors))
        self.assertGreaterEqual(len(by[6].errors), 3)
        self.assertIn("일 때만 입력", " ".join(by[8].errors))

        # 오류행 내보내기 → 수정 → 재업로드
        excel_io.write_error_rows(self.p("err.xlsx"), res.error_rows)
        wb = load_workbook(self.p("err.xlsx"))
        ws = wb["거래처"]
        self.assertEqual(ws.cell(1, len(excel_io.COLUMNS) + 1).value, "오류사유")
        self.assertEqual(ws.max_row, 1 + len(res.error_rows))
        ws.cell(2, 2).value = make_biz("666666666")  # X2 수정
        wb.save(self.p("err.xlsx"))
        res2 = excel_io.parse_upload(self.p("err.xlsx"), existing_biz={good, dup_existing}, existing_codes={"X1"})
        self.assertTrue(res2.rows[0].ok, res2.rows[0].errors)

    def test_missing_required_column(self):
        path = self._write([["a"]], header=["상호명"])
        with self.assertRaises(excel_io.UploadFormatError):
            excel_io.parse_upload(path, set(), set())

    def test_bulk_insert_with_db(self):
        db = Database(self.p("d.db"))
        db.set_password("x")
        path = self._write([
            self.row(code="Y1", biz_no=make_biz("777777777"), name="일", client_type="개인", rep_name="a",
                     rrn="8001012345678"),
            self.row(code="Y2", biz_no=make_biz("888888888"), name="이", client_type="공익법인", rep_name="b"),
        ])
        res = excel_io.parse_upload(path, db.all_biz_nos(), db.all_codes())
        ok, failed = db.add_clients_bulk((r.row_no, r.client) for r in res.ok_rows)
        self.assertEqual((ok, failed), (2, []))
        cid = [c for c in db.list_clients() if c.code == "Y1"][0].id
        self.assertEqual(db.get_rrn(cid), "8001012345678")
        ok, failed = db.add_clients_bulk((r.row_no, r.client) for r in res.ok_rows)
        self.assertEqual(ok, 0)
        self.assertEqual(len(failed), 2)
        db.close()


class RecurrenceTests(unittest.TestCase):
    """일정 기간·반복·신고기한 주말 이월."""

    def occ(self, ev, a, b):
        return [(o.start, o.end, o.shifted) for o in recurrence.occurrences(ev, a, b)]

    def test_multi_day_event(self):
        ev = Event(id=1, date="2026-12-08", end_date="2026-12-10", title="출장")
        self.assertEqual(self.occ(ev, date(2026, 12, 9), date(2026, 12, 9)),
                         [(date(2026, 12, 8), date(2026, 12, 10), False)])
        self.assertEqual(self.occ(ev, date(2026, 12, 11), date(2026, 12, 31)), [])
        self.assertEqual(len(recurrence.on_day(recurrence.expand([ev], date(2026, 12, 1), date(2026, 12, 31)),
                                               date(2026, 12, 10))), 1)

    def test_monthly_deadline_moves_to_next_weekday(self):
        # 2027-01-10(일), 2027-04-10(토) → 다음 평일 월요일
        ev = Event(id=1, date="2026-12-10", title="원천세", kind="deadline", repeat="monthly")
        got = self.occ(ev, date(2026, 12, 1), date(2027, 4, 30))
        self.assertEqual([g[0] for g in got], [date(2026, 12, 10), date(2027, 1, 11), date(2027, 2, 10),
                                               date(2027, 3, 10), date(2027, 4, 12)])
        self.assertEqual([g[2] for g in got], [False, True, False, False, True])

    def test_deadline_period_shifts_only_end(self):
        # 기간형 신고기한(1~10일): 종료일만 다음 평일로
        ev = Event(id=1, date="2027-04-01", end_date="2027-04-10", title="신고기간", kind="deadline",
                   repeat="yearly")
        self.assertEqual(self.occ(ev, date(2027, 1, 1), date(2027, 12, 31)),
                         [(date(2027, 4, 1), date(2027, 4, 12), True)])

    def test_plain_event_repeat_is_not_shifted(self):
        ev = Event(id=1, date="2027-01-10", title="정기 미팅", kind="event", repeat="monthly")
        self.assertEqual(self.occ(ev, date(2027, 1, 1), date(2027, 1, 31)),
                         [(date(2027, 1, 10), date(2027, 1, 10), False)])

    def test_repeat_until_and_month_end(self):
        ev = Event(id=1, date="2027-01-31", title="말일", repeat="monthly", repeat_until="2027-04-15")
        got = [g[0] for g in self.occ(ev, date(2027, 1, 1), date(2027, 12, 31))]
        self.assertEqual(got, [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)])
        wk = Event(id=2, date="2027-01-04", title="주간회의", repeat="weekly", repeat_until="2027-01-25")
        self.assertEqual(len(self.occ(wk, date(2027, 1, 1), date(2027, 12, 31))), 4)

    def test_repository_expands_and_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "old.db")
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL,
                  time TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, client_id INTEGER,
                  memo TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                INSERT INTO events(date, title, created_at, updated_at) VALUES('2026-12-08','예전 일정','t','t');
            """)
            conn.commit()
            conn.close()
            db = Database(path)   # 이전 버전 데이터 파일: 새 열 추가, 기존 일정 유지
            try:
                old = db.event_occurrences(date(2026, 12, 1), date(2026, 12, 31))
                self.assertEqual([(o.event.title, o.event.kind) for o in old], [("예전 일정", "event")])
                db.save_event(Event(date="2026-11-10", title="원천세", kind="deadline", repeat="monthly"))
                occ = db.event_occurrences(date(2027, 1, 1), date(2027, 1, 31))
                self.assertEqual([(o.event.title, o.start) for o in occ], [("원천세", date(2027, 1, 11))])
                e = db.get_event(occ[0].event.id)
                self.assertEqual((e.kind, e.repeat), ("deadline", "monthly"))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
