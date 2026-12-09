"""오른쪽 거래처 목록(표)과 필터 팝업."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...core import constants as C
from ...core.models import Client
from ...core.query import ClientFilter
from ...core.validators import format_biz_no, format_fee
from .. import theme
from ..widgets import Card, label

COLUMNS = ["거래처코드", "상호명", "대표자명", "사업자번호", "구분", "상태", "기장료(월)", "부가세", "원천신고유형"]
FEE_COL = 6


class _NumberItem(QTableWidgetItem):
    """금액 열을 숫자 크기로 정렬."""

    def __lt__(self, other):
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        return (a if a is not None else -1) < (b if b is not None else -1)


class ClientTable(Card):
    client_activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent, margins=(8, 16, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(14, 0, 14, 0)
        head.addWidget(label("거래처 목록", "cardTitle"))
        self.count = label("", "count")
        head.addWidget(self.count)
        head.addStretch(1)
        head.addWidget(label("행을 클릭하면 상세정보가 열립니다", "muted"))
        self.body.addLayout(head)

        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.body.addWidget(self.empty)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setCursor(Qt.CursorShape.PointingHandCursor)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # 나머지 열은 내용 폭에 맞추고, 상호명은 '가장 긴 상호명 폭'과 '남는 폭' 중 큰 쪽으로
        # (창이 좁아도 상호명은 잘리지 않고, 넘치면 표를 옆으로 밀어 봄)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setMinimumSectionSize(48)
        self._name_need = 160
        self.table.viewport().installEventFilter(self)
        self.table.cellClicked.connect(self._clicked)
        self.body.addWidget(self.table, 1)

    def eventFilter(self, obj, e):
        if obj is self.table.viewport() and e.type() == QEvent.Type.Resize:
            self._fit_name_column()
        return super().eventFilter(obj, e)

    def _fit_name_column(self) -> None:
        t = self.table
        others = sum(t.columnWidth(c) for c in range(t.columnCount()) if c != 1)
        avail = t.viewport().width() - others
        t.setColumnWidth(1, max(self._name_need, avail))

    def changeEvent(self, e):
        """화면 설정에서 글꼴·크기를 바꾸면 목록을 새 글꼴로 다시 그린다."""
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange and hasattr(self, "_clients"):
            self.set_clients(self._clients, self._total)

    def set_clients(self, clients: list[Client], total: int) -> None:
        self._clients, self._total = clients, total
        base = QApplication.font()                       # 현재 화면 설정 글꼴 (표의 글꼴이 늦게 바뀌는 경우 대비)
        self.table.setFont(base)
        bold = theme.sized(base, 0, bold=True)
        self.table.verticalHeader().setDefaultSectionSize(max(36, QFontMetrics(base).height() + 18))
        self.table.horizontalHeader().setFont(theme.sized(base, 0))
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(clients))
        for r, c in enumerate(clients):
            vals = [c.code, c.name, c.rep_name, format_biz_no(c.biz_no), c.client_type, c.status,
                    format_fee(c.bookkeeping_fee), c.vat_type, c.wht_type]
            for col, v in enumerate(vals):
                if col == FEE_COL:
                    it = _NumberItem(v)
                    it.setData(Qt.ItemDataRole.UserRole, c.bookkeeping_fee)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                else:
                    it = QTableWidgetItem(v)
                if col == 0:
                    it.setData(Qt.ItemDataRole.UserRole, c.id)
                it.setFont(bold if col == 1 else base)
                if col == 1:
                    it.setToolTip(v)
                if c.status == "폐업":
                    it.setForeground(QColor(theme.TEXT_MUTED))
                self.table.setItem(r, col, it)
        self.table.setSortingEnabled(True)
        # 가장 긴 상호명(굵은 글씨) 폭 + 여백, 너무 길면 420px 에서 멈춤 (그 이상은 마우스를 올리면 전체 이름)
        bfm = QFontMetrics(bold)
        longest = max((bfm.horizontalAdvance(c.name) for c in clients), default=0)
        head_w = QFontMetrics(self.table.horizontalHeader().font()).horizontalAdvance(COLUMNS[1])
        self._name_need = min(max(longest, head_w) + 36, 420)
        self.table.resizeColumnsToContents()
        self._fit_name_column()
        self.count.setText(f"{len(clients)}건" if len(clients) == total else f"{len(clients)}건 / 전체 {total}건")
        if total == 0:
            self.empty.setText("아직 등록된 거래처가 없습니다.\n상단의 ‘거래처 추가’를 누르거나, "
                               "버튼 옆 화살표에서 엑셀 일괄 업로드를 이용하세요.")
        elif not clients:
            self.empty.setText("검색·필터 조건에 맞는 거래처가 없습니다.")
        self.empty.setVisible(not clients)
        self.table.setVisible(bool(clients))

    def _clicked(self, row: int, _col: int) -> None:
        it = self.table.item(row, 0)
        if it is not None:
            self.client_activated.emit(int(it.data(Qt.ItemDataRole.UserRole)))


class FilterPopup(QFrame):
    """여러 조건을 함께 고를 수 있는 필터 팝업 (같은 항목 안은 '또는', 항목끼리는 '그리고')."""
    changed = Signal()

    GROUPS = [
        ("types", "구분", C.CLIENT_TYPES),
        ("statuses", "상태", C.STATUSES),
        ("vats", "부가세 구분", C.VAT_TYPES),
        ("whts", "원천신고유형", C.WHT_TYPES),
    ]

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("FilterPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        self.boxes: dict[str, dict[str, QCheckBox]] = {}
        for key, title, opts in self.GROUPS:
            lay.addWidget(label(title, "fieldLabel"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(6)
            self.boxes[key] = {}
            for i, o in enumerate(opts):
                cb = QCheckBox(o)
                cb.setCursor(Qt.CursorShape.PointingHandCursor)
                cb.toggled.connect(lambda _c: self.changed.emit())
                grid.addWidget(cb, i // 4, i % 4)
                self.boxes[key][o] = cb
            lay.addLayout(grid)
        bottom = QHBoxLayout()
        bottom.addWidget(label("같은 항목은 ‘또는’, 항목끼리는 ‘그리고’로 조합됩니다", "muted"))
        bottom.addStretch(1)
        reset = QPushButton("초기화")
        reset.clicked.connect(self.reset)
        bottom.addWidget(reset)
        lay.addLayout(bottom)

    def current(self) -> ClientFilter:
        f = ClientFilter()
        for key, _t, _o in self.GROUPS:
            setattr(f, key, {o for o, cb in self.boxes[key].items() if cb.isChecked()})
        return f

    def reset(self) -> None:
        for group in self.boxes.values():
            for cb in group.values():
                cb.blockSignals(True)
                cb.setChecked(False)
                cb.blockSignals(False)
        self.changed.emit()
