"""미수관리 탭: 거래처 기장료(=총 청구액) 기준 월별 청구 · 조정료 · 세금계산서 · 입금 · 미수, 연간 미수 총액.

거래처 상태별 하위 페이지(기장 / 신고대리 / 폐업·이관)를 제목 옆 선택 상자로 고른다.
"""
from __future__ import annotations

import os
import re
from datetime import date
from typing import Optional

from PySide6.QtCore import QDate, QEvent, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDateEdit, QDialog, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QMenu, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton,
                               QVBoxLayout, QWidget)

from ...core import receivables as R
from ...core import receivables_excel as X
from ...core.models import Receivable
from ...core.validators import format_fee, parse_fee
from .. import icons, theme
from ..home.page import _flat_icon_button
from ..widgets import AppContext, BasePage, Card, CenterCombo, Segment, from_qdate, label, parse_iso, to_qdate

ISSUED, NOT_ISSUED = "발급", "미발급"

# ---- 월별 표 열 ----
COLS = ["", "상호명", "대표자", "월 기장료", "세금계산서", "입금일", "입금액",
        "조정료", "세금계산서", "입금일", "입금액", "당월 미수", "누적 미수", "메모"]
(C_CHECK, C_NAME, C_REP, C_FEE, C_FEE_INV, C_FEE_PAIDDATE, C_FEE_PAID,
 C_ADJ, C_ADJ_INV, C_ADJ_PAIDDATE, C_ADJ_PAID, C_UNPAID, C_CUM, C_MEMO) = range(14)
MONEY_COLS = {C_FEE, C_FEE_PAID, C_ADJ, C_ADJ_PAID, C_UNPAID, C_CUM}
# 표에서 바로 입력하는 칸
EDITABLE_COLS = {C_FEE_PAIDDATE, C_FEE_PAID, C_ADJ, C_ADJ_PAIDDATE, C_ADJ_PAID, C_MEMO}

# 하위 페이지별 문구
GROUP_DESC = {
    "기장": "상태가 ‘기장’인 거래처의 기장료를 그 달 총 청구액으로 보고, 조정료·세금계산서·입금·미수를 관리합니다.",
    "신고대리": "상태가 ‘신고대리’인 거래처의 신고대리 수수료·조정료·세금계산서·입금·미수를 관리합니다. "
               "수수료 칸을 더블클릭해 금액을 입력합니다.",
    "폐업/이관": "상태가 ‘폐업’ 또는 ‘이관’인 거래처 중 청구 기록이나 남은 미수가 있는 곳을 보여줍니다.",
}
GROUP_EMPTY = {
    "기장": "이 달 미수관리 대상이 없습니다. 거래처의 상태를 ‘기장’으로 하고 기장료를 입력하면 여기에 나타납니다.",
    "신고대리": "상태가 ‘신고대리’인 거래처가 없습니다.",
    "폐업/이관": "폐업·이관 거래처 중 이 달 청구 기록이나 남은 미수가 있는 곳이 없습니다.",
}


def fee_label(group: str) -> str:
    """기장료 칸 이름: 기장 페이지는 ‘월 기장료’, 나머지는 ‘수수료’."""
    return "월 기장료" if group == "기장" else "수수료"


def _money(v: int) -> str:
    return format_fee(v) if v else "-"


def _short_date(s: str) -> str:
    d = parse_iso(s)
    return f"{d.month}.{d.day}" if d else ""


def parse_date_input(text: str, year: int) -> tuple[Optional[str], Optional[str]]:
    """'2026-12-08', '12.8', '12/8', '1208' 같은 입력을 YYYY-MM-DD 로. (값, 오류). 빈칸은 ("", None)."""
    t = text.strip()
    if not t:
        return "", None
    nums = [int(x) for x in re.findall(r"\d+", t)]
    try:
        if len(nums) == 3:
            y, m, d = nums
            y = y + 2000 if y < 100 else y
        elif len(nums) == 2:
            y, (m, d) = year, nums
        elif len(nums) == 1 and len(t) in (3, 4):
            y, m, d = year, int(t[:-2]), int(t[-2:])
        else:
            raise ValueError
        return date(y, m, d).isoformat(), None
    except ValueError:
        return None, "날짜는 2026-12-08 또는 12.8 처럼 입력하세요."


class _Num(QTableWidgetItem):
    def __lt__(self, other):
        return (self.data(Qt.ItemDataRole.UserRole) or 0) < (other.data(Qt.ItemDataRole.UserRole) or 0)


class _StatCard(Card):
    def __init__(self, title: str, color: str = theme.TEXT):
        super().__init__(margins=(18, 12, 18, 12), spacing=2)
        self.title_lb = label(title, "muted")
        self.body.addWidget(self.title_lb)
        self.value = QLabel("0")
        self.value.setStyleSheet(f"color: {color}; font-weight: 800;")
        self.value.setFont(theme.sized(QApplication.font(), 6, bold=True))
        self.body.addWidget(self.value)
        self.sub = label("", "muted")
        self.body.addWidget(self.sub)

    def changeEvent(self, e):
        """화면 설정에서 글꼴을 바꾸면 큰 숫자도 새 글꼴로 (섞여 보이지 않게)."""
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange:
            self.value.setFont(theme.sized(QApplication.font(), 6, bold=True))


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setShowGrid(False)
    hh = t.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    hh.setMinimumSectionSize(52)
    return t


