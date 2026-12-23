"""홈 탭: 상단 캘린더(주/월) + 하단 할 일 카드·선택한 날 일정 카드."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Optional

from PySide6.QtCore import QDate, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QApplication, QCalendarWidget, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QSizePolicy,
                               QMenu, QMessageBox, QPushButton, QScrollArea, QToolButton, QVBoxLayout,
                               QWidget)

from ...core import recurrence
from ...core.models import Task
from .. import density, icons, theme
from ..widgets import AppContext, BasePage, Card, Segment, hint, kr_date, label, parse_iso
from .calendar_view import CalendarView, CalItem, week_start
from .dialogs import EventDialog, TaskDialog

ORDINALS = ["첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째"]
WEEKDAY_FULL = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]


def _icon_badge(name: str, fg: str, bg: str) -> QLabel:
    lb = QLabel()
    lb.setFixedSize(34, 34)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lb.setStyleSheet(f"background: {bg}; border-radius: 9px;")
    lb.setPixmap(icons.icon(name, fg, 18).pixmap(18, 18))
    return lb


def _flat_icon_button(name: str, tip: str, color: str = theme.TEXT_SUB) -> QToolButton:
    b = QToolButton()
    b.setIcon(icons.icon(name, color))
    b.setProperty("flat", True)
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class ResponsiveRow(QWidget):
    """좁아지면 덜 중요한 것부터 숨겨 버튼 글자가 잘리지 않게 하는 한 줄.

    optional: 공간이 모자라면 숨길 위젯(앞에서부터), compact_buttons: 그래도 모자라면 글자를 빼고 아이콘만.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.optional: list = []
        self.compact_buttons: list = []
        self._texts: dict = {}
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def _need(self) -> int:
        lay = self.layout()
        return lay.minimumSize().width() if lay is not None else 0

    def relayout(self) -> None:
        for w in self.optional:
            w.setVisible(True)
        for b in self.compact_buttons:
            if b in self._texts:
                b.setText(self._texts.pop(b))
        if self.layout() is not None:
            self.layout().invalidate()
        width = self.width()
        for w in self.optional:
            if self._need() <= width:
                return
            w.setVisible(False)
            self.layout().invalidate()
        for b in self.compact_buttons:
            if self._need() <= width:
                return
            self._texts[b] = b.text()
            b.setText("")
            self.layout().invalidate()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        return QSize(0, s.height())


def _dot(color: str) -> QLabel:
    d = QLabel()
    d.setFixedSize(8, 8)
    d.setStyleSheet(f"background: {color}; border-radius: 4px;")
    return d


