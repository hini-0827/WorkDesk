"""홈 탭: 상단 캘린더(주/월) + 하단 할 일 카드·선택한 날 일정 카드."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from ...core import tax_calendar
from ...core.models import Task
from .. import icons, theme
from ..widgets import AppContext, BasePage, Card, ClientPicker, Segment, kr_date, label, parse_iso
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


class TaskRow(QFrame):
    def __init__(self, task: Task, client_name: str, show_due: bool,
                 on_toggle: Callable[[int, bool], None], on_edit: Callable[[Task], None],
                 on_delete: Callable[[Task], None], parent=None):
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
        edit = _flat_icon_button("edit", "수정")
        edit.clicked.connect(lambda: on_edit(task))
        delete = _flat_icon_button("trash", "삭제")
        delete.clicked.connect(lambda: on_delete(task))
        lay.addWidget(edit)
        lay.addWidget(delete)

    def mouseDoubleClickEvent(self, _e):
        self._on_edit(self.task)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class HomePage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.show_deadlines = ctx.db.get_setting("show_deadlines", "1") == "1"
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
        legend = head
        if two_rows:   # 좁은 화면: 범례·신고기한은 둘째 줄로
            legend = QHBoxLayout()
            legend.setSpacing(6)
        for text, kind in (("일정", "event"), ("할 일", "task"), ("신고기한", "deadline")):
            legend.addWidget(_dot(theme.KIND_COLORS[kind][0]))
            legend.addWidget(label(text, "muted"))
            legend.addSpacing(6)
        self.deadline_cb = QCheckBox("신고기한 표시")
        self.deadline_cb.setChecked(self.show_deadlines)
        self.deadline_cb.setToolTip("주요 세무 신고·납부 기본 기한을 표시합니다.\n"
                                    "주말은 다음 월요일로 반영하며, 공휴일·대체공휴일 및 개별 연장은 반영하지 않습니다.")
        self.deadline_cb.toggled.connect(self._toggle_deadlines)
        legend.addWidget(self.deadline_cb)
        legend.addSpacing(8)
        self.range_lb = label("", "count")
        legend.addWidget(self.range_lb)
        legend.addSpacing(8)
        self.mode_seg = Segment(["주", "월"], default_mode)
        self.mode_seg.changed.connect(self._set_mode)
        head.addWidget(self.mode_seg)
        add_ev = QPushButton(" 일정")
        add_ev.setIcon(icons.icon("plus", "#FFFFFF"))
        add_ev.setProperty("primary", True)
        add_ev.setCursor(Qt.CursorShape.PointingHandCursor)
        add_ev.clicked.connect(lambda: self._add_event(self.cal.selected))
        head.addWidget(add_ev)
        if with_task_button:
            add_task = QPushButton(" 할 일")
            add_task.setIcon(icons.icon("plus"))
            add_task.setCursor(Qt.CursorShape.PointingHandCursor)
            add_task.clicked.connect(lambda: self._edit_task(None))
            head.addWidget(add_task)
        cal_card.body.addLayout(head)
        if two_rows:
            legend.addStretch(1)
            cal_card.body.addLayout(legend)
        self.cal = CalendarView()
        self.cal.mode = "week" if default_mode == "주" else "month"
        self.cal.date_selected.connect(self._on_date_selected)
        self.cal.item_activated.connect(self._on_item_activated)
        self.cal.add_requested.connect(self._add_event)
        cal_card.body.addWidget(self.cal, 1)
        return cal_card

    # ================= 할 일 카드 =================
    def _build_todo_card(self, compact: bool = False) -> Card:
        card = Card(margins=(20, 16, 20, 12), spacing=10)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(_icon_badge("checklist", theme.PRIMARY, theme.PRIMARY_LIGHT))
        self.todo_title = label("할 일", "cardTitle")
        head.addWidget(self.todo_title)
        self.todo_count = label("", "count")
        head.addWidget(self.todo_count)
        head.addStretch(1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(120, 6)
        head.addWidget(self.progress)
        self.progress_lb = QLabel("0%")
        self.progress_lb.setStyleSheet(f"color: {theme.PRIMARY}; font-weight: 700;")
        head.addWidget(self.progress_lb)
        add_b = _flat_icon_button("plus", "할 일 추가 (자세히)")
        add_b.clicked.connect(lambda: self._edit_task(None))
        head.addWidget(add_b)
        card.body.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.scope_seg = Segment(["선택한 날짜", "전체"], "선택한 날짜")
        self.scope_seg.changed.connect(self._set_scope)
        row.addWidget(self.scope_seg)
        self.quick = QLineEdit()
        self.quick.returnPressed.connect(self._quick_add)
        self.quick_client = ClientPicker(self.ctx)
        self.quick_client.setMaximumWidth(220)
        qa = QPushButton("추가")
        qa.clicked.connect(self._quick_add)
        if compact:
            row.addStretch(1)
            card.body.addLayout(row)
            row = QHBoxLayout()
            row.setSpacing(8)
            self.quick_client.hide()
            row.addWidget(self.quick, 1)
        else:
            row.addWidget(self.quick, 1)
            row.addWidget(self.quick_client)
        row.addWidget(qa)
        card.body.addLayout(row)

        self.todo_area = QScrollArea()
        self.todo_area.setWidgetResizable(True)
        self.todo_wrap = QWidget()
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
        head.addWidget(_icon_badge("calendar", "#2F5E9E", "#EAF1FB"))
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
        wrap = QWidget()
        self.day_list = QVBoxLayout(wrap)
        self.day_list.setContentsMargins(0, 0, 6, 0)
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
        today_events = db.list_events(today.isoformat(), today.isoformat())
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
        if self.show_deadlines:
            for d, titles in tax_calendar.deadlines_between(s, e).items():
                for t in titles:
                    items.setdefault(d, []).append(
                        CalItem("deadline", 0, t, tooltip=f"{t}\n(기본 기한 · 공휴일 미반영)"))
        for ev in self.ctx.db.list_events(s.isoformat(), e.isoformat()):
            d = parse_iso(ev.date)
            if d:
                cname = self.ctx.client_name(ev.client_id)
                tip = (f"{ev.time} " if ev.time else "[종일] ") + ev.title + (f"\n거래처: {cname}" if cname else "")
                if ev.memo:
                    tip += "\n" + ev.memo
                items.setdefault(d, []).append(CalItem("event", ev.id, ev.title, ev.time, tooltip=tip))
        for t in sorted(self._tasks, key=lambda t: t.done):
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
            self.todo_title.setText(f"{kr_date(sel)} 할 일" if sel_iso != today_iso else "오늘 할 일")
            self.quick.setPlaceholderText(f"{sel.month}월 {sel.day}일 할 일을 입력하고 Enter")
        else:
            scoped = list(self._tasks)
            self.todo_title.setText("전체 할 일")
            self.quick.setPlaceholderText("할 일을 입력하고 Enter (마감일 없음)")
        done = [t for t in scoped if t.done]
        todo = [t for t in scoped if not t.done]
        total = len(scoped)
        rate = round(len(done) * 100 / total) if total else 0
        self.todo_count.setText(f"{len(done)}/{total}")
        self.progress.setValue(rate)
        self.progress_lb.setText(f"{rate}%")

        lay = self.todo_list
        self._clear(lay)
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
        elif not overdue:
            empty = label("할 일이 없습니다. 위 입력칸에 적고 Enter를 누르면 추가됩니다.", "empty")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(empty)
        lay.addStretch(1)

    def _task_row(self, t: Task, show_due: bool) -> TaskRow:
        return TaskRow(t, self.ctx.client_name(t.client_id), show_due,
                       self._toggle_task, self._edit_task, self._delete_task)

    def _refresh_day(self) -> None:
        sel = self.cal.selected
        self.day_title.setText(f"{kr_date(sel)} 일정")
        lay = self.day_list
        self._clear(lay)
        n = 0
        if self.show_deadlines:
            for t in tax_calendar.deadlines_between(sel, sel).get(sel, []):
                lay.addWidget(self._day_row("deadline", "신고기한", t, "기본 기한 · 공휴일 미반영", None))
                n += 1
        for ev in self.ctx.db.list_events(sel.isoformat(), sel.isoformat()):
            row = self._day_row("event", ev.time or "종일", ev.title, self.ctx.client_name(ev.client_id),
                                lambda e=ev: self._open_event(e.id))
            lay.addWidget(row)
            n += 1
        self.day_count.setText(f"{n}건")
        if n == 0:
            empty = label("등록된 일정이 없습니다.\n캘린더 날짜를 더블클릭하거나 + 를 눌러 추가하세요.", "empty")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(empty)
        lay.addStretch(1)

    def _day_row(self, kind: str, when: str, title: str, sub: str, on_click: Optional[Callable]) -> QFrame:
        fg, bg = theme.KIND_COLORS[kind]
        row = ClickRow() if on_click else QFrame()
        if on_click:
            row.clicked.connect(on_click)
        else:
            row.setObjectName("TaskRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 8, 10, 8)
        h.setSpacing(10)
        w = QLabel(when)
        w.setFixedWidth(58)
        w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        w.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 6px; padding: 2px 4px;"
                        f" font-weight: 700;")
        h.addWidget(w)
        t = QLabel(_esc(title))
        h.addWidget(t, 1)
        if sub:
            tag = QLabel(sub)
            tag.setProperty("tag", True)
            h.addWidget(tag)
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

    def _set_scope(self, text: str) -> None:
        self.scope = "date" if text == "선택한 날짜" else "all"
        self._refresh_todo()

    def _toggle_deadlines(self, on: bool) -> None:
        self.show_deadlines = on
        self.ctx.db.set_setting("show_deadlines", "1" if on else "0")
        self._refresh_calendar()
        self._refresh_day()

    def _on_date_selected(self, _d) -> None:
        self._refresh_todo()
        self._refresh_day()

    def _after_date_change(self) -> None:
        self._refresh_calendar()
        self._refresh_todo()
        self._refresh_day()

    def _on_item_activated(self, kind: str, item_id: int) -> None:
        if kind == "event":
            self._open_event(item_id)
        elif kind == "task":
            t = next((t for t in self._tasks if t.id == item_id), None)
            if t is not None:
                self._edit_task(t)

    def _open_event(self, event_id: int) -> None:
        s, e = self.cal.range()
        sel = self.cal.selected
        lo, hi = min(s, sel).isoformat(), max(e, sel).isoformat()
        ev = next((x for x in self.ctx.db.list_events(lo, hi) if x.id == event_id), None)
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

    def _toggle_task(self, task_id: int, done: bool) -> None:
        self.ctx.db.set_task_done(task_id, done)
        self.refresh()

    def _quick_add(self) -> None:
        title = self.quick.text().strip()
        if not title:
            self.quick.setFocus()
            return
        due = self.cal.selected.isoformat() if self.scope == "date" else ""
        self.ctx.db.save_task(Task(title=title, due_date=due, client_id=self.quick_client.selected_id()))
        self.quick.clear()
        self.quick_client.set_selected(None)
        self.refresh()
        self.quick.setFocus()

    def _on_clients_changed(self) -> None:
        self.quick_client.reload()
        self.refresh()
