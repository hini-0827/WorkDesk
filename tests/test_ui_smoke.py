"""실제 Qt(PySide6)로 화면을 만들어 보는 점검. 화면 없이(offscreen) 실행된다.

PySide6가 설치되지 않은 환경에서는 건너뛴다. GitHub Actions(Windows)에서는 빌드 전에 반드시 실행된다.
"""
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WORKDESK_NO_UPDATE_CHECK", "1")     # 테스트 중에는 인터넷으로 새 버전 확인 안 함

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False


def has_hangul_font() -> bool:
    """빌드 서버에는 한글 글꼴이 없어 글자가 네모(□) 폭으로 재어진다 → 그때는 표 폭 점검만 건너뜀."""
    from PySide6.QtGui import QFontDatabase
    return bool(QFontDatabase.families(QFontDatabase.WritingSystem.Korean))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class UiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # 테스트 중 확인창이 뜨면 멈추므로 자동 응답으로 바꾼다
        cls._orig = (QMessageBox.question, QMessageBox.warning, QMessageBox.information)
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Discard)
        QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        from workdesk.ui.theme import apply_theme
        apply_theme(cls.app)

    @classmethod
    def tearDownClass(cls):
        QMessageBox.question, QMessageBox.warning, QMessageBox.information = cls._orig

    def test_single_instance(self):
        """이미 켜져 있으면 새 실행은 신호만 보내고, 기존 쪽에서 창을 앞으로."""
        import time as _t
        from workdesk.ui import single_instance as SI
        name = "WorkDeskTest-" + str(os.getpid())
        self.assertFalse(SI.notify_running(name, 200))            # 아무것도 안 켜져 있음
        srv = SI.InstanceServer(name)
        self.assertTrue(srv.start())
        got = []
        srv.activated.connect(lambda: got.append(1))
        self.assertTrue(SI.notify_running(name, 1000))
        end = _t.monotonic() + 3
        while not got and _t.monotonic() < end:
            self.app.processEvents()
            _t.sleep(0.02)
        self.assertEqual(got, [1])
        srv.close()
        self.assertTrue(SI.wait_until_closed(name, 2))
        self.assertFalse(SI.notify_running(name, 200))
        self.assertTrue(SI.server_name().startswith("WorkDesk-"))

    def test_no_flashing_windows(self):
        """시작할 때와 창 크기를 바꿀 때 메인 창 말고 다른 창이 번쩍이지 않음."""
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QWidget
        from workdesk.core.repository import Database
        from workdesk.core.storage import LockFile
        from workdesk.ui.shell import MainWindow
        from workdesk.ui.widgets import AppContext
        shown = []

        class Spy(QObject):
            def eventFilter(self, o, e):
                if e.type() == QEvent.Type.Show and isinstance(o, QWidget) and o.isWindow():
                    shown.append(o)
                return False
        db = Database(os.path.join(tempfile.mkdtemp(), "n.db"))
        db.set_password("test-password")
        spy = Spy()
        self.app.installEventFilter(spy)
        try:
            win = MainWindow(AppContext(db), LockFile(db))
            win.show()
            for size in ((1440, 900), (960, 580), (1440, 900)):
                win.resize(*size)
                win.update_density()
                for i in range(len(win.pages)):
                    win.switch_to(i)
                    self.app.processEvents()
        finally:
            self.app.removeEventFilter(spy)
        self.assertEqual([type(w).__name__ for w in shown if w is not win], [])
        win.close()

    def test_download_dialog(self):
        """내려받는 창: 취소 단추가 글자에 맞는 보통 크기이고, 누르면 취소가 전달됨."""
        from workdesk.ui import theme
        from workdesk.ui.update import DownloadDialog
        theme.apply_theme(self.app)
        d = DownloadDialog()
        d.set_progress(20 << 20, 56 << 20)
        d.show()
        d.resize(700, 400)
        self.app.processEvents()
        self.assertEqual(d.cancel_btn.size(), d.cancel_btn.sizeHint())
        self.assertLess(d.cancel_btn.height(), 48)
        got = []
        d.canceled.connect(lambda: got.append(1))
        d.cancel_btn.click()
        self.assertEqual(got, [1])
        d = DownloadDialog()
        d.canceled.connect(lambda: got.append(2))
        d.finish()                                        # 다 받아서 닫힐 때는 취소가 아님
        self.assertEqual(got, [1])

    def test_small_window(self):
        """창을 줄여도 어느 탭이든 창 안에 들어가고 표에 가로 스크롤이 없음, 넓히면 원래대로."""
        from PySide6.QtGui import QFontMetrics
        from PySide6.QtWidgets import QTableWidget
        from workdesk.core.models import Client
        from workdesk.core.repository import Database
        from workdesk.core.storage import LockFile
        from workdesk.ui import density, theme
        from workdesk.ui.shell import MainWindow
        from workdesk.ui.widgets import AppContext
        theme.apply_theme(self.app)
        db = Database(os.path.join(tempfile.mkdtemp(), "s.db"))
        db.set_password("test-password")
        for i in range(8):
            db.add_client(Client(code=str(i), biz_no=f"12381{i:05d}", name=f"주식회사 가나다라 {i}", rep_name="김하나",
                                 client_type="법인", bookkeeping_fee=150000, wht_type="당월"))
        win = MainWindow(AppContext(db), LockFile(db))
        win.show()
        win.resize(1600, 950)
        win.update_density()
        self.assertEqual(theme.DENSITY, 0)
        px = self.app.font().pixelSize()
        win.resize(density.MIN_W, density.MIN_H)
        win.update_density()
        self.assertEqual(theme.DENSITY, 2)
        self.assertLess(self.app.font().pixelSize(), px)
        self.assertTrue(win.rail)
        for i, page in enumerate(win.pages):
            win.switch_to(i)
            for _ in range(5):
                self.app.processEvents()
            self.assertEqual((win.width(), win.height()), (density.MIN_W, density.MIN_H))
            if hasattr(page, "tax_seg"):              # 신고 검토: 칸이 가장 많은 원천세로
                page.tax_seg.set_value("원천세")
                page._change_tax()
                page.picker.setCurrentIndex(1)
                self.app.processEvents()
            for t in page.findChildren(QTableWidget):
                if t.isVisible() and hasattr(t, "_fit") and has_hangul_font():
                    self.assertEqual(t.horizontalScrollBar().maximum(), 0, f"{i}번 탭 표에 가로 스크롤")
                    for c in (c for c in range(t.columnCount()) if not t.isColumnHidden(c)):
                        for line in t.horizontalHeaderItem(c).text().split("\n"):
                            self.assertGreaterEqual(t.columnWidth(c), QFontMetrics(t.horizontalHeader().font())
                                                    .horizontalAdvance(line))
        win.open_search()
        self.assertTrue(win.global_search.isVisible())
        win.resize(1600, 950)
        win.update_density()
        self.assertEqual((theme.DENSITY, self.app.font().pixelSize(), win.rail), (0, px, False))
        self.assertTrue(win.global_search.isVisible())
        win.close()

    def test_full_window(self):
        from workdesk.core import excel_io
        from workdesk.core import validators as V
        from workdesk.core.models import Event, Task
        from workdesk.core.repository import Database
        from workdesk.core.storage import LockFile
        from workdesk.ui.clients.excel_dialog import ExcelUploadDialog
        from workdesk.ui.home.dialogs import EventDialog, TaskDialog
        from workdesk.ui.shell import MainWindow
        from workdesk.ui.startup import DataFileDialog, PasswordDialog
        from workdesk.ui.widgets import AppContext

        def biz(p):
            return next(p + str(i) for i in range(10) if V.biz_no_checksum_ok(p + str(i)))

        tmp = tempfile.mkdtemp()
        db = Database(os.path.join(tmp, "ui.db"))
        PasswordDialog(db)                    # 최초 비밀번호 화면 생성
        DataFileDialog("")
        db.set_password("test-password")
        today = date.today().isoformat()
        db.save_event(Event(date=today, time="10:00", title="미팅"))
        db.save_task(Task(title="원천세 신고서", due_date=today))
        db.save_task(Task(title="지난 일", due_date="2020-01-01"))

        ctx = AppContext(db)
        win = MainWindow(ctx, LockFile(db))
        win.show()
        win.resize(1440, 900)                 # 시험용 가상 화면은 800×800 이라 넓은 창으로 맞춤
        win.update_density()
        self.app.processEvents()
        home, schedule, tasks, clients, recv, memo_page, filing_page, review_page, autofetch_page = win.pages
        self.assertIs(win.stack.currentWidget(), home)   # 실행 시 홈

        # 홈: 주/월 전환, 이동, 범위 전환
        for mode in ("월", "주"):
            home._set_mode(mode)
            home._shift(1)
            home._shift(-1)
            self.app.processEvents()
        home._go_today()
        home._set_scope("전체")
        home._set_scope("선택한 날짜")
        home.cal.repaint()
        self.app.processEvents()

        # 일정관리: 월별 기본, 주간 전환, 일정·할 일 등록이 HOME과 공유됨
        win.switch_to(1)
        self.assertIs(win.stack.currentWidget(), schedule)
        self.assertEqual(schedule.cal.mode, "month")
        schedule._set_mode("주")
        self.assertEqual(schedule.cal.mode, "week")
        schedule._set_mode("월")
        db.save_task(Task(title="일정관리 탭에서 추가", due_date=today))
        schedule.refresh()
        self.assertIn("일정관리 탭에서 추가", [t.title for t in db.list_tasks()])
        db.save_event(Event(date=today, title="일정관리 일정"))
        schedule.refresh()
        self.assertGreaterEqual(int(schedule.day_count.text().rstrip("건")), 2)   # 미팅 + 일정관리 일정
        # 캘린더 표시 항목 고르기: 할 일만 / 일정만 / 모두
        kinds = lambda: {it.kind for lst in schedule.cal.items.values() for it in lst}  # noqa: E731
        schedule._set_cal_filter("할 일")
        self.assertEqual(kinds() - {"task"}, set())
        self.assertIn("task", kinds())
        schedule._set_cal_filter("일정")
        self.assertNotIn("task", kinds())
        self.assertIn("event", kinds())
        schedule._set_cal_filter("모두")
        self.assertTrue({"task", "event"} <= kinds())
        self.assertFalse(hasattr(home, "cal_filter_seg"))            # HOME 캘린더는 그대로
        win.switch_to(0)
        lay = home.todo_list
        self.assertIn("일정관리 탭에서 추가", [lay.itemAt(i).widget().task.title for i in range(lay.count())
                                         if hasattr(lay.itemAt(i).widget(), "task")])

        # 할 일 탭: 추가 → HOME에 반영, 수정 창 저장 시 창이 닫혀야 함 (v1.1.2 오류 재현)
        from PySide6.QtWidgets import QDialog
        win.switch_to(2)
        self.assertIs(win.stack.currentWidget(), tasks)
        tasks._go_today()
        # + 버튼: 팝업 없이 목록 맨 위 입력줄에서 바로 입력
        from workdesk.ui.home.page import InlineTaskInput
        tasks._start_inline_add()
        inline = tasks.todo_list.itemAt(0).widget()
        self.assertIsInstance(inline, InlineTaskInput)
        inline.edit.setText("할일탭에서 추가")
        inline._commit()
        self.app.processEvents()
        self.assertFalse(tasks._adding)
        # '전체' 보기에서 추가해도 선택한 날짜가 마감일 → 그 날짜 보기에 나타남
        tasks.scope_seg.set_value("전체")
        tasks._set_scope("전체")
        tasks._start_inline_add()
        tasks.todo_list.itemAt(0).widget().edit.setText("전체에서 추가")
        tasks.todo_list.itemAt(0).widget()._commit()
        self.app.processEvents()
        self.assertEqual(next(t for t in db.list_tasks() if t.title == "전체에서 추가").due_date,
                         tasks.cal.selected.isoformat())
        tasks.scope_seg.set_value("선택한 날짜")
        tasks._set_scope("선택한 날짜")
        lay = tasks.todo_list
        self.assertIn("전체에서 추가", [lay.itemAt(i).widget().task.title for i in range(lay.count())
                                    if hasattr(lay.itemAt(i).widget(), "task")])
        tasks._start_inline_add()                              # 빈 채로 끝내면 아무것도 저장 안 함
        before = len(db.list_tasks())
        tasks.todo_list.itemAt(0).widget()._cancel()
        self.assertEqual(len(db.list_tasks()), before)
        added = next(t for t in db.list_tasks() if t.title == "할일탭에서 추가")
        self.assertEqual(added.due_date, today)
        edit = TaskDialog(ctx, added, parent=win)
        edit.show()
        edit.title.setText("할일탭에서 추가(수정)")
        edit.done_cb.setChecked(True)
        edit._save()
        self.app.processEvents()
        self.assertEqual(edit.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(edit.isVisible())                     # 창이 닫힘
        got = next(t for t in db.list_tasks() if t.id == added.id)
        self.assertEqual((got.title, got.done), ("할일탭에서 추가(수정)", True))
        ev_dlg = EventDialog(ctx, None, on_date=date.today(), parent=win)
        ev_dlg.show()
        ev_dlg.title.setText("새 일정")
        ev_dlg._save()
        self.app.processEvents()
        self.assertFalse(ev_dlg.isVisible())

        # 신고기한 반복 등록: 기간·반복 저장, 주말이면 다음 평일로 표시
        from datetime import timedelta
        from PySide6.QtCore import QDate
        dl = EventDialog(ctx, None, on_date=date(2027, 1, 10), parent=win)
        dl.show()
        dl.kind_seg.set_value("신고기한")
        dl.title.setText("원천세 신고")
        dl.repeat_cb.setChecked(True)
        dl.repeat_combo.setCurrentIndex(dl.repeat_combo.findData("monthly"))
        self.assertIn("다음 평일", dl.hint.text())
        dl.start_de.setDate(QDate(2027, 1, 10))
        dl._save()
        self.app.processEvents()
        self.assertFalse(dl.isVisible())
        saved_ev = db.get_event(dl.ev.id)
        self.assertEqual((saved_ev.kind, saved_ev.repeat, saved_ev.date), ("deadline", "monthly", "2027-01-10"))
        occ = db.event_occurrences(date(2027, 1, 1), date(2027, 1, 31))
        self.assertIn(date(2027, 1, 11), [o.start for o in occ if o.event.id == dl.ev.id])
        period = EventDialog(ctx, None, on_date=date.today(), parent=win)
        period.title.setText("3일 일정")
        period.end_de.setDate(QDate(date.today().year, date.today().month, date.today().day).addDays(2))
        period._save()
        self.assertEqual(db.get_event(period.ev.id).end_date, (date.today() + timedelta(days=2)).isoformat())
        schedule.refresh()
        home.refresh()
        tasks._shift(1)
        tasks._shift(-1)
        # 캘린더 아이콘으로 날짜 이동, '날짜로 이동' 입력칸 없음
        self.assertFalse(hasattr(tasks, "date_edit"))
        tasks._open_calendar()
        from PySide6.QtCore import QDate
        tasks._cal_menu.close()
        tasks._on_date_edit(QDate(2027, 3, 2))
        self.assertEqual(tasks.cal.selected, date(2027, 3, 2))
        self.assertEqual(tasks.todo_title.text(), "3월 2일 (화)")          # '할 일' 없이 날짜만
        tasks._go_today()
        # 할 일 탭 주간 캘린더: 할 일만, 날짜를 누르면 목록이 그 날로
        self.assertEqual(tasks.cal.mode, "week")
        lay = tasks.layout()
        idx = {lay.itemAt(i).widget(): i for i in range(lay.count()) if lay.itemAt(i).widget()}
        self.assertLess(idx[tasks.cal.parentWidget()], idx[tasks.day_lb.parentWidget()])   # 날짜 선택 칸은 캘린더 아래
        self.assertFalse(tasks.cal.isHidden())
        tasks.refresh()
        self.assertTrue(all(it.kind == "task" for lst in tasks.cal.items.values() for it in lst))
        self.assertTrue(any(tasks.cal.items.values()))
        s0, e0 = tasks.cal.range()
        self.assertEqual((e0 - s0).days, 6)
        tasks._shift_week(1)
        self.assertEqual(tasks.cal.range()[0], s0 + timedelta(days=7))
        tasks.cal.select(s0 + timedelta(days=2))
        tasks.cal.date_selected.emit(tasks.cal.selected)
        self.assertEqual(tasks.todo_title.text().split()[0], f"{(s0 + timedelta(days=2)).month}월")
        tasks._go_today()
        # 할 일 탭: 날짜 조절은 할 일 칸 제목 자리, 할 일 추가(+) 단추는 그 오른쪽 그대로
        self.assertIs(tasks.day_lb.parentWidget(), tasks.todo_add_btn.parentWidget())
        self.assertTrue(tasks.todo_title.isHidden())
        head = tasks.todo_head
        self.assertLess(head.indexOf(tasks.day_lb), head.indexOf(tasks.todo_add_btn))
        # 일정 관리 · 할 일 탭: 목록 맨 아래 빈 줄(빈 체크박스)을 누르면 그 자리에서 새 할 일 입력
        from workdesk.ui.home.page import BlankTaskRow

        def todo_widgets(page):
            lay = page.todo_list
            return [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]
        blank = next(w for w in todo_widgets(tasks) if isinstance(w, BlankTaskRow))
        blank.clicked.emit()
        inp = next(w for w in todo_widgets(tasks) if isinstance(w, InlineTaskInput))
        self.assertIs(todo_widgets(tasks)[-1], inp)                         # 맨 아래 자리
        inp.edit.setText("빈칸에서 추가")
        inp._commit_enter()
        self.app.processEvents()
        added_blank = next(t for t in db.list_tasks() if t.title == "빈칸에서 추가")
        self.assertEqual(added_blank.due_date, tasks.cal.selected.isoformat())
        self.assertEqual(tasks._adding, "bottom")                           # Enter 면 다음 할 일을 이어서
        tasks._cancel_inline_add()
        self.assertFalse(tasks._adding)
        tasks._on_blank_clicked()                                           # 빈 곳을 눌러도 같음
        self.assertEqual(tasks._adding, "bottom")
        tasks._cancel_inline_add()
        self.assertTrue(any(isinstance(w, BlankTaskRow) for w in todo_widgets(schedule)))
        self.assertFalse(any(isinstance(w, BlankTaskRow) for w in todo_widgets(home)))    # HOME 은 그대로
        # 일정관리: 창을 줄여도 모두/일정/할 일 글자가 잘리지 않게 (범례 → 추가 버튼 글자 순으로 숨김)
        from PySide6.QtGui import QFont as _F, QFontMetrics as _FM
        row2 = schedule.cal_row2
        for w in (900, 520, 380):
            row2.resize(w, row2.height())
            row2.relayout()
            for b in schedule.cal_filter_seg.buttons.values():
                bf = _F(b.font())
                bf.setBold(True)
                self.assertGreaterEqual(b.minimumSizeHint().width(), _FM(bf).horizontalAdvance(b.text()))
        row2.resize(380, row2.height())
        row2.relayout()
        self.assertTrue(row2.optional[0].isHidden())                       # 좁으면 범례 숨김
        self.assertLessEqual(row2.layout().minimumSize().width(), 380)    # 남은 것은 칸 안에 들어감
        row2.resize(1400, row2.height())
        row2.relayout()
        self.assertFalse(row2.optional[0].isHidden())
        self.assertTrue(all(b.text() for b in row2.compact_buttons))       # 넓으면 버튼 글자 다시
        # 선택(굵은 글씨) 상태에서도 글자가 잘리지 않게 버튼 폭 확보
        from PySide6.QtGui import QFont, QFontMetrics
        for b in tasks.scope_seg.buttons.values():
            bf = QFont(b.font())
            bf.setBold(True)
            self.assertGreaterEqual(b.sizeHint().width(), QFontMetrics(bf).horizontalAdvance(b.text()) + 20)
        win.switch_to(0)                                       # HOME에도 반영
        self.assertFalse(hasattr(home, "quick"))                # 빠른 입력줄 제거됨
        lay = home.todo_list                                   # 지금 목록에 있는 행만 확인
        titles = [lay.itemAt(i).widget().task.title for i in range(lay.count())
                  if lay.itemAt(i).widget() is not None and hasattr(lay.itemAt(i).widget(), "task")]
        self.assertIn("할일탭에서 추가(수정)", titles)

        # 하루 크게 보기: 일정·할 일 표시, 바로 추가·완료, 하루 이동
        from workdesk.ui.home.page import DayDetailDialog, TaskRow as _TR
        dd = DayDetailDialog(home, date.today())
        texts = [dd.body.itemAt(i).widget() for i in range(dd.body.count()) if dd.body.itemAt(i).widget()]
        self.assertTrue(any(isinstance(w, _TR) for w in texts))
        dd._start_add_task()
        inp = next(dd.body.itemAt(i).widget() for i in range(dd.body.count())
                   if type(dd.body.itemAt(i).widget()).__name__ == "InlineTaskInput")
        inp.edit.setText("크게보기에서 추가")
        inp._commit()
        self.app.processEvents()
        added_dd = next(t for t in db.list_tasks() if t.title == "크게보기에서 추가")
        self.assertEqual(added_dd.due_date, today)
        dd._toggle(added_dd.id, True)
        self.assertTrue(next(t for t in db.list_tasks() if t.id == added_dd.id).done)
        dd._go(1)
        self.assertEqual(dd.day, date.today() + timedelta(days=1))
        self.assertGreater(dd.font().pixelSize(), self.app.font().pixelSize())   # 글씨가 더 큼
        dd.accept()

        # 할 일 옮기기: 안 한 일은 내일로 미루기, 한 일은 내일 또 하기(복사), 지난 일은 오늘 기준 내일로
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        undone = Task(title="미룰 일", due_date=today)
        db.save_task(undone)
        home._move_task(undone, "move_tomorrow")
        self.assertEqual(db.list_tasks() and next(t for t in db.list_tasks() if t.id == undone.id).due_date, tomorrow)
        did = Task(title="또 할 일", due_date=today, done=True)
        db.save_task(did)
        home._move_task(did, "copy_tomorrow")
        copies = [t for t in db.list_tasks() if t.title == "또 할 일"]
        self.assertEqual(sorted((t.due_date, t.done) for t in copies), [(today, True), (tomorrow, False)])
        old = Task(title="지난 미룰 일", due_date="2020-01-01")
        db.save_task(old)
        home._move_task(old, "move_tomorrow")
        self.assertEqual(next(t for t in db.list_tasks() if t.id == old.id).due_date, tomorrow)
        home._move_task(old, "move_pick", target=date(2027, 5, 3))
        self.assertEqual(next(t for t in db.list_tasks() if t.id == old.id).due_date, "2027-05-03")
        from workdesk.ui.home.page import TaskRow
        rows = [home.todo_list.itemAt(i).widget() for i in range(home.todo_list.count())]
        self.assertTrue(any(isinstance(r, TaskRow) for r in rows))

        # 거래처: 신규 등록 → 저장 → 사이드바·목록 반영 → 수정
        win.switch_to(3)
        clients.new_client()
        f = clients.form
        self.assertEqual(f.title.text(), "거래처 등록")
        f.code.setText("A100")
        f.biz_no.setText(biz("123456789"))
        f.name.setText("테스트상사")
        f.client_type.set_value("법인")
        f._update_corp_fields()
        f.rep_name.setText("홍길동")
        f.rrn.setText("900101-1234567")
        f.wht_type.set_value("반기")
        f.income_types.set_values(["근로(상용)", "사업"])
        f.memo.setPlainText("메모")
        f.status.set_value("기장")
        f._update_fee_field()
        self.assertTrue(f.fee.isEnabled())
        f.fee.setText("150,000")
        self.assertTrue(f.save())
        self.assertEqual(f.fee.text(), "150,000")
        saved = [c for c in db.list_clients() if c.code == "A100"][0]
        self.assertEqual((saved.client_type, saved.wht_type, saved.fiscal_month), ("법인", "반기", 12))
        self.assertEqual(db.get_rrn(saved.id), "9001011234567")
        self.assertEqual(saved.bookkeeping_fee, 150000)
        self.assertIn(saved.id, clients.sidebar._items)
        from workdesk.ui.clients.sidebar import INFO_ROLE
        self.assertFalse(clients.sidebar._items[saved.id].data(0, INFO_ROLE)["wht_unset"])   # 반기 → 색칠 안 함
        self.assertEqual([b.text().strip() for b in win.nav_buttons], ["HOME", "일정 관리", "할 일", "거래처", "미수 관리", "메모", "신고 관리", "신고 검토", "자동 발급"])
        self.assertEqual(clients.table.table.rowCount(), 1)
        self.assertFalse(f.is_dirty())
        self.assertEqual(f.rrn.text(), "900101-1******")   # 저장 후 가림
        # 저장하면 거래처 목록으로 돌아감 → 다시 열어서 수정
        self.assertIs(clients.stack.currentWidget(), clients.table)
        clients.open_client(saved.id)
        self.assertIs(clients.stack.currentWidget(), clients.form)

        f.name.setText("테스트상사(수정)")
        self.assertTrue(f.is_dirty())
        self.assertTrue(f.save())
        self.assertIs(clients.stack.currentWidget(), clients.table)   # 수정 저장도 목록으로
        clients.open_client(saved.id)
        # 공익법인: 구분은 법인/개인, 공익법인은 부가세 구분 옆 체크
        self.assertEqual(list(f.client_type.buttons), ["법인", "개인"])
        self.assertTrue(f.public_cb.isCheckable())
        self.assertTrue(f.public_cb.property("choice"))                       # 일반/간이/면세와 같은 버튼 모양
        f.public_cb.setChecked(True)
        self.assertTrue(f.save())
        self.assertIs(clients.stack.currentWidget(), clients.table)   # 수정 저장도 목록으로
        clients.open_client(saved.id)
        self.assertEqual(db.get_client(saved.id).client_type, "공익법인")
        f.load_client(saved.id)
        self.assertEqual((f.client_type.value(), f.public_cb.isChecked()), ("법인", True))
        f.public_cb.setChecked(False)
        self.assertTrue(f.save())
        self.assertIs(clients.stack.currentWidget(), clients.table)   # 수정 저장도 목록으로
        clients.open_client(saved.id)
        self.assertEqual(db.get_client(saved.id).client_type, "법인")
        # 주소 검색 작은 창: Windows에서는 Edge/Chrome 앱 모드 브라우저를 찾아야 함
        from workdesk.ui.popup_browser import find_app_browser
        if sys.platform.startswith("win"):
            self.assertIsNotNone(find_app_browser())
        # 주소 검색 결과 입력 → 우편번호·주소 저장
        f.apply_address({"zonecode": "06236", "address": "서울 강남구 테헤란로 1 (역삼동)"})
        f.address.setText(f.address.text() + "101호")
        self.assertTrue(f.save())
        self.assertIs(clients.stack.currentWidget(), clients.table)   # 수정 저장도 목록으로
        clients.open_client(saved.id)
        got_c = db.get_client(saved.id)
        self.assertEqual((got_c.zip_code, got_c.address), ("06236", "서울 강남구 테헤란로 1 (역삼동) 101호"))
        f.zip_code.setText("123")
        self.assertFalse(f.save())                                     # 우편번호 형식 오류
        f.zip_code.setText("06236")
        self.assertEqual(db.get_client(saved.id).name, "테스트상사(수정)")
        self.assertEqual(db.get_rrn(saved.id), "9001011234567")  # 주민번호 유지

        # 중복 사업자번호는 저장 거부
        clients.new_client()
        f.code.setText("A101")
        f.biz_no.setText(biz("123456789"))
        f.name.setText("중복")
        f.client_type.set_value("개인")
        f.rep_name.setText("김")
        self.assertFalse(f.save())

        # 검색·필터
        clients.search.setText("수정")
        clients.apply_view()
        self.assertEqual(clients.table.table.rowCount(), 1)
        clients.filter_popup.boxes["types"]["개인"].setChecked(True)
        self.assertEqual(clients.table.table.rowCount(), 0)
        clients.filter_popup.reset()
        clients.search.setText("")
        clients.apply_view()
        clients.show_list()
        # 거래처 목록 맨 앞 체크 상자 + 거래처 추가 옆 삭제
        from workdesk.ui.clients import list_view as LV
        from workdesk.core.models import Client as _DC
        did = db.add_client(_DC(code="D900", biz_no=biz("613456789"), name="삭제상사", client_type="개인",
                                rep_name="삭", vat_type="일반", status="기장"))
        clients.reload()
        ct = clients.table.table
        self.assertEqual(ct.horizontalHeaderItem(LV.CHECK_COL).text(), "")
        self.assertTrue(ct.horizontalHeader().font().bold())                      # 표 제목에도 설정 글꼴
        self.assertEqual(ct.horizontalHeader().font().family(), self.app.font().family())
        di = next(r for r in range(ct.rowCount())
                  if ct.item(r, LV.CHECK_COL).data(Qt.ItemDataRole.UserRole) == did)
        ct.item(di, LV.CHECK_COL).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(clients.table.checked, {did})
        self.assertIn("(1)", clients.del_btn.text())
        clients.table._clicked(di, LV.CHECK_COL)                                  # 체크 칸은 상세를 열지 않음
        self.assertIs(clients.stack.currentWidget(), clients.table)
        self.assertEqual(clients.delete_checked(confirm=False), 1)
        self.assertIsNone(db.get_client(did))
        self.assertEqual(clients.del_btn.text().strip(), "삭제")
        self.assertEqual(clients.table.checked, set())

        # 미수관리: 기장료 = 총 청구액, 조정료·입금 표에서 바로 입력, 계산서 드롭다운, 연간 미수
        from workdesk.ui.receivables import page as RP
        win.switch_to(4)
        self.assertIs(win.stack.currentWidget(), recv)
        target = next(r for r in recv.rows if r.client.id == saved.id)
        self.assertEqual(target.record.total, 150000)
        recv._create_month()

        def row_index():
            return next(i for i in range(recv.table.rowCount())
                        if recv.table.item(i, RP.C_NAME).data(Qt.ItemDataRole.UserRole) == saved.id)

        recv.table.item(row_index(), RP.C_ADJ).setText("300,000")          # 조정료 입력
        self.app.processEvents()
        recv.table.item(row_index(), RP.C_FEE_PAID).setText("150000")      # 기장료 입금액
        self.app.processEvents()
        recv.table.item(row_index(), RP.C_FEE_PAIDDATE).setText("12/5")    # 기장료 입금일
        self.app.processEvents()
        recv.table.item(row_index(), RP.C_ADJ_PAID).setText("50,000")      # 조정료 입금액
        self.app.processEvents()
        inv = recv.table.cellWidget(row_index(), RP.C_FEE_INV)
        # 발급/미발급 글자가 실제로 그려지는지 (글자를 지웠을 때와 화면이 달라야 함)
        self.assertFalse(inv.isEditable())
        inv.resize(110, 30)
        with_text = inv.grab().toImage()
        cur = inv.currentIndex()
        inv.blockSignals(True)
        saved_text = inv.itemText(cur)
        inv.setItemText(cur, "")
        without_text = inv.grab().toImage()
        inv.setItemText(cur, saved_text)
        inv.blockSignals(False)
        self.assertNotEqual(with_text, without_text)
        # 글자가 칸 가운데에 그려지는지: 달라진 픽셀들의 가운데가 칸 가운데 근처
        xs = [x for x in range(with_text.width()) for y in range(with_text.height())
              if with_text.pixel(x, y) != without_text.pixel(x, y)]
        self.assertLess(abs((min(xs) + max(xs)) / 2 - with_text.width() / 2), 8)
        self.assertEqual(recv.table.horizontalHeaderItem(RP.C_FEE_INV).text(), "세금계산서")
        recv.table.cellWidget(row_index(), RP.C_FEE_INV).setCurrentIndex(1)  # 기장료 세금계산서 발급
        self.app.processEvents()
        recv.table.cellWidget(row_index(), RP.C_ADJ_INV).setCurrentIndex(1)  # 조정료 세금계산서 발급
        self.app.processEvents()
        rec = next(r for r in recv.rows if r.client.id == saved.id).record
        self.assertEqual((rec.fee, rec.adjust_amount, rec.total, rec.paid_amount, rec.adjust_paid_amount, rec.unpaid),
                         (150000, 300000, 450000, 150000, 50000, 250000))
        self.assertEqual(rec.paid_date, f"{recv.month[:4]}-12-05")
        self.assertEqual(recv.table.item(row_index(), RP.C_FEE_PAIDDATE).text(), "12/05")   # 12/31 형식
        self.assertEqual(rec.adjust_paid_date, date.today().isoformat())
        self.assertEqual([recv.table.horizontalHeaderItem(c).text() for c in range(1, recv.table.columnCount())],
                         ["상호명", "대표자", "월 기장료", "세금계산서", "입금일", "입금액", "조정료", "세금계산서",
                          "입금일", "입금액", "당월 미수", "누적 미수", "메모"])
        self.assertTrue(rec.invoice_issued and rec.adjust_invoice_issued)
        # 도구: 체크한 거래처 일괄 처리 (세금계산서 발급 해제 후 다시 일괄 발급, 전액 입금)
        recv.table.cellWidget(row_index(), RP.C_FEE_INV).setCurrentIndex(0)
        self.app.processEvents()
        self.assertFalse(next(r for r in recv.rows if r.client.id == saved.id).record.invoice_issued)
        recv.table.item(row_index(), RP.C_CHECK).setCheckState(Qt.CheckState.Checked)
        self.assertIn(saved.id, recv._checked)
        self.assertIn("1곳 체크", recv.tools_btn.text())
        self.assertTrue(recv.tools_btn.text().startswith("도구모음"))
        self.assertEqual(recv._bulk_issue(adjust=False, confirm=False), 1)
        self.assertTrue(next(r for r in recv.rows if r.client.id == saved.id).record.invoice_issued)
        self.assertEqual(recv._bulk_pay_full(confirm=False), 1)
        rec = next(r for r in recv.rows if r.client.id == saved.id).record
        self.assertEqual((rec.paid_amount, rec.adjust_paid_amount, rec.unpaid), (150000, 300000, 0))
        rec.adjust_paid_amount = 50000
        db.save_receivable(rec)
        recv.refresh()
        self.assertTrue(recv.table.item(row_index(), RP.C_CHECK).checkState() == Qt.CheckState.Checked)  # 체크 유지
        recv._check_all(False)
        self.assertEqual(recv._checked, set())
        self.assertEqual(recv.tools_btn.text().strip(), "도구모음")
        # 표 제목(머리글)도 화면 설정 글꼴
        self.assertEqual(recv.table.horizontalHeader().font().family(), self.app.font().family())
        self.assertTrue(recv.table.horizontalHeader().font().bold())
        # 다음 달: 조정료는 같은 해면 이어서 보이고, 체크해서 일괄 청구 · 일괄 청구 해제
        cur_month = recv.month
        nxt = RP.R.shift_month(cur_month, 1)
        recv._set_month(nxt)
        nrow = next(r for r in recv.rows if r.client.id == saved.id)
        self.assertFalse(nrow.saved)
        if nxt[:4] == cur_month[:4]:
            self.assertTrue(nrow.adjust_carried)
            self.assertEqual(recv.table.item(row_index(), RP.C_ADJ).text(), "300,000")
            self.assertEqual(recv.table.item(row_index(), RP.C_ADJ_PAID).text(), "50,000")
        else:
            self.assertFalse(nrow.adjust_carried)                                  # 해가 바뀌면 이어지지 않음
        self.assertEqual(nrow.record.adjust_amount, 0)                             # 이 달 청구에는 넣지 않음
        recv.table.item(row_index(), RP.C_CHECK).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(recv._tool_actions["체크한 거래처 일괄 청구"].isVisible())
        self.assertEqual(recv._bulk_bill(confirm=False), 1)
        self.assertTrue(next(r for r in recv.rows if r.client.id == saved.id).saved)
        self.assertEqual(recv._bulk_unbill(confirm=False), 1)
        self.assertFalse(next(r for r in recv.rows if r.client.id == saved.id).saved)
        self.assertNotIn(saved.id, {r.client_id for r in db.list_receivables(month=nxt)})
        recv._set_month(cur_month)
        self.assertEqual(RP.parse_date_input("2026-12-08", 2026), ("2026-12-08", None))
        self.assertEqual(RP.parse_date_input("1208", 2026), ("2026-12-08", None))
        self.assertIsNotNone(RP.parse_date_input("13.40", 2026)[1])
        rd = RP.ReceivableDialog(next(r for r in recv.rows if r.client.id == saved.id), win)
        rd._fill_full(adjust=False)
        rd._fill_full(adjust=True)
        self.assertEqual((rd.paid.text(), rd.adj_paid.text()), ("150,000", "300,000"))
        recv.mode_seg.set_value("연간")
        recv.refresh()
        self.assertEqual(recv.stack.currentIndex(), 1)
        self.assertIn("250,000", recv.y_unpaid.value.text())
        self.assertLessEqual(recv.ytable.columnWidth(0), 240)                 # 상호명 칸 너무 넓지 않게
        # 연간 미수: 월 칸 금액(굵은 합계 포함)이 잘리지 않게 → 칸 폭 ≥ 글자 폭
        from PySide6.QtGui import QFontMetrics as _YFM
        yt = recv.ytable
        bfm = _YFM(__import__("workdesk.ui.theme", fromlist=["sized"]).sized(self.app.font(), 0, bold=True))
        for narrow in (False, True):
            if narrow:
                yt.resize(500, yt.height())
                self.app.processEvents()
            for c in range(1, 13):
                for r in range(yt.rowCount()):
                    it = yt.item(r, c)
                    if it is not None and it.text():
                        self.assertGreaterEqual(yt.columnWidth(c), __import__("PySide6.QtGui", fromlist=["x"]).QFontMetrics(it.font()).horizontalAdvance(it.text()) + 8)
        recv.year_view_seg.set_value("세금계산서 대조")
        recv._refresh_year()
        self.assertEqual(recv.year_stack.currentIndex(), 1)
        self.assertIn("450,000", recv.y_billed.value.text())                 # 연간 청구액
        self.assertEqual(recv.itable.horizontalHeaderItem(15).text(), "미발급액")
        self.assertEqual(recv.itable.item(0, 0).text(), saved_name := recv.itable.item(0, 0).text())
        self.assertEqual(recv.itable.item(0, int(recv.month[5:7])).text(), "발급")
        recv.inv_filter.set_value("미발급 있는 곳")
        recv._refresh_year()
        self.assertEqual(recv.itable.item(0, 0).text(), "미발급 합계")             # 모두 발급 → 합계 행만
        self.assertTrue(saved_name)
        recv.inv_filter.set_value("전체")
        # 하위 페이지: 신고대리 / 폐업·이관 (거래처 상태 기준)
        self.assertEqual([recv.group_cb.itemText(i) for i in range(recv.group_cb.count())],
                         ["기장", "신고대리", "폐업/이관"])
        recv.mode_seg.set_value("월별")
        recv.group_cb.setCurrentText("신고대리")
        self.app.processEvents()
        self.assertEqual(recv.table.horizontalHeaderItem(RP.C_FEE).text(), "수수료")
        self.assertTrue(all(r.client.status == "신고대리" for r in recv.rows))
        recv.group_cb.setCurrentText("폐업/이관")
        self.app.processEvents()
        self.assertTrue(all(r.client.status in ("폐업", "이관") for r in recv.rows))
        recv.group_cb.setCurrentText("기장")
        self.app.processEvents()
        self.assertEqual(recv.table.horizontalHeaderItem(RP.C_FEE).text(), "월 기장료")
        # 하위 페이지 선택 상자는 그대로 쓰되 화살표 아이콘은 없음 (화살표는 왼쪽 탭 바의 미수관리 옆)
        self.assertFalse(recv.group_cb.isHidden())
        self.assertIn("image: none", recv.group_cb.styleSheet())
        self.assertIn(4, win.fold_buttons)
        # 가운데 정렬 선택 상자(표의 발급/미발급 등): 글자가 상자 가운데에
        from workdesk.ui.widgets import CenterCombo
        gcb = CenterCombo(["기장", "신고대리"])
        gcb.resize(130, 32)
        with_text = gcb.grab().toImage()
        gcb.blockSignals(True)
        gcb.setItemText(gcb.currentIndex(), "")
        without_text = gcb.grab().toImage()
        gcb.setItemText(gcb.currentIndex(), "기장")
        gcb.blockSignals(False)
        xs = [x for x in range(with_text.width()) for y in range(with_text.height())
              if with_text.pixel(x, y) != without_text.pixel(x, y)]
        self.assertTrue(xs)
        self.assertLess(abs((min(xs) + max(xs)) / 2 - with_text.width() / 2), 4 if has_hangul_font() else 12)
        # 보고용 엑셀 저장 (월별 → 한 시트, 연간 → 두 시트)
        import openpyxl
        xp = recv.export_excel(os.path.join(tmp, "월별.xlsx"), ask_open=False)
        self.assertTrue(xp and os.path.exists(xp))
        self.assertIn("미수 관리", str(openpyxl.load_workbook(xp).active["A1"].value))
        recv.mode_seg.set_value("연간")
        recv.refresh()
        yp = recv.export_excel(os.path.join(tmp, "연간"), ask_open=False)      # 확장자 자동
        self.assertTrue(yp.endswith(".xlsx"))
        self.assertEqual(openpyxl.load_workbook(yp).sheetnames, ["연간 미수", "세금계산서 대조"])
        recv.mode_seg.set_value("월별")
        recv.refresh()
        # 왼쪽 탭 바의 하위 항목
        subs = win.sub_buttons[4]
        self.assertEqual(list(subs), ["기장", "신고대리", "폐업/이관"])
        self.assertTrue(subs["기장"].isChecked())
        win.switch_to(0)
        self.assertFalse(any(b.isChecked() for b in subs.values()))
        subs["신고대리"].click()
        self.app.processEvents()
        self.assertIs(win.stack.currentWidget(), recv)
        self.assertEqual(recv.group, "신고대리")
        self.assertTrue(subs["신고대리"].isChecked() and not subs["기장"].isChecked())
        self.assertEqual(recv.group_cb.currentText(), "신고대리")
        recv.group_cb.setCurrentText("기장")                                  # 드롭다운으로 바꾸면 탭 바도 따라감
        self.app.processEvents()
        self.assertTrue(subs["기장"].isChecked() and not subs["신고대리"].isChecked())
        # 하위 항목 접기/펼치기 (이 컴퓨터 설정 파일에 기억)
        from workdesk.core import storage as _st
        _st.config_dir = lambda: __import__("pathlib").Path(tmp)
        fold = win.fold_buttons[4]
        self.assertTrue(win.subs_open(4))
        fold.click()
        self.app.processEvents()
        self.assertFalse(win.subs_open(4))
        self.assertTrue(all(b.isHidden() for b in subs.values()))
        self.assertIn("receivables", _st.load_config().get("nav_folded", []))
        fold.click()
        self.app.processEvents()
        self.assertTrue(win.subs_open(4) and not subs["기장"].isHidden())
        # 화살표는 미수관리 버튼 안 오른쪽 끝에
        nav_b = win.nav_buttons[4]
        self.assertIs(fold.parent(), nav_b)
        self.assertGreater(fold.x(), nav_b.width() // 2)
        # 화살표 아이콘이 실제로 그려지는지 (단추 여백 때문에 가려지지 않게)

        def icon_drawn(btn):
            with_icon = btn.grab().toImage()
            ic = btn.icon()
            btn.setIcon(__import__("PySide6.QtGui", fromlist=["QIcon"]).QIcon())
            without = btn.grab().toImage()
            btn.setIcon(ic)
            return with_icon != without

        self.assertTrue(icon_drawn(fold))
        self.assertGreaterEqual(fold.contentsRect().width(), 14)

        # 신고대리: 미수 내역 직접 추가 (상호명·대표자·수수료·세금계산서·입금일·입금액·메모)
        recv.mode_seg.set_value("월별")
        recv.group_cb.setCurrentText("신고대리")
        self.app.processEvents()
        self.assertTrue(recv.add_btn.isVisible() or not recv.isVisible())
        self.assertEqual([recv.atable.horizontalHeaderItem(c).text() for c in range(1, recv.atable.columnCount())],
                         ["상호명", "대표자", "수수료", "세금계산서", "입금일", "입금액", "미수", "메모"])
        from workdesk.core.models import AgencyFee
        ad = RP.AgencyDialog(AgencyFee(month=recv.month), db.list_clients(), win)
        ad.name.setText("새로운상회")
        ad._match_client()
        self.assertIsNone(ad.entry.client_id)
        ad.rep.setText("박대표")
        ad.fee.setText("330,000")
        ad.inv.setCurrentIndex(1)
        ad.paid.setText("100,000")
        ad.memo.setPlainText("종소세 신고")
        ad._save()
        self.assertEqual(ad.result(), 1)
        recv._apply_agency_dialog(ad)
        self.assertEqual(recv.atable.rowCount(), 1)
        self.assertEqual(recv.atable.item(0, RP.A_NAME).text(), "새로운상회")
        self.assertEqual(recv.atable.item(0, RP.A_UNPAID).text(), "230,000")
        self.assertIn("330,000", recv.st_billed.value.text())
        self.assertFalse(recv.st_billed.cmp.isHidden())                          # 전월 대비
        self.assertIn("전월", recv.st_billed.cmp.text())
        # 표에서 바로: 입금액 → 미수 0
        recv.atable.item(0, RP.A_PAID).setText("330,000")
        self.app.processEvents()
        self.app.processEvents()
        self.assertEqual(recv.arows[0].unpaid, 0)
        # 거래처 목록에 있는 상호는 연결 + 대표자 자동
        ad2 = RP.AgencyDialog(AgencyFee(month=recv.month), db.list_clients(), win)
        ad2.name.setText(saved_client_name := db.get_client(saved.id).name)
        ad2._match_client()
        self.assertEqual(ad2.entry.client_id, saved.id)
        self.assertTrue(ad2.rep.text())
        self.assertTrue(saved_client_name)
        # 엑셀 (신고대리 양식)
        ap = recv.export_excel(os.path.join(tmp, "신고대리.xlsx"), ask_open=False)
        heads = [c.value for r in openpyxl.load_workbook(ap).active.iter_rows() for c in r]
        self.assertIn("수수료", heads)
        self.assertIn("새로운상회", heads)
        # 체크 후 삭제
        recv.atable.item(0, RP.A_CHECK).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(recv._bulk_delete_agency(confirm=False), 1)
        self.assertEqual(db.list_agency_fees(), [])
        recv.group_cb.setCurrentText("기장")
        self.app.processEvents()
        recv.mode_seg.set_value("연간")
        recv.refresh()
        recv.year_view_seg.set_value("미수")
        recv._refresh_year()
        recv._year_cell_open(0, int(recv.month[5:7]))
        self.assertEqual(recv.stack.currentIndex(), 0)

        # 메모 탭: 거래처 고르기 → 메모 추가 · 고정 1건 맨 위 · 중요 · 일반(날짜 최신순) · 검색 · 상세 검색
        from workdesk.ui.memos import page as MP
        from workdesk.core.models import ClientMemo
        win.switch_to(5)
        self.assertIs(win.stack.currentWidget(), memo_page)
        self.assertFalse(memo_page.add_btn.isEnabled())                       # 거래처 고르기 전
        memo_page.open_client(saved.id)
        self.assertTrue(memo_page.add_btn.isEnabled())
        self.assertEqual(memo_page.title.text(), db.get_client(saved.id).name)

        def add(text, d, important=False, pinned=False):
            dlg = memo_page.new_memo_dialog()
            dlg.content.setPlainText(text)
            dlg.date.setDate(QDate.fromString(d, "yyyy-MM-dd"))
            dlg.important.setChecked(important)
            dlg.pinned.setChecked(pinned)
            dlg._save()
            self.assertEqual(dlg.result(), 1)
            memo_page.save_from_dialog(dlg)
            return dlg.memo

        add("일반 오래된 메모", "2026-10-01")
        add("일반 최신 메모 부가세", "2026-12-01")
        add("중요한 메모", "2026-09-01", important=True)
        p1 = add("첫 고정 메모", "2026-01-01", pinned=True)
        p2 = add("새 고정 메모 부가세", "2026-02-01", pinned=True)
        order = [c.memo.content for c in memo_page.cards]
        self.assertEqual(order, ["새 고정 메모 부가세", "첫 고정 메모", "중요한 메모", "일반 최신 메모 부가세",
                                 "일반 오래된 메모"])                          # 고정 여러 개 (최신순)
        self.assertTrue(memo_page.cards[0].property("pinned") and memo_page.cards[1].property("pinned"))
        self.assertTrue(next(m for m in db.list_memos(saved.id) if m.id == p1.id).pinned)
        # 별 단추로 중요 표시 → 중요 묶음으로 이동 (중요 안에서도 날짜 최신순)
        memo_page.cards[4].star_btn.click()
        self.app.processEvents()
        self.assertEqual([c.memo.content for c in memo_page.cards][2:4], ["일반 오래된 메모", "중요한 메모"])
        self.assertTrue(memo_page.cards[2].memo.important)
        # 고정 단추: 3개까지 고정, 4번째는 안 됨 (안내 후 그대로)
        memo_page.cards[2].pin_btn.click()
        self.app.processEvents()
        self.assertEqual(memo_page.cards[0].memo.content, "일반 오래된 메모")
        self.assertEqual(sum(1 for m in db.list_memos(saved.id) if m.pinned), 3)
        memo_page.cards[3].pin_btn.click()                                    # 중요한 메모 → 4번째 고정 시도
        self.app.processEvents()
        self.assertEqual(sum(1 for m in db.list_memos(saved.id) if m.pinned), 3)
        self.assertFalse(next(m for m in db.list_memos(saved.id) if m.content == "중요한 메모").pinned)
        self.assertGreaterEqual(memo_page.cards[0].star_btn.contentsRect().width(), 16)   # 별·압정 아이콘 보임
        self.assertTrue(icon_drawn(memo_page.cards[0].pin_btn))
        # 이 페이지 안 검색
        memo_page.search.setText("부가세")
        self.app.processEvents()
        self.assertEqual(len(memo_page.cards), 2)
        self.assertIn("검색 결과 2건", memo_page.sub.text())
        memo_page.search.setText("없는말")
        self.assertTrue(memo_page.empty.isVisibleTo(memo_page) and not memo_page.cards)
        memo_page.search.clear()
        # 상세 검색: 모든 거래처, 거래처 지정, 기간, 중요만 → 결과 더블클릭으로 이동
        from workdesk.core.models import Client as _Cl
        oid = db.add_client(_Cl(code="M900", biz_no=biz("413456789"), name="메모검색상사", client_type="개인",
                                rep_name="최", vat_type="일반", status="기장", bookkeeping_fee=100000))
        memo_page.reload_clients()
        other = next(c for c in db.list_clients() if c.id == oid)
        db.save_memo(ClientMemo(client_id=other.id, memo_date="2026-12-05", content="다른 거래처 부가세 자료"))
        adv = MP.AdvancedSearchDialog(db, memo_page.client, win)
        adv.keyword.setText("부가세")
        self.assertEqual(len(adv.run()), 3)
        adv.client_cb.setCurrentIndex(adv.client_cb.findData(other.id))
        self.assertEqual([h.client.id for h in adv.run()], [other.id])
        adv.client_cb.setCurrentIndex(0)
        adv.important_only.setChecked(True)
        self.assertEqual(len(adv.run()), 1)                                  # 고정된 '새 고정 메모 부가세'
        adv.important_only.setChecked(False)
        adv.use_period.setChecked(True)
        adv.d_from.setDate(QDate(2026, 12, 3))
        adv.d_to.setDate(QDate(2026, 12, 31))
        hits = adv.run()
        self.assertEqual(len(hits), 1)
        adv.open_memo.connect(memo_page.jump_to)
        adv._open_row(0)
        self.app.processEvents()
        self.assertEqual(memo_page.client.id, other.id)
        self.assertEqual(memo_page.cards[0].memo.id, hits[0].memo.id)
        adv.close()
        # 삭제
        memo_page.delete_memo(memo_page.cards[0].memo, confirm=False)
        self.assertEqual(db.list_memos(other.id), [])
        self.assertIn("<span", MP.highlight("부가세 <b>", "부가세"))
        self.assertNotIn("<b>", MP.highlight("부가세 <b>", "부가세"))
        self.assertTrue(p2.id)

        # 신고관리: 맨 위 세목 보드(마감일 표시, 아이콘 없음) → 원천세 화면 (현황 보드 + 목록)
        from workdesk.ui.filings import page as FP
        from workdesk.core import wht as WH
        win.switch_to(6)
        self.assertIs(win.stack.currentWidget(), filing_page)
        self.assertEqual(list(filing_page.cards), ["원천세", "지급명세서", "부가가치세", "면세", "법인세", "종합소득세"])
        self.assertLessEqual(filing_page.cards["원천세"].height(), 60)               # 예전의 절반 정도
        from PySide6.QtWidgets import QLabel as _QL
        self.assertFalse(any(not lb.pixmap().isNull() for lb in filing_page.cards["원천세"].findChildren(_QL)))
        filing_page.set_month("2027-03")
        self.assertIn("03/10", filing_page.cards["원천세"].due.text())               # 보드 안에 마감일
        self.assertIn("03/31", filing_page.cards["법인세"].due.text())
        self.assertIn("없음", filing_page.cards["부가가치세"].due.text())
        wp = filing_page.panels["원천세"]
        self.assertIs(filing_page.stack.currentWidget(), wp)
        self.assertEqual([wp.table.horizontalHeaderItem(c).text() for c in range(wp.table.columnCount())],
                         ["", "상호명", "대표자", "사업자번호", "구분", "원천구분", "급여일", "근로", "일용", "사업", "퇴직", "기타", "이자배당", "", "신고", "전달",
                          "납부"])                                                  # 맨 앞 체크 칸, 메모 칸 없음
        # 원천신고유형이 신고안함이 아닌 거래처는 자동으로 리스트에 (거래처 화면의 '신고 대상'은 없어짐)
        from workdesk.core.models import Client as _WC
        self.assertFalse(hasattr(clients.form, "filing_taxes"))
        wid = db.add_client(_WC(code="W100", biz_no=biz("513456789"), name="원천상사", client_type="개인",
                                rep_name="원대표", vat_type="일반", status="기장", wht_type="당월",
                                income_types=["근로(상용)"]))
        filing_page.refresh()
        self.assertTrue(any(row.client and row.client.id == wid for row in wp.rows))       # 바로 올라옴
        win.switch_to(6)
        filing_page.select_tax("원천세")

        def ridx():
            return next(i for i, row in enumerate(wp.shown) if row.client and row.client.id == wid)
        r = ridx()
        self.assertEqual(wp.table.item(r, FP.C_KIND0).checkState(), Qt.CheckState.Unchecked)   # 거래처 소득 종류와 연동 안 함
        wp.table.item(r, FP.C_KIND0).setCheckState(Qt.CheckState.Checked)          # 근로는 직접 체크
        self.app.processEvents()
        r = ridx()
        wp.set_payday(wp.shown[r], "25")
        self.app.processEvents()
        r = ridx()
        self.assertEqual(wp.table.item(r, FP.C_PAY).text(), "25일")
        pdlg = FP.TargetDialog(wp.shown[r], wp.month, wp)                          # 급여일: 당월 / 익월
        self.assertEqual((pdlg.pay_next.currentText(), pdlg.pay.currentData()), ("당월", "25"))
        pdlg.pay_next.setCurrentIndex(1)
        pdlg._save()
        self.assertEqual(wp.shown[r].target.pay_day, "익25")
        wp.set_payday(wp.shown[r], "익25")
        self.app.processEvents()
        r = ridx()
        self.assertEqual(wp.table.item(r, FP.C_PAY).text(), "익월 25일")
        wp.set_payday(wp.shown[r], "25")
        self.app.processEvents()
        r = ridx()
        tid = wp.shown[r].target.id
        wp.table.item(r, FP.C_STEP0).setCheckState(Qt.CheckState.Checked)          # 신고
        wp.table.item(r, FP.C_KIND0 + 3).setCheckState(Qt.CheckState.Checked)      # 퇴직
        self.app.processEvents()
        rec = db.filing_records("2027-03")[tid]
        self.assertEqual((rec.filed, rec.kinds), (True, ["근로", "퇴직"]))
        self.assertIn("1 /", wp.t_filed.value.text())                              # 현황 보드
        self.assertFalse(hasattr(wp, "t_done"))                                    # 모두 완료 칸 없음
        self.assertIs(wp.t_filed.parent(), wp.stat_board)                          # 한 칸 안에 4구역
        self.assertLessEqual(filing_page.cards["원천세"].width(), 160)
        # 가운데 체크 상자를 누르면 바뀜
        rect = wp.table.visualItemRect(wp.table.item(r, FP.C_STEP0 + 1))
        from PySide6.QtTest import QTest
        QTest.mouseClick(wp.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.app.processEvents()
        self.assertTrue(db.filing_records("2027-03")[tid].delivered)
        # 직접 추가 (거래처에 없는 업체) + 상호명 → 상세: 집계 제외 · 리스트에서 빼기
        wp.add_target((None, "수동추가상회", "김수동"))
        self.app.processEvents()
        man = next(row for row in wp.rows if row.manual)
        self.assertEqual((man.name, man.rep_name), ("수동추가상회", "김수동"))
        total_before = int(wp.t_total.value.text().split("곳")[0])
        dlg = FP.TargetDialog(man, wp.month, wp)
        dlg.exclude.setChecked(True)
        dlg._save()
        wp.apply_detail(dlg)
        self.app.processEvents()
        self.assertTrue(next(row for row in wp.rows if row.manual).excluded)
        self.assertEqual(int(wp.t_total.value.text().split("곳")[0]), total_before - 1)   # 집계에서 빠짐
        self.assertIn("제외 1", wp.t_total.value.text())
        man = next(row for row in wp.rows if row.manual)
        dlg = FP.TargetDialog(man, wp.month, wp)
        dlg.removed = True
        wp.apply_detail(dlg)
        self.app.processEvents()
        self.assertFalse(any(row.manual for row in wp.rows))
        cdlg = FP.TargetDialog(next(row for row in wp.rows if row.client and row.client.id == wid), wp.month, wp)
        self.assertIsNone(cdlg.name_edit)                                          # 거래처 업체는 상세만
        cdlg.reject()
        # 원천세 표: 설정 글꼴, 기타 칸, 이자배당 | 신고 사이 구분선, 체크 칸 고르게
        self.assertEqual(wp.table.font().family(), self.app.font().family())
        heads = [wp.table.horizontalHeaderItem(c).text() for c in range(wp.table.columnCount())]
        self.assertEqual(heads[FP.C_KIND0:FP.C_END], ["근로", "일용", "사업", "퇴직", "기타", "이자배당", "", "신고", "전달", "납부"])
        if has_hangul_font():
            self.assertEqual(wp.table.columnWidth(FP.C_SEP), FP.SEP_W)
        wp.table.resize(1200, 400)
        self.app.processEvents()
        widths = [wp.table.columnWidth(c) for c in list(range(FP.C_KIND0, FP.C_SEP)) + list(range(FP.C_STEP0, FP.C_END))]
        self.assertLessEqual(max(widths) - min(widths), 2)                         # 체크 칸 폭이 고름
        self.assertLessEqual(max(widths), FP.UNIFORM_MAX)                         # 체크 칸은 넓어도 최대 폭까지
        self.assertEqual(wp.table.item(ridx(), FP.C_TYPE).text(), "개인")            # 구분 · 원천구분
        self.assertEqual(wp.table.item(ridx(), FP.C_WHT).text(), "당월")
        self.assertIn("-", wp.table.item(ridx(), FP.C_BIZ).text())                    # 사업자번호
        self.assertEqual(wp.table.columnWidth(FP.C_PAY), wp.table.columnWidth(FP.C_KIND0))
        self.assertTrue(wp.table.item(0, FP.C_NAME).textAlignment() & int(Qt.AlignmentFlag.AlignHCenter))   # 가운데 정렬
        self.assertLessEqual(wp.table.columnWidth(FP.C_NAME), 320)                  # 상호명 칸이 너무 길지 않게
        # 지급명세서 월별: 원천세에서 근로를 체크한 '원천상사'가 자동으로
        filing_page.select_tax("지급명세서")
        ps_panel = filing_page.panels["지급명세서"]
        self.assertIs(filing_page.stack.currentWidget(), ps_panel)
        pp = ps_panel.monthly
        self.assertIs(ps_panel.inner.currentWidget(), pp)                          # 처음엔 월별
        self.assertEqual(pp.title.text(), "2월 지급분")                             # 지급분만
        self.assertEqual(pp.t_total.title.text(), "신고 대상")
        self.assertEqual([pp.table.horizontalHeaderItem(c).text() for c in range(pp.table.columnCount())],
                         ["", "상호명", "대표자", "근로", "일용", "사업", "기타", "근로내용"])   # 구분선 · 메모 없음
        prow = next(i for i, row in enumerate(pp.shown) if row.client and row.client.id == wid)
        self.assertTrue(pp.shown[prow].derived)
        # 원천세에서 체크한 소득 칸만 활성화, 체크하면 그 소득 제출 · 신고 대상은 소득별로 셈
        targets = pp.shown[prow].kinds
        self.assertIn("근로", targets)
        for k, kind in enumerate(WH.PS_KINDS):
            enabled = bool(pp.table.item(prow, FP.P_KIND0 + k).flags() & Qt.ItemFlag.ItemIsEnabled)
            self.assertEqual(enabled, kind in targets, kind)
        self.assertEqual(pp.table.item(prow, FP.P_KIND0).checkState(), Qt.CheckState.Unchecked)  # 아직 제출 전
        self.assertEqual([t.title.text() for t in pp.t_kinds.values()], ["근로", "일용", "사업", "기타"])
        n_work = WH.ps_summarize(pp.rows).kind_total["근로"]
        self.assertEqual(pp.t_kinds["근로"].value.text(), f"0 / {n_work}")
        pp.table.item(prow, FP.P_KIND0).setCheckState(Qt.CheckState.Checked)       # 근로 제출
        self.app.processEvents()
        self.assertEqual(pp.t_kinds["근로"].value.text(), f"1 / {n_work}")
        off = next((k for k in WH.PS_KINDS if k not in targets), None)
        if off is not None:                                                         # 비활성 칸은 바뀌지 않음
            col = FP.P_KIND0 + WH.PS_KINDS.index(off)
            pp.table.item(prow, col).setCheckState(Qt.CheckState.Checked)
            self.app.processEvents()
            pp.refresh()
            prow = next(i for i, row in enumerate(pp.shown) if row.client and row.client.id == wid)
            self.assertNotIn(off, pp.shown[prow].submitted)
        pp.table.item(prow, FP.P_FILED).setCheckState(Qt.CheckState.Checked)       # 근로내용
        self.app.processEvents()
        self.assertIn("1 /", pp.t_filed.value.text())
        pp.refresh()
        self.assertTrue(next(row for row in pp.rows if row.client and row.client.id == wid).record.filed)
        # 지급명세서 연간: 월별에 신고내역이 있던 '원천상사'가 2027년 귀속에
        ps_panel.set_mode("연간")
        ap = ps_panel.annual
        self.assertTrue(ap.year_bar.isVisibleTo(ap))                               # 연간은 화면 안에 연도
        self.assertIs(ps_panel.inner.currentWidget(), ap)
        ap.set_year(2027)
        self.assertEqual([ap.table.horizontalHeaderItem(c).text() for c in range(ap.table.columnCount())],
                         ["", "상호명", "대표자", "근로", "의료비", "사업", "기타", "퇴직", "이자배당"])
        ai = next((i for i, row in enumerate(ap.shown) if row.client and row.client.id == wid), None)
        if ai is not None:                         # 오늘 날짜가 2027-03 이전이면 아직 세지 않음
            ap.table.item(ai, FP.A_KIND0 + 1).setCheckState(Qt.CheckState.Checked)     # 의료비
            self.app.processEvents()
            ap.refresh()
            self.assertIn("의료비", next(r for r in ap.rows if r.client and r.client.id == wid).record.kinds)
        ps_panel.set_mode("월별")
        self.assertFalse(hasattr(filing_page, "nav_stack"))                       # 맨 위 기간 조절은 없음
        pp.month_bar.changed.emit("2027-04")                                      # 화면 안에서 달 바꾸기
        self.assertEqual((filing_page.month, pp.month, pp.month_bar.lb.text()), ("2027-04", "2027-04", "2027년 4월"))
        pp.month_bar.changed.emit("2027-03")
        picker = pp.month_bar.open_picker()                                       # 연도별 달 캘린더
        self.assertTrue(picker.buttons[2].isChecked())                            # 3월 표시
        picker.year_list.setCurrentRow(picker._years.index(2026))                # 왼쪽 연도 목록에서 2026년
        self.assertEqual(picker.year, 2026)
        picker.buttons[10].click()                                                # 2026년 11월
        self.assertEqual(filing_page.month, "2026-11")
        pp.month_bar.changed.emit("2027-03")
        # 부가가치세 · 종합소득세: 개인 · 일반과세 '원천상사'가 자동으로, 법인세에는 없음
        for tax in ("부가가치세", "종합소득세"):
            filing_page.select_tax(tax)
            gp = filing_page.panels[tax]
            gi = next(i for i, row in enumerate(gp.shown) if row.client and row.client.id == wid)
            gp.table.item(gi, FP.G_STEP0).setCheckState(Qt.CheckState.Checked)
            self.app.processEvents()
            self.assertIn("1 /", gp.t_filed.value.text())
        # 부가세 메뉴(1기 예정~2기 확정) · 납부 금액 · 기납부 불러오기
        vp = filing_page.panels["부가가치세"]
        filing_page.select_tax("부가가치세")
        self.assertEqual(list(vp.period_seg.buttons), ["1기 예정", "1기 확정", "2기 예정", "2기 확정"])
        self.assertEqual(vp.cur_period(), (2027, "V1P"))                          # 3월 → 1기 예정
        self.assertTrue(vp.period_bar.isVisibleTo(vp))                             # 화면 안: 연도 + 1기 예정~2기 확정
        self.assertEqual(vp.year_lb.text(), "2027년 귀속")
        vp.set_period(2026, "V2F")
        self.assertEqual(vp.cur_period(), (2026, "V2F"))
        filing_page.select_tax("원천세")
        self.assertEqual(wp.month_bar.lb.text(), "2027년 3월")
        self.assertEqual(wp.title.text(), "2월 지급분")                             # 지급분만                      # 원천세는 화면 안에서 달
        filing_page.select_tax("부가가치세")
        self.assertEqual(vp.cur_period(), (2026, "V2F"))                          # 고른 기간 유지
        vp.set_period(2027, "V1P")
        self.assertFalse(vp.prepaid_btn.isVisibleTo(vp))
        vi = next(i for i, row in enumerate(vp.shown) if row.client and row.client.id == wid)
        vp.table.item(vi, FP.G_PAY).setText("1,200,000")
        self.app.processEvents()
        self.assertEqual(db.filing_records("2027-V1P")[vp.shown[vi].target.id].pay_amount, 1_200_000)
        vp._on_period_seg("1기 확정")
        self.assertTrue(vp.prepaid_btn.isVisibleTo(vp))
        self.assertGreaterEqual(vp.pull_prepaid(), 1)
        vi = next(i for i, row in enumerate(vp.shown) if row.client and row.client.id == wid)
        self.assertEqual(vp.table.item(vi, FP.G_PRE).text(), "1,200,000")
        self.assertEqual(list(filing_page.panels["종합소득세"].period_seg.buttons), ["중간예납", "정기신고"])
        filing_page.select_tax("법인세")
        self.assertFalse(any(row.client and row.client.id == wid for row in filing_page.panels["법인세"].rows))
        filing_page.panels["법인세"].add_target((None, "직접법인", "최"))           # 거래처에 없는 업체는 추가
        self.app.processEvents()
        self.assertIn("직접법인", [row.name for row in filing_page.panels["법인세"].rows])
        filing_page.select_tax("원천세")
        filing_page.select_tax("부가가치세")
        self.assertIs(filing_page.stack.currentWidget(), filing_page.panels["부가가치세"])
        self.assertTrue(filing_page.cards["부가가치세"].property("selected"))
        self.assertEqual(FP.due_text(date(2027, 1, 11)), "01/11 (월)")
        self.assertEqual(WH.payday_text("말일"), "말일")
        filing_page.select_tax("원천세")
        # 반기 신고 업체: 매달 리스트에 보이되 1 · 7월 신고분이 아니면 신고 · 전달 · 납부 칸 비활성, 집계 안 함
        for i, row in enumerate(wp.shown):
            if row.half_off:
                self.assertIn("(반기)", wp.table.item(i, FP.C_NAME).text())
                self.assertFalse(wp.table.item(i, FP.C_STEP0).flags() & Qt.ItemFlag.ItemIsEnabled)
                self.assertTrue(wp.table.item(i, FP.C_KIND0).flags() & Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(int(wp.t_total.value.text().split("곳")[0]),
                         len([r for r in wp.rows if not r.excluded and not r.half_off]))
        # 모든 신고 리스트: 맨 앞 체크 칸 + 도구모음 일괄 처리, 상호명 두 번 누르면 집계 제외(제외 줄은 아래로)
        r = ridx()
        wp.table.item(r, FP.C_SEL).setCheckState(Qt.CheckState.Checked)
        self.assertIn("1곳 체크", wp.tools_btn.text())
        self.assertEqual(wp.bulk_set({"paid": True}, "납부 완료"), 1)
        self.assertTrue(db.filing_records(wp.month)[tid].paid)
        self.assertEqual(wp.table.item(ridx(), FP.C_SEL).checkState(), Qt.CheckState.Checked)   # 체크 유지
        wp._name_double_clicked(ridx(), FP.C_NAME)
        self.app.processEvents()
        self.assertTrue(db.filing_records(wp.month)[tid].excluded)
        self.assertTrue(wp.shown[-1].excluded)
        self.assertFalse(any(row.excluded for row in wp.shown[:-1]))
        wp._name_double_clicked(ridx(), FP.C_NAME)                                 # 다시 두 번 → 포함
        self.app.processEvents()
        self.assertFalse(db.filing_records(wp.month)[tid].excluded)
        wp.check_all(False)
        self.assertEqual(wp.tools_btn.text().strip(), "도구모음")
        # '완료' 보기: 완료한 업체가 없어도 표 제목 줄은 그대로 (사라지지 않음)
        wp.view_seg.set_value("완료")
        wp._fill()
        self.assertFalse(wp.table.isHidden())
        if not wp.shown:
            self.assertFalse(wp.empty.isHidden())
        wp.view_seg.set_value("전체")
        wp._fill()
        for tax in ("지급명세서", "부가가치세", "면세", "법인세", "종합소득세"):
            filing_page.select_tax(tax)
            panel = filing_page.panels[tax]
            panel = getattr(panel, "monthly", panel)
            self.assertEqual(panel.table.horizontalHeaderItem(0).text(), "")
            self.assertTrue(hasattr(panel, "tools_btn"))
        # 법인세 · 종합소득세 중간예납 리스트에는 기납부 금액 칸 없음
        for tax in ("법인세", "종합소득세"):
            filing_page.select_tax(tax)
            cp = filing_page.panels[tax]
            cp.set_period(2027, "MID")
            self.assertTrue(cp.table.isColumnHidden(FP.G_PRE))
            cp.set_period(2027, "REG")
            self.assertFalse(cp.table.isColumnHidden(FP.G_PRE))
        filing_page.select_tax("부가가치세")
        self.assertFalse(filing_page.panels["부가가치세"].table.isColumnHidden(FP.G_PRE))
        # 면세(사업장현황신고): 부가가치세와 법인세 사이, 낼 세금이 없어 금액 칸 없음
        filing_page.select_tax("면세")
        xp = filing_page.panels["면세"]
        self.assertIs(filing_page.stack.currentWidget(), xp)
        self.assertTrue(xp.table.isColumnHidden(FP.G_PAY) and xp.table.isColumnHidden(FP.G_PRE))
        self.assertIn("사업장현황신고", xp.title.text())
        self.assertFalse(filing_page.panels["법인세"].table.isColumnHidden(FP.G_PAY))
        filing_page.select_tax("원천세")

        # 전체 검색 (탭 바 맨 위): 모든 탭에서 찾고, 누르면 그 탭으로
        win.global_search.setText("원천상사")
        win.run_global_search()
        self.assertTrue(win.search_hits)
        self.assertGreater(win.search_model.rowCount(), 1)            # 머리글 + 결과
        hit = next(h for h in win.search_hits if h.kind == "거래처")
        win.open_search_hit(hit)
        self.assertIs(win.stack.currentWidget(), clients)
        memo_hit = next((h for h in __import__("workdesk.core.search", fromlist=["search"]).search(db, "부가세")
                         if h.kind == "메모"), None)
        if memo_hit is not None:
            win.open_search_hit(memo_hit)
            self.assertIs(win.stack.currentWidget(), memo_page)
            self.assertEqual(memo_page.client.id, memo_hit.target["client_id"])
        win.global_search.setText("없는검색어zz")
        win.run_global_search()
        self.assertEqual(win.search_hits, [])
        win.global_search.clear()
        # 탭 순서 바꾸기 (화면 설정): 순서대로 탭 바에 놓이고, 이 컴퓨터 설정에 저장
        from workdesk.ui import shell as SH
        from workdesk.core import storage as _st2
        _st2.config_dir = lambda: __import__("pathlib").Path(tmp)
        keys = [k for k, _t in win.nav_tabs()]
        new = ["memos"] + [k for k in keys if k != "memos"]
        SH.save_nav_order(new)
        win.apply_nav_order(SH.load_nav_order())
        self.assertEqual([k for k, _t in win.nav_tabs()], new)
        self.assertIs(win.nav_lay.itemAt(0).widget(), win.nav_groups[5])   # 메모 묶음이 맨 위
        self.assertEqual(SH.order_from_keys(["없는탭", "memos"])[0], 5)       # 모르는 key 무시, 나머지는 뒤에
        self.assertEqual(len(SH.order_from_keys([])), len(SH.PAGES))
        from workdesk.ui.appearance import AppearanceDialog as _AD
        ad = _AD(win)
        self.assertEqual(ad.tab_order(), new)
        ad.tab_list.setCurrentRow(0)
        ad._move_tab(1)
        self.assertEqual(ad.tab_order()[1], "memos")
        ad._fill_tabs(ad._default_tabs)
        self.assertEqual(ad.tab_order()[0], "home")
        ad.reject()
        SH.save_nav_order([])
        win.apply_nav_order([])
        self.assertEqual(win.nav_order, list(range(len(SH.PAGES))))
        # 거래처 목록 글자는 모두 가운데 정렬
        clients.apply_view()
        ct = clients.table.table
        if ct.rowCount():
            self.assertTrue(all(ct.item(0, c).textAlignment() & int(Qt.AlignmentFlag.AlignHCenter.value)
                                for c in range(ct.columnCount())))

        # 엑셀 미리보기 창
        p = os.path.join(tmp, "u.xlsx")
        excel_io.write_template(p)
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "거래처"
        ws.append([c.header for c in excel_io.COLUMNS])
        ws.append(["B1", biz("223456789"), "엑셀상사", "개인", "", "이"])
        ws.append(["B2", "1", "", "", "", ""])
        wb.save(p)
        res = excel_io.parse_upload(p, db.all_biz_nos(), db.all_codes())
        dlg = ExcelUploadDialog(db, res, win)
        self.assertEqual(dlg.table.rowCount(), 2)

        EventDialog(ctx, None, on_date=date.today(), parent=win)
        TaskDialog(ctx, db.list_tasks()[0], parent=win)
        win.switch_to(0)
        self.app.processEvents()

        # 화면 설정: 글꼴·크기·배경색 미리보기, 저장, 취소 시 되돌림
        from workdesk.ui import theme
        from workdesk.ui.appearance import AppearanceDialog, load_appearance
        from workdesk.core import storage
        storage.config_dir = lambda: __import__("pathlib").Path(tmp)   # 실제 설정 파일을 건드리지 않음
        self.assertFalse(hasattr(win, "logo"))
        dlg = AppearanceDialog(win)
        # 글꼴 목록은 이름만 표시 (예시 글자 없음)
        from PySide6.QtWidgets import QFontComboBox
        self.assertNotIsInstance(dlg.font_box, QFontComboBox)
        names = [dlg.font_box.itemText(i) for i in range(dlg.font_box.count())]
        self.assertTrue(names)
        self.assertFalse(any(n.startswith("@") for n in names))
        # 목록의 각 글꼴 이름은 그 글꼴 모양으로 표시
        i0 = 0
        item_font = dlg.font_box.itemData(i0, Qt.ItemDataRole.FontRole)
        self.assertEqual(item_font.family(), dlg.font_box.itemText(i0))
        if len(names) > 1:
            other = next(n for n in names if n != dlg.current()["font_family"])
            dlg.font_box.setCurrentText(other)
            dlg.flush_preview()
            self.assertEqual(dlg.current()["font_family"], other)
            self.assertEqual(self.app.font().family(), other)
            self.assertEqual(dlg.font_box.font().family(), other)                 # 상자 글자도 그 글꼴
            self.assertFalse(dlg.font_box.isEditable())                           # 눌러서 펼치는 드롭다운
            # 거래처 사이드바·캘린더도 바뀐 글꼴을 씀
            from workdesk.ui.clients.sidebar import ClientDelegate  # noqa: F401
            clients.sidebar.set_clients(db.list_clients(), len(db.list_clients()), None)
            self.assertEqual(clients.sidebar.tree.font().family(), other)
        dlg.size_box.setValue(12)
        dlg._set_bg("#FFFFFF")
        dlg.flush_preview()
        self.assertEqual(self.app.font().pixelSize(), 16)   # 12pt → 정수 16px
        self.assertEqual(theme.BG, "#FFFFFF")
        dlg.reject()                                      # 취소 → 원래대로
        # 모든 글꼴은 정수 픽셀 + 힌팅 (Windows에서 글자가 이글거리지 않도록)
        from PySide6.QtGui import QFont
        self.assertGreater(self.app.font().pixelSize(), 0)
        if sys.platform.startswith("win"):
            self.assertEqual(self.app.font().hintingPreference(), QFont.HintingPreference.PreferFullHinting)
        css = theme.build_stylesheet("#FFFFFF", 10, "x")
        self.assertNotIn("pt;", css)
        self.assertEqual(self.app.font().pixelSize(), theme.base_px(theme.DEFAULT_FONT_SIZE))
        self.assertEqual(theme.BG, theme.DEFAULT_BG)
        dlg = AppearanceDialog(win)
        dlg.size_box.setValue(11)
        dlg._set_bg("#F7F4EE")
        dlg._save()
        # 거래처 목록 표도 바뀐 글꼴·크기를 따름
        clients.apply_view()
        self.app.processEvents()
        if clients.table.table.rowCount():
            it = clients.table.table.item(0, LV.NAME_COL)
            self.assertEqual(it.font().family(), self.app.font().family())
            if has_hangul_font():                 # 자리가 모자라면 표 글자를 줄이므로 실제 글자 폭일 때만
                self.assertEqual(it.font().pixelSize(), self.app.font().pixelSize())
            self.assertTrue(it.font().bold())
            self.assertEqual(clients.table.table.horizontalHeaderItem(9).text(), "원천신고유형")
            self.assertEqual(clients.table.table.horizontalHeader().font().family(), self.app.font().family())
            # 상호명 칸은 가장 긴 상호명(굵게)보다 넓게 → 잘리지 않음, 창이 넓으면 남는 폭까지
            from PySide6.QtGui import QFontMetrics as _QFM
            t = clients.table.table
            nc = LV.NAME_COL
            longest = max(_QFM(t.item(r, nc).font()).horizontalAdvance(t.item(r, nc).text()) for r in range(t.rowCount()))
            if has_hangul_font():
                self.assertGreaterEqual(t.columnWidth(nc), min(longest + 20, 420))
            clients.table.resize(700, 500)
            self.app.processEvents()
            if has_hangul_font():
                self.assertGreaterEqual(t.columnWidth(nc), min(longest + 20, 420))
        self.assertEqual(load_appearance()["bg"], "#F7F4EE")
        self.assertEqual(load_appearance()["font_size"], 11)
        self.assertEqual(theme.normalize_appearance({"bg": "#000000"})["bg"], theme.DEFAULT_BG)  # 어두운 색 거부
        # 흰색 기본: 예전 기본 배경으로 저장된 설정은 한 번만 새 기본(흰색)으로
        self.assertEqual(theme.DEFAULT_BG, "#FFFFFF")
        storage.save_config({"appearance": {"bg": "#F7F5FA", "font_size": 11}})
        self.assertEqual(load_appearance()["bg"], "#FFFFFF")
        save_cfg = storage.load_config()
        save_cfg["appearance"]["bg"] = "#F6F6F8"            # 이후 사용자가 연회색을 직접 고르면 유지
        storage.save_config(save_cfg)
        self.assertEqual(load_appearance()["bg"], "#F6F6F8")
        css = theme.build_stylesheet(theme.DEFAULT_BG, 10, "x")
        self.assertIn(theme.PRIMARY_FILL, css)
        # 푸른 계열 색은 쓰지 않음 (할 일 포함)
        import colorsys
        for name in ("task", "task_done", "event", "deadline"):
            for hexc in theme.KIND_COLORS[name]:
                r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))
                h, _l, sat = colorsys.rgb_to_hls(r, g, b)
                self.assertFalse(0.45 <= h <= 0.75 and sat > 0.08, f"{name} {hexc} 푸른색")
        self.assertNotIn("color: white; font-weight: 700", css)   # 파스텔 바탕 위 흰 글씨 없음
        # 미수 관리 체크 칸도 다른 탭과 같은 둥근 체크 상자
        from workdesk.ui.widgets import CenterCheckDelegate
        self.assertIsInstance(recv.table.itemDelegateForColumn(0), CenterCheckDelegate)
        # 자동 발급: 거래처·서류 고르기, 기록된 단계로 작업 만들기, 작업자 알림 반영 (브라우저는 띄우지 않음)
        from pathlib import Path as _P
        from workdesk.core.autofetch import catalog as _cat
        win.switch_to(win.pages.index(autofetch_page))
        af = autofetch_page
        af.reload_clients()
        self.assertGreater(af.client_table.rowCount(), 0)
        af_cid = af._client_id_at(0)
        af.client_table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(af.checked, {af_cid})
        af.client_search.setText("없는거래처이름")
        self.assertEqual(af.client_table.rowCount(), 0)
        af.client_search.clear()
        af.kind_seg.set_value("법인")
        af.apply_client_filter()
        af.kind_seg.set_value("전체")
        af.show_inactive.setChecked(True)
        self.assertEqual(af.checked, {af_cid})                       # 걸러 보여도 체크는 유지
        af_items = af._doc_items()
        self.assertEqual(len(af_items), len(_cat.DOCS))
        for it in af_items:
            it.setCheckState(0, Qt.CheckState.Unchecked)
        af_it = next(i for i in af_items if i.data(0, Qt.ItemDataRole.UserRole) == "ht_bizreg")
        af_it.setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual([d.key for d in af.checked_docs()], ["ht_bizreg"])
        self.assertIn("기록 필요", af_it.text(2))
        self.assertEqual(af.build_jobs(), ([], [(db.get_client(af_cid).name, "사업자등록증명")]))
        af.store.put("ht_bizreg", [{"do": "goto", "url": "https://hometax.go.kr"},
                                   {"do": "fill", "sel": "#b", "value": "{사업자번호}"}, {"do": "save_pdf"}])
        self.assertEqual(af.store.path.parent, _P(db.path).parent)    # 데이터 파일과 같은 폴더
        af.refresh_docs()
        self.assertIn("기록됨", af_it.text(2))
        # 서류 이름이 잘리지 않음
        af.doc_tree.expandAll()
        self.app.processEvents()
        from PySide6.QtGui import QFontMetrics as _FM
        longest = max(_FM(af.doc_tree.font()).horizontalAdvance(d.label) for d in _cat.DOCS)
        self.assertGreater(af.doc_tree.header().sectionSize(0), longest)
        # 서류마다 기간: 체크한 서류 옆에서 고르고, 한꺼번에 맞추기
        vat_it = next(i for i in af_items if i.data(0, Qt.ItemDataRole.UserRole) == "ht_ret_vat")
        vat_w = af.pickers["ht_ret_vat"]
        self.assertIs(af.doc_tree.itemWidget(vat_it, 1), vat_w)
        self.assertNotIn("ht_bizreg", af.pickers)                    # 기간 없는 서류는 칸 없음
        self.assertFalse(vat_w.isEnabled())                          # 체크 안 한 서류는 흐리게
        vat_it.setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(vat_w.isEnabled())
        vat_w.year.setValue(2024)
        vat_w.term.setCurrentText("2기 확정")
        self.assertEqual(af.doc_period(_cat.get("ht_ret_vat")).label("vat"), "2024_2기확정")
        af.year_spin.setValue(2026)
        af.vat_combo.setCurrentText("1기 예정")
        af.apply_period_to_checked()
        self.assertEqual(af.doc_period(_cat.get("ht_ret_vat")).label("vat"), "2026_1기예정")
        vat_it.setCheckState(0, Qt.CheckState.Unchecked)
        # 기간 범위: 부가세 과세표준증명(0000년 0기 ~ 0000년 0기) · 소득금액증명 · 표준재무제표증명(결산월)
        vb = af.pickers["ht_vat_base"]
        vb.year.setValue(2023)
        vb.half1.setCurrentIndex(1)
        vb.year2.setValue(2025)
        vb.half2.setCurrentIndex(0)
        self.assertEqual(af.doc_period(_cat.get("ht_vat_base")).label("vat_range"), "2023_2기-2025_1기")
        ic = af.pickers["ht_income_cert"]
        ic.year.setValue(2022)
        ic.year2.setValue(2024)
        self.assertEqual(af.doc_period(_cat.get("ht_income_cert")).label("year_range"), "2022-2024")
        fs = af.pickers["ht_fin_stmt"]
        fs.fiscal.setCurrentIndex(5)
        fs.year.setValue(2024)
        fs.year2.setValue(2025)
        self.assertEqual(af.doc_period(_cat.get("ht_fin_stmt")).label("fs"), "6월결산_2024-2025")
        self.assertLessEqual(vb.year.height(), af.doc_tree.fontMetrics().height() + 8)   # 글자 높이에 맞춘 작은 칸
        af_jobs, af_missing = af.build_jobs()
        self.assertEqual((len(af_jobs), af_missing), (1, []))
        self.assertEqual(af_jobs[0].values["사업자번호"], db.get_client(af_cid).biz_no)
        self.assertEqual(_P(af_jobs[0].folder), _P(af.root_edit.text()) / "민원증명" / date.today().isoformat())
        self.assertTrue(af_jobs[0].save_date)
        af.jobs = {j.id: j for j in af_jobs}
        af.result_table.setRowCount(1)
        af.job_rows = {1: 0}
        af.print_after = False
        af._on_event("item", {"id": 1, "status": "진행 중", "detail": "", "files": []})
        af._on_event("step", {"id": 1, "index": 1, "total": 3, "text": "누르기  조회"})
        self.assertFalse(af.now_box.isHidden())                        # 지금 하는 일 표시
        self.assertIn(af_jobs[0].client_name, af.now_lb.text())
        self.assertIn("2/3단계", af.now_step_lb.text())
        af._on_event("help", {"id": 1, "step": 1, "text": "못 찾음", "step_text": "입력", "pause": False})
        self.assertFalse(af.help_box.isHidden())
        af.answer("skip")
        self.assertTrue(af.help_box.isHidden())
        af_pdf = os.path.join(tmp, "x.pdf")
        with open(af_pdf, "wb") as fh:
            fh.write(b"%PDF-1.4")
        af._on_event("item", {"id": 1, "status": "완료", "detail": "", "files": [af_pdf]})
        self.assertEqual(af._row_files(0), [af_pdf])
        from workdesk.ui.autofetch.page import R_TIME as _RT, _fmt_secs
        self.assertTrue(af.result_table.item(0, _RT).text().endswith("초"))      # 서류별 소요 시간
        self.assertEqual((_fmt_secs(7.4), _fmt_secs(65)), ("7초", "1분 05초"))
        self.assertEqual(af.run_files, [af_pdf])
        af._on_event("done", {"stopped": False})
        self.assertIn("완료 1", af.summary_lb.text())
        self.assertEqual(af.now_lb.text(), "모두 끝났습니다")
        af._on_event("rec_step", {"steps": [{"do": "goto", "url": "u"}, {"do": "save_pdf"}]})
        self.assertEqual(af.steps_list.count(), 2)
        af._on_event("log", {"text": "안내"})
        af._on_event("state", {"browser": True, "busy": False, "recording": False})
        self.assertEqual(af.open_b.text(), "브라우저 다시 열기")
        self.assertTrue(af.start_b.isEnabled())
        # 단계 편집: 값 고치기 · 순서 · 지우기 · 단계 넣기 · 변수 넣기 · 파일 받기 체크
        from workdesk.ui.autofetch.editor import StepEditor, C_VALUE, C_DL
        ed = StepEditor(_cat.get("ht_bizreg"), "공통", af.store.get("ht_bizreg"), af)
        self.assertEqual(ed.table.rowCount(), 3)
        ed.table.setCurrentCell(1, C_VALUE)
        ed.table.item(1, C_VALUE).setText("{주민번호}")
        self.assertEqual(ed.steps[1]["value"], "{주민번호}")
        ed.var_box.setCurrentText("{사업자번호-}")
        ed.put_var()
        self.assertEqual(ed.steps[1]["value"], "{사업자번호-}")
        ed.add_step({"do": "click", "sel": "#x", "text": "받기"})          # 1번 다음에
        self.assertEqual([s["do"] for s in ed.steps], ["goto", "fill", "click", "save_pdf"])
        ed.table.item(2, C_DL).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(ed.steps[2]["download"])
        ed.table.setCurrentCell(3, 0)
        ed.move(-1)
        self.assertEqual([s["do"] for s in ed.steps], ["goto", "fill", "save_pdf", "click"])
        ed.table.setCurrentCell(3, 0)
        ed.delete()
        self.assertEqual(len(ed.result_steps()), 3)
        ed.table.item(0, C_DL).setCheckState(Qt.CheckState.Checked)     # 누르기가 아니면 무시
        self.assertNotIn("download", ed.steps[0])
        self.assertFalse(ed.keep_src.isEnabled())
        ed.variant_box.setCurrentText("법인")                             # 공통 → 법인으로 옮기기
        self.assertTrue(ed.keep_src.isEnabled())
        self.assertEqual(ed.target_variant(), "법인")
        ed.reject()
        base_steps = af.store.get("ht_bizreg")
        self.assertTrue(af.save_edited(_cat.get("ht_bizreg"), "공통", "법인", base_steps, keep_src=True))
        self.assertEqual(af.store.variants("ht_bizreg"), ["공통", "법인"])        # 복사
        af.store.remove("ht_bizreg", "법인")
        self.assertTrue(af.save_edited(_cat.get("ht_bizreg"), "공통", "개인", base_steps, keep_src=False))
        self.assertEqual(af.store.variants("ht_bizreg"), ["개인"])                # 옮기기
        af.save_edited(_cat.get("ht_bizreg"), "개인", "공통", base_steps, keep_src=False)
        self.assertEqual(af.store.variants("ht_bizreg"), ["공통"])

        # 단계 복사 · 마감 · 마감 풀기 · 덮어쓰기 묻기
        from workdesk.ui.autofetch.editor import CopyDialog
        cd = CopyDialog(_cat.get("ht_bizreg"), af.store, af)
        cd._check_group(_cat.get("ht_bizreg"))
        self.assertIn("ht_taxpaid", cd.selected())
        self.assertNotIn("ht_bizreg", cd.selected())
        cd.reject()
        af.store.copy("ht_bizreg", "ht_taxpaid")
        af.refresh_docs()
        tp_it = next(i for i in af_items if i.data(0, Qt.ItemDataRole.UserRole) == "ht_taxpaid")
        self.assertEqual(tp_it.text(2), "기록됨")
        af.doc_tree.setCurrentItem(af_it)
        af.toggle_lock()
        self.assertTrue(af.store.is_locked("ht_bizreg"))
        self.assertEqual(af_it.text(2), "마감")
        self.assertEqual(af.lock_rec_b.text(), "마감 풀기")
        self.assertTrue(af._blocked_by_lock(_cat.get("ht_bizreg"), "단계 편집"))
        n_before = len(af.store.get("ht_bizreg"))
        af.delete_record()                                              # 마감이면 지우지 않음
        self.assertEqual(len(af.store.get("ht_bizreg")), n_before)
        af.toggle_lock()
        self.assertFalse(af.store.is_locked("ht_bizreg"))
        self.assertEqual(af.lock_rec_b.text(), "마감")
        # 기록을 끝낼 때 브라우저 연결 끊김 알림이 먼저 와도 기록이 취소되지 않고 법인 단계로 저장됨
        af.recording = {"doc": _cat.get("ht_ret_vat"), "client": None, "variant": "법인"}
        af.rec_box.show()
        af._on_event("state", {"browser": False, "busy": False, "recording": False})
        self.assertIsNotNone(af.recording)
        af._on_event("rec_done", {"keep": True, "steps": [{"do": "goto", "url": "u"}, {"do": "save_pdf"}]})
        self.assertIn("법인", af.store.variants("ht_ret_vat"))
        self.assertIsNone(af.recording)
        af.store.remove("ht_ret_vat", "법인")
        # 기존 단계가 있을 때 새 기록 저장은 물어봄 ([아니요] → 기존 그대로)
        af.recording = {"doc": _cat.get("ht_bizreg"), "client": None, "variant": "공통"}
        af._on_event("rec_done", {"keep": True, "steps": [{"do": "goto", "url": "새것"}]})
        self.assertEqual(len(af.store.get("ht_bizreg")), n_before)
        self.assertIsNone(af.recording)
        af.apply_fonts()                                               # 화면 설정 글꼴을 따름
        self.assertEqual(af.client_table.font().family(), self.app.font().family())
        self.assertEqual(self.app.font("QAbstractItemView").family(), self.app.font().family())  # 표·목록도 같은 글꼴
        self.assertEqual(self.app.font("QTreeWidget").family(), self.app.font().family())
        self.assertIn('font-family: "가나 글꼴"', theme.build_stylesheet("#FFFFFF", 10, "x", "가나 글꼴"))
        # 글꼴별 크기 배율은 안전한 범위, 기준 글꼴(맑은 고딕)은 그대로
        from PySide6.QtGui import QFontDatabase
        for fam in QFontDatabase.families()[:30]:
            self.assertTrue(0.85 <= theme.font_scale(fam) <= 1.2, fam)
        self.assertEqual(theme.ui_px(10, "Malgun Gothic"), theme.base_px(10))
        af.shutdown()
        self.app.processEvents()

        # 세무일정 불러오기 (점검 중에는 인터넷 대신 법정 기한 규칙으로)
        from workdesk.ui.taxcal import TaxCalDialog
        from workdesk.core import taxcal as _TC
        tcd = TaxCalDialog(ctx, win)
        tcd.year.setValue(2027)
        for nm, cb in tcd.checks.items():
            cb.setChecked(nm == "부가가치세")
        tcd.run()
        import time as _time
        end = _time.monotonic() + 10
        while "넣었습니다" not in tcd.status.text() and _time.monotonic() < end:
            self.app.processEvents()
            _time.sleep(0.02)
        self.assertIn("4건", tcd.status.text())                                     # 부가세 4번
        self.assertIn(2027, _TC.imported_years(db))
        vat = [e for e in db.list_events("2027-01-01", "2027-12-31") if e.memo == _TC.MEMO_TAG]
        self.assertEqual(sorted(e.date for e in vat), ["2027-01-25", "2027-04-26", "2027-07-26", "2027-10-25"])
        self.assertTrue(all(e.kind == "deadline" for e in vat))
        tcd.accept()
        self.assertEqual(db.get_setting(_TC.SETTING_CATS), "부가가치세")
        self.assertEqual(_TC.remove_year(db, 2027), 4)

        # 업데이트 알림 창
        from workdesk.core.updater import ReleaseInfo
        from workdesk.ui.update import UpdateDialog
        UpdateDialog(ReleaseInfo("9.9.9", "v9.9.9", "t", "변경 내용", "https://x", "", "", 0), win)
        # 쓰는 동안 새 버전이 나오면 창 맨 위 알림 띠 (켤 때 확인이 끝난 뒤)
        from workdesk.ui.update import UpdateNotifier
        n = UpdateNotifier(win)
        n._first = False
        info = ReleaseInfo("9.9.8", "v9.9.8", "t", "변경 내용", "https://x", "", "", 0)
        n._on_found(info)
        self.assertIsNotNone(n.banner)
        self.assertIn("v9.9.8", n.banner.text.text())
        self.assertIs(n.banner.parentWidget(), win.centralWidget())
        n.hide_banner()
        self.assertIsNone(n.banner)
        n._on_found(info)                                   # 같은 버전은 다시 띄우지 않음
        self.assertIsNone(n.banner)
        n._timer.stop()
        win.close()


if __name__ == "__main__":
    unittest.main()