class ClickRow(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class DoubleClickRow(ClickRow):
    """두 번 눌러야 clicked (일정 줄: 한 번 눌러 열리지 않게)."""

    def mouseReleaseEvent(self, e):
        QFrame.mouseReleaseEvent(self, e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        QFrame.mouseDoubleClickEvent(self, e)


class TaskRow(QFrame):
    def __init__(self, task: Task, client_name: str, show_due: bool,
                 on_toggle: Callable[[int, bool], None], on_edit: Callable[[Task], None],
                 on_delete: Callable[[Task], None],
                 on_move: Optional[Callable[[Task, str], None]] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.task = task
        self._on_edit = on_edit
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 6, 7)
        lay.setSpacing(10)
        cb = QCheckBox()
        cb.setChecked(task.done)
        cb.setCursor(Qt.CursorShape.PointingHandCursor)
        cb.setToolTip("완료 표시")
        cb.toggled.connect(lambda c: on_toggle(task.id, c))
        lay.addWidget(cb)
        title = QLabel(f"<s>{_esc(task.title)}</s>" if task.done else _esc(task.title))
        title.setTextFormat(Qt.TextFormat.RichText)
        if task.done:
            title.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        title.setToolTip(task.memo or "")
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title.setMinimumWidth(66)
        lay.addWidget(title, 1)
        if client_name:
            tag = QLabel(client_name)
            tag.setProperty("tag", True)
            lay.addWidget(tag)
        due = parse_iso(task.due_date)
        today = date.today()
        if due and not task.done and due < today:
            pill = QLabel(f"기한 지남 {due.month}.{due.day}")
            pill.setProperty("pill", "overdue")
            lay.addWidget(pill)
        elif due and not task.done and due == today and show_due:
            pill = QLabel("오늘")
            pill.setProperty("pill", "today")
            lay.addWidget(pill)
        elif due and show_due:
            pill = QLabel(f"{due.month}.{due.day} ({'월화수목금토일'[due.weekday()]})")
            pill.setProperty("pill", "date")
            lay.addWidget(pill)
        if on_move is not None:
            # 내일로: 안 한 일은 내일로 미루고, 한 일은 내일 또 하도록 복사 (화살표로 다른 날 선택)
            mv = QToolButton()
            mv.setProperty("flat", True)
            mv.setCursor(Qt.CursorShape.PointingHandCursor)
            mv.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            if task.done:
                mv.setIcon(icons.icon("copy", theme.TEXT_SUB))
                mv.setToolTip("내일 또 하기 (내일 할 일로 복사)")
                items = (("내일 또 하기", "copy_tomorrow"), ("다른 날에 또 하기…", "copy_pick"))
            else:
                mv.setIcon(icons.icon("arrow-right", theme.TEXT_SUB))
                mv.setToolTip("내일로 미루기")
                items = (("내일로 미루기", "move_tomorrow"), ("다른 날로 옮기기…", "move_pick"))
            menu = QMenu(mv)
            for text, mode in items:
                act = menu.addAction(text)
                act.triggered.connect(lambda _c=False, m=mode: on_move(task, m))
            mv.setMenu(menu)
            mv.clicked.connect(lambda: on_move(task, items[0][1]))
            lay.addWidget(mv)
        edit = _flat_icon_button("edit", "수정")
        edit.clicked.connect(lambda: on_edit(task))
        delete = _flat_icon_button("trash", "삭제")
        delete.clicked.connect(lambda: on_delete(task))
        lay.addWidget(edit)
        lay.addWidget(delete)

    def mouseDoubleClickEvent(self, _e):
        self._on_edit(self.task)


class _InlineEdit(QLineEdit):
    escape_pressed = Signal()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(e)


class InlineTaskInput(QFrame):
    """할 일 목록 맨 위에 나타나는 입력 줄 (체크박스 모양 + 바로 입력).

    Enter 또는 다른 곳을 누르면 저장, 비어 있으면 취소, Esc 는 취소.
    """
    submitted = Signal(str)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._finished = False
        self.by_enter = False             # Enter 로 끝냈는지 (다른 곳을 눌러 끝낸 것과 구분)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 6, 5)
        lay.setSpacing(10)
        cb = QCheckBox()
        cb.setEnabled(False)
        lay.addWidget(cb)
        self.edit = _InlineEdit()
        self.edit.setPlaceholderText("할 일을 입력하고 Enter  (Esc: 취소)")
        self.edit.returnPressed.connect(self._commit_enter)
        self.edit.editingFinished.connect(self._commit)
        self.edit.escape_pressed.connect(self._cancel)
        lay.addWidget(self.edit, 1)

    def focus(self) -> None:
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _commit_enter(self) -> None:
        if not self._finished:
            self.by_enter = True
        self._commit()

    def _commit(self) -> None:
        if self._finished:
            return
        text = self.edit.text().strip()
        self._finished = True
        if text:
            self.submitted.emit(text)
        else:
            self.cancelled.emit()

    def _cancel(self) -> None:
        if not self._finished:
            self._finished = True
            self.cancelled.emit()


class BlankTaskRow(ClickRow):
    """할 일 목록 맨 아래 빈 줄 (빈 체크박스 + '새 할 일'): 누르면 그 자리에서 바로 새 할 일을 입력."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setToolTip("눌러서 새 할 일 추가")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 6, 7)
        lay.setSpacing(10)
        cb = QCheckBox()
        cb.setEnabled(False)
        cb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(cb)
        hint = QLabel("새 할 일")
        hint.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(hint, 1)


class TodoListArea(QWidget):
    """할 일 목록이 놓이는 바탕: 할 일 줄이 없는 빈 곳을 누르면 blank_clicked."""
    blank_clicked = Signal()

    def mousePressEvent(self, e):
        if self.childAt(e.position().toPoint()) is None:
            e.accept()                 # 빈 곳: 떼는 순간(mouseRelease)을 받도록
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.childAt(e.position().toPoint()) is None:
            self.blank_clicked.emit()
        super().mouseReleaseEvent(e)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class HomePage(BasePage):
    blank_add = False          # True: 할 일 목록 맨 아래 빈 줄 · 빈 곳을 누르면 새 할 일 입력 (일정 관리 · 할 일 탭)

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.scope = "date"
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(18)

        # ---- 머리말 ----
        self.date_lb = label("", "pageDate")
        self.headline = label("", "pageTitle")
        root.addWidget(self.date_lb)
        root.addWidget(self.headline)

        root.addWidget(self._build_calendar_card("주"), 5)

        # ---- 하단 카드 ----
        bottom = QHBoxLayout()
        bottom.setSpacing(18)
        bottom.addWidget(self._build_todo_card(), 3)
        bottom.addWidget(self._build_day_card(), 2)
        root.addLayout(bottom, 4)

        ctx.clients_changed.connect(self._on_clients_changed)
        self.refresh()

    def apply_density(self) -> None:
        self.cal.HEAD_H = density.pick(30, 26, 22)
        self.cal.setMinimumHeight(density.pick(300, 240, 170))

    # ================= 캘린더 카드 =================
    def _build_calendar_card(self, default_mode: str, with_task_button: bool = False,
                             two_rows: bool = False) -> Card:
        cal_card = Card(margins=(18, 14, 18, 14), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "이전")
        next_b = _flat_icon_button("chev-right", "다음")
        self.period_lb = label("", "cardTitle")
        today_b = QPushButton("오늘")
        today_b.setCursor(Qt.CursorShape.PointingHandCursor)
        prev_b.clicked.connect(lambda: self._shift(-1))
        next_b.clicked.connect(lambda: self._shift(1))
        today_b.clicked.connect(self._go_today)
        head.addWidget(prev_b)
        head.addWidget(self.period_lb)
        head.addWidget(next_b)
        head.addSpacing(6)
        head.addWidget(today_b)
        head.addStretch(1)
        legend_w = QWidget()
        legend = QHBoxLayout(legend_w)
        legend.setContentsMargins(0, 0, 0, 0)
        legend.setSpacing(6)
        for text, kind in (("일정", "event"), ("신고기한", "deadline"), ("할 일", "task")):
            legend.addWidget(_dot(theme.KIND_DOT[kind]))
            legend.addWidget(label(text, "muted"))
            legend.addSpacing(6)
        self.range_lb = label("", "count")      # 기간 표시는 쓰지 않음(제목에 이미 기간이 있음)
        self.range_lb.hide()
        self.mode_seg = Segment(["주", "월"], default_mode)
        self.mode_seg.changed.connect(self._set_mode)
        add_ev = QPushButton(" 일정")
        add_ev.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        add_ev.setProperty("primary", True)
        add_ev.setCursor(Qt.CursorShape.PointingHandCursor)
        add_ev.setToolTip("일정 추가")
        add_ev.clicked.connect(lambda: self._add_event(self.cal.selected))
        self.cal_filter = "all"
        add_task = None
        if with_task_button:
            self.cal_filter_seg = Segment(["모두", "일정", "할 일"], "모두")
            self.cal_filter_seg.setToolTip("캘린더에 표시할 항목: 모두 / 일정만(신고기한 포함) / 할 일만")
            self.cal_filter_seg.changed.connect(self._set_cal_filter)
            add_task = QPushButton(" 할 일")
            add_task.setIcon(icons.icon("plus"))
            add_task.setCursor(Qt.CursorShape.PointingHandCursor)
            add_task.setToolTip("할 일 추가")
            add_task.clicked.connect(lambda: self._edit_task(None))
        if not two_rows:
            head.addWidget(legend_w)
            head.addSpacing(8)
            if with_task_button:
                head.addWidget(self.cal_filter_seg)
                head.addSpacing(8)
            head.addWidget(self.mode_seg)
            head.addWidget(add_ev)
            if add_task is not None:
                head.addWidget(add_task)
            cal_card.body.addLayout(head)
        else:
            # 좁은 화면(일정 관리): 첫 줄 = 기간 이동 + 주/월, 둘째 줄 = 표시 항목 + 범례 + 추가 버튼.
            # 창을 줄이면 범례 → 추가 버튼 글자 순서로 숨겨 버튼 글자가 잘리지 않게 한다.
            head.addWidget(self.mode_seg)
            cal_card.body.addLayout(head)
            row2 = ResponsiveRow()
            r2 = QHBoxLayout(row2)
            r2.setContentsMargins(0, 0, 0, 0)
            r2.setSpacing(6)
            if with_task_button:
                r2.addWidget(self.cal_filter_seg)
            r2.addStretch(1)
            r2.addWidget(legend_w)
            r2.addSpacing(4)
            r2.addWidget(add_ev)
            if add_task is not None:
                r2.addWidget(add_task)
            row2.optional = [legend_w]
            row2.compact_buttons = [b for b in (add_ev, add_task) if b is not None]
            self.cal_row2 = row2
            cal_card.body.addWidget(row2)
        self.cal = CalendarView()
        self.cal.mode = "week" if default_mode == "주" else "month"
        self.cal.date_selected.connect(self._on_date_selected)
        self.cal.item_activated.connect(self._on_item_activated)
        self.cal.day_open_requested.connect(self._open_day)
        cal_card.body.addWidget(self.cal, 1)
        return cal_card

    # ================= 할 일 카드 =================
    def _build_todo_card(self, compact: bool = False) -> Card:  # noqa: ARG002 (호출부 호환)
        card = Card(margins=(20, 16, 20, 12), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.todo_head = head
        head.addWidget(_icon_badge("checklist", theme.PRIMARY, theme.PRIMARY_LIGHT))
        self.todo_title = label("할 일", "cardTitle")
        head.addWidget(self.todo_title)
        self.todo_count = label("", "count")
        head.addWidget(self.todo_count)
        head.addStretch(1)
        self.progress_lb = QLabel("0%")
        self.progress_lb.setStyleSheet(f"color: {theme.PRIMARY}; font-weight: 700;")
        head.addWidget(self.progress_lb)
        add_b = _flat_icon_button("plus", "할 일 추가 (목록에서 바로 입력)")
        add_b.clicked.connect(lambda: self._start_inline_add())
        self.todo_add_btn = add_b
        head.addWidget(add_b)
        card.body.addLayout(head)
        sub = QHBoxLayout()
        sub.setSpacing(12)
        self.scope_seg = Segment(["선택한 날짜", "전체"], "선택한 날짜")
        self.scope_seg.changed.connect(self._set_scope)
        sub.addWidget(self.scope_seg)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setMinimumWidth(60)
        sub.addWidget(self.progress, 1, Qt.AlignmentFlag.AlignVCenter)
        card.body.addLayout(sub)

        self.todo_area = QScrollArea()
        self.todo_area.setWidgetResizable(True)
        self.todo_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.todo_wrap = TodoListArea()
        self.todo_wrap.blank_clicked.connect(self._on_blank_clicked)
        self.todo_list = QVBoxLayout(self.todo_wrap)
        self.todo_list.setContentsMargins(0, 0, 6, 0)
        self.todo_list.setSpacing(2)
        self.todo_area.setWidget(self.todo_wrap)
        card.body.addWidget(self.todo_area, 1)
        return card

    def _build_day_card(self) -> Card:
        card = Card(margins=(20, 16, 20, 12), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(_icon_badge("calendar", *theme.KIND_COLORS["event"]))
        self.day_title = label("", "cardTitle")
        head.addWidget(self.day_title)
        self.day_count = label("", "count")
        head.addWidget(self.day_count)
        head.addStretch(1)
        add_b = _flat_icon_button("plus", "이 날짜에 일정 추가")
        add_b.clicked.connect(lambda: self._add_event(self.cal.selected))
        head.addWidget(add_b)
        card.body.addLayout(head)
        self.day_area = QScrollArea()
        self.day_area.setWidgetResizable(True)
        # 스크롤바 없이: 가로는 칸 너비에 맞춰 글자를 줄바꿈, 세로는 넘치면 마우스 휠로 이동
        self.day_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.day_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.day_area.setFrameShape(QFrame.Shape.NoFrame)
        wrap = QWidget()
        self.day_list = QVBoxLayout(wrap)
        self.day_list.setContentsMargins(0, 0, 0, 0)
        self.day_list.setSpacing(2)
        self.day_area.setWidget(wrap)
        card.body.addWidget(self.day_area, 1)
        return card

    # ================= 새로 고침 =================
    def on_activated(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self._tasks = self.ctx.db.list_tasks()
        self._refresh_header()
        self._refresh_calendar()
        self._refresh_todo()
        self._refresh_day()

    def _refresh_header(self) -> None:
        today = date.today()
        self.date_lb.setText(f"{today.year}년 {today.month}월 {today.day}일 {WEEKDAY_FULL[today.weekday()]}"
                             f" · {today.isocalendar()[1]}주차")
        db = self.ctx.db
        today_events = db.event_occurrences(today, today)
        today_tasks = [t for t in self._tasks if t.due_date == today.isoformat() and not t.done]
        overdue = [t for t in self._tasks if t.due_date and t.due_date < today.isoformat() and not t.done]
        if not today_events and not today_tasks:
            text = "오늘은 등록된 일정과 할 일이 없어요."
        else:
            parts = []
            if today_events:
                parts.append(f"일정 {len(today_events)}건")
            if today_tasks:
                parts.append(f"할 일 {len(today_tasks)}건")
            text = "오늘 " + ", ".join(parts) + "이 있어요."
        if overdue:
            text += f"  기한 지난 할 일 {len(overdue)}건"
        self.headline.setText(text)

    def _period_text(self) -> str:
        cal = self.cal
        s, e = cal.range()
        if cal.mode == "week":
            mid = week_start(cal.anchor).toordinal() + 3
            wed = date.fromordinal(mid)
            n = (wed.day - 1) // 7
            title = f"{wed.year}년 {wed.month}월 {ORDINALS[n]} 주"
        else:
            title = f"{cal.anchor.year}년 {cal.anchor.month}월"
        self.range_lb.setText(f"{s.month}.{s.day} – {e.month}.{e.day}")
        return title

    def _refresh_calendar(self) -> None:
        s, e = self.cal.range()
        self.period_lb.setText(self._period_text())
        items: dict[date, list[CalItem]] = {}
        flt = getattr(self, "cal_filter", "all")
        for o in (self.ctx.db.event_occurrences(s, e) if flt != "task" else []):
            ev = o.event
            if flt == "task_deadline" and ev.kind != recurrence.KIND_DEADLINE:
                continue                          # 할 일 탭: 일정 중 신고기한만
            tip = self._event_tooltip(o)
            d = max(o.start, s)
            while d <= min(o.end, e):
                text = ev.title if d == o.start else f"↳ {ev.title}"
                time = ev.time if d == o.start else ""
                items.setdefault(d, []).append(CalItem(ev.kind or "event", ev.id, text, time, tooltip=tip))
                d += timedelta(days=1)
        for t in (sorted(self._tasks, key=lambda t: t.done) if flt not in ("event",) else []):
            d = parse_iso(t.due_date)
            if d and s <= d <= e:
                cname = self.ctx.client_name(t.client_id)
                tip = ("[완료] " if t.done else "[할 일] ") + t.title + (f"\n거래처: {cname}" if cname else "")
                items.setdefault(d, []).append(CalItem("task", t.id, t.title, done=t.done, tooltip=tip))
        self.cal.set_items(items)

    def _clear(self, lay: QVBoxLayout) -> None:
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

    def _section(self, lay: QVBoxLayout, text: str, color: str = theme.TEXT_SUB) -> None:
        lb = QLabel(text)
        lb.setStyleSheet(f"color: {color}; font-weight: 700; padding: 8px 4px 2px 4px;")
        lay.addWidget(lb)

    def _refresh_todo(self) -> None:
        sel = self.cal.selected
        sel_iso = sel.isoformat()
        today_iso = date.today().isoformat()
        if self.scope == "date":
            scoped = [t for t in self._tasks if t.due_date == sel_iso]
            self.todo_title.setText(kr_date(sel))
        else:
            scoped = list(self._tasks)
            self.todo_title.setText("전체")
        done = [t for t in scoped if t.done]
        todo = [t for t in scoped if not t.done]
        total = len(scoped)
        rate = round(len(done) * 100 / total) if total else 0
        self.todo_count.setText(f"{len(done)}/{total}")
        self.progress.setValue(rate)
        self.progress_lb.setText(f"{rate}%")

        lay = self.todo_list
        self._clear(lay)
        adding = getattr(self, "_adding", False)
        if adding is True:                            # + 를 누르면 맨 위에 바로 입력하는 줄
            row = self._inline_row()
            lay.addWidget(row)
            row.focus()
        show_due = self.scope == "all"
        overdue = []
        if self.scope == "date" and sel_iso == today_iso:
            overdue = [t for t in self._tasks if not t.done and t.due_date and t.due_date < today_iso]
        if overdue:
            self._section(lay, f"기한 지남  {len(overdue)}", theme.DANGER)
            for t in overdue:
                lay.addWidget(self._task_row(t, True))
        if todo or done:
            self._section(lay, f"진행 중  {len(todo)}")
            for t in todo:
                lay.addWidget(self._task_row(t, show_due))
            if done:
                self._section(lay, f"완료  {len(done)}", theme.TEXT_MUTED)
                for t in done:
                    lay.addWidget(self._task_row(t, show_due))
        if adding == "bottom":                        # 맨 아래 빈 줄을 눌렀을 때: 그 자리에서 입력
            row = self._inline_row(again=True)
            lay.addWidget(row)
            row.focus()
            QTimer.singleShot(0, lambda w=row: self._scroll_to(w))
        elif self.blank_add:
            blank = BlankTaskRow()
            blank.clicked.connect(lambda: self._start_inline_add("bottom"))
            lay.addWidget(blank)
        lay.addStretch(1)
        density.scale_layouts(self.todo_wrap)        # 작은 창이면 새로 만든 줄도 여백을 줄임

    def _inline_row(self, again: bool = False) -> InlineTaskInput:
        """바로 입력하는 줄. again: Enter 로 추가하면 다음 할 일을 이어서 입력할 수 있게 빈 줄을 다시 연다."""
        row = InlineTaskInput()
        row.submitted.connect(lambda title, w=row: self._finish_inline_add(title, again and w.by_enter))
        row.cancelled.connect(self._cancel_inline_add)
        return row

    def _scroll_to(self, w: QWidget) -> None:
        try:
            self.todo_area.ensureWidgetVisible(w)
        except RuntimeError:          # 그 사이 목록을 다시 그려 입력줄이 없어짐
            pass

    def _on_blank_clicked(self) -> None:
        """할 일 목록의 빈 곳을 누름 (일정 관리 · 할 일 탭): 맨 아래에 새 할 일 입력줄."""
        if self.blank_add and not getattr(self, "_adding", False):
            self._start_inline_add("bottom")

    def _task_row(self, t: Task, show_due: bool) -> TaskRow:
        return TaskRow(t, self.ctx.client_name(t.client_id), show_due,
                       self._toggle_task, self._edit_task, self._delete_task, self._move_task)

    def _move_target_base(self, task: Task) -> date:
        """옮길 기준일: 할 일의 날짜와 오늘 중 늦은 날 (지난 일을 미루면 내일로)."""
        due = parse_iso(task.due_date)
        today = date.today()
        return max(due, today) if due else today

    def _move_task(self, task: Task, mode: str, target: Optional[date] = None) -> None:
        """mode: move_tomorrow / move_pick (안 한 일 옮기기), copy_tomorrow / copy_pick (한 일 또 하기)."""
        if target is None:
            if mode.endswith("_pick"):
                target = self._pick_date(self._move_target_base(task) + timedelta(days=1))
                if target is None:
                    return
            else:
                target = self._move_target_base(task) + timedelta(days=1)
        if mode.startswith("copy"):
            self.ctx.db.save_task(Task(title=task.title, due_date=target.isoformat(), client_id=task.client_id,
                                       memo=task.memo))
            self.ctx.notify.emit(f"‘{task.title}’을(를) {kr_date(target)} 할 일로 추가했습니다.")
        else:
            task.due_date = target.isoformat()
            self.ctx.db.save_task(task)
            self.ctx.notify.emit(f"‘{task.title}’을(를) {kr_date(target)}로 옮겼습니다.")
        self.refresh()

    def _pick_date(self, initial: date) -> Optional[date]:
        """작은 달력 창에서 날짜를 고른다."""
        dlg = QDialog(self)
        dlg.setWindowTitle("날짜 선택")
        v = QVBoxLayout(dlg)
        cal = QCalendarWidget()
        cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        cal.setFirstDayOfWeek(Qt.DayOfWeek.Sunday)
        cal.setSelectedDate(QDate(initial.year, initial.month, initial.day))
        cal.activated.connect(lambda _d: dlg.accept())
        v.addWidget(cal)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("취소")
        cancel.clicked.connect(dlg.reject)
        ok = QPushButton("선택")
        ok.setProperty("primary", True)
        ok.clicked.connect(dlg.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)
        if not dlg.exec():
            return None
        qd = cal.selectedDate()
        return date(qd.year(), qd.month(), qd.day())

    def _event_tooltip(self, o) -> str:
        ev = o.event
        lines = [f"[{recurrence.KINDS.get(ev.kind, '일정')}] {ev.title}"]
        span = (f"{o.start.month}.{o.start.day} ~ {o.end.month}.{o.end.day}" if o.multi_day
                else f"{o.start.month}.{o.start.day}")
        lines.append(span + (f" {ev.time}" if ev.time else " 종일"))
        if ev.repeat:
            lines.append(recurrence.REPEATS.get(ev.repeat, "") + " 반복"
                         + (f" (~{ev.repeat_until})" if ev.repeat_until else ""))
        if o.shifted:
            lines.append("기한이 주말이라 다음 평일로 옮겨 표시")
        cname = self.ctx.client_name(ev.client_id)
        if cname:
            lines.append(f"거래처: {cname}")
        if ev.memo:
            lines.append(ev.memo)
        return "\n".join(lines)

    def _refresh_day(self) -> None:
        sel = self.cal.selected
        self.day_title.setText(f"{kr_date(sel)} 일정")
        lay = self.day_list
        self._clear(lay)
        n = 0
        for o in recurrence.on_day(self.ctx.db.event_occurrences(sel, sel), sel):
            ev = o.event
            when = ("신고기한" if ev.kind == recurrence.KIND_DEADLINE else (ev.time or "종일"))
            subs = []
            if o.multi_day:
                subs.append(f"{o.start.month}.{o.start.day}~{o.end.month}.{o.end.day}")
            if ev.repeat:
                subs.append(recurrence.REPEATS.get(ev.repeat, "") + (" · 주말→평일" if o.shifted else ""))
            cname = self.ctx.client_name(ev.client_id)
            if cname:
                subs.append(cname)
            row = self._day_row(ev.kind or "event", when, ev.title, "  ·  ".join(subs),
                                lambda e=ev: self._open_event(e.id))
            row.setToolTip(self._event_tooltip(o))
            lay.addWidget(row)
            n += 1
        self.day_count.setText(f"{n}건")
        if n == 0:
            empty = label("등록된 일정이 없습니다.", "empty")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lay.addWidget(empty)
            hint = label("+ 를 눌러 추가하세요. 날짜를 더블클릭하면 그 날을 크게 볼 수 있습니다.", "muted")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint.setWordWrap(True)
            hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lay.addWidget(hint)
        lay.addStretch(1)

    def _day_row(self, kind: str, when: str, title: str, sub: str, on_click: Optional[Callable]) -> QFrame:
        fg, bg = theme.KIND_COLORS[kind]
        row = DoubleClickRow() if on_click else QFrame()   # 일정은 두 번 눌러 수정
        if on_click:
            row.clicked.connect(on_click)
        else:
            row.setObjectName("TaskRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 8, 10, 8)
        h.setSpacing(10)
        w = QLabel(when)
        bf = theme.sized(QApplication.font(), 0, bold=True)
        w.setFont(bf)
        fm = QFontMetrics(bf)
        # 제목이 두 줄이 되어도 표시가 늘어나지 않게 크기를 고정 (모든 줄의 표시 크기가 같게)
        w.setFixedSize(max(fm.horizontalAdvance(x) for x in ("신고기한", "00:00", "종일", when)) + 18, fm.height() + 8)
        w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        w.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 6px; padding: 0px 4px;"
                        f" font-weight: 700;")
        h.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)
        # 제목과 부가 정보(기간·반복·거래처)를 위아래 두 줄로: 좁은 칸에서도 가로로 넘치지 않게 줄바꿈
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        t = QLabel(_esc(title))
        t.setWordWrap(True)
        t.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        t.setMinimumWidth(40)
        texts.addWidget(t)
        if sub:
            tag = QLabel(sub)
            tag.setProperty("role", "muted")
            tag.setWordWrap(True)
            tag.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            texts.addWidget(tag)
        h.addLayout(texts, 1)
        return row

    # ================= 동작 =================
    def _shift(self, step: int) -> None:
        self.cal.shift(step)
        self._after_date_change()

    def _go_today(self) -> None:
        self.cal.go_today()
        self._after_date_change()

    def _set_mode(self, text: str) -> None:
        self.cal.set_mode("week" if text == "주" else "month")
        self._refresh_calendar()

    def _set_cal_filter(self, text: str) -> None:
        self.cal_filter = {"모두": "all", "일정": "event", "할 일": "task"}[text]
        self._refresh_calendar()

    def _set_scope(self, text: str) -> None:
        self.scope = "date" if text == "선택한 날짜" else "all"
        self._refresh_todo()

    def _on_date_selected(self, _d) -> None:
        self._refresh_todo()
        self._refresh_day()

    def _after_date_change(self) -> None:
        self._refresh_calendar()
        self._refresh_todo()
        self._refresh_day()

    def _on_item_activated(self, kind: str, item_id: int) -> None:
        if kind in ("event", "deadline"):
            self._open_event(item_id)
        elif kind == "task":
            t = next((t for t in self._tasks if t.id == item_id), None)
            if t is not None:
                self._edit_task(t)

    def _open_event(self, event_id: int) -> None:
        ev = self.ctx.db.get_event(event_id)
        if ev is None:
            return
        dlg = EventDialog(self.ctx, ev, parent=self)
        if dlg.exec() and dlg.changed:
            self.refresh()

    def _add_event(self, d) -> None:
        dlg = EventDialog(self.ctx, None, on_date=d, parent=self)
        if dlg.exec() and dlg.changed:
            new_d = parse_iso(dlg.ev.date)
            if new_d:
                self.cal.select(new_d)
            self.refresh()

    def _edit_task(self, task: Optional[Task]) -> None:
        dlg = TaskDialog(self.ctx, task, on_date=self.cal.selected, parent=self)
        if dlg.exec() and dlg.changed:
            self.refresh()

    def _delete_task(self, task: Task) -> None:
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, "삭제 확인", f"‘{task.title}’을(를) 삭제할까요?\n삭제하면 되돌릴 수 없습니다."
                                ) == QMessageBox.StandardButton.Yes:
            self.ctx.db.delete_task(task.id)
            self.refresh()

    def _start_inline_add(self, where: str = "top") -> None:
        """where: 'top' (+ 단추, 목록 맨 위) / 'bottom' (맨 아래 빈 줄 · 빈 곳)."""
        self._adding = "bottom" if where == "bottom" else True
        self._refresh_todo()

    def _cancel_inline_add(self) -> None:
        self._adding = False
        self._refresh_todo()

    def _finish_inline_add(self, title: str, again: bool = False) -> None:
        """입력줄에서 Enter: 선택한 날짜(기본은 오늘)를 마감일로 저장. '전체' 보기에서 추가해도 같다.
        again: 맨 아래 빈 줄에서 Enter 로 추가했으면 다음 할 일을 바로 이어서 입력."""
        self._adding = "bottom" if again else False
        due = self.cal.selected.isoformat()
        self.ctx.db.save_task(Task(title=title, due_date=due))
        self.refresh()

    def _toggle_task(self, task_id: int, done: bool) -> None:
        self.ctx.db.set_task_done(task_id, done)
        self.refresh()

    def _open_day(self, d) -> None:
        """캘린더 날짜 칸 더블클릭: 그 날의 일정과 할 일을 크게 보는 창."""
        self.cal.select(d)
        self._after_date_change()
        DayDetailDialog(self, d).exec()
        self.refresh()

    def _on_clients_changed(self) -> None:
        self.refresh()


class DayDetailDialog(QDialog):
    """하루 크게 보기: 그 날의 일정·할 일을 큰 글씨로 보고, 바로 추가·완료·수정·삭제·옮기기."""

    def __init__(self, page: "HomePage", d: date):
        super().__init__(page)
        self.page = page
        self.day = d
        self.setWindowTitle("하루 크게 보기")
        self.resize(760, 620)
        self.setMinimumSize(560, 420)
        self.setFont(theme.sized(QApplication.font(), 2))          # 글씨를 한 단계 크게
        self._adding = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        head = QHBoxLayout()
        prev_b = _flat_icon_button("chev-left", "전날")
        next_b = _flat_icon_button("chev-right", "다음날")
        prev_b.clicked.connect(lambda: self._go(-1))
        next_b.clicked.connect(lambda: self._go(1))
        self.title_lb = label("", "pageTitle")
        head.addWidget(prev_b)
        head.addWidget(self.title_lb)
        head.addWidget(next_b)
        head.addStretch(1)
        add_ev = QPushButton(" 일정")
        add_ev.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        add_ev.setProperty("primary", True)
        add_ev.clicked.connect(self._add_event)
        add_task = QPushButton(" 할 일")
        add_task.setIcon(icons.icon("plus"))
        add_task.clicked.connect(self._start_add_task)
        head.addWidget(add_ev)
        head.addWidget(add_task)
        root.addLayout(head)

        area = QScrollArea()
        area.setWidgetResizable(True)
        wrap = QWidget()
        self.body = QVBoxLayout(wrap)
        self.body.setContentsMargins(0, 0, 8, 0)
        self.body.setSpacing(4)
        area.setWidget(wrap)
        root.addWidget(area, 1)

        btns = QHBoxLayout()
        btns.addWidget(label("일정을 누르면 수정, 할 일은 체크·수정·옮기기·삭제를 여기서 바로 할 수 있습니다.", "muted"))
        btns.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        btns.addWidget(close)
        root.addLayout(btns)
        self.reload()

    # ---------- 내용 ----------
    def _section(self, text: str) -> None:
        lb = label(text, "sectionTitle")
        lb.setContentsMargins(4, 10, 0, 4)
        self.body.addWidget(lb)

    def _empty(self, text: str) -> None:
        lb = label(text, "muted")
        lb.setContentsMargins(8, 2, 0, 6)
        self.body.addWidget(lb)

    def reload(self) -> None:
        page, d = self.page, self.day
        self.title_lb.setText(kr_date(d, with_year=True) + ("  · 오늘" if d == date.today() else ""))
        while self.body.count():
            it = self.body.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        occ = recurrence.on_day(page.ctx.db.event_occurrences(d, d), d)
        self._section(f"일정  {len(occ)}")
        if not occ:
            self._empty("등록된 일정이 없습니다.")
        for o in occ:
            ev = o.event
            when = "신고기한" if ev.kind == recurrence.KIND_DEADLINE else (ev.time or "종일")
            subs = []
            if o.multi_day:
                subs.append(f"{o.start.month}.{o.start.day}~{o.end.month}.{o.end.day}")
            if ev.repeat:
                subs.append(recurrence.REPEATS.get(ev.repeat, ""))
            cname = page.ctx.client_name(ev.client_id)
            if cname:
                subs.append(cname)
            row = page._day_row(ev.kind or "event", when, ev.title, "  ·  ".join(subs),
                                lambda e=ev: self._open_event(e.id))
            row.setToolTip(page._event_tooltip(o))
            self.body.addWidget(row)

        tasks = [t for t in page.ctx.db.list_tasks() if t.due_date == d.isoformat()]
        todo = [t for t in tasks if not t.done]
        done = [t for t in tasks if t.done]
        self._section(f"할 일  {len(done)}/{len(tasks)}")
        if self._adding:
            inp = InlineTaskInput()
            inp.submitted.connect(self._finish_add_task)
            inp.cancelled.connect(self._cancel_add_task)
            self.body.addWidget(inp)
            inp.focus()
        if not tasks and not self._adding:
            self._empty("등록된 할 일이 없습니다.")
        for t in todo + done:
            self.body.addWidget(TaskRow(t, page.ctx.client_name(t.client_id), False,
                                        self._toggle, self._edit_task, self._delete_task, self._move_task))
        self.body.addStretch(1)

    # ---------- 동작 (본 화면과 같은 기능, 끝나면 이 창도 새로 고침) ----------
    def _go(self, step: int) -> None:
        self.day += timedelta(days=step)
        self.page.cal.select(self.day)
        self.page._after_date_change()
        self._adding = False
        self.reload()

    def _after(self) -> None:
        self.page.refresh()
        self.reload()

    def _open_event(self, event_id: int) -> None:
        self.page._open_event(event_id)
        self.reload()

    def _add_event(self) -> None:
        self.page._add_event(self.day)
        self.page.cal.select(self.day)
        self._after()

    def _start_add_task(self) -> None:
        self._adding = True
        self.reload()

    def _cancel_add_task(self) -> None:
        self._adding = False
        self.reload()

    def _finish_add_task(self, title: str) -> None:
        self._adding = False
        self.page.ctx.db.save_task(Task(title=title, due_date=self.day.isoformat()))
        self._after()

    def _toggle(self, task_id: int, done: bool) -> None:
        self.page.ctx.db.set_task_done(task_id, done)
        self._after()

    def _edit_task(self, task: Task) -> None:
        dlg = TaskDialog(self.page.ctx, task, on_date=self.day, parent=self)
        if dlg.exec() and dlg.changed:
            self._after()

    def _delete_task(self, task: Task) -> None:
        if QMessageBox.question(self, "삭제 확인", f"‘{task.title}’을(를) 삭제할까요?\n삭제하면 되돌릴 수 없습니다."
                                ) == QMessageBox.StandardButton.Yes:
            self.page.ctx.db.delete_task(task.id)
            self._after()

    def _move_task(self, task: Task, mode: str) -> None:
        self.page._move_task(task, mode)
        self.reload()
