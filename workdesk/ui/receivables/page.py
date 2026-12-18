"""미수 관리 탭: 거래처 기장료(=총 청구액) 기준 월별 청구 · 조정료 · 세금계산서 · 입금 · 미수, 연간 미수 총액.

거래처 상태별 하위 페이지(기장 / 신고대리 / 폐업·이관)를 제목 옆 선택 상자로 고른다.
"""
from __future__ import annotations

import os
import re
from datetime import date
from typing import Optional

from PySide6.QtCore import QDate, QEvent, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDateEdit, QDialog, QFileDialog, QFormLayout,
                               QCompleter, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QMenu, QPushButton, QStackedWidget, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton,
                               QVBoxLayout, QWidget)

from ...core import receivables as R
from ...core import receivables_excel as X
from ...core.models import AgencyFee, Receivable
from ...core.validators import format_fee, parse_fee
from .. import icons, theme
from ..home.page import _flat_icon_button
from ..widgets import AppContext, BasePage, Card, CenterCheckDelegate, CenterCombo, Segment, from_qdate, label, parse_iso, to_qdate

ISSUED, NOT_ISSUED = "발급", "미발급"

# ---- 월별 표 열 ----
COLS = ["", "상호명", "대표자", "월 기장료", "세금계산서", "입금일", "입금액",
        "조정료", "세금계산서", "입금일", "입금액", "당월 미수", "누적 미수", "메모"]
(C_CHECK, C_NAME, C_REP, C_FEE, C_FEE_INV, C_FEE_PAIDDATE, C_FEE_PAID,
 C_ADJ, C_ADJ_INV, C_ADJ_PAIDDATE, C_ADJ_PAID, C_UNPAID, C_CUM, C_MEMO) = range(14)
MONEY_COLS = {C_FEE, C_FEE_PAID, C_ADJ, C_ADJ_PAID, C_UNPAID, C_CUM}
# 표에서 바로 입력하는 칸
EDITABLE_COLS = {C_FEE_PAIDDATE, C_FEE_PAID, C_ADJ, C_ADJ_PAIDDATE, C_ADJ_PAID, C_MEMO}

# ---- 신고대리 표 열 (직접 추가한 미수 내역) ----
ACOLS = ["", "상호명", "대표자", "수수료", "세금계산서", "입금일", "입금액", "미수", "메모"]
A_CHECK, A_NAME, A_REP, A_FEE, A_INV, A_PAIDDATE, A_PAID, A_UNPAID, A_MEMO = range(9)
A_MONEY = {A_FEE, A_PAID, A_UNPAID}
A_EDITABLE = {A_FEE, A_PAIDDATE, A_PAID, A_MEMO}

# 하위 페이지별 문구
GROUP_DESC = {
    "기장": "상태가 ‘기장’인 거래처의 기장료를 그 달 총 청구액으로 보고, 조정료·세금계산서·입금·미수를 관리합니다.",
    "신고대리": "신고대리 미수 내역을 직접 추가해 관리합니다. ‘미수 내역 추가’로 상호명·대표자·수수료·세금계산서·"
               "입금일·입금액·메모를 적습니다.",
    "폐업/이관": "상태가 ‘폐업’ 또는 ‘이관’인 거래처 중 청구 기록이나 남은 미수가 있는 곳을 보여줍니다.",
}
GROUP_EMPTY = {
    "기장": "이 달 미수 관리 대상이 없습니다. 거래처의 상태를 ‘기장’으로 하고 기장료를 입력하면 여기에 나타납니다.",
    "신고대리": "이 달 신고대리 미수 내역이 없습니다. 오른쪽 위 ‘미수 내역 추가’로 추가하세요.",
    "폐업/이관": "폐업·이관 거래처 중 이 달 청구 기록이나 남은 미수가 있는 곳이 없습니다.",
}


def fee_label(group: str) -> str:
    """기장료 칸 이름: 기장 페이지는 ‘월 기장료’, 나머지는 ‘수수료’."""
    return "월 기장료" if group == "기장" else "수수료"


class _DashClearDelegate(QStyledItemDelegate):
    """금액 칸을 고치려고 열면 빈 칸 표시 '-' 는 바로 지워서, 지우지 않고 바로 숫자를 칠 수 있게."""

    def setEditorData(self, editor, index):
        super().setEditorData(editor, index)
        if isinstance(editor, QLineEdit) and editor.text().strip() in ("-", "0"):
            editor.clear()


def _money(v: int) -> str:
    return format_fee(v) if v else "-"


