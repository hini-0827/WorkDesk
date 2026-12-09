"""일정 관리 탭: 큰 캘린더(월별/주간) + 선택한 날의 일정·할 일.

HOME 탭과 같은 데이터(일정·할 일)를 쓰므로 어느 탭에서 등록해도 양쪽에 함께 보인다.
"""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..home.page import HomePage
from ..widgets import AppContext, BasePage, label


class SchedulePage(HomePage):
    blank_add = True           # 할 일 목록 맨 아래 빈 줄 · 빈 곳을 누르면 새 할 일

    def __init__(self, ctx: AppContext, parent=None):
        BasePage.__init__(self, ctx, parent)
        self.scope = "date"
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(16)

        root.addWidget(label("일정 관리", "pageTitle"))
        root.addWidget(label("월별·주간 캘린더에서 날짜를 고르고 일정과 할 일을 등록하세요. "
                             "날짜를 더블클릭하면 그 날의 일정과 할 일을 크게 볼 수 있습니다.", "sub"))

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addWidget(self._build_calendar_card("월", with_task_button=True, two_rows=True), 1)
        side = QWidget()
        side.setFixedWidth(400)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(18)
        sl.addWidget(self._build_day_card(), 2)
        sl.addWidget(self._build_todo_card(compact=True), 3)
        body.addWidget(side)
        root.addLayout(body, 1)

        ctx.clients_changed.connect(self._on_clients_changed)
        self.refresh()

    def _refresh_header(self) -> None:
        """일정 관리 탭은 고정 제목만 쓴다."""
