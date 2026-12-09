"""신고관리 탭: 맨 위 세목 보드(원천세 · 지급명세서 · 부가가치세 · 법인세 · 종합소득세)에서 세목을 고르면
그 달에 신고기한이 있는 거래처 목록을 보여준다. 목록은 거래처 정보로 추산하며, 완료 체크는 데이터 파일에 저장된다.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...core import filings as F
from ...core import receivables as R
from .. import icons, theme
from ..home.page import _flat_icon_button
from ..widgets import AppContext, BasePage, Card, Segment, label

COLS = ["완료", "상호명", "대표자", "구분", "상태", "신고 항목", "귀속", "신고기한", "비고"]
(C_DONE, C_NAME, C_REP, C_TYPE, C_STATUS, C_TITLE, C_PERIOD, C_DUE, C_NOTE) = range(9)
TAX_ICONS = {"원천세": "receipt", "지급명세서": "file", "부가가치세": "checklist", "법인세": "building",
             "종합소득세": "home"}
WD = "월화수목금토일"


def due_text(d: date) -> str:
    return f"{d.month:02d}/{d.day:02d} ({WD[d.weekday()]})"


class BoardCard(QFrame):
    """보드의 세목 카드: 남은 건수 · 전체/완료 · 다음 기한. 누르면 그 세목 목록."""
    clicked = Signal(str)

    def __init__(self, tax: str, parent=None):
        super().__init__(parent)
        self.tax = tax
        self.setObjectName("BoardCard")
        self.setProperty("selected", False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(150)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(icons.icon(TAX_ICONS.get(tax, "file"), theme.PRIMARY, 16).pixmap(16, 16))
        top.addWidget(ic)
        name = QLabel(tax)
        name.setStyleSheet("font-weight: 700;")
        top.addWidget(name)
        top.addStretch(1)
        lay.addLayout(top)
        self.big = QLabel("0건")
        self.big.setFont(theme.sized(QApplication.font(), 6, bold=True))
        lay.addWidget(self.big)
        self.sub = label("", "muted")
        lay.addWidget(self.sub)
        self.due = label("", "muted")
        lay.addWidget(self.due)

    def set_summary(self, s: F.TaxSummary) -> None:
        self.big.setFont(theme.sized(QApplication.font(), 6, bold=True))
        if s.total == 0:
            self.big.setText("없음")
            self.big.setStyleSheet(f"color: {theme.TEXT_MUTED};")
            self.sub.setText("이 달 신고 대상 없음")
            self.due.setText("")
            return
        self.big.setText(f"{s.left}건 남음" if s.left else "모두 완료")
        self.big.setStyleSheet(f"color: {theme.DANGER if s.left else theme.SUCCESS};")
        self.sub.setText(f"전체 {s.total} · 완료 {s.done}" + (f" · 유형 미설정 {s.unset}" if s.unset else ""))
        self.due.setText(f"다음 기한 {due_text(s.next_due)}" if s.next_due else "")

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.tax)
        super().mousePressEvent(e)


class FilingPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.month = R.month_str(date.today())
        self.tax = F.TAXES[0]
        self.filings: list[F.Filing] = []
        self.shown: list[F.Filing] = []
        self.done: dict = {}
        self._filling = False

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label("신고관리", "pageTitle"))
        top.addSpacing(14)
        prev_b = _flat_icon_button("chev-left", "이전 달")
        next_b = _flat_icon_button("chev-right", "다음 달")
        prev_b.clicked.connect(lambda: self.set_month(R.shift_month(self.month, -1)))
        next_b.clicked.connect(lambda: self.set_month(R.shift_month(self.month, 1)))
        self.month_lb = label("", "cardTitle")
        this_b = QPushButton("이번 달")
        this_b.setCursor(Qt.CursorShape.PointingHandCursor)
        this_b.clicked.connect(lambda: self.set_month(R.month_str(date.today())))
        top.addWidget(prev_b, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.month_lb, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(next_b, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addSpacing(6)
        top.addWidget(this_b, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        root.addLayout(top)
        desc = label("거래처 정보(구분 · 부가세 구분 · 결산월 · 원천세 신고유형 · 소득 종류)로 그 달에 신고기한이 있는 "
                     "신고를 추산합니다. 기한이 주말이면 다음 월요일로 보며, 공휴일은 반영하지 않습니다.", "sub")
        desc.setWordWrap(True)
        root.addWidget(desc)

        # ---- 세목 보드 ----
        board = QHBoxLayout()
        board.setSpacing(12)
        self.cards: dict[str, BoardCard] = {}
        for t in F.TAXES:
            c = BoardCard(t)
            c.clicked.connect(self.select_tax)
            board.addWidget(c, 1)
            self.cards[t] = c
        root.addLayout(board)

        # ---- 세목 목록 ----
        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.list_title = label("", "cardTitle")
        head.addWidget(self.list_title)
        self.count_lb = label("", "count")
        head.addWidget(self.count_lb)
        head.addSpacing(10)
        self.view_seg = Segment(["전체", "미완료", "완료"], "전체")
        self.view_seg.changed.connect(lambda _v: self._fill())
        head.addWidget(self.view_seg)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("상호명·대표자 검색")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(240)
        self.search.textChanged.connect(lambda _t: self._fill())
        head.addWidget(self.search)
        card.body.addLayout(head)
        card.body.addWidget(label("  맨 앞 칸을 체크하면 신고 완료로 기록됩니다 (체크한 날이 저장됨). "
                                  "기한이 지났는데 완료하지 않은 신고는 기한이 빨갛게 보입니다.", "muted"))
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_NOTE, QHeaderView.ResizeMode.Stretch)
        hh.setMinimumSectionSize(48)
        self.table.itemChanged.connect(self._on_item_changed)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        root.addWidget(card, 1)

        ctx.clients_changed.connect(self.refresh)
        self.select_tax(self.tax)

    # ================= 데이터 =================
    def on_activated(self) -> None:
        self.refresh()

    def set_month(self, month: str) -> None:
        self.month = month
        self.refresh()

    def select_tax(self, tax: str) -> None:
        self.tax = tax
        for t, c in self.cards.items():
            c.set_selected(t == tax)
        self.refresh()

    def refresh(self) -> None:
        y, m = int(self.month[:4]), int(self.month[5:7])
        self.month_lb.setText(f"{y}년 {m}월")
        self.filings = F.filings_for_month(self.ctx.db.list_clients(), self.month)
        self.done = self.ctx.db.done_filings()
        summary = F.summarize(self.filings, set(self.done))
        for t, c in self.cards.items():
            c.set_summary(summary[t])
        self.list_title.setText(f"{m}월 {self.tax}")
        self._fill()

    def visible(self) -> list[F.Filing]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for f in self.filings:
            if f.tax != self.tax:
                continue
            is_done = f.check_key in self.done
            if (mode == "미완료" and is_done) or (mode == "완료" and not is_done):
                continue
            if q and q not in "".join(f.client.name.split()).casefold() and q not in f.client.rep_name.casefold():
                continue
            out.append(f)
        return out

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        today = date.today()
        t = self.table
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        for i, f in enumerate(rows):
            c = f.client
            done_on: Optional[str] = self.done.get(f.check_key)
            ck = QTableWidgetItem("")
            ck.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            ck.setCheckState(Qt.CheckState.Checked if done_on else Qt.CheckState.Unchecked)
            ck.setToolTip(f"{done_on} 완료" if done_on else "체크하면 완료로 기록")
            t.setItem(i, C_DONE, ck)
            vals = {C_NAME: c.name, C_REP: c.rep_name, C_TYPE: c.client_type, C_STATUS: c.status,
                    C_TITLE: f.title, C_PERIOD: f.period, C_DUE: due_text(f.due), C_NOTE: f.note}
            for col, v in vals.items():
                it = QTableWidgetItem(v)
                it.setFont(bold if col == C_NAME else base)
                if col == C_NAME:
                    it.setToolTip(f"{c.name}\n대표자 {c.rep_name}")
                if col == C_DUE:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if not done_on and f.due < today:
                        it.setForeground(QColor(theme.DANGER))
                        it.setFont(bold)
                        it.setToolTip("기한이 지났습니다")
                if col == C_NOTE and v:
                    it.setForeground(QColor(theme.WARN))
                if done_on and col != C_DUE:
                    it.setForeground(QColor(theme.TEXT_MUTED))
                t.setItem(i, col, it)
        t.verticalHeader().setDefaultSectionSize(max(36, t.fontMetrics().height() + 18))
        self._filling = False
        total = sum(1 for f in self.filings if f.tax == self.tax)
        self.count_lb.setText(f"{len(rows)}건" if len(rows) == total else f"{len(rows)}건 / 전체 {total}건")
        if total == 0:
            self.empty.setText(f"{int(self.month[5:7])}월에는 {self.tax} 신고 대상이 없습니다.")
        else:
            self.empty.setText("조건에 맞는 신고가 없습니다.")
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or it.column() != C_DONE:
            return
        if not 0 <= it.row() < len(self.shown):
            return
        f = self.shown[it.row()]
        on = it.checkState() == Qt.CheckState.Checked
        self.ctx.db.set_filing_done(f.client.id, f.key, on)
        self.ctx.notify.emit(f"{f.client.name} {f.title} " + ("완료로 기록했습니다." if on else "완료를 취소했습니다."))
        QTimer.singleShot(0, self.refresh)        # 표 신호 안에서 표를 다시 그리지 않도록 다음 순간에