def _short_date(s: str) -> str:
    """표에 보이는 날짜: 12/31 형식 (월/일 두 자리)."""
    d = parse_iso(s)
    return f"{d.month:02d}/{d.day:02d}" if d else ""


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
        return None, "날짜는 12/31 또는 2026-12-31 처럼 입력하세요."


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
        self.cmp = label("", "muted")              # 전월 대비
        self.cmp.hide()
        self.body.addWidget(self.cmp)

    def set_cmp(self, cur: int, prev: int, unit: str = "원", up_good: bool = True) -> None:
        """전월 대비 표시. 늘어난 게 좋은 값(청구 · 입금)은 ▲ 초록, 나쁜 값(미수 · 미발급)은 ▲ 빨강."""
        self.cmp.setText(R.diff_text(cur, prev, unit))
        d = cur - prev
        color = theme.TEXT_SUB if d == 0 else (theme.SUCCESS if (d > 0) == up_good else theme.DANGER)
        self.cmp.setStyleSheet(f"color: {color};")
        self.cmp.setToolTip(f"전월 {prev:,}{unit}")
        self.cmp.show()

    def clear_cmp(self) -> None:
        self.cmp.hide()

    def changeEvent(self, e):
        """화면 설정에서 글꼴을 바꾸면 큰 숫자도 새 글꼴로 (섞여 보이지 않게)."""
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange:
            self.value.setFont(theme.sized(QApplication.font(), 6, bold=True))


