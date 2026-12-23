"""할 일 탭: 주간 캘린더(할 일만) + 날짜별 할 일 목록.

HOME·일정 관리와 같은 할 일 데이터를 쓰므로 어디서 추가·완료·수정·삭제해도 모든 탭에 반영된다.
"""
from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import (QCalendarWidget, QHBoxLayout, QMenu, QPushButton, QToolButton, QVBoxLayout,
                               QWidgetAction)

from ..home.calendar_view import CalendarView
from ..home.page import HomePage, _flat_icon_button
from .. import density, icons, theme
from ..widgets import AppContext, BasePage, Card, from_qdate, hint, kr_date, label, to_qdate


class TasksPage(HomePage):
    blank_add = True           # 할 일 목록 맨 아래 빈 줄 · 빈 곳을 누르면 새 할 일

    def __init__(self, ctx: AppContext, parent=None):
        BasePage.__init__(self, ctx, parent)
        self.scope = "date"
        self.cal_filter = "task_deadline"  # 주간 캘린더에는 할 일 + 신고기한 (아래 목록은 할 일만)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(16)
        root.addWidget(label("할 일", "pageTitle"))
        root.addWidget(hint("HOME·일정 관리와 같은 할 일 목록입니다. 여기서 추가·완료·수정·삭제하면 모든 탭에 바로 반영됩니다.",
                             "sub"))

        # 날짜 조절(◀ 날짜 ▶ · 오늘 · 달력): 아래 할 일 칸의 제목 자리에 둔다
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

        # ---- 주간 캘린더 (할 일만, 날짜를 누르면 아래 목록이 그 날로) ----
        week = Card(margins=(18, 12, 18, 12), spacing=8)
        wh = QHBoxLayout()
        wh.setSpacing(6)
        wprev = _flat_icon_button("chev-left", "지난주")
        wnext = _flat_icon_button("chev-right", "다음 주")
        wprev.clicked.connect(lambda: self._shift_week(-1))
        wnext.clicked.connect(lambda: self._shift_week(1))
        self.period_lb = label("", "cardTitle")
        self.range_lb = label("", "count")
        self.range_lb.hide()
        wh.addWidget(wprev)
        wh.addWidget(self.period_lb)
        wh.addWidget(wnext)
        wh.addStretch(1)
        wh.addWidget(hint("날짜를 누르면 아래 목록이 그 날로 바뀌고, 할 일·신고기한을 두 번 누르면 수정합니다."), 8)
        week.body.addLayout(wh)
        self.cal = CalendarView()
        self.cal.mode = "week"
        self.cal.setMinimumHeight(170)
        self.cal.date_selected.connect(lambda _d: self._after_date_change())
        self.cal.item_activated.connect(self._on_item_activated)
        self.cal.day_open_requested.connect(self._open_day)
        week.body.addWidget(self.cal, 1)
        root.addWidget(week, 2)

        todo = self._build_todo_card()
        head = self.todo_head                  # 할 일 칸 제목 = 날짜 조절 (할 일 추가 + 단추는 오른쪽 그대로)
        i = head.indexOf(self.todo_title)
        self.todo_title.hide()
        for w in (prev_b, self.day_lb, next_b):
            head.insertWidget(i, w, 0, Qt.AlignmentFlag.AlignVCenter)
            i += 1
        head.insertSpacing(i, 4)
        head.insertWidget(i + 1, today_b, 0, Qt.AlignmentFlag.AlignVCenter)
        head.insertWidget(i + 2, self.cal_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(todo, 3)
        ctx.clients_changed.connect(self._on_clients_changed)
        self.refresh()

    def apply_density(self) -> None:
        super().apply_density()
        self.cal.setMinimumHeight(density.pick(170, 150, 130))

    # HOME의 머리말·캘린더·일정 카드는 이 탭에 없다
    def _refresh_header(self) -> None:
        pass

    def _refresh_calendar(self) -> None:
        sel = self.cal.selected
        self.day_lb.setText(kr_date(sel, with_year=True))
        super()._refresh_calendar()            # 주간 캘린더에 할 일 표시

    def _shift_week(self, step: int) -> None:
        self.cal.shift(step)                   # 주 단위로 이동 (선택한 요일은 유지)
        self._after_date_change()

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
