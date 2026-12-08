"""할 일 탭: 날짜별 할 일 목록 전용 화면.

HOME·일정 관리와 같은 할 일 데이터를 쓰므로 어디서 추가·완료·수정·삭제해도 모든 탭에 반영된다.
"""
from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDateEdit, QHBoxLayout, QPushButton, QVBoxLayout

from ..home.calendar_view import CalendarView
from ..home.page import HomePage, _flat_icon_button
from ..widgets import AppContext, BasePage, Card, from_qdate, kr_date, label, to_qdate


class TasksPage(HomePage):
    def __init__(self, ctx: AppContext, parent=None):
        BasePage.__init__(self, ctx, parent)
        self.show_deadlines = False
        self.scope = "date"
        # 날짜 선택 상태만 쓰는 보이지 않는 캘린더 (HOME과 같은 할 일 로직 재사용)
        self.cal = CalendarView(self)
        self.cal.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(16)
        root.addWidget(label("할 일", "pageTitle"))
        root.addWidget(label("HOME·일정 관리와 같은 할 일 목록입니다. 여기서 추가·완료·수정·삭제하면 모든 탭에 바로 반영됩니다.",
                             "sub"))

        nav = Card(margins=(16, 10, 16, 10), spacing=0)
        row = QHBoxLayout()
        row.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "전날")
        next_b = _flat_icon_button("chev-right", "다음날")
        prev_b.clicked.connect(lambda: self._shift(-1))
        next_b.clicked.connect(lambda: self._shift(1))
        self.day_lb = label("", "cardTitle")
        today_b = QPushButton("오늘")
        today_b.setCursor(Qt.CursorShape.PointingHandCursor)
        today_b.clicked.connect(self._go_today)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd (ddd)")
        self.date_edit.dateChanged.connect(self._on_date_edit)
        row.addWidget(prev_b)
        row.addWidget(self.day_lb)
        row.addWidget(next_b)
        row.addSpacing(8)
        row.addWidget(today_b)
        row.addStretch(1)
        row.addWidget(label("날짜로 이동", "muted"))
        row.addWidget(self.date_edit)
        nav.body.addLayout(row)
        root.addWidget(nav)

        root.addWidget(self._build_todo_card(), 1)
        ctx.clients_changed.connect(self._on_clients_changed)
        self.refresh()

    # HOME의 머리말·캘린더·일정 카드는 이 탭에 없다
    def _refresh_header(self) -> None:
        pass

    def _refresh_calendar(self) -> None:
        sel = self.cal.selected
        self.day_lb.setText(kr_date(sel, with_year=True))
        self.date_edit.blockSignals(True)
        self.date_edit.setDate(to_qdate(sel))
        self.date_edit.blockSignals(False)

    def _refresh_day(self) -> None:
        pass

    def _shift(self, step: int) -> None:
        self.cal.select(self.cal.selected + timedelta(days=step))
        self._after_date_change()

    def _on_date_edit(self, qd) -> None:
        self.cal.select(from_qdate(qd))
        self._after_date_change()
