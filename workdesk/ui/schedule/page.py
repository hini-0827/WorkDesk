"""일정 관리 탭: 큰 캘린더(월별/주간) + 선택한 날의 일정·할 일.

HOME 탭과 같은 데이터(일정·할 일)를 쓰므로 어느 탭에서 등록해도 양쪽에 함께 보인다.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .. import density, icons, theme
from ..home.page import HomePage
from ..widgets import AppContext, BasePage, hint, label


class SchedulePage(HomePage):
    blank_add = True           # 할 일 목록 맨 아래 빈 줄 · 빈 곳을 누르면 새 할 일

    def __init__(self, ctx: AppContext, parent=None):
        BasePage.__init__(self, ctx, parent)
        self.scope = "date"
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(16)

        head = QHBoxLayout()
        head.addWidget(label("일정 관리", "pageTitle"))
        head.addStretch(1)
        tax_b = QPushButton(" 세무일정 불러오기")
        tax_b.setIcon(icons.icon("calendar", theme.TEXT_SUB))
        tax_b.setToolTip("국세청 세무일정(원천세 · 부가세 · 법인세 · 종소세 · 지급명세서 등)을 캘린더에 신고기한으로 넣습니다.")
        tax_b.setCursor(Qt.CursorShape.PointingHandCursor)
        tax_b.clicked.connect(self.open_taxcal)
        head.addWidget(tax_b)
        self.tax_b = tax_b
        root.addLayout(head)
        root.addWidget(hint("월별·주간 캘린더에서 날짜를 고르고 일정과 할 일을 등록하세요. "
                             "날짜를 더블클릭하면 그 날의 일정과 할 일을 크게 볼 수 있습니다.", "sub"))

        body = QHBoxLayout()
        body.setSpacing(18)
        body.addWidget(self._build_calendar_card("월", with_task_button=True, two_rows=True), 1)
        side = QWidget()
        side.setFixedWidth(400)
        self.side = side
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(18)
        sl.addWidget(self._build_day_card(), 2)
        sl.addWidget(self._build_todo_card(compact=True), 3)
        body.addWidget(side)
        root.addLayout(body, 1)

        ctx.clients_changed.connect(self._on_clients_changed)
        self.refresh()

    def apply_density(self) -> None:
        super().apply_density()
        self.side.setFixedWidth(density.pick(400, 370, 340))

    def _refresh_header(self) -> None:
        """일정 관리 탭은 고정 제목만 쓴다."""

    def open_taxcal(self) -> None:
        from ..taxcal import TaxCalDialog
        TaxCalDialog(self.ctx, self).exec()
        self.refresh()