def apply_table_font(t: QTableWidget) -> None:
    """화면 설정에서 고른 글꼴·크기를 표 내용과 표 제목(머리글)에도 (신고 관리 표와 같게)."""
    base = QApplication.font()
    if t.font() != base:
        t.setFont(base)
    head = theme.sized(base, 0, bold=True)
    if t.horizontalHeader().font() != head:
        t.horizontalHeader().setFont(head)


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
    apply_table_font(t)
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
        self.arows: list[R.AgencyRow] = []  # 신고대리 페이지 줄
        self.asummary = R.AgencySummary()
        self._achecked: set[tuple] = set()  # 체크한 신고대리 줄 key

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("미수 관리", "pageTitle"))
        top.addSpacing(10)
        self.group_cb = CenterCombo(R.GROUP_NAMES)
        # 가장 긴 항목(폐업/이관 등)에 맞춘 너비로 (예전엔 130px로 너무 넓었음)
        _fm = self.group_cb.fontMetrics()
        self.group_cb.setFixedWidth(max(_fm.horizontalAdvance(x) for x in R.GROUP_NAMES) + 28)
        self.group_cb.setToolTip("거래처 상태별 페이지")
        self.group_cb.set_text_color(theme.ON_PRIMARY)
        self.group_cb.currentIndexChanged.connect(self._set_group)
        # 펼침 화살표 아이콘은 이 상자에서 빼고, 왼쪽 탭 바의 '미수 관리' 옆에 둔다 (상자를 누르면 그대로 펼쳐짐)
        self.group_cb.setStyleSheet("QComboBox::drop-down { width: 0px; border: none; }"
                                    "QComboBox::down-arrow { image: none; width: 0px; height: 0px; }")
        self.group_cb.setToolTip("기장 · 신고대리 · 폐업/이관 (눌러서 선택)")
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

    def changeEvent(self, e):
        """화면 설정에서 글꼴을 바꾸면 표 제목까지 새 글꼴로 다시 그린다."""
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange and not getattr(self, "_font_refresh", False):
            self._font_refresh = True
            QTimer.singleShot(0, self._refresh_for_font)

    def _refresh_for_font(self) -> None:
        self._font_refresh = False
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
        self.add_btn = QPushButton(" 미수 내역 추가")
        self.add_btn.setProperty("primary", True)
        self.add_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.add_btn.setToolTip("신고대리 미수 내역(상호명·대표자·수수료·세금계산서·입금·메모)을 이 달에 추가합니다.")
        self.add_btn.clicked.connect(lambda: self._open_agency())
        self.add_btn.setVisible(False)
        bar.addWidget(self.add_btn)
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
        self._tool_actions: dict[str, QAction] = {}
        for text, fn in (("체크한 거래처 일괄 청구", lambda: self._bulk_bill()),
                         ("체크한 거래처 일괄 청구 해제", lambda: self._bulk_unbill()),
                         (None, None),
                         ("체크한 거래처 기장료 세금계산서 발급", lambda: self._bulk_issue(adjust=False)),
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
            self._tool_actions[text] = act
        self._del_action = QAction("체크한 내역 삭제", tools)
        self._del_action.triggered.connect(lambda: self._bulk_delete_agency())
        tools.addSeparator()
        tools.addAction(self._del_action)
        self.tools_btn.setMenu(tools)
        head.addWidget(self.tools_btn)
        card.body.addLayout(head)
        self.hint_lb = label("", "muted")
        card.body.addWidget(self.hint_lb)
        self._hint_bk = ("  조정료·입금액·입금일·메모 칸은 더블클릭해 바로 입력합니다. 세금계산서는 칸의 목록에서 "
                                  "발급/미발급을 고릅니다. 맨 앞 체크박스로 여러 곳을 체크한 뒤 ‘도구모음’에서 한 번에 처리합니다.")

        self.table = _table(COLS)
        self.table.horizontalHeader().setSectionResizeMode(C_MEMO, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(C_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(C_CHECK, 40)
        self._check_delegate = CenterCheckDelegate(self)            # 다른 탭과 같은 둥근 체크 상자
        self.table.setItemDelegateForColumn(C_CHECK, self._check_delegate)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self._dash_clear = _DashClearDelegate(self)
        self.table.setItemDelegate(self._dash_clear)            # 입금액 · 조정료 등 '-' 칸을 열면 바로 비움
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.itemChanged.connect(self._on_item_changed)
        card.body.addWidget(self.table, 1)
        # 신고대리 표
        self.atable = _table(ACOLS)
        ah = self.atable.horizontalHeader()
        ah.setSectionResizeMode(A_MEMO, QHeaderView.ResizeMode.Stretch)
        ah.setSectionResizeMode(A_CHECK, QHeaderView.ResizeMode.Fixed)
        self.atable.setColumnWidth(A_CHECK, 40)
        self.atable.setItemDelegateForColumn(A_CHECK, self._check_delegate)
        self.atable.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                    | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.atable.setItemDelegate(self._dash_clear)
        self.atable.cellDoubleClicked.connect(self._agency_double_click)
        self.atable.itemChanged.connect(self._agency_item_changed)
        self.atable.setVisible(False)
        card.body.addWidget(self.atable, 1)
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
        # 상호명은 내용 폭(최대 240px), 월 칸은 '가장 긴 금액이 다 보이는 폭'과 '남는 폭 ÷ 12' 중 큰 쪽.
        # 창이 좁아 다 안 들어가면 글자를 자르지 않고 표를 옆으로 밀어 봄
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for c in range(1, 13):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        t.setProperty("monthNeed", 60)
        t.viewport().installEventFilter(self)
        t.cellDoubleClicked.connect(self._year_cell_open)
        return t

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            for t in (getattr(self, "ytable", None), getattr(self, "itable", None)):
                if t is not None and obj is t.viewport():
                    self._fit_month_columns(t)
        return super().eventFilter(obj, e)

    @staticmethod
    def _fit_month_columns(t: QTableWidget) -> None:
        need = int(t.property("monthNeed") or 60)
        others = sum(t.columnWidth(c) for c in range(t.columnCount()) if not 1 <= c <= 12)
        avail = (t.viewport().width() - others) // 12
        w = max(need, avail)
        for c in range(1, 13):
            t.setColumnWidth(c, w)

    def _fit_name_column(self, t: QTableWidget) -> None:
        """상호명·합계 칸은 내용 폭, 월 칸은 가장 긴 글자(굵은 합계 포함)가 다 보이게."""
        t.resizeColumnToContents(0)
        t.setColumnWidth(0, min(max(t.columnWidth(0), 110), 240))
        for c in range(13, t.columnCount()):
            t.resizeColumnToContents(c)
        bold = QFontMetrics(theme.sized(QApplication.font(), 0, bold=True))
        need = 0
        for c in range(1, 13):
            head = t.horizontalHeaderItem(c)
            if head is not None:
                need = max(need, bold.horizontalAdvance(head.text()))
            for r in range(t.rowCount()):
                it = t.item(r, c)
                if it is not None and it.text():
                    need = max(need, bold.horizontalAdvance(it.text()))
        t.setProperty("monthNeed", need + 22)
        self._fit_month_columns(t)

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
        agency = g == R.AGENCY_GROUP
        self.add_btn.setVisible(agency)
        self._del_action.setVisible(agency)
        self._tool_actions["체크한 거래처 조정료 세금계산서 발급"].setVisible(not agency)
        for key in ("체크한 거래처 일괄 청구", "체크한 거래처 일괄 청구 해제"):
            self._tool_actions[key].setVisible(not agency)
        if agency:
            self._fee_actions[0].setText("체크한 내역 세금계산서 발급")
            self._tool_actions["체크한 거래처 전액 입금"].setText("체크한 내역 전액 입금")
            self.hint_lb.setText("  수수료·입금일·입금액·메모 칸은 더블클릭해 바로 입력합니다. 상호명·대표자를 고치거나 "
                                 "삭제하려면 상호명을 더블클릭하세요. 세금계산서는 칸의 목록에서 고릅니다.")
            self._refresh_agency()
            return
        self._tool_actions["체크한 거래처 전액 입금"].setText("체크한 거래처 전액 입금")
        self.hint_lb.setText(self._hint_bk)
        self.rows = R.build_month(self.ctx.db, self.month, g)
        s = R.summarize(self.rows)
        ps = R.summarize(R.build_month(self.ctx.db, R.shift_month(self.month, -1), g))    # 전월
        self.st_billed.value.setText(f"{s.billed:,}원")
        self.st_billed.sub.setText(f"이 달 청구한 {s.billed_count}곳 · {what}+조정료")
        self.st_billed.set_cmp(s.billed, ps.billed)
        self.st_paid.set_cmp(s.paid, ps.paid)
        self.st_unpaid.set_cmp(s.unpaid, ps.unpaid, up_good=False)
        self.st_inv.set_cmp(s.not_issued, ps.not_issued, "건", up_good=False)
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
        rec = row.adj_record if adjust else row.record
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
        if adjust and row.adjust_carried:
            cb.setToolTip(cb.toolTip() + f"\n({int(rec.month[5:7])}월에 입력한 조정료)")
        cb.currentIndexChanged.connect(lambda i, cid=row.client.id, a=adjust: self._set_invoice(cid, a, i == 1))
        return cb

    def _fill(self) -> None:
        if self.group == R.AGENCY_GROUP:
            self._fill_agency()
            return
        rows = self._visible_rows()
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        edit_cols = self._edit_cols()
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        carried_c = QColor(theme.TEXT_SUB)
        adj_cols = (C_ADJ, C_ADJ_PAIDDATE, C_ADJ_PAID)
        for i, row in enumerate(rows):
            rec = row.record
            adj = row.adj_record          # 이 달 조정료가 없으면 같은 해 앞선 달에 입력한 조정료를 이어서
            vals = {
                C_NAME: row.client.name, C_REP: row.client.rep_name,
                C_FEE: rec.fee, C_ADJ: adj.adjust_amount, C_FEE_PAID: rec.paid_amount,
                C_ADJ_PAID: adj.adjust_paid_amount, C_ADJ_PAIDDATE: _short_date(adj.adjust_paid_date),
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
                if row.adjust_carried and col in adj_cols:
                    it.setForeground(carried_c)
                    it.setToolTip(f"{int(adj.month[5:7])}월에 입력한 조정료 (12월까지 이어서 표시)\n"
                                  "더블클릭해 고치면 그 달 기록이 바뀝니다")
                t.setItem(i, col, it)
            t.setCellWidget(i, C_FEE_INV, self._inv_combo(row, adjust=False))
            t.setCellWidget(i, C_ADJ_INV, self._inv_combo(row, adjust=True))
        apply_table_font(t)
        t.verticalHeader().setDefaultSectionSize(max(38, t.fontMetrics().height() + 20))
        self._filling = False
        self.count_lb.setText(f"{len(rows)}곳")
        self._update_tools_label()
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))
        self.atable.setVisible(False)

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
        apply_table_font(t)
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
        apply_table_font(t)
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

    # ================= 신고대리 (직접 추가한 미수 내역) =================
    def _refresh_agency(self) -> None:
        self.create_btn.setVisible(False)
        self.rows = []                      # 기장 방식 줄은 이 페이지에서 쓰지 않음
        self.arows, s = R.build_agency_month(self.ctx.db, self.month)
        self.asummary = s
        ps = R.build_agency_month(self.ctx.db, R.shift_month(self.month, -1))[1]     # 전월
        self.st_billed.set_cmp(s.billed, ps.billed)
        self.st_paid.set_cmp(s.paid, ps.paid)
        self.st_unpaid.set_cmp(s.unpaid, ps.unpaid, up_good=False)
        self.st_inv.set_cmp(s.not_issued, ps.not_issued, "건", up_good=False)
        self.st_billed.value.setText(f"{s.billed:,}원")
        self.st_billed.sub.setText(f"{s.rows}건 · 수수료")
        self.st_paid.value.setText(f"{s.paid:,}원")
        self.st_paid.sub.setText(f"입금률 {round(s.paid * 100 / s.billed) if s.billed else 0}%")
        self.st_unpaid.value.setText(f"{s.unpaid:,}원")
        self.st_unpaid.sub.setText(f"누적 미수 {s.cumulative_unpaid:,}원")
        self.st_inv.value.setText(f"{s.not_issued}건")
        self.st_inv.sub.setText("수수료 세금계산서")
        self._fill_agency()

    def _visible_agency_rows(self) -> list[R.AgencyRow]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.arows:
            if mode == "미수" and r.unpaid <= 0 and not (r.legacy and r.legacy.cumulative_unpaid > 0):
                continue
            if mode == "세금계산서 미발급" and not r.not_issued:
                continue
            if q and q not in "".join(r.name.split()).casefold() and q not in r.rep_name.casefold():
                continue
            out.append(r)
        return out

    def _fill_agency(self) -> None:
        rows = self._visible_agency_rows()
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        t = self.atable
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        for i, row in enumerate(rows):
            entry = row.entry is not None
            vals = {A_CHECK: "", A_NAME: row.name, A_REP: row.rep_name, A_FEE: row.fee, A_INV: row.invoice,
                    A_PAIDDATE: _short_date(row.paid_date), A_PAID: row.paid_amount, A_UNPAID: row.unpaid,
                    A_MEMO: row.memo}
            for col in range(len(ACOLS)):
                v = vals[col]
                if col == A_CHECK:
                    ck = QTableWidgetItem()
                    if entry:
                        ck.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                                    | Qt.ItemFlag.ItemIsSelectable)
                        ck.setCheckState(Qt.CheckState.Checked if row.key in self._achecked
                                         else Qt.CheckState.Unchecked)
                    else:
                        ck.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    t.setItem(i, col, ck)
                    continue
                if col in A_MONEY:
                    it = _Num(_money(v))
                    it.setData(Qt.ItemDataRole.UserRole, v)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                else:
                    it = QTableWidgetItem(str(v))
                flags = it.flags() & ~Qt.ItemFlag.ItemIsEditable
                if entry and col in A_EDITABLE:
                    flags |= Qt.ItemFlag.ItemIsEditable
                    it.setToolTip("더블클릭해 입력")
                it.setFlags(flags)
                it.setFont(bold if col == A_NAME or (col == A_UNPAID and v) else base)
                if col == A_NAME:
                    it.setData(Qt.ItemDataRole.UserRole, i)
                    it.setToolTip(row.name + ("\n더블클릭해 수정·삭제" if entry
                                              else "\n(예전 방식 월 청구 기록 · 더블클릭해 수정)"))
                if col == A_UNPAID and v:
                    it.setForeground(QColor(theme.DANGER))
                if col == A_INV:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if v and v != "발급":
                        it.setForeground(QColor(theme.WARN))
                t.setItem(i, col, it)
            if entry:
                t.setCellWidget(i, A_INV, self._agency_inv_combo(row))
        apply_table_font(t)
        t.verticalHeader().setDefaultSectionSize(max(38, t.fontMetrics().height() + 20))
        self._shown_arows = rows
        self._filling = False
        self.count_lb.setText(f"{len(rows)}건")
        self._update_tools_label()
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))
        self.table.setVisible(False)

    def _agency_inv_combo(self, row: R.AgencyRow) -> QComboBox:
        cb = CenterCombo([NOT_ISSUED, ISSUED])
        cb.setCurrentIndex(1 if row.entry.invoice_issued else 0)
        cb.set_text_color(theme.TEXT if row.entry.invoice_issued else theme.WARN)
        cb.setEnabled(bool(row.entry.fee))
        cb.currentIndexChanged.connect(lambda i, e=row.entry: self._set_agency_invoice(e, i == 1))
        return cb

    def _set_agency_invoice(self, e: AgencyFee, issued: bool) -> None:
        if self._filling:
            return
        e.invoice_issued, e.invoice_date = issued, (date.today().isoformat() if issued else "")
        self.ctx.db.save_agency_fee(e)
        QTimer.singleShot(0, self.refresh)

    def _agency_row_at(self, table_row: int) -> Optional[R.AgencyRow]:
        rows = getattr(self, "_shown_arows", [])
        return rows[table_row] if 0 <= table_row < len(rows) else None

    def _agency_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling:
            return
        row = self._agency_row_at(it.row())
        if row is None or row.entry is None:
            return
        col, text, e = it.column(), it.text(), row.entry
        if col == A_CHECK:
            if it.checkState() == Qt.CheckState.Checked:
                self._achecked.add(row.key)
            else:
                self._achecked.discard(row.key)
            self._update_tools_label()
            return
        if col not in A_EDITABLE:
            return
        if col in (A_FEE, A_PAID):
            v, err = parse_fee("" if text.strip() == "-" else text)
            if err:
                QMessageBox.warning(self, "미수 관리", "금액은 숫자로 입력하세요. (예: 150,000)")
                QTimer.singleShot(0, self.refresh)
                return
            v = v or 0
            if col == A_FEE:
                e.fee = v
                if not v:
                    e.invoice_issued, e.invoice_date = False, ""
            else:
                e.paid_amount = v
                e.paid_date = (e.paid_date or date.today().isoformat()) if v else ""
        elif col == A_PAIDDATE:
            d, err = parse_date_input(text, int(e.month[:4]))
            if err:
                QMessageBox.warning(self, "미수 관리", err)
                QTimer.singleShot(0, self.refresh)
                return
            e.paid_date = d
        elif col == A_MEMO:
            e.memo = text
        self.ctx.db.save_agency_fee(e)
        QTimer.singleShot(0, self.refresh)

    def _agency_double_click(self, table_row: int, col: int) -> None:
        row = self._agency_row_at(table_row)
        if row is None or col in (A_CHECK, A_INV) or (row.entry is not None and col in A_EDITABLE):
            return
        if row.entry is not None:
            self._open_agency(row.entry)
            return
        dlg = ReceivableDialog(row.legacy, self, fee_name="수수료")
        if dlg.exec():
            if dlg.deleted:
                self.ctx.db.delete_receivable(row.legacy.client.id, self.month)
            else:
                self.ctx.db.save_receivable(dlg.rec)
            self.refresh()

    def _open_agency(self, entry: Optional[AgencyFee] = None) -> Optional[AgencyDialog]:
        dlg = AgencyDialog(entry or AgencyFee(month=self.month), self.ctx.db.list_clients(), self)
        if dlg.exec():
            self._apply_agency_dialog(dlg)
        return dlg

    def _apply_agency_dialog(self, dlg: "AgencyDialog") -> None:
        if dlg.deleted:
            if dlg.entry.id is not None:
                self.ctx.db.delete_agency_fee(dlg.entry.id)
                self.ctx.notify.emit("미수 내역을 삭제했습니다.")
        else:
            new = dlg.entry.id is None
            self.ctx.db.save_agency_fee(dlg.entry)
            if new:
                self.ctx.notify.emit(f"‘{dlg.entry.name}’ 미수 내역을 추가했습니다.")
        self.refresh()

    def _checked_entries(self) -> list[AgencyFee]:
        out = [r.entry for r in self.arows if r.entry is not None and r.key in self._achecked]
        if not out:
            QMessageBox.information(self, "미수 관리", "먼저 목록 맨 앞 체크박스로 내역을 체크하세요.")
        return out

    def _bulk_issue_agency(self, confirm: bool = True) -> int:
        entries = self._checked_entries()
        targets = [e for e in entries if e.fee and not e.invoice_issued]
        if entries and not targets:
            QMessageBox.information(self, "미수 관리", "체크한 내역 중 세금계산서를 발급할 곳이 없습니다.")
        if not targets or (confirm and not self._confirm(
                f"체크한 {len(targets)}건의 세금계산서를 ‘발급’으로 바꿀까요?\n발급일은 오늘로 기록됩니다.")):
            return 0
        today = date.today().isoformat()
        for e in targets:
            e.invoice_issued, e.invoice_date = True, today
            self.ctx.db.save_agency_fee(e)
        self.ctx.notify.emit(f"세금계산서 {len(targets)}건을 발급으로 바꿨습니다.")
        self.refresh()
        return len(targets)

    def _bulk_pay_agency(self, confirm: bool = True) -> int:
        entries = self._checked_entries()
        targets = [e for e in entries if e.unpaid > 0]
        if entries and not targets:
            QMessageBox.information(self, "미수 관리", "체크한 내역은 미수가 없습니다.")
        if not targets or (confirm and not self._confirm(
                f"체크한 {len(targets)}건을 전액 입금 처리할까요? (합계 {sum(e.unpaid for e in targets):,}원)\n"
                "입금일은 오늘로 기록됩니다.")):
            return 0
        today = date.today().isoformat()
        for e in targets:
            e.paid_amount, e.paid_date = e.fee, today
            self.ctx.db.save_agency_fee(e)
        self.ctx.notify.emit(f"{len(targets)}건 전액 입금 처리했습니다.")
        self.refresh()
        return len(targets)

    def _bulk_delete_agency(self, confirm: bool = True) -> int:
        entries = self._checked_entries()
        if not entries or (confirm and QMessageBox.question(
                self, "미수 관리", f"체크한 미수 내역 {len(entries)}건을 삭제할까요?\n삭제하면 되돌릴 수 없습니다."
        ) != QMessageBox.StandardButton.Yes):
            return 0
        for e in entries:
            self.ctx.db.delete_agency_fee(e.id)
        self._achecked.clear()
        self.ctx.notify.emit(f"미수 내역 {len(entries)}건을 삭제했습니다.")
        self.refresh()
        return len(entries)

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
            path, _ = QFileDialog.getSaveFileName(self, "미수 관리 엑셀로 저장", os.path.join(start, name),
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
                if g == R.AGENCY_GROUP:
                    n = X.export_agency_month(path, self._visible_agency_rows(), self.asummary, self.month, view)
                else:
                    n = X.export_month(path, self._visible_rows(), self.month, g, view)
        except PermissionError:
            QMessageBox.warning(self, "미수 관리", "파일을 저장할 수 없습니다.\n"
                                "같은 이름의 파일이 엑셀에서 열려 있으면 닫고 다시 저장하세요.")
            return None
        except OSError as e:
            QMessageBox.warning(self, "미수 관리", f"파일을 저장할 수 없습니다.\n{e}")
            return None
        ReceivablesPage._last_dir = os.path.dirname(path)
        self.ctx.notify.emit(f"엑셀로 저장했습니다: {os.path.basename(path)} ({n}곳)")
        if ask_open and QMessageBox.question(
                self, "미수 관리", f"엑셀로 저장했습니다. ({n}곳)\n{path}\n\n지금 파일을 열까요?"
        ) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def _set_group(self, _i: int) -> None:
        self._checked.clear()
        self._achecked.clear()
        self.search.clear()
        self.refresh()
        self.subpage_changed.emit(self.group)

    def _shift_month(self, step: int) -> None:
        self._set_month(R.shift_month(self.month, step))

    def _set_month(self, month: str) -> None:
        self.month = month
        self._checked.clear()
        self._achecked.clear()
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
        rec = row.adj_record if adjust else row.record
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
        col, text = it.column(), it.text()
        # 조정료 칸(앞선 달에서 이어서 보여주는 조정료 포함)은 그 조정료를 입력한 달 기록을 고친다
        rec = row.adj_record if col in (C_ADJ, C_ADJ_PAIDDATE, C_ADJ_PAID) else row.record
        today = date.today().isoformat()
        if col in (C_FEE, C_ADJ, C_FEE_PAID, C_ADJ_PAID):
            v, err = parse_fee("" if text.strip() == "-" else text)
            if err:
                QMessageBox.warning(self, "미수 관리", "금액은 숫자로 입력하세요. (예: 150,000)")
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
                QMessageBox.warning(self, "미수 관리", err)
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
        if self.group == R.AGENCY_GROUP:
            n = len(self._achecked & {r.key for r in self.arows})
            self.tools_btn.setText(f"도구모음 ({n}건 체크) " if n else "도구모음 ")
            return
        n = len(self._checked & {r.client.id for r in self.rows})
        self.tools_btn.setText(f"도구모음 ({n}곳 체크) " if n else "도구모음 ")

    def _checked_rows(self) -> list:
        rows = [r for r in self.rows if r.client.id in self._checked]
        if not rows:
            QMessageBox.information(self, "미수 관리", "먼저 목록 맨 앞 체크박스로 거래처를 체크하세요.")
        return rows

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "미수 관리", text) == QMessageBox.StandardButton.Yes

    def _check_all(self, on: bool) -> None:
        if self.group == R.AGENCY_GROUP:
            keys = {r.key for r in self._visible_agency_rows() if r.entry is not None}
            self._achecked = (self._achecked | keys) if on else (self._achecked - keys)
            self._fill_agency()
            return
        ids = {r.client.id for r in self._visible_rows()}
        self._checked = (self._checked | ids) if on else (self._checked - ids)
        self._fill()
        self._update_tools_label()

    def _bulk_issue(self, adjust: bool, confirm: bool = True) -> int:
        """체크한 거래처의 기장료(또는 조정료) 세금계산서를 발급으로. 처리 건수."""
        if self.group == R.AGENCY_GROUP:
            return 0 if adjust else self._bulk_issue_agency(confirm)
        rows = self._checked_rows()
        if not rows:
            return 0
        what = "조정료" if adjust else ("기장료" if self.group == "기장" else "수수료")
        targets = [r for r in rows if (r.adj_record.adjust_amount if adjust else r.record.fee)
                   and not (r.adj_record.adjust_invoice_issued if adjust else r.record.invoice_issued)]
        if not targets:
            QMessageBox.information(self, "미수 관리", f"체크한 거래처 중 {what} 세금계산서를 발급할 곳이 없습니다.\n"
                                                    f"(이미 발급했거나 {what} 금액이 없음)")
            return 0
        if confirm and not self._confirm(f"체크한 {len(targets)}곳의 {what} 세금계산서를 ‘발급’으로 바꿀까요?\n"
                                         f"발급일은 오늘로 기록됩니다."):
            return 0
        today = date.today().isoformat()
        for r in targets:
            rec = r.adj_record if adjust else r.record
            if adjust:
                rec.adjust_invoice_issued, rec.adjust_invoice_date = True, today
            else:
                rec.invoice_issued, rec.invoice_date = True, today
            self.ctx.db.save_receivable(rec)
        self.ctx.notify.emit(f"{what} 세금계산서 {len(targets)}건을 발급으로 바꿨습니다.")
        self.refresh()
        return len(targets)

    def _bulk_bill(self, confirm: bool = True) -> int:
        """체크한 거래처 중 이 달 청구 기록이 없는 곳의 청구를 현재 기장료로 만든다."""
        if self.group == R.AGENCY_GROUP:
            return 0
        rows = self._checked_rows()
        if not rows:
            return 0
        targets = [r for r in rows if not r.saved and r.record.total]
        if not targets:
            QMessageBox.information(self, "미수 관리", "체크한 거래처 중 새로 청구할 곳이 없습니다.\n"
                                                    "(이미 청구했거나 기장료가 없음)")
            return 0
        total = sum(r.record.total for r in targets)
        if confirm and not self._confirm(f"체크한 {len(targets)}곳의 {self.month_lb.text()} 청구를 만들까요? "
                                         f"(합계 {total:,}원)"):
            return 0
        n = R.bill_rows(self.ctx.db, targets)
        self.ctx.notify.emit(f"{self.month_lb.text()} 청구 {n}건을 만들었습니다.")
        self.refresh()
        return n

    def _bulk_unbill(self, confirm: bool = True) -> int:
        """체크한 거래처의 이 달 청구 기록을 지운다 (청구 전 상태로)."""
        if self.group == R.AGENCY_GROUP:
            return 0
        rows = self._checked_rows()
        if not rows:
            return 0
        targets = [r for r in rows if r.saved]
        if not targets:
            QMessageBox.information(self, "미수 관리", "체크한 거래처는 이 달 청구 기록이 없습니다.")
            return 0
        paid = sum(1 for r in targets if r.record.paid_total or r.record.invoice_issued
                   or r.record.adjust_invoice_issued or r.record.adjust_amount)
        warn = (f"\n\n이 중 {paid}곳은 조정료·세금계산서·입금 내용이 있으며 함께 지워집니다." if paid else "")
        if confirm and not self._confirm(f"체크한 {len(targets)}곳의 {self.month_lb.text()} 청구를 해제할까요?"
                                         f"{warn}\n되돌릴 수 없습니다."):
            return 0
        n = R.unbill_rows(self.ctx.db, targets)
        self.ctx.notify.emit(f"{self.month_lb.text()} 청구 {n}건을 해제했습니다.")
        self.refresh()
        return n

    def _bulk_pay_full(self, confirm: bool = True) -> int:
        if self.group == R.AGENCY_GROUP:
            return self._bulk_pay_agency(confirm)
        rows = self._checked_rows()
        if not rows:
            return 0
        def unpaid(r: R.Row) -> int:
            return r.record.unpaid + (r.adj_record.adjust_unpaid if r.adjust_carried else 0)
        targets = [r for r in rows if unpaid(r) > 0]
        if not targets:
            QMessageBox.information(self, "미수 관리", "체크한 거래처는 이 달 미수가 없습니다.")
            return 0
        total = sum(unpaid(r) for r in targets)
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
            if rec.unpaid or rec.paid_total:
                self.ctx.db.save_receivable(rec)
            src = r.adj_record
            if r.adjust_carried and src.adjust_unpaid:          # 앞선 달에 입력한 조정료
                src.adjust_paid_amount, src.adjust_paid_date = src.adjust_amount, today
                self.ctx.db.save_receivable(src)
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
        self.setWindowTitle("미수 관리")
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
            QMessageBox.warning(self, "미수 관리", "금액은 숫자로 입력하세요. (예: 150,000)")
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