class ReceivablesPage(BasePage):
    subpage_changed = Signal(str)       # 하위 페이지(기장/신고대리/폐업·이관)가 바뀜 → 왼쪽 탭 바 표시

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.month = R.month_str(date.today())
        self.year = date.today().year
        self.rows: list[R.Row] = []
        self._filling = False
        self._checked: set[int] = set()     # 체크한 거래처 id

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("미수관리", "pageTitle"))
        top.addSpacing(10)
        self.group_cb = CenterCombo(R.GROUP_NAMES)
        self.group_cb.setMinimumWidth(130)
        self.group_cb.setToolTip("거래처 상태별 페이지")
        self.group_cb.set_text_color(theme.ON_PRIMARY)
        self.group_cb.currentIndexChanged.connect(self._set_group)
        top.addWidget(self.group_cb, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addSpacing(10)
        self.mode_seg = Segment(["월별", "연간"], "월별")
        self.mode_seg.changed.connect(self._set_mode)
        top.addWidget(self.mode_seg, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        self.excel_btn = QPushButton(" 엑셀로 저장")
        self.excel_btn.setIcon(icons.icon("download", theme.TEXT_SUB))
        self.excel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.excel_btn.setToolTip("지금 보고 있는 화면(월별 또는 연간)을 보고용 엑셀 파일로 저장합니다.")
        self.excel_btn.clicked.connect(lambda: self.export_excel())
        top.addWidget(self.excel_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        self.desc = label("", "sub")
        root.addWidget(self.desc)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_month_view())
        self.stack.addWidget(self._build_year_view())
        root.addWidget(self.stack, 1)

        ctx.clients_changed.connect(self.refresh)
        self.refresh()

    # ================= 월별 화면 =================
    def _build_month_view(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "이전 달")
        next_b = _flat_icon_button("chev-right", "다음 달")
        prev_b.clicked.connect(lambda: self._shift_month(-1))
        next_b.clicked.connect(lambda: self._shift_month(1))
        self.month_lb = label("", "cardTitle")
        this_b = QPushButton("이번 달")
        this_b.clicked.connect(lambda: self._set_month(R.month_str(date.today())))
        bar.addWidget(prev_b)
        bar.addWidget(self.month_lb)
        bar.addWidget(next_b)
        bar.addSpacing(6)
        bar.addWidget(this_b)
        bar.addStretch(1)
        self.create_btn = QPushButton()
        self.create_btn.setProperty("primary", True)
        self.create_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.create_btn.setToolTip("이 달 청구 기록이 없는 기장 거래처의 청구를 현재 기장료로 만듭니다.")
        self.create_btn.clicked.connect(self._create_month)
        bar.addWidget(self.create_btn)
        lay.addLayout(bar)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.st_billed = _StatCard("이 달 청구액")
        self.st_paid = _StatCard("입금액", theme.SUCCESS)
        self.st_unpaid = _StatCard("이 달 미수", theme.DANGER)
        self.st_inv = _StatCard("세금계산서 미발급", theme.WARN)
        for c in (self.st_billed, self.st_paid, self.st_unpaid, self.st_inv):
            stats.addWidget(c, 1)
        lay.addLayout(stats)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        head.addWidget(label("거래처별 청구·입금", "cardTitle"))
        self.count_lb = label("", "count")
        head.addWidget(self.count_lb)
        head.addSpacing(10)
        self.view_seg = Segment(["전체", "미수", "세금계산서 미발급"], "전체")
        self.view_seg.changed.connect(lambda _v: self._fill())
        head.addWidget(self.view_seg)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("상호명·대표자 검색")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(lambda _t: self._fill())
        head.addWidget(self.search)
        # 도구: 체크한 거래처 일괄 처리
        self.tools_btn = QToolButton()
        self.tools_btn.setText("도구모음 ")
        self.tools_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tools_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tools = QMenu(self.tools_btn)
        self._fee_actions: list[QAction] = []
        for text, fn in (("체크한 거래처 기장료 세금계산서 발급", lambda: self._bulk_issue(adjust=False)),
                         ("체크한 거래처 조정료 세금계산서 발급", lambda: self._bulk_issue(adjust=True)),
                         (None, None),
                         ("체크한 거래처 전액 입금", lambda: self._bulk_pay_full()),
                         (None, None),
                         ("목록 모두 체크", lambda: self._check_all(True)),
                         ("체크 모두 해제", lambda: self._check_all(False))):
            if text is None:
                tools.addSeparator()
                continue
            act = QAction(text, tools)
            act.triggered.connect(fn)
            tools.addAction(act)
            if "기장료" in text:
                self._fee_actions.append(act)
        self.tools_btn.setMenu(tools)
        head.addWidget(self.tools_btn)
        card.body.addLayout(head)
        card.body.addWidget(label("  조정료·입금액·입금일·메모 칸은 더블클릭해 바로 입력합니다. 세금계산서는 칸의 목록에서 "
                                  "발급/미발급을 고릅니다. 맨 앞 체크박스로 여러 곳을 체크한 뒤 ‘도구모음’에서 한 번에 처리합니다.",
                                  "muted"))

        self.table = _table(COLS)
        self.table.horizontalHeader().setSectionResizeMode(C_MEMO, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(C_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(C_CHECK, 40)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.itemChanged.connect(self._on_item_changed)
        card.body.addWidget(self.table, 1)
        self.empty = label(GROUP_EMPTY["기장"], "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)
        return w

    # ================= 연간 화면 =================
    def _build_year_view(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "이전 해")
        next_b = _flat_icon_button("chev-right", "다음 해")
        prev_b.clicked.connect(lambda: self._set_year(self.year - 1))
        next_b.clicked.connect(lambda: self._set_year(self.year + 1))
        self.year_lb = label("", "cardTitle")
        this_b = QPushButton("올해")
        this_b.clicked.connect(lambda: self._set_year(date.today().year))
        bar.addWidget(prev_b)
        bar.addWidget(self.year_lb)
        bar.addWidget(next_b)
        bar.addSpacing(6)
        bar.addWidget(this_b)
        bar.addSpacing(14)
        self.year_view_seg = Segment(["미수", "세금계산서 대조"], "미수")
        self.year_view_seg.changed.connect(lambda _v: self._refresh_year())
        bar.addWidget(self.year_view_seg)
        bar.addStretch(1)
        lay.addLayout(bar)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.y_billed = _StatCard("연간 청구액")
        self.y_paid = _StatCard("연간 입금액", theme.SUCCESS)
        self.y_unpaid = _StatCard("연간 미수 총액", theme.DANGER)
        for c in (self.y_billed, self.y_paid, self.y_unpaid):
            stats.addWidget(c, 1)
        lay.addLayout(stats)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.y_title = label("거래처별 월 미수", "cardTitle")
        head.addWidget(self.y_title)
        self.y_count = label("", "count")
        head.addWidget(self.y_count)
        head.addSpacing(10)
        self.inv_filter = Segment(["전체", "미발급 있는 곳"], "전체")
        self.inv_filter.changed.connect(lambda _v: self._refresh_year())
        head.addWidget(self.inv_filter)
        head.addStretch(1)
        self.y_hint = label("월 칸을 더블클릭하면 그 달 화면으로 이동합니다", "muted")
        head.addWidget(self.y_hint)
        card.body.addLayout(head)
        self.year_stack = QStackedWidget()
        self.ytable = self._year_table(["상호명"] + [f"{m}월" for m in range(1, 13)] + ["연간 미수"])
        self.itable = self._year_table(["상호명"] + [f"{m}월" for m in range(1, 13)]
                                       + ["청구액", "발급액", "미발급액"])
        self.year_stack.addWidget(self.ytable)
        self.year_stack.addWidget(self.itable)
        card.body.addWidget(self.year_stack, 1)
        lay.addWidget(card, 1)
        return w

    def _year_table(self, cols: list[str]) -> QTableWidget:
        t = _table(cols)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = t.horizontalHeader()
        # 상호명은 내용 폭(최대 200px)만, 월 칸이 남는 폭을 나눠 씀
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for c in range(1, 13):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        t.cellDoubleClicked.connect(self._year_cell_open)
        return t

    @staticmethod
    def _fit_name_column(t: QTableWidget) -> None:
        t.resizeColumnToContents(0)
        t.setColumnWidth(0, min(max(t.columnWidth(0), 110), 200))

    # ================= 새로 고침 =================
    def on_activated(self) -> None:
        self.refresh()

    @property
    def group(self) -> str:
        return self.group_cb.currentText() or "기장"

    def subpages(self) -> list[str]:
        return list(R.GROUP_NAMES)

    def current_subpage(self) -> str:
        return self.group

    def set_subpage(self, name: str) -> None:
        if name in R.GROUP_NAMES and name != self.group:
            self.group_cb.setCurrentText(name)      # → _set_group 에서 새로 고침

    def _edit_cols(self) -> set:
        """표에서 바로 입력하는 칸 (기장 외 페이지는 수수료도 바로 입력)."""
        return EDITABLE_COLS if self.group == "기장" else EDITABLE_COLS | {C_FEE}

    def refresh(self) -> None:
        g = self.group
        what = "기장료" if g == "기장" else "수수료"
        self.table.horizontalHeaderItem(C_FEE).setText(fee_label(g))
        for act in self._fee_actions:
            act.setText(f"체크한 거래처 {what} 세금계산서 발급")
        self.empty.setText(GROUP_EMPTY[g])
        if self.mode_seg.value() == "연간":
            self.desc.setText(f"[{g}] 그 해 1~12월 청구 기록을 기준으로 거래처별·월별 미수와 세금계산서 발급을 보여줍니다.")
            self.stack.setCurrentIndex(1)
            self._refresh_year()
            return
        self.desc.setText(GROUP_DESC[g])
        self.stack.setCurrentIndex(0)
        y, m = int(self.month[:4]), int(self.month[5:7])
        self.month_lb.setText(f"{y}년 {m}월")
        self.rows = R.build_month(self.ctx.db, self.month, g)
        s = R.summarize(self.rows)
        self.st_billed.value.setText(f"{s.billed:,}원")
        self.st_billed.sub.setText(f"{sum(1 for r in self.rows if r.record.total)}곳 · {what}+조정료")
        self.st_paid.value.setText(f"{s.paid:,}원")
        self.st_paid.sub.setText(f"입금률 {round(s.paid * 100 / s.billed) if s.billed else 0}%")
        self.st_unpaid.value.setText(f"{s.unpaid:,}원")
        self.st_unpaid.sub.setText(f"누적 미수 {s.cumulative_unpaid:,}원")
        self.st_inv.value.setText(f"{s.not_issued}건")
        self.st_inv.sub.setText(f"{what}·조정료 각각")
        self.create_btn.setText(f" 이 달 청구 만들기 ({s.not_created}곳)")
        self.create_btn.setVisible(s.not_created > 0)
        self._fill()

    def _visible_rows(self) -> list[R.Row]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if mode == "미수" and r.cumulative_unpaid <= 0:
                continue
            if mode == "세금계산서 미발급" and not R.not_issued_count(r.record):
                continue
            if q and q not in "".join(r.client.name.split()).casefold() and q not in r.client.rep_name.casefold():
                continue
            out.append(r)
        return out

    def _inv_combo(self, row: R.Row, adjust: bool) -> QComboBox:
        rec = row.record
        amount = rec.adjust_amount if adjust else rec.fee
        issued = rec.adjust_invoice_issued if adjust else rec.invoice_issued
        when = rec.adjust_invoice_date if adjust else rec.invoice_date
        cb = CenterCombo([NOT_ISSUED, ISSUED])
        cb.setCurrentIndex(1 if issued else 0)
        cb.setEnabled(bool(amount))
        color = theme.SUCCESS if issued else theme.WARN
        cb.set_text_color(color if amount else theme.TEXT_MUTED)
        # 표 칸: 화살표를 숨기고 칸 전체의 가운데에 글자 (누르면 목록이 열림)
        cb.setStyleSheet("QComboBox { padding: 1px 4px; min-height: 0px; }"
                         "QComboBox::drop-down { width: 0px; border: none; }"
                         "QComboBox::down-arrow { image: none; width: 0px; height: 0px; }")
        cb.setToolTip(cb.toolTip() + ("  (기장료)" if not adjust else "  (조정료)"))
        cb.setToolTip((f"발급일 {when}" if issued and when else "발급/미발급 선택") if amount else "금액이 없습니다")
        cb.currentIndexChanged.connect(lambda i, cid=row.client.id, a=adjust: self._set_invoice(cid, a, i == 1))
        return cb

    def _fill(self) -> None:
        rows = self._visible_rows()
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        edit_cols = self._edit_cols()
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        for i, row in enumerate(rows):
            rec = row.record
            vals = {
                C_NAME: row.client.name, C_REP: row.client.rep_name,
                C_FEE: rec.fee, C_ADJ: rec.adjust_amount, C_FEE_PAID: rec.paid_amount,
                C_ADJ_PAID: rec.adjust_paid_amount, C_ADJ_PAIDDATE: _short_date(rec.adjust_paid_date),
                C_UNPAID: rec.unpaid, C_CUM: row.cumulative_unpaid,
                C_FEE_INV: "", C_ADJ_INV: "", C_FEE_PAIDDATE: _short_date(rec.paid_date), C_MEMO: rec.memo,
                C_CHECK: "",
            }
            for col in range(len(COLS)):
                v = vals[col]
                if col == C_CHECK:
                    ck = QTableWidgetItem()
                    ck.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                    ck.setCheckState(Qt.CheckState.Checked if row.client.id in self._checked
                                     else Qt.CheckState.Unchecked)
                    t.setItem(i, col, ck)
                    continue
                if col in MONEY_COLS:
                    it = _Num(_money(v))
                    it.setData(Qt.ItemDataRole.UserRole, v)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                else:
                    it = QTableWidgetItem(str(v))
                flags = it.flags() & ~Qt.ItemFlag.ItemIsEditable
                if col in edit_cols:
                    flags |= Qt.ItemFlag.ItemIsEditable
                it.setFlags(flags)
                it.setFont(bold if col == C_NAME or (col in (C_UNPAID, C_CUM) and v) else base)
                if col == C_NAME:
                    it.setData(Qt.ItemDataRole.UserRole, row.client.id)
                    it.setToolTip(row.client.name + ("" if row.saved else "\n(청구 전)"))
                if col in (C_UNPAID, C_CUM) and v:
                    it.setForeground(QColor(theme.DANGER))
                elif not row.saved and col not in edit_cols:
                    it.setForeground(muted)
                if col in edit_cols:
                    it.setToolTip("더블클릭해 입력")
                t.setItem(i, col, it)
            t.setCellWidget(i, C_FEE_INV, self._inv_combo(row, adjust=False))
            t.setCellWidget(i, C_ADJ_INV, self._inv_combo(row, adjust=True))
        t.verticalHeader().setDefaultSectionSize(max(38, t.fontMetrics().height() + 20))
        self._filling = False
        self.count_lb.setText(f"{len(rows)}곳")
        self._update_tools_label()
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))

    def _refresh_year(self) -> None:
        self.year_lb.setText(f"{self.year}년")
        inv = self.year_view_seg.value() == "세금계산서 대조"
        self.inv_filter.setVisible(inv)
        if inv:
            self._refresh_year_invoices()
            return
        self.year_stack.setCurrentIndex(0)
        self.y_title.setText("거래처별 월 미수")
        self.y_hint.setText("월 칸을 더블클릭하면 그 달 화면으로 이동합니다")
        self.y_billed.title_lb.setText("연간 청구액")
        self.y_paid.title_lb.setText("연간 입금액")
        self.y_unpaid.title_lb.setText("연간 미수 총액")
        yrows, s = R.build_year(self.ctx.db, self.year, self.group)
        self.y_billed.value.setText(f"{s.billed:,}원")
        self.y_billed.sub.setText(f"{len(yrows)}곳")
        self.y_paid.value.setText(f"{s.paid:,}원")
        self.y_paid.sub.setText(f"입금률 {round(s.paid * 100 / s.billed) if s.billed else 0}%")
        self.y_unpaid.value.setText(f"{s.unpaid:,}원")
        self.y_unpaid.sub.setText(f"미수 거래처 {s.unpaid_clients}곳")
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        red = QColor(theme.DANGER)
        t = self.ytable
        t.setRowCount(len(yrows) + 1)
        for i, yr in enumerate(yrows):
            name = QTableWidgetItem(yr.client.name)
            name.setFont(bold)
            name.setData(Qt.ItemDataRole.UserRole, yr.client.id)
            t.setItem(i, 0, name)
            for m in range(12):
                v = yr.monthly_unpaid[m]
                it = QTableWidgetItem("" if v is None else (_money(v) if v else "0"))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it.setFont(base)
                if v:
                    it.setForeground(red)
                elif v == 0:
                    it.setForeground(QColor(theme.TEXT_MUTED))
                t.setItem(i, m + 1, it)
            tot = QTableWidgetItem(_money(yr.unpaid))
            tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tot.setFont(bold)
            if yr.unpaid:
                tot.setForeground(red)
            t.setItem(i, 13, tot)
        last = len(yrows)
        head = QTableWidgetItem("합계")
        head.setFont(bold)
        t.setItem(last, 0, head)
        for m in range(12):
            it = QTableWidgetItem(_money(s.monthly_unpaid[m]))
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it.setFont(bold)
            t.setItem(last, m + 1, it)
        tot = QTableWidgetItem(_money(s.unpaid))
        tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tot.setFont(bold)
        tot.setForeground(red)
        t.setItem(last, 13, tot)
        for c in range(14):
            t.item(last, c).setBackground(QColor(theme.BG if theme.BG != "#FFFFFF" else theme.HOVER))
        t.verticalHeader().setDefaultSectionSize(max(34, t.fontMetrics().height() + 16))
        self._fit_name_column(t)
        self.y_count.setText(f"{len(yrows)}곳")

    def _refresh_year_invoices(self) -> None:
        """연간 세금계산서 대조: 월 칸은 발급 상태(발급/일부/미발급)만 간단히, 금액은 끝 칸과 툴팁으로."""
        self.year_stack.setCurrentIndex(1)
        self.y_title.setText("거래처별 세금계산서 발급")
        self.y_hint.setText("발급 · 일부 · 미발급  |  칸에 마우스를 올리면 금액, 더블클릭하면 그 달로 이동")
        rows, s = R.build_year_invoices(self.ctx.db, self.year, self.group)
        self.y_billed.title_lb.setText("연간 청구액")
        self.y_billed.value.setText(f"{s.billed:,}원")
        self.y_billed.sub.setText(f"{len(rows)}곳")
        self.y_paid.title_lb.setText("세금계산서 발급액")
        self.y_paid.value.setText(f"{s.issued:,}원")
        self.y_paid.sub.setText(f"발급률 {round(s.issued * 100 / s.billed) if s.billed else 0}%")
        self.y_unpaid.title_lb.setText("미발급액")
        self.y_unpaid.value.setText(f"{s.unissued:,}원")
        self.y_unpaid.sub.setText(f"미발급 {s.unissued_count}건")
        if self.inv_filter.value() == "미발급 있는 곳":
            rows = [r for r in rows if r.unissued]
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        ok_c, warn_c, bad_c = QColor(theme.SUCCESS), QColor(theme.WARN), QColor(theme.DANGER)
        muted = QColor(theme.TEXT_MUTED)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        center = Qt.AlignmentFlag.AlignCenter
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        def cell(text, font=base, color=None, align=right, tip=""):
            it = QTableWidgetItem(text)
            it.setFont(font)
            it.setTextAlignment(align)
            if color is not None:
                it.setForeground(color)
            if tip:
                it.setToolTip(tip)
            return it

        t = self.itable
        t.setRowCount(0)
        t.setRowCount(len(rows) + 1)
        for i, yr in enumerate(rows):
            name = cell(yr.client.name, bold, align=left)
            name.setData(Qt.ItemDataRole.UserRole, yr.client.id)
            t.setItem(i, 0, name)
            for m in range(12):
                c = yr.months[m]
                if c is None:
                    t.setItem(i, m + 1, cell("", align=center))
                    continue
                tip = f"{m + 1}월 청구 {c.billed:,}원\n세금계산서 발급 {c.issued:,}원"
                if not c.unissued:
                    t.setItem(i, m + 1, cell("발급", color=ok_c, align=center, tip=tip))
                elif c.issued:
                    t.setItem(i, m + 1, cell("일부", bold, warn_c, center, tip + f"\n미발급 {c.unissued:,}원"))
                else:
                    t.setItem(i, m + 1, cell("미발급", bold, bad_c, center, tip + f"\n미발급 {c.unissued:,}원"))
            t.setItem(i, 13, cell(_money(yr.billed)))
            t.setItem(i, 14, cell(_money(yr.issued), color=muted if not yr.issued else None))
            t.setItem(i, 15, cell(_money(yr.unissued) if yr.unissued else "-", bold if yr.unissued else base,
                                  bad_c if yr.unissued else muted))
        last = len(rows)
        t.setItem(last, 0, cell("미발급 합계", bold, align=left))
        for m in range(12):
            b, x = s.monthly_billed[m], s.monthly_unissued(m)
            text = "" if not b else (_money(x) if x else "-")
            t.setItem(last, m + 1, cell(text, bold if x else base, bad_c if x else muted, center,
                                        f"{m + 1}월 청구 {b:,}원 / 발급 {s.monthly_issued[m]:,}원" if b else ""))
        t.setItem(last, 13, cell(_money(s.billed), bold))
        t.setItem(last, 14, cell(_money(s.issued), bold))
        t.setItem(last, 15, cell(_money(s.unissued) if s.unissued else "-", bold, bad_c if s.unissued else muted))
        for c in range(t.columnCount()):
            t.item(last, c).setBackground(QColor(theme.BG if theme.BG != "#FFFFFF" else theme.HOVER))
        t.verticalHeader().setDefaultSectionSize(max(34, t.fontMetrics().height() + 16))
        self._fit_name_column(t)
        hh = t.horizontalHeader()
        for c in (13, 14, 15):
            t.resizeColumnToContents(c)
            t.setColumnWidth(c, max(t.columnWidth(c), 96))
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self.y_count.setText(f"{len(rows)}곳")

    # ================= 동작 =================
    def _set_mode(self, _text: str) -> None:
        self.refresh()

    # ---------- 보고용 엑셀 ----------
    _last_dir = ""

    def export_excel(self, path: Optional[str] = None, ask_open: bool = True) -> Optional[str]:
        """월별 화면이면 그 달, 연간 화면이면 그 해(연간 미수 + 세금계산서 대조)를 엑셀로 저장."""
        g = self.group
        yearly = self.mode_seg.value() == "연간"
        name = X.default_filename(g, year=self.year) if yearly else X.default_filename(g, month=self.month)
        if path is None:
            start = ReceivablesPage._last_dir or QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation) or os.path.expanduser("~")
            path, _ = QFileDialog.getSaveFileName(self, "미수관리 엑셀로 저장", os.path.join(start, name),
                                                  "Excel 파일 (*.xlsx)")
            if not path:
                return None
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            if yearly:
                n = X.export_year(path, self.ctx.db, self.year, g)
            else:
                view = self.view_seg.value()
                if self.search.text().strip():
                    view += f" · 검색 ‘{self.search.text().strip()}’"
                n = X.export_month(path, self._visible_rows(), self.month, g, view)
        except PermissionError:
            QMessageBox.warning(self, "미수관리", "파일을 저장할 수 없습니다.\n"
                                "같은 이름의 파일이 엑셀에서 열려 있으면 닫고 다시 저장하세요.")
            return None
        except OSError as e:
            QMessageBox.warning(self, "미수관리", f"파일을 저장할 수 없습니다.\n{e}")
            return None
        ReceivablesPage._last_dir = os.path.dirname(path)
        self.ctx.notify.emit(f"엑셀로 저장했습니다: {os.path.basename(path)} ({n}곳)")
        if ask_open and QMessageBox.question(
                self, "미수관리", f"엑셀로 저장했습니다. ({n}곳)\n{path}\n\n지금 파일을 열까요?"
        ) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def _set_group(self, _i: int) -> None:
        self._checked.clear()
        self.search.clear()
        self.refresh()
        self.subpage_changed.emit(self.group)

    def _shift_month(self, step: int) -> None:
        self._set_month(R.shift_month(self.month, step))

    def _set_month(self, month: str) -> None:
        self.month = month
        self._checked.clear()
        self.refresh()

    def _set_year(self, year: int) -> None:
        self.year = year
        self.refresh()

    def _year_cell_open(self, row: int, col: int) -> None:
        if 1 <= col <= 12:
            self.month = f"{self.year:04d}-{col:02d}"
            self.mode_seg.set_value("월별")
            self.refresh()

    def _create_month(self) -> None:
        n = R.create_month(self.ctx.db, self.month, self.group)
        self.ctx.notify.emit(f"{self.month_lb.text()} 청구 {n}건을 만들었습니다.")
        self.refresh()

    def _row_at(self, table_row: int) -> Optional[R.Row]:
        it = self.table.item(table_row, C_NAME)
        return R.find_row(self.rows, int(it.data(Qt.ItemDataRole.UserRole))) if it else None

    def _save_later(self, rec: Receivable) -> None:
        """표 편집 중 신호 안에서 표를 다시 그리지 않도록 저장 후 다음 순간에 새로 고침."""
        self.ctx.db.save_receivable(rec)
        QTimer.singleShot(0, self.refresh)

    def _set_invoice(self, client_id: int, adjust: bool, issued: bool) -> None:
        if self._filling:
            return
        row = R.find_row(self.rows, client_id)
        if row is None:
            return
        rec = row.record
        stamp = date.today().isoformat() if issued else ""
        if adjust:
            rec.adjust_invoice_issued, rec.adjust_invoice_date = issued, stamp
        else:
            rec.invoice_issued, rec.invoice_date = issued, stamp
        self._save_later(rec)

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling:
            return
        if it.column() == C_CHECK:
            row = self._row_at(it.row())
            if row is not None:
                if it.checkState() == Qt.CheckState.Checked:
                    self._checked.add(row.client.id)
                else:
                    self._checked.discard(row.client.id)
                self._update_tools_label()
            return
        if it.column() not in self._edit_cols():
            return
        row = self._row_at(it.row())
        if row is None:
            return
        rec, col, text = row.record, it.column(), it.text()
        today = date.today().isoformat()
        if col in (C_FEE, C_ADJ, C_FEE_PAID, C_ADJ_PAID):
            v, err = parse_fee("" if text.strip() == "-" else text)
            if err:
                QMessageBox.warning(self, "미수관리", "금액은 숫자로 입력하세요. (예: 150,000)")
                QTimer.singleShot(0, self.refresh)
                return
            v = v or 0
            if col == C_FEE:                   # 수수료 (기장 외 페이지)
                rec.supply, rec.vat = v, 0
                if not v:
                    rec.invoice_issued, rec.invoice_date = False, ""
            elif col == C_ADJ:
                rec.adjust_amount = v
                if not v:
                    rec.adjust_invoice_issued, rec.adjust_invoice_date = False, ""
            elif col == C_FEE_PAID:            # 기장료(수수료) 입금액 (입금일이 비어 있으면 오늘)
                rec.paid_amount = v
                rec.paid_date = (rec.paid_date or today) if v else ""
            else:                              # 조정료 입금액
                rec.adjust_paid_amount = v
                rec.adjust_paid_date = (rec.adjust_paid_date or today) if v else ""
        elif col in (C_FEE_PAIDDATE, C_ADJ_PAIDDATE):
            d, err = parse_date_input(text, int(rec.month[:4]))
            if err:
                QMessageBox.warning(self, "미수관리", err)
                QTimer.singleShot(0, self.refresh)
                return
            if col == C_FEE_PAIDDATE:
                rec.paid_date = d
            else:
                rec.adjust_paid_date = d
        elif col == C_MEMO:
            rec.memo = text
        self._save_later(rec)

    def _on_double_click(self, table_row: int, col: int) -> None:
        if col in self._edit_cols() or col in (C_FEE_INV, C_ADJ_INV, C_CHECK):
            return
        self._open_row(table_row)

    # ---------- 도구: 체크한 거래처 일괄 처리 ----------
    def _update_tools_label(self) -> None:
        n = len(self._checked & {r.client.id for r in self.rows})
        self.tools_btn.setText(f"도구모음 ({n}곳 체크) " if n else "도구모음 ")

    def _checked_rows(self) -> list:
        rows = [r for r in self.rows if r.client.id in self._checked]
        if not rows:
            QMessageBox.information(self, "미수관리", "먼저 목록 맨 앞 체크박스로 거래처를 체크하세요.")
        return rows

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "미수관리", text) == QMessageBox.StandardButton.Yes

    def _check_all(self, on: bool) -> None:
        ids = {r.client.id for r in self._visible_rows()}
        self._checked = (self._checked | ids) if on else (self._checked - ids)
        self._fill()
        self._update_tools_label()

    def _bulk_issue(self, adjust: bool, confirm: bool = True) -> int:
        """체크한 거래처의 기장료(또는 조정료) 세금계산서를 발급으로. 처리 건수."""
        rows = self._checked_rows()
        if not rows:
            return 0
        what = "조정료" if adjust else ("기장료" if self.group == "기장" else "수수료")
        targets = [r for r in rows if (r.record.adjust_amount if adjust else r.record.fee)
                   and not (r.record.adjust_invoice_issued if adjust else r.record.invoice_issued)]
        if not targets:
            QMessageBox.information(self, "미수관리", f"체크한 거래처 중 {what} 세금계산서를 발급할 곳이 없습니다.\n"
                                                    f"(이미 발급했거나 {what} 금액이 없음)")
            return 0
        if confirm and not self._confirm(f"체크한 {len(targets)}곳의 {what} 세금계산서를 ‘발급’으로 바꿀까요?\n"
                                         f"발급일은 오늘로 기록됩니다."):
            return 0
        today = date.today().isoformat()
        for r in targets:
            if adjust:
                r.record.adjust_invoice_issued, r.record.adjust_invoice_date = True, today
            else:
                r.record.invoice_issued, r.record.invoice_date = True, today
            self.ctx.db.save_receivable(r.record)
        self.ctx.notify.emit(f"{what} 세금계산서 {len(targets)}건을 발급으로 바꿨습니다.")
        self.refresh()
        return len(targets)

    def _bulk_pay_full(self, confirm: bool = True) -> int:
        rows = self._checked_rows()
        if not rows:
            return 0
        targets = [r for r in rows if r.record.unpaid > 0]
        if not targets:
            QMessageBox.information(self, "미수관리", "체크한 거래처는 이 달 미수가 없습니다.")
            return 0
        total = sum(r.record.unpaid for r in targets)
        if confirm and not self._confirm(f"체크한 {len(targets)}곳을 전액 입금 처리할까요? (합계 {total:,}원)\n"
                                         "입금일은 오늘로 기록됩니다."):
            return 0
        today = date.today().isoformat()
        for r in targets:
            rec = r.record
            if rec.fee_unpaid:
                rec.paid_amount, rec.paid_date = rec.fee, today
            if rec.adjust_unpaid:
                rec.adjust_paid_amount, rec.adjust_paid_date = rec.adjust_amount, today
            self.ctx.db.save_receivable(r.record)
        self.ctx.notify.emit(f"{len(targets)}곳 전액 입금 처리했습니다.")
        self.refresh()
        return len(targets)

    def _open_row(self, table_row: int) -> None:
        row = self._row_at(table_row)
        if row is None:
            return
        dlg = ReceivableDialog(row, self, fee_name="기장료" if self.group == "기장" else "수수료")
        if dlg.exec():
            if dlg.deleted:
                self.ctx.db.delete_receivable(row.client.id, self.month)
            else:
                self.ctx.db.save_receivable(dlg.rec)
            self.refresh()


class ReceivableDialog(QDialog):
    """한 거래처의 그 달 청구 상세: 기장료·조정료와 각 세금계산서, 입금."""

    def __init__(self, row: R.Row, parent=None, fee_name: str = "기장료"):
        super().__init__(parent)
        self.row = row
        self.deleted = False
        r = row.record
        self.rec = Receivable(**{k: getattr(r, k) for k in Receivable.__dataclass_fields__})
        self.setWindowTitle("미수관리")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addWidget(label(row.client.name, "cardTitle"))
        lay.addWidget(label(f"{r.month[:4]}년 {int(r.month[5:7])}월 청구"
                            + ("" if row.saved else "  (아직 청구 전 · 저장하면 청구가 만들어집니다)"), "sub"))
        form = QFormLayout()
        form.setSpacing(10)
        self.fee = self._money_edit(r.fee)
        self.fee_inv, self.fee_inv_date, fee_row = self._inv_row(r.invoice_issued, r.invoice_date)
        self.adj = self._money_edit(r.adjust_amount)
        self.adj_inv, self.adj_inv_date, adj_row = self._inv_row(r.adjust_invoice_issued, r.adjust_invoice_date)
        self.paid, fee_paid_row = self._paid_row(r.paid_amount, lambda: self._fill_full(adjust=False))
        self.paid_date = self._date_edit(r.paid_date)
        self.adj_paid, adj_paid_row = self._paid_row(r.adjust_paid_amount, lambda: self._fill_full(adjust=True))
        self.adj_paid_date = self._date_edit(r.adjust_paid_date)
        self.memo = QPlainTextEdit(r.memo)
        self.memo.setFixedHeight(70)
        form.addRow(label(fee_name, "sectionTitle"))
        form.addRow("월 기장료(원)" if fee_name == "기장료" else "수수료(원)", self.fee)
        form.addRow("세금계산서", fee_row)
        form.addRow("입금일", self.paid_date)
        form.addRow("입금액(원)", fee_paid_row)
        form.addRow(label("조정료", "sectionTitle"))
        form.addRow("조정료(원)", self.adj)
        form.addRow("세금계산서", adj_row)
        form.addRow("입금일", self.adj_paid_date)
        form.addRow("입금액(원)", adj_paid_row)
        form.addRow("메모", self.memo)
        lay.addLayout(form)
        btns = QHBoxLayout()
        dele = QPushButton("이 달 청구 삭제")
        dele.setProperty("danger", True)
        dele.setVisible(row.saved)
        dele.clicked.connect(self._delete)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장")
        save.setProperty("primary", True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        btns.addWidget(dele)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)

    @staticmethod
    def _money_edit(v: int) -> QLineEdit:
        e = QLineEdit(format_fee(v))
        e.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        e.setPlaceholderText("0")
        return e

    def _paid_row(self, amount: int, on_full):
        e = self._money_edit(amount)
        full = QPushButton("전액")
        full.clicked.connect(on_full)
        row = QHBoxLayout()
        row.addWidget(e, 1)
        row.addWidget(full)
        return e, row

    @staticmethod
    def _date_edit(s: str) -> QDateEdit:
        de = QDateEdit(to_qdate(parse_iso(s) or date.today()))
        de.setCalendarPopup(True)
        de.setDisplayFormat("yyyy-MM-dd (ddd)")
        return de

    def _inv_row(self, issued: bool, when: str):
        cb = CenterCombo([NOT_ISSUED, ISSUED])
        cb.setMinimumWidth(90)
        cb.setCurrentIndex(1 if issued else 0)
        de = self._date_edit(when)
        de.setEnabled(issued)
        cb.currentIndexChanged.connect(lambda i: de.setEnabled(i == 1))
        row = QHBoxLayout()
        row.addWidget(cb)
        row.addWidget(label("발급일", "muted"))
        row.addWidget(de, 1)
        return cb, de, row

    @staticmethod
    def _num(w: QLineEdit) -> Optional[int]:
        v, err = parse_fee(w.text())
        return None if err else (v or 0)

    def _fill_full(self, adjust: bool = False) -> None:
        if adjust:
            self.adj_paid.setText(format_fee(self._num(self.adj) or 0))
            self.adj_paid_date.setDate(QDate.currentDate())
        else:
            self.paid.setText(format_fee(self._num(self.fee) or 0))
            self.paid_date.setDate(QDate.currentDate())

    def _save(self) -> None:
        fee, adj = self._num(self.fee), self._num(self.adj)
        paid, adj_paid = self._num(self.paid), self._num(self.adj_paid)
        if None in (fee, adj, paid, adj_paid):
            QMessageBox.warning(self, "미수관리", "금액은 숫자로 입력하세요. (예: 150,000)")
            return
        r = self.rec
        r.supply, r.vat, r.adjust_amount, r.paid_amount, r.adjust_paid_amount = fee, 0, adj, paid, adj_paid
        r.invoice_issued = self.fee_inv.currentIndex() == 1
        r.invoice_date = from_qdate(self.fee_inv_date.date()).isoformat() if r.invoice_issued else ""
        r.adjust_invoice_issued = self.adj_inv.currentIndex() == 1
        r.adjust_invoice_date = from_qdate(self.adj_inv_date.date()).isoformat() if r.adjust_invoice_issued else ""
        r.paid_date = from_qdate(self.paid_date.date()).isoformat() if paid else ""
        r.adjust_paid_date = from_qdate(self.adj_paid_date.date()).isoformat() if adj_paid else ""
        r.memo = self.memo.toPlainText()
        self.accept()

    def _delete(self) -> None:
        if QMessageBox.question(self, "청구 삭제", "이 달 청구 기록(조정료·세금계산서·입금 내용 포함)을 삭제할까요?"
                                ) == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.accept()
