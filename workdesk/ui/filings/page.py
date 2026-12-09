"""신고관리 탭: 맨 위 세목 보드(원천세 · 지급명세서 · 부가가치세 · 법인세 · 종합소득세)에서 세목을 고르면
아래에 그 세목 화면이 열린다. 세목별 화면 내용은 이후에 하나씩 채운다 (지금은 빈 칸).

세목 화면을 만들 때는 TaxPanel 을 상속한 클래스를 만들어 PANELS 에 등록하면 된다.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ...core import filings as F
from .. import icons, theme
from ..widgets import AppContext, BasePage, Card, label

TAX_ICONS = {"원천세": "receipt", "지급명세서": "file", "부가가치세": "checklist", "법인세": "building",
             "종합소득세": "home"}


class BoardCard(QFrame):
    """보드의 세목 칸. 누르면 그 세목 화면."""
    clicked = Signal(str)

    def __init__(self, tax: str, parent=None):
        super().__init__(parent)
        self.tax = tax
        self.setObjectName("BoardCard")
        self.setProperty("selected", False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(140)
        self.setMinimumHeight(96)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.icon(TAX_ICONS.get(tax, "file"), theme.PRIMARY, 22).pixmap(22, 22))
        lay.addWidget(ic)
        self.name = QLabel(tax)
        self.name.setStyleSheet("font-weight: 700;")
        self.name.setFont(theme.sized(self.name.font(), 3, bold=True))
        lay.addWidget(self.name)
        self.sub = label("", "muted")      # 세목 화면을 만들면 요약(건수 등)을 여기에
        lay.addWidget(self.sub)
        lay.addStretch(1)

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.tax)
        super().mousePressEvent(e)


class TaxPanel(QWidget):
    """세목 화면의 기본 틀 (지금은 빈 칸)."""

    def __init__(self, ctx: AppContext, tax: str, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.tax = tax
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        card = Card(margins=(24, 20, 24, 20), spacing=10)
        card.body.addWidget(label(tax, "cardTitle"))
        empty = label(f"{tax} 화면은 준비 중입니다.", "empty")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.body.addWidget(empty, 1)
        lay.addWidget(card, 1)

    def refresh(self) -> None:
        """세목 화면이 보일 때 (내용을 만들면 여기서 새로 고침)."""


PANELS: dict[str, type] = {}        # 세목 → TaxPanel 하위 클래스 (만들어지면 등록)


class FilingPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.tax = F.TAXES[0]
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(16)
        root.addWidget(label("신고관리", "pageTitle"))
        root.addWidget(label("위 보드에서 세목을 고르면 아래에 그 세목 화면이 열립니다.", "sub"))

        board = QHBoxLayout()
        board.setSpacing(12)
        self.cards: dict[str, BoardCard] = {}
        for t in F.TAXES:
            c = BoardCard(t)
            c.clicked.connect(self.select_tax)
            board.addWidget(c, 1)
            self.cards[t] = c
        root.addLayout(board)

        self.stack = QStackedWidget()
        self.panels: dict[str, TaxPanel] = {}
        for t in F.TAXES:
            p = PANELS.get(t, TaxPanel)(ctx, t)
            self.stack.addWidget(p)
            self.panels[t] = p
        root.addWidget(self.stack, 1)
        self.select_tax(self.tax)

    def on_activated(self) -> None:
        self.panels[self.tax].refresh()

    def select_tax(self, tax: str) -> None:
        self.tax = tax
        for t, c in self.cards.items():
            c.set_selected(t == tax)
        self.stack.setCurrentWidget(self.panels[tax])
        self.panels[tax].refresh()