class AgencyDialog(QDialog):
    """신고대리 미수 내역 추가·수정: 상호명·대표자·수수료·세금계산서·입금일·입금액·메모."""

    def __init__(self, entry: AgencyFee, clients: list, parent=None):
        super().__init__(parent)
        self.entry = AgencyFee(**{k: getattr(entry, k) for k in AgencyFee.__dataclass_fields__})
        self.clients = clients
        self.deleted = False
        new = entry.id is None
        self.setWindowTitle("신고대리 미수 내역 " + ("추가" if new else "수정"))
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        e = self.entry
        lay.addWidget(label("미수 내역 " + ("추가" if new else "수정"), "cardTitle"))
        lay.addWidget(label(f"{e.month[:4]}년 {int(e.month[5:7])}월 · 신고대리", "sub"))
        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(e.name)
        self.name.setPlaceholderText("상호명 (거래처 목록에서 고르거나 직접 입력)")
        names = sorted({c.name for c in clients}, key=lambda n: (
            0 if any(c.name == n and c.status == R.AGENCY_GROUP for c in clients) else 1, n))
        comp = QCompleter(names, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.name.setCompleter(comp)
        comp.activated.connect(lambda _t: self._match_client())
        self.name.editingFinished.connect(self._match_client)
        self.rep = QLineEdit(e.rep_name)
        self.rep.setPlaceholderText("대표자")
        self.fee = ReceivableDialog._money_edit(e.fee)
        self.inv = CenterCombo([NOT_ISSUED, ISSUED])
        self.inv.setMinimumWidth(90)
        self.inv.setCurrentIndex(1 if e.invoice_issued else 0)
        self.inv_date = ReceivableDialog._date_edit(e.invoice_date)
        self.inv_date.setEnabled(e.invoice_issued)
        self.inv.currentIndexChanged.connect(lambda i: self.inv_date.setEnabled(i == 1))
        inv_row = QHBoxLayout()
        inv_row.addWidget(self.inv)
        inv_row.addWidget(label("발급일", "muted"))
        inv_row.addWidget(self.inv_date, 1)
        self.paid_date = ReceivableDialog._date_edit(e.paid_date)
        self.paid = ReceivableDialog._money_edit(e.paid_amount)
        full = QPushButton("전액")
        full.clicked.connect(self._fill_full)
        paid_row = QHBoxLayout()
        paid_row.addWidget(self.paid, 1)
        paid_row.addWidget(full)
        self.memo = QPlainTextEdit(e.memo)
        self.memo.setFixedHeight(70)
        self.memo.setPlaceholderText("예: 2026년 종합소득세 신고")
        form.addRow("상호명", self.name)
        form.addRow("대표자", self.rep)
        form.addRow("수수료(원)", self.fee)
        form.addRow("세금계산서", inv_row)
        form.addRow("입금일", self.paid_date)
        form.addRow("입금액(원)", paid_row)
        form.addRow("메모", self.memo)
        lay.addLayout(form)
        self.link_lb = label("", "muted")
        lay.addWidget(self.link_lb)
        btns = QHBoxLayout()
        dele = QPushButton("삭제")
        dele.setProperty("danger", True)
        dele.setVisible(not new)
        dele.clicked.connect(self._delete)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        save = QPushButton("추가" if new else "저장")
        save.setProperty("primary", True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        btns.addWidget(dele)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        self._match_client()

    def _match_client(self) -> None:
        """상호명이 거래처 목록과 같으면 연결하고, 대표자가 비어 있으면 채운다."""
        c = R.find_client_by_name(self.clients, self.name.text())
        self.entry.client_id = c.id if c else None
        if c and not self.rep.text().strip():
            self.rep.setText(c.rep_name)
        self.link_lb.setText(f"거래처 목록의 ‘{c.name}’과 연결됩니다." if c
                             else ("거래처 목록에 없는 상호로 저장됩니다." if self.name.text().strip() else ""))

    def _fill_full(self) -> None:
        self.paid.setText(format_fee(ReceivableDialog._num(self.fee) or 0))
        self.paid_date.setDate(QDate.currentDate())

    def _save(self) -> None:
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, "미수 관리", "상호명을 입력하세요.")
            self.name.setFocus()
            return
        fee, paid = ReceivableDialog._num(self.fee), ReceivableDialog._num(self.paid)
        if None in (fee, paid):
            QMessageBox.warning(self, "미수 관리", "금액은 숫자로 입력하세요. (예: 150,000)")
            return
        self._match_client()
        e = self.entry
        e.name, e.rep_name, e.fee, e.paid_amount = name, self.rep.text().strip(), fee, paid
        e.invoice_issued = self.inv.currentIndex() == 1 and bool(fee)
        e.invoice_date = from_qdate(self.inv_date.date()).isoformat() if e.invoice_issued else ""
        e.paid_date = from_qdate(self.paid_date.date()).isoformat() if paid else ""
        e.memo = self.memo.toPlainText()
        self.accept()

    def _delete(self) -> None:
        if QMessageBox.question(self, "미수 내역 삭제", "이 미수 내역을 삭제할까요?") == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.accept()
