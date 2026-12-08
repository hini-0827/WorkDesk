"""할 일 탭: 날짜별 할 일 목록 전용 화면.

HOME·일정 관리와 같은 할 일 데이터를 쓰므로 어디서 추가·완료·수정·삭제해도 모든 탭에 반영된다.
"""
from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import (QCalendarWidget, QHBoxLayout, QMenu, QPushButton, QToolButton, QVBoxLayout,
                               QWidgetAction)

from ..home.calendar_view import CalendarView
from ..home.page import HomePage, _flat_icon_button
from .. import icons, theme
from ..widgets import AppContext, BasePage, Card, from_qdate, kr_date, label, to_qdate


class TasksPage(HomePage):
    def __init__(self, ctx: AppContext, parent=None):
        BasePage.__init__(self, ctx, parent)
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
        self.cal_btn = QToolButton()
        self.cal_btn.setIcon(icons.icon("calendar", theme.TEXT_SUB, 18))
        self.cal_btn.setIconSize(QSize(18, 18))
        self.cal_btn.setToolTip("달력에서 날짜 선택")
        self.cal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cal_btn.clicked.connect(self._open_calendar)
        row.addWidget(prev_b)
        row.addWidget(self.day_lb)
        row.addWidget(next_b)
        row.addSpacing(8)
        row.addWidget(today_b)
        row.addWidget(self.cal_btn)
        row.addStretch(1)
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

    def _refresh_day(self) -> None:
        pass

    def _shift(self, step: int) -> None:
        self.cal.select(self.cal.selected + timedelta(days=step))
        self._after_date_change()

    def _open_calendar(self) -> None:
        """캘린더 아이콘 아래에 달력을 띄우고, 날짜를 누르면 그 날로 이동."""
        menu = QMenu(self)
        cal = QCalendarWidget()
        cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        cal.setFirstDayOfWeek(Qt.DayOfWeek.Sunday)
        cal.setGridVisible(False)
        cal.setSelectedDate(to_qdate(self.cal.selected))
        cal.setMinimumSize(300, 240)
        act = QWidgetAction(menu)
        act.setDefaultWidget(cal)
        menu.addAction(act)
        cal.clicked.connect(lambda qd: (menu.close(), self._on_date_edit(qd)))
        self._cal_menu = menu
        menu.popup(self.cal_btn.mapToGlobal(QPoint(0, self.cal_btn.height() + 4)))

    def _on_date_edit(self, qd) -> None:
        self.cal.select(from_qdate(qd))
        self._after_date_change()
