"""신고 관리 탭: 맨 위 세목 보드(원천세 · 지급명세서 · 부가가치세 · 면세 · 법인세 · 종합소득세, 그 달 마감일 표시)에서
세목을 고르면 아래에 그 세목 화면이 열린다.

- 원천세: 신고·전달·납부 현황 보드 + 거래처 목록 (급여일 · 소득 종류 체크 · 신고/전달/납부 체크)
- 지급명세서: 월별 / 연간 (월별에 한 번이라도 신고내역이 있으면 연간에)
- 부가가치세 · 법인세 · 종합소득세: 공통 신고 리스트

세목 화면을 만들 때는 TaxPanel 을 상속한 클래스를 만들어 PANELS 에 등록하면 된다.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QToolButton,
                               QVBoxLayout, QWidget)

from ...core import filings as F
from ...core import receivables as R
from ...core import wht as W
from .. import icons, theme
from ..home.page import _flat_icon_button
from ..widgets import AppContext, BasePage, Card, Segment, label

WD = "월화수목금토일"


def due_text(d: date) -> str:
    return f"{d.month:02d}/{d.day:02d} ({WD[d.weekday()]})"


def _checked(v) -> bool:
    v = getattr(v, "value", v)
    return int(v or 0) == 2


# ======================= 보드 =======================
class BoardCard(QFrame):
    """보드의 세목 칸: 세목 이름 + 그 달 마감일. 누르면 그 세목 화면."""
    clicked = Signal(str)

    def __init__(self, tax: str, parent=None):
        super().__init__(parent)
        self.tax = tax
        self.setObjectName("BoardCard")
        self.setProperty("selected", False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(156, 56)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 6)
        lay.setSpacing(0)
        self.name = QLabel(tax)
        self.name.setStyleSheet("font-weight: 700;")
        lay.addWidget(self.name)
        self.due = label("", "muted")
        lay.addWidget(self.due)

    def set_deadline(self, items: list[tuple[date, str]]) -> None:
        if not items:
            self.due.setText("이 달 마감 없음")
            self.due.setStyleSheet("")
            self.setToolTip(f"{self.tax}: 이 달에는 마감이 없습니다")
            return
        d, _what = items[0]
        more = f" 외 {len(items) - 1}" if len(items) > 1 else ""
        self.due.setText(f"마감 {due_text(d)}{more}")
        past = d < date.today()
        self.due.setStyleSheet(f"color: {theme.TEXT_MUTED if past else theme.DANGER}; font-weight: 700;")
        self.setToolTip(f"{self.tax} 마감\n" + "\n".join(f"{due_text(x)}  {w}" for x, w in items))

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
    month_changed = Signal(str)     # 화면 안 달 고르기에서 달을 바꿨을 때 (원천세 · 지급명세서 월별이 함께 씀)

    def __init__(self, ctx: AppContext, tax: str, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.tax = tax
        self.month = R.month_str(date.today())
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        card = Card(margins=(24, 20, 24, 20), spacing=10)
        card.body.addWidget(label(self.tax, "cardTitle"))
        empty = label(f"{self.tax} 화면은 준비 중입니다.", "empty")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.body.addWidget(empty, 1)
        lay.addWidget(card, 1)

    def set_month(self, month: str) -> None:
        self.month = month

    def refresh(self) -> None:
        """세목 화면이 보일 때 (내용을 만들면 여기서 새로 고침)."""


# ======================= 원천세 =======================
# 가운데 둥근 체크 상자: 공통 위젯 (미수 관리 표에서도 씀)
from ..widgets import CenterCheckDelegate  # noqa: E402


class StatTile(QWidget):
    """현황 보드 안의 한 구역: 제목 · n/전체 · 진행 막대."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 12)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.title = label(title, "muted")
        top.addWidget(self.title)
        top.addStretch(1)
        self.value = QLabel("0")
        self.value.setStyleSheet("font-weight: 800;")
        top.addWidget(self.value)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)

    def set(self, n: int, total: int, text: Optional[str] = None) -> None:
        self.value.setText(text if text is not None else f"{n} / {total}")
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(n if total else 0)
        self.bar.setVisible(text is None)


class TargetDialog(QDialog):
    """신고 리스트에서 상호명을 누르면: 상세 내용 · 급여일 · 이 달 집계에서 제외 · 리스트에서 빼기."""

    def __init__(self, row: W.WhtRow, month: str, parent=None, show_payday: bool = True, tax: str = "원천세",
                 period_text: Optional[str] = None):
        super().__init__(parent)
        self.row = row
        self.removed = False
        self.tax = tax
        self.setWindowTitle(f"{tax} 신고 리스트 상세")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label(row.name, "cardTitle"))
        form = QFormLayout()
        form.setSpacing(8)
        c = row.client
        self.name_edit = self.rep_edit = None
        if c is not None:
            from ...core.validators import format_biz_no
            for k, v in (("대표자", c.rep_name), ("사업자번호", format_biz_no(c.biz_no)),
                         ("구분 · 상태", f"{c.client_type} · {c.status}"),
                         ("부가세 구분", c.vat_type), ("원천신고유형", c.wht_type),
                         ("소득 종류", ", ".join(c.income_types) or "-")):
                form.addRow(label(k, "muted"), QLabel(v))
            if tax in W.AUTO_TAXES:
                lay.addWidget(label("거래처 정보로 자동으로 올라온 업체입니다. 리스트에서 빼려면 거래처 탭에서 정보를 고치거나, "
                                    "이 달만 집계에서 제외하세요.", "muted"))
            else:
                lay.addWidget(label("거래처에 등록된 업체입니다. 거래처 정보는 거래처 탭에서 고칩니다.", "muted"))
        else:
            self.name_edit = QLineEdit(row.target.name)
            self.rep_edit = QLineEdit(row.target.rep_name)
            form.addRow(label("상호명", "muted"), self.name_edit)
            form.addRow(label("대표자", "muted"), self.rep_edit)
            lay.addWidget(label("직접 추가한 업체입니다.", "muted"))
        # 급여일: 당월 / 익월 + 날 (1~31일 · 말일)
        nxt, day = W.split_payday(row.target.pay_day)
        self.pay_next = QComboBox()
        self.pay_next.addItems(["당월", "익월"])
        self.pay_next.setCurrentIndex(1 if nxt else 0)
        self.pay_next.setToolTip("급여를 그 달에 주면 당월, 다음 달에 주면 익월")
        self.pay = QComboBox()
        self.pay.addItem("지정 안 함", "")
        for v in W.PAYDAY_DAYS:
            self.pay.addItem(W.payday_text(v), v)
        self.pay.setCurrentIndex(max(self.pay.findData(day), 0))
        self.pay.setMaxVisibleItems(12)
        self.pay_next.setEnabled(bool(day))
        self.pay.currentIndexChanged.connect(lambda _i: self.pay_next.setEnabled(bool(self.pay.currentData())))
        pay_row = QHBoxLayout()
        pay_row.setSpacing(6)
        pay_row.addWidget(self.pay_next)
        pay_row.addWidget(self.pay, 1)
        if show_payday:
            form.addRow(label("급여일", "muted"), pay_row)
        else:
            self.pay_next.hide()
            self.pay.hide()
        self.memo = QPlainTextEdit(row.target.memo)
        self.memo.setPlaceholderText("늘 참고할 내용")
        self.memo.setFixedHeight(64)
        form.addRow(label("상세 메모", "muted"), self.memo)
        lay.addLayout(form)
        self.exclude = QCheckBox(f"{period_text or str(int(month[5:7])) + '월'} 집계에서 제외")
        self.exclude.setChecked(row.record.excluded)
        self.exclude.setToolTip("체크하면 이 달 현황(신고 대상 · 신고 · 전달 · 납부)에서 세지 않습니다")
        lay.addWidget(self.exclude)
        btns = QHBoxLayout()
        if c is None or tax not in W.AUTO_TAXES:     # 자동으로 올라온 거래처는 빼도 다시 올라오므로 단추 없음
            remove = QPushButton(" 리스트에서 빼기")
            remove.setIcon(icons.icon("trash", theme.DANGER))
            remove.setProperty("danger", True)
            remove.clicked.connect(self._remove)
            btns.addWidget(remove)
        btns.addStretch(1)
        cancel = QPushButton(" 취소")
        cancel.setIcon(icons.icon("x", theme.TEXT_SUB))
        cancel.clicked.connect(self.reject)
        ok = QPushButton(" 저장")
        ok.setIcon(icons.icon("check", theme.ON_PRIMARY))
        ok.setProperty("primary", True)
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _save(self) -> None:
        t = self.row.target
        if self.name_edit is not None:
            if not self.name_edit.text().strip():
                QMessageBox.warning(self, "신고 리스트", "상호명을 입력하세요.")
                return
            t.name, t.rep_name = self.name_edit.text().strip(), self.rep_edit.text().strip()
        t.pay_day = W.join_payday(self.pay_next.currentIndex() == 1, self.pay.currentData() or "")
        t.memo = self.memo.toPlainText()
        self.row.record.excluded = self.exclude.isChecked()
        self.accept()

    def _remove(self) -> None:
        if QMessageBox.question(self, "리스트에서 빼기", f"‘{self.row.name}’을(를) {self.tax} 신고 리스트에서 뺄까요?\n"
                                "(거래처 정보는 그대로이고, 이 리스트의 기록만 지워집니다)"
                                ) == QMessageBox.StandardButton.Yes:
            self.removed = True
            self.accept()


class AddTargetDialog(QDialog):
    """신고 리스트에 직접 추가: 등록된 거래처를 고르거나, 거래처에 없는 업체를 상호명·대표자로."""

    def __init__(self, tax: str, clients: list, existing_ids: set, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{tax} 신고 리스트에 추가")
        self.setMinimumWidth(420)
        self.tax = tax
        self.auto = tax in W.AUTO_TAXES
        # 자동 세목: 등록된 거래처는 거래처 정보로 정해지므로 고를 수 없게 하고, 이름이 같으면 이유를 알려 준다
        self.all_clients = list(clients)
        self.clients = [] if self.auto else [c for c in clients if c.id not in existing_ids]
        self.result_target: Optional[tuple] = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label(f"{tax} 신고 리스트에 추가", "cardTitle"))
        form = QFormLayout()
        form.setSpacing(8)
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name.addItem("", None)
        for c in sorted(self.clients, key=lambda c: "".join(c.name.split()).casefold()):
            self.name.addItem(c.name, c.id)
        self.name.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.name.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.name.lineEdit().setPlaceholderText("거래처를 고르거나 상호명을 입력")
        self.name.currentTextChanged.connect(self._sync)
        self.rep = QLineEdit()
        self.rep.setPlaceholderText("대표자 (거래처에 없는 업체만)")
        if self.auto:
            self.name.lineEdit().setPlaceholderText("거래처에 없는 업체의 상호명")
        form.addRow(label("상호명", "muted"), self.name)
        form.addRow(label("대표자", "muted"), self.rep)
        lay.addLayout(form)
        self.hint = label("", "muted")
        lay.addWidget(self.hint)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton(" 취소")
        cancel.setIcon(icons.icon("x", theme.TEXT_SUB))
        cancel.clicked.connect(self.reject)
        ok = QPushButton(" 추가")
        ok.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        ok.setProperty("primary", True)
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)
        self._sync()

    def _match(self):
        from ...core.receivables import find_client_by_name
        return find_client_by_name(self.clients, self.name.currentText())

    def _sync(self, _t: str = "") -> None:
        c = self._match()
        self.rep.setEnabled(c is None)
        if c is not None:
            self.rep.setText(c.rep_name)
            self.hint.setText("등록된 거래처로 추가합니다.")
        else:
            self.hint.setText("거래처에 없는 업체로 추가합니다." if self.name.currentText().strip() else "")

    def _ok(self) -> None:
        text = self.name.currentText().strip()
        if not text:
            QMessageBox.warning(self, "신고 리스트", "상호명을 입력하거나 거래처를 고르세요.")
            return
        if self.auto:
            from ...core.receivables import find_client_by_name
            reg = find_client_by_name(self.all_clients, text)
            if reg is not None:
                why = W.auto_reason(reg, self.tax)
                QMessageBox.information(
                    self, "신고 리스트",
                    f"‘{reg.name}’은(는) 등록된 거래처라 거래처 정보로 {self.tax} 리스트에 "
                    + (f"자동으로 올라오지 않습니다 ({why}).\n거래처 탭에서 정보를 고치세요." if why
                       else "이미 자동으로 올라와 있습니다."))
                return
        c = self._match()
        self.result_target = (c.id, "", "") if c is not None else (None, text, self.rep.text().strip())
        self.accept()


class SeparatorDelegate(QStyledItemDelegate):
    """구분선 칸: 칸 가운데에 세로선."""

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setPen(QPen(QColor(theme.BORDER_STRONG), 1.5))
        x = option.rect.center().x()
        p.drawLine(x, option.rect.top(), x, option.rect.bottom() + 1)
        p.restore()


class SepHeader(QHeaderView):
    """머리글에도 구분선 칸에 세로선."""

    def __init__(self, sep_cols: set, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.sep_cols = sep_cols

    def paintSection(self, p: QPainter, rect, logical: int):
        super().paintSection(p, rect, logical)
        if logical in self.sep_cols:
            p.save()
            p.setPen(QPen(QColor(theme.BORDER_STRONG), 1.5))
            x = rect.center().x()
            p.drawLine(x, rect.top() + 4, x, rect.bottom())
            p.restore()


SEP_W = 16


def make_check_table(cols: list[str], text_cols: list[int], check_cols: list[int], sep_cols: list[int],
                     memo_col: Optional[int] = None, amount_cols: Optional[list] = None,
                     select_col: Optional[int] = None) -> QTableWidget:
    """신고 리스트 표: 상호명 칸이 남는 폭을 차지하고, 나머지 글자 칸은 내용 폭, 체크 칸은 모두 같은 폭으로
    오른쪽에 모아 둔다 (칸이 화면 폭에 따라 흩어지지 않게). 구분선 칸, (있으면) 메모 · 금액 칸."""
    t = QTableWidget(0, len(cols))
    hh = SepHeader(set(sep_cols), t)
    t.setHorizontalHeader(hh)
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                      if memo_col is not None or amount_cols else QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setShowGrid(False)
    hh.setMinimumSectionSize(SEP_W)
    hh.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
    for c in text_cols:
        hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
    if text_cols:
        hh.setSectionResizeMode(text_cols[0], QHeaderView.ResizeMode.Stretch)   # 상호명이 남는 폭
    hh.setStretchLastSection(False)
    check = CenterCheckDelegate(t)
    for c in check_cols:
        hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        t.setItemDelegateForColumn(c, check)
    t._check_cols = list(check_cols)
    t._text_cols = list(text_cols)
    sep = SeparatorDelegate(t)
    for c in sep_cols:
        hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        t.setColumnWidth(c, SEP_W)
        t.setItemDelegateForColumn(c, sep)
    if memo_col is not None:
        hh.setSectionResizeMode(memo_col, QHeaderView.ResizeMode.Interactive)
        t.setColumnWidth(memo_col, 240)
    for c in amount_cols or []:
        hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        t.setColumnWidth(c, 130)
    t._sel_col = select_col
    if select_col is not None:                     # 맨 앞 선택 체크 칸 (체크한 업체를 도구모음에서 한 번에 처리)
        hh.setSectionResizeMode(select_col, QHeaderView.ResizeMode.Fixed)
        t.setColumnWidth(select_col, SEL_W)
        t.setItemDelegateForColumn(select_col, check)
    t._keep = (check, sep)       # 대리자가 사라지지 않도록
    return t


def apply_table_font(t: QTableWidget) -> None:
    """화면 설정에서 고른 글꼴·크기를 표와 머리글에도."""
    base = QApplication.font()
    t.setFont(base)
    t.horizontalHeader().setFont(theme.sized(base, 0, bold=True))
    t.verticalHeader().setDefaultSectionSize(max(36, QFontMetrics(base).height() + 18))
    # 체크 칸: 가장 긴 머리글에 맞춘 같은 폭 (글꼴 크기를 바꿔도 맞게)
    hf = QFontMetrics(t.horizontalHeader().font())
    cols = getattr(t, "_check_cols", [])
    if cols:
        w = max(58, max(hf.horizontalAdvance(t.horizontalHeaderItem(c).text()) for c in cols) + 26)
        for c in cols:
            t.setColumnWidth(c, w)


class _ResizeWatcher(QObject):
    """표 크기가 바뀌면 칸 폭을 다시 나눈다."""

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            layout_columns(obj.parent() if not isinstance(obj, QTableWidget) else obj)
        return False


UNIFORM_MAX = 140           # 대표자 · 급여일 · 체크 칸 한 칸의 최대 폭 (넓은 화면에서도 칸이 흩어지지 않게)


def fit_columns(t: QTableWidget) -> None:
    """표를 채운 뒤: 글자는 모두 가운데 정렬, 칸 폭 다시 나누기."""
    checks = getattr(t, "_check_cols", [])
    center = Qt.AlignmentFlag.AlignCenter
    for r in range(t.rowCount()):
        for c in range(t.columnCount()):
            if c in checks:
                continue
            it = t.item(r, c)
            if it is not None:
                it.setTextAlignment(center)
    if not hasattr(t, "_watcher"):
        t._watcher = _ResizeWatcher(t)
        t.viewport().installEventFilter(t._watcher)
    layout_columns(t)


def layout_columns(t: QTableWidget) -> None:
    """칸 폭 나누기.

    - 상호명: 가장 긴 상호에 맞춘 폭 (너무 길지 않게)
    - 대표자 · 급여일 · 체크 칸(근로 · 일용 … · 신고 · 전달 · 납부): 모두 같은 폭 → 칸 사이 간격이 고르게
      남는 폭을 이 칸들이 똑같이 나누되 한 칸 최대 UNIFORM_MAX, 그래도 남으면 상호명 칸에
    - 구분선 · 금액 칸은 정해진 폭
    """
    text_cols = getattr(t, "_text_cols", [])
    checks = getattr(t, "_check_cols", [])
    if not text_cols or getattr(t, "_laying", False):
        return
    t._laying = True
    try:
        _layout_columns(t, text_cols, checks)
    finally:
        t._laying = False


def _layout_columns(t: QTableWidget, text_cols: list, checks: list) -> None:
    name_c = text_cols[0]
    info = [c for c in getattr(t, "_info_cols", []) if c in text_cols[1:]]     # 내용 폭 칸 (사업자번호 · 구분 등)
    uniform_text = [c for c in text_cols[1:] if c not in info]
    uniform = uniform_text + list(checks)
    hh = t.horizontalHeader()
    hf = QFontMetrics(hh.font())
    cf = QFontMetrics(t.font())
    bold = QFontMetrics(theme.sized(t.font(), 0, bold=True))
    for c in range(t.columnCount()):
        hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
    for c in info:
        w = hf.horizontalAdvance(t.horizontalHeaderItem(c).text()) + 26
        for r in range(t.rowCount()):
            it = t.item(r, c)
            if it is not None and it.text():
                w = max(w, cf.horizontalAdvance(it.text()) + 26)
        t.setColumnWidth(c, w)
    # 상호명 폭
    name_w = hf.horizontalAdvance(t.horizontalHeaderItem(name_c).text()) + 40
    for r in range(t.rowCount()):
        it = t.item(r, name_c)
        if it is not None:
            name_w = max(name_w, bold.horizontalAdvance(it.text()) + 40)
    name_w = max(140, min(name_w, 300))
    # 같은 폭 칸의 최소 폭 (머리글 · 대표자 이름 · 급여일 글자가 다 보이게)
    u_min = 58
    for c in uniform:
        u_min = max(u_min, hf.horizontalAdvance(t.horizontalHeaderItem(c).text()) + 26)
    for c in uniform_text:
        for r in range(t.rowCount()):
            it = t.item(r, c)
            if it is not None and it.text():
                u_min = max(u_min, cf.horizontalAdvance(it.text()) + 26)
    other = [c for c in range(t.columnCount()) if c != name_c and c not in uniform and not t.isColumnHidden(c)]
    other_w = sum(t.columnWidth(c) for c in other)
    avail = t.viewport().width() - name_w - other_w
    if uniform and avail < u_min * len(uniform):
        # 창이 좁을 때: 가로 스크롤이 생기지 않게 칸을 줄인다 (전체 화면이 아니어도 한 화면에 다 보이게)
        _layout_compact(t, name_c, name_w, uniform_text, list(checks), other_w, hf, cf)
        return
    u = u_min
    if uniform and avail > u_min * len(uniform):
        u = max(u_min, min(avail // len(uniform), max(UNIFORM_MAX, u_min)))
    for c in uniform:
        t.setColumnWidth(c, u)
    left = avail - u * len(uniform)
    t.setColumnWidth(name_c, name_w + max(0, left))


def _layout_compact(t: QTableWidget, name_c: int, name_w: int, uniform_text: list, checks: list,
                    other_w: int, hf: QFontMetrics, cf: QFontMetrics) -> None:
    """좁은 창: 대표자 등 글자 칸은 각자 내용 폭, 체크 칸은 머리글이 보이는 만큼만, 그래도 모자라면 상호명을 줄임."""
    view_w = t.viewport().width()
    text_w = {}
    for c in uniform_text:
        w = hf.horizontalAdvance(t.horizontalHeaderItem(c).text()) + 16
        for r in range(t.rowCount()):
            it = t.item(r, c)
            if it is not None and it.text():
                w = max(w, cf.horizontalAdvance(it.text()) + 16)
        text_w[c] = w
    chk_min = max([36] + [hf.horizontalAdvance(t.horizontalHeaderItem(c).text()) + 12 for c in checks])
    name_min = 110
    # 같은 폭 칸들의 폭 u: 글자 칸은 max(내용 폭, u) (짧은 칸은 체크 칸과 같은 폭), 다 들어가는 가장 큰 u
    u = chk_min
    for cand in range(max(UNIFORM_MAX, chk_min), chk_min - 1, -1):
        need = other_w + sum(max(w, cand) for w in text_w.values()) + cand * len(checks) + name_min
        if need <= view_w:
            u = cand
            break
    for c, w in text_w.items():
        t.setColumnWidth(c, max(w, u))
    for c in checks:
        t.setColumnWidth(c, u)
    fixed = other_w + sum(max(w, u) for w in text_w.values())
    left = view_w - fixed - u * len(checks)
    t.setColumnWidth(name_c, max(name_min, min(name_w, left)) if left < name_w else left)


def sep_item() -> QTableWidgetItem:
    it = QTableWidgetItem("")
    it.setFlags(Qt.ItemFlag.ItemIsEnabled)
    return it


SEL_W = 40                  # 맨 앞 선택 체크 칸 폭
_MAX_H = 16777215


def show_rows(t: QTableWidget, empty: QLabel, shown: bool, has_rows: bool) -> None:
    """보이는 줄이 없어도(완료 · 미완료 보기 등) 리스트에 업체가 있으면 표 제목 줄은 그대로 두고 아래에 안내."""
    t.setVisible(has_rows)
    if shown:
        t.setMaximumHeight(_MAX_H)
    else:
        t.setMaximumHeight(t.horizontalHeader().sizeHint().height() + 6)
    empty.setVisible(not shown)


def empty_text(view: str, searching: bool) -> str:
    if view == "완료":
        return "완료한 업체가 없습니다." + ("\n(검색어에 맞는 업체 중)" if searching else "")
    if view == "미완료":
        return "남은 업체가 없습니다. 모두 완료했습니다." + ("\n(검색어에 맞는 업체 중)" if searching else "")
    return "조건에 맞는 업체가 없습니다."


class ListToolsMixin:
    """신고 리스트 공통 동작.

    - 맨 앞 선택 체크 칸 + 도구모음(체크한 업체를 한 번에 처리)
    - 상호명 한 번 누르기: 상세 / 두 번 누르기(더블클릭): 집계에서 제외 ↔ 다시 포함
    - 집계에서 제외한 줄은 집계되는 줄 아래로
    """
    sel_col = 0
    name_col = 1

    def _init_list_tools(self, head: QHBoxLayout, actions: list) -> None:
        self._sel: set = set()
        self._pending = None
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._open_pending)
        self.tools_btn = QToolButton()
        self.tools_btn.setText("도구모음 ")
        self.tools_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tools_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tools_btn.setToolTip("맨 앞 체크 칸으로 체크한 업체를 한 번에 처리합니다")
        menu = QMenu(self.tools_btn)
        self._tool_actions = {}
        items = list(actions) + ([None] if actions else []) + [
            ("목록 모두 체크", lambda: self.check_all(True)), ("체크 모두 해제", lambda: self.check_all(False))]
        for a in items:
            if a is None:
                menu.addSeparator()
                continue
            text, fn = a
            act = menu.addAction(text)
            act.triggered.connect(lambda _c=False, f=fn: f())
            self._tool_actions[text] = act
        self.tools_btn.setMenu(menu)
        head.addWidget(self.tools_btn)

    def step_actions(self) -> list:
        """신고 · 전달 · 납부 체크가 있는 리스트(원천세 · 부가가치세 · 법인세 · 종합소득세)의 도구모음."""
        return [("체크한 곳 신고 완료", lambda: self.bulk_set({"filed": True}, "신고 완료")),
                ("체크한 곳 전달 완료", lambda: self.bulk_set({"delivered": True}, "전달 완료")),
                ("체크한 곳 납부 완료", lambda: self.bulk_set({"paid": True}, "납부 완료")),
                ("체크한 곳 신고 · 전달 · 납부 모두 완료",
                 lambda: self.bulk_set({"filed": True, "delivered": True, "paid": True}, "모두 완료")),
                ("체크한 곳 신고 · 전달 · 납부 모두 해제",
                 lambda: self.bulk_set({"filed": False, "delivered": False, "paid": False}, "완료 해제")),
                None,
                ("체크한 곳 집계에서 제외", lambda: self.bulk_set({"excluded": True}, "집계 제외")),
                ("체크한 곳 다시 집계에 포함", lambda: self.bulk_set({"excluded": False}, "집계 포함"))]

    @staticmethod
    def row_key(row) -> tuple:
        return W._key(row.client, row.name)

    def sel_item(self, row) -> QTableWidgetItem:
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if self.row_key(row) in self._sel else Qt.CheckState.Unchecked)
        it.setToolTip("체크해서 도구모음에서 한 번에 처리")
        return it

    def handle_sel(self, it: QTableWidgetItem) -> bool:
        """선택 체크 칸이 바뀌었으면 처리하고 True."""
        if it.column() != self.sel_col:
            return False
        if 0 <= it.row() < len(self.shown):
            key = self.row_key(self.shown[it.row()])
            if _checked(it.checkState()):
                self._sel.add(key)
            else:
                self._sel.discard(key)
        self.update_tools_label()
        return True

    def update_tools_label(self) -> None:
        n = len(self._sel & {self.row_key(r) for r in self.rows})
        self.tools_btn.setText(f"도구모음 ({n}곳 체크) " if n else "도구모음 ")

    def checked_rows(self, quiet: bool = False) -> list:
        rows = [r for r in self.rows if self.row_key(r) in self._sel]
        if not rows and not quiet:
            QMessageBox.information(self, "신고 리스트", "먼저 목록 맨 앞 체크 칸으로 업체를 체크하세요.")
        return rows

    def check_all(self, on: bool) -> None:
        keys = {self.row_key(r) for r in self.visible()}
        self._sel = (self._sel | keys) if on else (self._sel - keys)
        self._fill()

    @staticmethod
    def excluded_last(rows: list) -> list:
        """집계에서 제외한 줄은 집계되는 줄 아래로 (순서는 그대로)."""
        return sorted(rows, key=lambda r: bool(getattr(r, "excluded", False)))

    def save_row(self, row) -> None:
        self.ctx.db.save_filing_record(row.record)

    def bulk_set(self, changes: dict, what: str) -> int:
        """체크한 업체의 기록을 한 번에 바꾼다 (예: {'filed': True}). 바꾼 수."""
        rows = self.checked_rows()
        if not rows:
            return 0
        if set(changes) & {"filed", "delivered", "paid"}:        # 반기 업체는 신고 달(1·7월)에만 신고·전달·납부
            rows = [r for r in rows if not getattr(r, "half_off", False)]
            if not rows:
                QMessageBox.information(self, "신고 리스트", "체크한 곳은 반기 신고 업체라 이 달은 신고 · 전달 · 납부가 없습니다.")
                return 0
        for r in rows:
            for k, v in changes.items():
                setattr(r.record, k, v)
            self.save_row(r)
        self.ctx.notify.emit(f"체크한 {len(rows)}곳을 {what} 처리했습니다.")
        self.refresh()
        return len(rows)

    # ---------- 상호명: 한 번 누르면 상세, 두 번 누르면 집계 제외 ----------
    def _name_clicked(self, r: int, col: int) -> None:
        if col != self.name_col or not 0 <= r < len(self.shown):
            return
        self._pending = self.shown[r]
        self._click_timer.start(QApplication.styleHints().mouseDoubleClickInterval())

    def _name_double_clicked(self, r: int, col: int) -> None:
        if col != self.name_col or not 0 <= r < len(self.shown):
            return
        self._click_timer.stop()
        self._pending = None
        self.toggle_exclude(self.shown[r])

    def _open_pending(self) -> None:
        row, self._pending = self._pending, None
        if row is not None:
            self.open_detail(row)

    def toggle_exclude(self, row) -> None:
        row.record.excluded = not row.record.excluded
        self.save_row(row)
        self.ctx.notify.emit(f"{row.name}: " + ("집계에서 제외했습니다." if row.record.excluded
                                                 else "다시 집계에 넣었습니다."))
        QTimer.singleShot(0, self.refresh)


COLS = ["", "상호명", "대표자", "사업자번호", "구분", "원천구분", "급여일"] + W.KINDS + [""] + [t for _k, t in W.STEPS]
C_SEL = 0                   # 맨 앞 선택 체크 칸
C_NAME, C_REP, C_BIZ, C_TYPE, C_WHT, C_PAY = 1, 2, 3, 4, 5, 6
C_KIND0 = 7
C_SEP = C_KIND0 + len(W.KINDS)
C_STEP0 = C_SEP + 1
C_END = C_STEP0 + len(W.STEPS)        # 신고·전달·납부 다음 (메모 칸은 없앰)


class MonthPicker(QFrame):
    """달 고르기 캘린더 (팝업): 왼쪽 연도 목록 + ◀ 2027년 ▶ + 1월~12월. 연도 → 달 순서로 눌러 한 번에 이동."""
    picked = Signal(str)

    def __init__(self, month: str, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("MonthPicker")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setStyleSheet(
            f"QFrame#MonthPicker {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER_STRONG}; border-radius: 10px; }}"
            f"QPushButton[mp=\"m\"] {{ border: 1px solid transparent; border-radius: 8px; padding: 6px 0px; background: transparent; }}"
            f"QPushButton[mp=\"m\"]:hover {{ background: {theme.HOVER}; }}"
            f"QPushButton[mp=\"m\"]:checked {{ background: {theme.PRIMARY_LIGHT}; border-color: {theme.PRIMARY_FILL}; font-weight: 700; }}"
            f"QPushButton[mp=\"m\"][today=\"true\"] {{ color: {theme.PRIMARY}; font-weight: 700; }}")
        self.month = month
        self.year = int(month[:4])
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 12)
        outer.setSpacing(12)
        # 왼쪽: 연도 목록 (눌러서 바로 그 해로)
        from PySide6.QtWidgets import QListWidget
        self.year_list = QListWidget()
        self.year_list.setObjectName("MonthPickerYears")
        self.year_list.setFixedWidth(84)
        self.year_list.setStyleSheet(
            f"QListWidget#MonthPickerYears {{ border: none; border-right: 1px solid {theme.BORDER}; background: transparent; outline: 0; }}"
            f"QListWidget#MonthPickerYears::item {{ padding: 5px 8px; border-radius: 6px; }}"
            f"QListWidget#MonthPickerYears::item:selected {{ background: {theme.PRIMARY_LIGHT}; color: {theme.TEXT}; font-weight: 700; }}")
        base_y = int(month[:4])
        this_y = date.today().year
        self._years = list(range(min(base_y, this_y) - 5, max(base_y, this_y) + 2))
        for y in self._years:
            self.year_list.addItem(f"{y}년")
        self.year_list.currentRowChanged.connect(
            lambda r: self.set_year(self._years[r]) if 0 <= r < len(self._years) else None)
        outer.addWidget(self.year_list)
        lay = QVBoxLayout()
        lay.setSpacing(8)
        outer.addLayout(lay)
        head = QHBoxLayout()
        prev_b = _flat_icon_button("chev-left", "이전 해")
        next_b = _flat_icon_button("chev-right", "다음 해")
        prev_b.clicked.connect(lambda: self.set_year(self.year - 1))
        next_b.clicked.connect(lambda: self.set_year(self.year + 1))
        self.year_lb = label("", "cardTitle")
        self.year_lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(prev_b)
        head.addWidget(self.year_lb, 1)
        head.addWidget(next_b)
        lay.addLayout(head)
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout()
        grid.setSpacing(4)
        self.buttons: list[QPushButton] = []
        for m in range(1, 13):
            b = QPushButton(f"{m}월")
            b.setProperty("mp", "m")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumWidth(56)
            b.clicked.connect(lambda _c=False, m=m: self._pick(m))
            grid.addWidget(b, (m - 1) // 4, (m - 1) % 4)
            self.buttons.append(b)
        lay.addLayout(grid)
        self.set_year(self.year)

    def set_year(self, year: int) -> None:
        self.year = year
        self.year_lb.setText(f"{year}년")
        if year in self._years and self.year_list.currentRow() != self._years.index(year):
            self.year_list.blockSignals(True)
            self.year_list.setCurrentRow(self._years.index(year))
            self.year_list.scrollToItem(self.year_list.currentItem())
            self.year_list.blockSignals(False)
        today = R.month_str(date.today())
        for m, b in enumerate(self.buttons, 1):
            key = f"{year}-{m:02d}"
            b.setChecked(key == self.month)
            b.setProperty("today", key == today)
            b.style().unpolish(b)
            b.style().polish(b)

    def _pick(self, m: int) -> None:
        self.picked.emit(f"{self.year}-{m:02d}")
        self.close()


class MonthBar(QWidget):
    """제목 줄에 붙는 달 고르기: ◀ [2027년 3월 ▾] ▶ · 이번 달. 가운데를 누르면 연도별 달 캘린더."""
    changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.month = R.month_str(date.today())
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        prev_b = _flat_icon_button("chev-left", "이전 달")
        next_b = _flat_icon_button("chev-right", "다음 달")
        prev_b.clicked.connect(lambda: self.changed.emit(R.shift_month(self.month, -1)))
        next_b.clicked.connect(lambda: self.changed.emit(R.shift_month(self.month, 1)))
        self.pick_btn = QPushButton()
        self.pick_btn.setProperty("flat", True)
        self.pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_btn.setToolTip("눌러서 연도별 달 캘린더에서 고르기")
        self.pick_btn.setIcon(icons.icon("calendar", theme.TEXT_SUB, 15))
        self.pick_btn.setStyleSheet("font-weight: 700;")
        self.pick_btn.clicked.connect(self.open_picker)
        for w in (prev_b, self.pick_btn, next_b):
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addSpacing(4)
        this_b = QPushButton("이번 달")
        this_b.setCursor(Qt.CursorShape.PointingHandCursor)
        this_b.clicked.connect(lambda: self.changed.emit(R.month_str(date.today())))
        lay.addWidget(this_b, 0, Qt.AlignmentFlag.AlignVCenter)
        self.picker: Optional[MonthPicker] = None
        self.set_month(self.month)

    @property
    def lb(self) -> QPushButton:          # 예전 이름 (글자 확인용)
        return self.pick_btn

    def set_month(self, month: str) -> None:
        self.month = month
        self.pick_btn.setText(f"{int(month[:4])}년 {int(month[5:7])}월")

    def open_picker(self) -> MonthPicker:
        self.picker = MonthPicker(self.month, self)
        self.picker.picked.connect(self.changed.emit)
        self.picker.adjustSize()
        self.picker.move(self.pick_btn.mapToGlobal(self.pick_btn.rect().bottomLeft()))
        self.picker.show()
        return self.picker


def nav_row(w: QWidget) -> QHBoxLayout:
    """카드 맨 위 기간 선택 줄."""
    row = QHBoxLayout()
    row.setContentsMargins(12, 0, 12, 0)
    row.addWidget(w)
    row.addStretch(1)
    return row


class WithholdingPanel(ListToolsMixin, TaxPanel):
    """원천세: 신고·전달·납부 현황 보드 + 거래처 목록."""

    def _build(self) -> None:
        self.rows: list[W.WhtRow] = []
        self.shown: list[W.WhtRow] = []
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ---- 신고 대상 · 신고 · 전달 · 납부 현황 (목록 위 큰 한 칸) ----
        board = QFrame()
        board.setObjectName("StatTile")
        board.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        stats = QHBoxLayout(board)
        stats.setContentsMargins(4, 2, 4, 2)
        stats.setSpacing(0)
        self.t_total = StatTile("신고 대상")
        self.t_filed = StatTile("신고")
        self.t_delivered = StatTile("전달")
        self.t_paid = StatTile("납부")
        for i, t in enumerate((self.t_total, self.t_filed, self.t_delivered, self.t_paid)):
            if i:
                line = QFrame()
                line.setObjectName("StatDivider")
                line.setFixedWidth(1)
                stats.addWidget(line)
            stats.addWidget(t, 1)
        self.stat_board = board
        lay.addWidget(board)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.month_bar = MonthBar()
        self.month_bar.changed.connect(self.month_changed.emit)
        head.addWidget(self.month_bar)
        head.addSpacing(10)
        self.title = label("", "cardTitle")
        head.addWidget(self.title)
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
        self.add_btn = QPushButton(" 추가")
        self.add_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.add_btn.setProperty("primary", True)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setToolTip("신고 리스트에 업체 추가 (등록된 거래처 또는 직접 입력)")
        self.add_btn.clicked.connect(lambda: self.add_target())
        self._init_list_tools(head, self.step_actions())
        head.addWidget(self.add_btn)
        card.body.addLayout(head)
        card.body.addWidget(label("  원천신고유형이 신고안함이 아닌 거래처(반기는 1 · 7월만)와 ‘추가’로 넣은 업체가 보입니다. "
                                  "상호명을 누르면 상세 · 급여일, 두 번 누르면 집계 제외(다시 두 번 누르면 포함), "
                                  "체크 칸은 눌러서 바꿉니다.", "muted"))
        self.table = make_check_table(COLS, [C_NAME, C_REP, C_BIZ, C_TYPE, C_WHT, C_PAY],
                                      list(range(C_KIND0, C_SEP)) + list(range(C_STEP0, C_END)), [C_SEP],
                                      select_col=C_SEL)
        self.table._info_cols = [C_REP, C_BIZ, C_TYPE, C_WHT]      # 내용에 맞춘 폭
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.cellDoubleClicked.connect(self._name_double_clicked)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)

    # ---------- 데이터 ----------
    def refresh(self) -> None:
        self.month_bar.set_month(self.month)
        self.rows = W.rows_for_month(self.ctx.db, self.month)
        m = int(self.month[5:7])
        pm = int(R.shift_month(self.month, -1)[5:7])
        self.title.setText(f"{pm}월 지급분")
        self._update_stats()
        self._fill()

    def _update_stats(self) -> None:
        s = W.summarize(self.rows)
        extra = [f"제외 {s.excluded}"] if s.excluded else []
        if s.half_off:
            extra.append(f"반기 {s.half_off}")
        self.t_total.set(s.total, s.total, f"{s.total}곳" + (f"  ({' · '.join(extra)})" if extra else ""))
        self.t_total.setToolTip("반기 신고 업체는 1월 · 7월 신고분에만 집계합니다" if s.half_off else "")
        self.t_filed.set(s.filed, s.total)
        self.t_delivered.set(s.delivered, s.total)
        self.t_paid.set(s.paid, s.total)

    def visible(self) -> list[W.WhtRow]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if ((mode == "미완료" and (r.done or r.excluded or getattr(r, "half_off", False)))
                    or (mode == "완료" and not r.done)):
                continue
            if q and q not in "".join(r.name.split()).casefold() and q not in r.rep_name.casefold():
                continue
            out.append(r)
        return self.excluded_last(out)

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        apply_table_font(t)
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        center = Qt.AlignmentFlag.AlignCenter
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        check = fixed | Qt.ItemFlag.ItemIsUserCheckable
        for i, row in enumerate(rows):
            c, rec = row.client, row.record
            name = QTableWidgetItem(row.name + ("  (집계 제외)" if row.excluded else "  (반기)" if row.half_off else ""))
            name.setFlags(fixed)
            name.setFont(bold)
            tip = f"{row.name}\n대표자 {row.rep_name}"
            if c is not None:
                tip += f"\n원천신고유형 {c.wht_type}"
            else:
                tip += "\n(직접 추가한 업체)"
            if row.half_off:
                tip += "\n반기 신고: 1월 · 7월 신고분에만 신고 · 전달 · 납부 (이 달은 소득 체크만, 집계 안 함)"
            if row.target.memo:
                tip += "\n\n" + row.target.memo
            name.setToolTip(tip + "\n\n누르면 상세 · 급여일 / 두 번 누르면 집계 " + ("포함" if row.excluded else "제외"))
            t.setItem(i, C_SEL, self.sel_item(row))
            t.setItem(i, C_NAME, name)
            rep = QTableWidgetItem(row.rep_name)
            rep.setFlags(fixed)
            t.setItem(i, C_REP, rep)
            if c is not None:
                from ...core.validators import format_biz_no
                info = (format_biz_no(c.biz_no), c.client_type or "-", c.wht_type or "-")
            else:
                info = ("-", "-", "-")
            for col, v in zip((C_BIZ, C_TYPE, C_WHT), info):
                x = QTableWidgetItem(v)
                x.setFlags(fixed)
                if v == "-":
                    x.setForeground(muted)
                t.setItem(i, col, x)
            pay = QTableWidgetItem(W.payday_text(row.payday) or "-")
            pay.setFlags(fixed)
            pay.setTextAlignment(center)
            if not row.payday:
                pay.setForeground(muted)
            pay.setToolTip("상호명을 누르면 급여일 입력")
            t.setItem(i, C_PAY, pay)
            for k, kind in enumerate(W.KINDS):
                it = QTableWidgetItem("")
                it.setFlags(check)
                it.setCheckState(Qt.CheckState.Checked if kind in rec.kinds else Qt.CheckState.Unchecked)
                it.setToolTip(kind)
                t.setItem(i, C_KIND0 + k, it)
            t.setItem(i, C_SEP, sep_item())
            for k, (attr, text) in enumerate(W.STEPS):
                it = QTableWidgetItem("")
                if row.half_off:             # 반기 업체: 1월 · 7월 신고분에만 신고 · 전달 · 납부
                    it.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    it.setToolTip(f"{text} — 반기 신고 업체는 1월 · 7월 신고분에만")
                else:
                    it.setFlags(check)
                    it.setToolTip(text)
                it.setCheckState(Qt.CheckState.Checked if getattr(rec, attr) else Qt.CheckState.Unchecked)
                t.setItem(i, C_STEP0 + k, it)
            if row.done or row.excluded or row.half_off:
                for col in (C_NAME, C_REP, C_BIZ, C_TYPE, C_WHT, C_PAY):
                    t.item(i, col).setForeground(muted)
        self._filling = False
        fit_columns(t)
        total = len(self.rows)
        self.count_lb.setText(f"{len(rows)}곳" if len(rows) == total else f"{len(rows)}곳 / 전체 {total}곳")
        if not self.rows:
            self.empty.setText("원천세 신고 리스트가 비어 있습니다.\n"
                               "거래처의 원천신고유형을 정하거나(신고안함 제외), 오른쪽 위 ‘추가’로 넣으세요.")
        else:
            self.empty.setText(empty_text(self.view_seg.value(), bool(self.search.text().strip())))
        show_rows(t, self.empty, bool(rows), bool(self.rows))
        self.update_tools_label()

    # ---------- 동작 ----------
    def _on_cell_clicked(self, r: int, col: int) -> None:
        self._name_clicked(r, col)           # 한 번: 상세 (두 번 누르면 집계 제외)

    def open_detail(self, row: W.WhtRow) -> None:
        dlg = TargetDialog(row, self.month, self)
        if dlg.exec():
            self.apply_detail(dlg)

    def apply_detail(self, dlg: "TargetDialog") -> None:
        row = dlg.row
        if dlg.removed:
            self.ctx.db.delete_filing_target(row.target.id)
            self.ctx.notify.emit(f"{row.name}을(를) {self.tax} 신고 리스트에서 뺐습니다.")
        else:
            self.ctx.db.save_filing_target(row.target)
            self.ctx.db.save_filing_record(row.record)
        QTimer.singleShot(0, self.refresh)

    def set_payday(self, row: W.WhtRow, value: str) -> None:
        row.target.pay_day = value
        self.ctx.db.save_filing_target(row.target)
        QTimer.singleShot(0, self.refresh)

    def add_target(self, result: Optional[tuple] = None) -> None:
        """신고 리스트에 업체 추가. result = (거래처 id, 상호명, 대표자) 를 주면 창 없이."""
        if result is None:
            existing = {r.client.id for r in self.rows if r.client is not None}
            dlg = AddTargetDialog(self.tax, self.ctx.db.list_clients(), existing, self)
            if not dlg.exec() or dlg.result_target is None:
                return
            result = dlg.result_target
        cid, name, rep = result
        from ...core.models import FilingTarget
        self.ctx.db.save_filing_target(FilingTarget(tax=self.tax, client_id=cid, name=name, rep_name=rep))
        self.ctx.notify.emit(f"{self.tax} 신고 리스트에 추가했습니다.")
        QTimer.singleShot(0, self.refresh)

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.shown):
            return
        if self.handle_sel(it):
            return
        row = self.shown[it.row()]
        rec, col = row.record, it.column()
        if C_KIND0 <= col < C_SEP:
            kind = W.KINDS[col - C_KIND0]
            on = _checked(it.checkState())
            kinds = [k for k in rec.kinds if k != kind] + ([kind] if on else [])
            rec.kinds = [k for k in W.KINDS if k in kinds]
        elif C_STEP0 <= col < C_END and not row.half_off:      # 반기 업체는 신고 달에만
            setattr(rec, W.STEPS[col - C_STEP0][0], _checked(it.checkState()))
        else:
            return
        self.ctx.db.save_filing_record(rec)
        row.saved = True
        QTimer.singleShot(0, self._after_change)

    def _after_change(self) -> None:
        self._update_stats()
        if self.view_seg.value() != "전체":
            self._fill()


# ======================= 지급명세서 (월별) =======================
PCOLS = ["", "상호명", "대표자"] + W.PS_KINDS + ["근로내용"]      # 근로내용 앞 구분선 · 메모 칸은 없앰
P_SEL = 0
P_NAME, P_REP = 1, 2
P_KIND0 = 3
P_FILED = P_KIND0 + len(W.PS_KINDS)     # '근로내용' 체크 (저장은 예전 '제출'과 같은 칸)


class PsDetailDialog(QDialog):
    """지급명세서 리스트 상세: 업체 정보 · 이 달 집계에서 제외 · (직접 추가한 줄은) 리스트에서 빼기."""

    def __init__(self, row: W.PsRow, month: str, parent=None):
        super().__init__(parent)
        self.row = row
        self.removed = False
        self.setWindowTitle("지급명세서 리스트 상세")
        self.setMinimumWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label(row.name, "cardTitle"))
        form = QFormLayout()
        form.setSpacing(8)
        c = row.client
        if c is not None:
            from ...core.validators import format_biz_no
            for k, v in (("대표자", c.rep_name), ("사업자번호", format_biz_no(c.biz_no)),
                         ("구분 · 상태", f"{c.client_type} · {c.status}"), ("소득 종류", ", ".join(c.income_types) or "-")):
                form.addRow(label(k, "muted"), QLabel(v))
        else:
            form.addRow(label("대표자", "muted"), QLabel(row.rep_name or "-"))
        form.addRow(label("이 달 소득", "muted"), QLabel(", ".join(row.kinds) or "-"))
        lay.addLayout(form)
        lay.addWidget(label("원천세 리스트에서 근로 · 일용 · 사업 · 기타를 체크해 자동으로 올라온 업체입니다."
                            if row.derived else "지급명세서 리스트에 직접 넣은 업체입니다.", "muted"))
        self.exclude = QCheckBox(f"{int(month[5:7])}월 집계에서 제외")
        self.exclude.setChecked(row.record.excluded)
        lay.addWidget(self.exclude)
        btns = QHBoxLayout()
        if not row.derived:
            remove = QPushButton(" 리스트에서 빼기")
            remove.setIcon(icons.icon("trash", theme.DANGER))
            remove.setProperty("danger", True)
            remove.clicked.connect(self._remove)
            btns.addWidget(remove)
        btns.addStretch(1)
        cancel = QPushButton(" 취소")
        cancel.setIcon(icons.icon("x", theme.TEXT_SUB))
        cancel.clicked.connect(self.reject)
        ok = QPushButton(" 저장")
        ok.setIcon(icons.icon("check", theme.ON_PRIMARY))
        ok.setProperty("primary", True)
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _save(self) -> None:
        self.row.record.excluded = self.exclude.isChecked()
        self.accept()

    def _remove(self) -> None:
        if QMessageBox.question(self, "리스트에서 빼기", f"‘{self.row.name}’을(를) 지급명세서 리스트에서 뺄까요?"
                                ) == QMessageBox.StandardButton.Yes:
            self.removed = True
            self.accept()


class PsMonthlyPanel(ListToolsMixin, TaxPanel):
    """지급명세서 월별: 원천세에서 근로·일용·사업·기타를 체크한 업체가 자동으로 + 직접 추가."""

    def _build(self) -> None:
        self.rows: list[W.PsRow] = []
        self.shown: list[W.PsRow] = []
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        board = QFrame()
        board.setObjectName("StatTile")
        board.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        stats = QHBoxLayout(board)
        stats.setContentsMargins(4, 2, 4, 2)
        stats.setSpacing(0)
        self.t_total = StatTile("신고 대상")
        self.t_kinds = {k: StatTile(k) for k in W.PS_KINDS}      # 소득별 제출 / 신고 대상
        self.t_filed = StatTile("근로내용")
        for i, t in enumerate([self.t_total] + list(self.t_kinds.values()) + [self.t_filed]):
            if i:
                line = QFrame()
                line.setObjectName("StatDivider")
                line.setFixedWidth(1)
                stats.addWidget(line)
            stats.addWidget(t, 1)
        self.stat_board = board
        lay.addWidget(board)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.month_bar = MonthBar()
        self.month_bar.changed.connect(self.month_changed.emit)
        head.addWidget(self.month_bar)
        head.addSpacing(10)
        self.title = label("", "cardTitle")
        head.addWidget(self.title)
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
        self.add_btn = QPushButton(" 추가")
        self.add_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.add_btn.setProperty("primary", True)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(lambda: self.add_target())
        self._init_list_tools(head, [
            ("체크한 곳 신고 대상 소득 모두 제출 체크", lambda: self.bulk_submit(True)),
            ("체크한 곳 소득 제출 체크 모두 해제", lambda: self.bulk_submit(False)),
            None,
            ("체크한 곳 근로내용 체크", lambda: self.bulk_set({"filed": True}, "근로내용 체크")),
            ("체크한 곳 근로내용 해제", lambda: self.bulk_set({"filed": False}, "근로내용 해제")),
            None,
            ("체크한 곳 집계에서 제외", lambda: self.bulk_set({"excluded": True}, "집계 제외")),
            ("체크한 곳 다시 집계에 포함", lambda: self.bulk_set({"excluded": False}, "집계 포함"))])
        head.addWidget(self.add_btn)
        card.body.addLayout(head)
        card.body.addWidget(label("  월별(간이지급명세서 · 일용근로소득): 원천세 리스트에서 같은 달에 근로 · 일용 · 사업 · 기타를 "
                                  "체크한 업체가 자동으로 올라오고, 원천세에서 체크한 소득 칸만 눌러서 제출 체크할 수 있습니다. "
                                  "상호명을 누르면 상세, 두 번 누르면 집계 제외.", "muted"))
        self.table = make_check_table(PCOLS, [P_NAME, P_REP], list(range(P_KIND0, P_FILED)) + [P_FILED], [],
                                      select_col=P_SEL)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.cellDoubleClicked.connect(self._name_double_clicked)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)

    def refresh(self) -> None:
        self.month_bar.set_month(self.month)
        self.rows = W.ps_rows_for_month(self.ctx.db, self.month)
        m = int(self.month[5:7])
        pm = int(R.shift_month(self.month, -1)[5:7])
        self.title.setText(f"{pm}월 지급분")
        self._update_stats()
        self._fill()

    def _update_stats(self) -> None:
        s = W.ps_summarize(self.rows)
        self.t_total.set(s.submitted, s.targets, f"{s.targets}건 · {s.total}곳"
                         + (f"  (제외 {s.excluded})" if s.excluded else ""))
        self.t_total.setToolTip("신고 대상 = 근로 · 일용 · 사업 · 기타를 모두 더한 수\n"
                                + " · ".join(f"{k} {s.kind_total[k]}" for k in W.PS_KINDS))
        for k, tile in self.t_kinds.items():
            tile.set(s.kind_done[k], s.kind_total[k])
            tile.setToolTip(f"{k}: 제출 체크 {s.kind_done[k]} / 신고 대상 {s.kind_total[k]}")
        self.t_filed.set(s.filed, s.total)

    def visible(self) -> list[W.PsRow]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if ((mode == "미완료" and (r.done or r.excluded or getattr(r, "half_off", False)))
                    or (mode == "완료" and not r.done)):
                continue
            if q and q not in "".join(r.name.split()).casefold() and q not in r.rep_name.casefold():
                continue
            out.append(r)
        return self.excluded_last(out)

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        bold = theme.sized(QApplication.font(), 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        apply_table_font(t)
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        check = fixed | Qt.ItemFlag.ItemIsUserCheckable
        for i, row in enumerate(rows):
            name = QTableWidgetItem(row.name + ("  (집계 제외)" if row.excluded else ""))
            name.setFlags(fixed)
            name.setFont(bold)
            name.setToolTip(f"{row.name}\n대표자 {row.rep_name}\n"
                            + ("원천세 리스트에서 자동" if row.derived else "직접 넣은 업체")
                            + "\n\n누르면 상세 / 두 번 누르면 집계 " + ("포함" if row.excluded else "제외"))
            t.setItem(i, P_SEL, self.sel_item(row))
            t.setItem(i, P_NAME, name)
            rep = QTableWidgetItem(row.rep_name)
            rep.setFlags(fixed)
            t.setItem(i, P_REP, rep)
            targets = row.kinds
            for k, kind in enumerate(W.PS_KINDS):
                it = QTableWidgetItem("")
                active = kind in targets or not row.derived     # 자동 줄: 원천세에서 체크한 소득만 활성화
                it.setFlags(check if active else Qt.ItemFlag.ItemIsSelectable)
                it.setCheckState(Qt.CheckState.Checked if kind in row.record.kinds and active
                                 else Qt.CheckState.Unchecked)
                if not active:
                    it.setToolTip(f"{kind} — 원천세 리스트에서 체크하지 않은 소득")
                else:
                    it.setToolTip(f"{kind} 제출 체크" + (" (원천세 리스트에서 체크한 소득)" if row.derived else ""))
                t.setItem(i, P_KIND0 + k, it)
            f = QTableWidgetItem("")
            f.setFlags(check)
            f.setCheckState(Qt.CheckState.Checked if row.record.filed else Qt.CheckState.Unchecked)
            f.setToolTip("근로내용")
            t.setItem(i, P_FILED, f)
            if row.done or row.excluded:
                for col in (P_NAME, P_REP):
                    t.item(i, col).setForeground(muted)
        self._filling = False
        fit_columns(t)
        total = len(self.rows)
        self.count_lb.setText(f"{len(rows)}곳" if len(rows) == total else f"{len(rows)}곳 / 전체 {total}곳")
        self.empty.setText("이 달 지급명세서(월별) 대상이 없습니다.\n원천세 리스트에서 근로 · 일용 · 사업 · 기타를 체크하거나, "
                           "오른쪽 위 ‘추가’로 넣으세요." if not self.rows
                           else empty_text(self.view_seg.value(), bool(self.search.text().strip())))
        show_rows(t, self.empty, bool(rows), bool(self.rows))
        self.update_tools_label()

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.shown):
            return
        if self.handle_sel(it):
            return
        row = self.shown[it.row()]
        col = it.column()
        if P_KIND0 <= col < P_FILED:
            kind = W.PS_KINDS[col - P_KIND0]
            if row.derived and kind not in row.kinds:          # 원천세에서 체크하지 않은 소득은 비활성
                return
            kinds = [k for k in row.record.kinds if k != kind] + ([kind] if _checked(it.checkState()) else [])
            row.record.kinds = [k for k in W.PS_KINDS if k in kinds]
        elif col == P_FILED:
            row.record.filed = _checked(it.checkState())
        else:
            return
        W.ensure_ps_target(self.ctx.db, row)
        self.ctx.db.save_filing_record(row.record)
        QTimer.singleShot(0, self._after_change)

    def _after_change(self) -> None:
        self._update_stats()
        if self.view_seg.value() != "전체":
            self._fill()

    def _on_cell_clicked(self, r: int, col: int) -> None:
        self._name_clicked(r, col)           # 한 번: 상세 (두 번 누르면 집계 제외)

    def open_detail(self, row: W.PsRow) -> None:
        dlg = PsDetailDialog(row, self.month, self)
        if dlg.exec():
            self.apply_detail(dlg)

    def save_row(self, row: W.PsRow) -> None:
        W.ensure_ps_target(self.ctx.db, row)        # 자동으로 올라온 줄은 처음 고칠 때 대상을 만든다
        self.ctx.db.save_filing_record(row.record)

    def bulk_submit(self, on: bool) -> int:
        """체크한 업체의 신고 대상 소득(원천세에서 체크한 소득)을 모두 제출 체크 / 해제."""
        rows = self.checked_rows()
        if not rows:
            return 0
        for r in rows:
            r.record.kinds = list(r.kinds) if on else []
            self.save_row(r)
        self.ctx.notify.emit(f"체크한 {len(rows)}곳의 소득 제출 체크를 " + ("모두 했습니다." if on else "해제했습니다."))
        self.refresh()
        return len(rows)

    def apply_detail(self, dlg: "PsDetailDialog") -> None:
        row = dlg.row
        if dlg.removed and row.target is not None:
            self.ctx.db.delete_filing_target(row.target.id)
        else:
            W.ensure_ps_target(self.ctx.db, row)
            self.ctx.db.save_filing_record(row.record)
        QTimer.singleShot(0, self.refresh)

    def add_target(self, result: Optional[tuple] = None) -> None:
        if result is None:
            existing = {r.client.id for r in self.rows if r.client is not None}
            dlg = AddTargetDialog("지급명세서", self.ctx.db.list_clients(), existing, self)
            if not dlg.exec() or dlg.result_target is None:
                return
            result = dlg.result_target
        cid, name, rep = result
        from ...core.models import FilingTarget
        self.ctx.db.save_filing_target(FilingTarget(tax="지급명세서", client_id=cid, name=name, rep_name=rep))
        self.ctx.notify.emit("지급명세서 리스트에 추가했습니다.")
        QTimer.singleShot(0, self.refresh)


# ======================= 지급명세서 (연간) =======================
ACOLS = ["", "상호명", "대표자"] + W.PS_ANNUAL_KINDS
A_SEL = 0
A_NAME, A_REP = 1, 2
A_KIND0 = 3
A_END = A_KIND0 + len(W.PS_ANNUAL_KINDS)


class PsAnnualPanel(ListToolsMixin, TaxPanel):
    """지급명세서 연간: 그 귀속연도 월별 리스트에 한 번이라도 신고내역이 있던 업체 · 소득별 제출 체크."""

    def _build(self) -> None:
        self.rows: list[W.PsAnnualRow] = []
        self.shown: list[W.PsAnnualRow] = []
        self.year: Optional[int] = None          # None 이면 달에 맞춰 (1~3월 → 전년 귀속)
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        card = Card(margins=(8, 14, 8, 8), spacing=8)
        # 연도 선택 (신고 관리 맨 위, 달 고르기 자리에 들어감)
        self.year_bar = QWidget()
        yb = QHBoxLayout(self.year_bar)
        yb.setContentsMargins(0, 0, 0, 0)
        yb.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "이전 해")
        next_b = _flat_icon_button("chev-right", "다음 해")
        prev_b.clicked.connect(lambda: self.set_year(self.cur_year() - 1))
        next_b.clicked.connect(lambda: self.set_year(self.cur_year() + 1))
        self.year_lb = label("", "cardTitle")
        for w in (prev_b, self.year_lb, next_b):
            yb.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.title = label("", "cardTitle")
        head.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        self.count_lb = label("", "count")
        head.addWidget(self.count_lb)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("상호명·대표자 검색")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(240)
        self.search.textChanged.connect(lambda _t: self._fill())
        head.addWidget(self.search)
        self._init_list_tools(head, [
            ("체크한 곳 월별 소득을 연간 제출로 체크", lambda: self.bulk_from_monthly()),
            ("체크한 곳 연간 제출 체크 모두 해제", lambda: self.bulk_kinds(clear=True))])
        card.body.addLayout(nav_row(self.year_bar))
        card.body.addLayout(head)
        card.body.addWidget(label("  그 해 귀속 월별 지급명세서 리스트에 한 번이라도 신고내역이 있던 업체가 자동으로 올라옵니다. "
                                  "제출한 소득 칸을 눌러 체크하세요.", "muted"))
        self.table = make_check_table(ACOLS, [A_NAME, A_REP], list(range(A_KIND0, A_END)), [], select_col=A_SEL)
        self.table.itemChanged.connect(self._on_item_changed)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)

    def cur_year(self) -> int:
        return self.year if self.year is not None else W.default_annual_year(self.month)

    def set_year(self, year: int) -> None:
        self.year = year
        self.refresh()

    def set_month(self, month: str) -> None:
        if month != self.month:
            self.year = None                     # 달을 옮기면 그 달에 맞는 귀속연도로
        self.month = month

    def refresh(self) -> None:
        y = self.cur_year()
        self.rows = W.ps_annual_rows(self.ctx.db, y)
        self.year_lb.setText(f"{y}년 귀속")
        self.title.setText(f"{y}년 귀속 연간 지급명세서")
        self._fill()

    def visible(self) -> list[W.PsAnnualRow]:
        q = "".join(self.search.text().split()).casefold()
        return [r for r in self.rows
                if not q or q in "".join(r.name.split()).casefold() or q in r.rep_name.casefold()]

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        bold = theme.sized(QApplication.font(), 0, bold=True)
        t = self.table
        apply_table_font(t)
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        check = fixed | Qt.ItemFlag.ItemIsUserCheckable
        for i, row in enumerate(rows):
            name = QTableWidgetItem(row.name)
            name.setFlags(fixed)
            name.setFont(bold)
            months = ", ".join(f"{int(m[5:7])}월" for m in row.months) or "-"
            name.setToolTip(f"{row.name}\n대표자 {row.rep_name}\n월별 신고내역: {months}"
                            + (f"\n월별 소득: {', '.join(row.monthly_kinds)}" if row.monthly_kinds else ""))
            t.setItem(i, A_SEL, self.sel_item(row))
            t.setItem(i, A_NAME, name)
            rep = QTableWidgetItem(row.rep_name)
            rep.setFlags(fixed)
            t.setItem(i, A_REP, rep)
            for k, kind in enumerate(W.PS_ANNUAL_KINDS):
                it = QTableWidgetItem("")
                it.setFlags(check)
                it.setCheckState(Qt.CheckState.Checked if kind in row.record.kinds else Qt.CheckState.Unchecked)
                it.setToolTip(f"{kind} 연간 지급명세서")
                t.setItem(i, A_KIND0 + k, it)
        self._filling = False
        fit_columns(t)
        total = len(self.rows)
        self.count_lb.setText(f"{len(rows)}곳" if len(rows) == total else f"{len(rows)}곳 / 전체 {total}곳")
        self.empty.setText(f"{self.cur_year()}년 귀속 월별 지급명세서에 신고내역이 있는 업체가 없습니다."
                           if not self.rows else "조건에 맞는 업체가 없습니다.")
        show_rows(t, self.empty, bool(rows), bool(self.rows))
        self.update_tools_label()

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.shown):
            return
        if self.handle_sel(it):
            return
        col = it.column()
        if not A_KIND0 <= col < A_END:
            return
        row = self.shown[it.row()]
        kind = W.PS_ANNUAL_KINDS[col - A_KIND0]
        kinds = [k for k in row.record.kinds if k != kind] + ([kind] if _checked(it.checkState()) else [])
        row.record.kinds = kinds
        row.record.month = W.annual_key(self.cur_year())
        W.save_annual(self.ctx.db, row)

    # 월별 소득 → 연간 지급명세서 소득 (일용은 연간 제출이 없음)
    _FROM_MONTHLY = {"근로": "근로", "사업": "사업", "기타": "기타"}

    def bulk_from_monthly(self) -> int:
        rows = self.checked_rows()
        if not rows:
            return 0
        for r in rows:
            add = [self._FROM_MONTHLY[k] for k in r.monthly_kinds if k in self._FROM_MONTHLY]
            r.record.kinds = list(dict.fromkeys(list(r.record.kinds) + add))
            r.record.month = W.annual_key(self.cur_year())
            W.save_annual(self.ctx.db, r)
        self.ctx.notify.emit(f"체크한 {len(rows)}곳의 월별 소득을 연간 제출로 체크했습니다.")
        self.refresh()
        return len(rows)

    def bulk_kinds(self, clear: bool = True) -> int:
        rows = self.checked_rows()
        if not rows:
            return 0
        for r in rows:
            r.record.kinds = []
            r.record.month = W.annual_key(self.cur_year())
            W.save_annual(self.ctx.db, r)
        self.ctx.notify.emit(f"체크한 {len(rows)}곳의 연간 제출 체크를 해제했습니다.")
        self.refresh()
        return len(rows)


class PaymentStatementPanel(TaxPanel):
    """지급명세서: 월별 / 연간 전환."""

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.mode_seg = Segment(["월별", "연간"], "월별")
        self.mode_seg.changed.connect(self.set_mode)
        top.addWidget(self.mode_seg)
        top.addStretch(1)
        lay.addLayout(top)
        self.monthly = PsMonthlyPanel(self.ctx, self.tax)
        self.annual = PsAnnualPanel(self.ctx, self.tax)
        self.monthly.month_changed.connect(self.month_changed.emit)
        self.inner = QStackedWidget()
        self.inner.addWidget(self.monthly)
        self.inner.addWidget(self.annual)
        lay.addWidget(self.inner, 1)

    def current(self) -> TaxPanel:
        return self.annual if self.mode_seg.value() == "연간" else self.monthly

    def set_mode(self, mode: str) -> None:
        self.mode_seg.set_value(mode)
        self.inner.setCurrentWidget(self.current())
        self.refresh()

    def set_month(self, month: str) -> None:
        self.month = month
        self.monthly.set_month(month)
        self.annual.set_month(month)

    def refresh(self) -> None:
        self.current().refresh()


# ======================= 부가가치세 · 법인세 · 종합소득세 (공통 신고 리스트) =======================
GCOLS = ["", "상호명", "대표자", "납부 금액", "기납부 금액", ""] + [t for _k, t in W.STEPS]
G_SEL = 0
G_NAME, G_REP, G_PAY, G_PRE, G_SEP = 1, 2, 3, 4, 5
G_STEP0 = 6
NO_PREPAID = {("법인세", "MID"), ("종합소득세", "MID"), ("면세", "REG")}   # 중간예납 · 면세 리스트에는 기납부 금액 칸 없음
NO_AMOUNT = {"면세"}            # 면세 사업장현황신고는 낼 세금이 없어 납부 금액 칸도 없음
G_END = G_STEP0 + len(W.STEPS)        # 메모 칸은 없앰


class TaxListPanel(ListToolsMixin, TaxPanel):
    """부가가치세 · 법인세 · 종합소득세 신고 리스트: 신고 구분(부가세 1기 예정~2기 확정 / 중간예납 · 정기신고) ·
    납부 금액 · 기납부 금액(직전 예정고지 · 중간예납에서 불러오기) · 신고/전달/납부 체크."""

    def _build(self) -> None:
        self.year: Optional[int] = None       # None 이면 달에 맞춰
        self.code: Optional[str] = None
        self.rows: list[W.WhtRow] = []
        self.shown: list[W.WhtRow] = []
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        board = QFrame()
        board.setObjectName("StatTile")
        board.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        stats = QHBoxLayout(board)
        stats.setContentsMargins(4, 2, 4, 2)
        stats.setSpacing(0)
        self.t_total = StatTile("신고 대상")
        self.t_filed = StatTile("신고")
        self.t_delivered = StatTile("전달")
        self.t_paid = StatTile("납부")
        for i, t in enumerate((self.t_total, self.t_filed, self.t_delivered, self.t_paid)):
            if i:
                line = QFrame()
                line.setObjectName("StatDivider")
                line.setFixedWidth(1)
                stats.addWidget(line)
            stats.addWidget(t, 1)
        self.stat_board = board
        lay.addWidget(board)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        # 기간 선택 (신고 관리 맨 위, 달 고르기 자리에 들어감): 귀속연도 ◀ ▶ + 신고 구분
        #   부가가치세: 1기 예정 · 1기 확정 · 2기 예정 · 2기 확정 / 법인세 · 종합소득세: 중간예납 · 정기신고
        self.period_bar = QWidget()
        menu = QHBoxLayout(self.period_bar)
        menu.setContentsMargins(0, 0, 0, 0)
        menu.setSpacing(6)
        prev_y = _flat_icon_button("chev-left", "이전 해")
        next_y = _flat_icon_button("chev-right", "다음 해")
        prev_y.clicked.connect(lambda: self.set_period(self.cur_period()[0] - 1, self.cur_period()[1]))
        next_y.clicked.connect(lambda: self.set_period(self.cur_period()[0] + 1, self.cur_period()[1]))
        self.year_lb = label("", "cardTitle")
        for w in (prev_y, self.year_lb, next_y):
            menu.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        menu.addSpacing(10)
        names = [n for _c, n in W.PERIODS.get(self.tax, [])]
        self.period_seg = Segment(names, names[0] if names else "")
        self.period_seg.changed.connect(self._on_period_seg)
        menu.addWidget(self.period_seg, 0, Qt.AlignmentFlag.AlignVCenter)
        menu.addSpacing(6)
        now_b = QPushButton("이번 신고")
        now_b.setCursor(Qt.CursorShape.PointingHandCursor)
        now_b.setToolTip("오늘 날짜에 맞는 신고로")
        now_b.clicked.connect(lambda: self.set_period(*W.default_period(self.tax, R.month_str(date.today()))))
        menu.addWidget(now_b, 0, Qt.AlignmentFlag.AlignVCenter)
        self.prepaid_btn = QPushButton(" 기납부 불러오기")
        self.prepaid_btn.setIcon(icons.icon("download", theme.TEXT_SUB))
        self.prepaid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prepaid_btn.clicked.connect(lambda: self.pull_prepaid())
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        self.title = label("", "cardTitle")
        head.addWidget(self.title)
        self.count_lb = label("", "count")
        head.addWidget(self.count_lb)
        self.sum_lb = label("", "muted")
        head.addSpacing(8)
        head.addWidget(self.sum_lb)
        head.addSpacing(10)
        self.view_seg = Segment(["전체", "미완료", "완료"], "전체")
        self.view_seg.changed.connect(lambda _v: self._fill())
        head.addWidget(self.view_seg)
        head.addStretch(1)
        head.addWidget(self.prepaid_btn)
        self.search = QLineEdit()
        self.search.setPlaceholderText("상호명·대표자 검색")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMaximumWidth(240)
        self.search.textChanged.connect(lambda _t: self._fill())
        head.addWidget(self.search)
        self.add_btn = QPushButton(" 추가")
        self.add_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.add_btn.setProperty("primary", True)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setToolTip(f"{self.tax} 신고 리스트에 업체 추가 (등록된 거래처 또는 직접 입력)")
        self.add_btn.clicked.connect(lambda: self.add_target())
        self._init_list_tools(head, self.step_actions())
        head.addWidget(self.add_btn)
        card.body.addLayout(nav_row(self.period_bar))
        card.body.addLayout(head)
        rule = {"부가가치세": "부가세 구분이 면세가 아니고 공익법인이 아닌 거래처",
                "면세": "부가세 구분이 면세인 개인 거래처(사업장현황신고)",
                "법인세": "구분이 법인(공익법인 포함)인 거래처",
                "종합소득세": "구분이 개인인 거래처"}.get(self.tax, "거래처")
        card.body.addWidget(label(f"  {rule}(기장 · 신고대리)와 ‘추가’로 넣은 업체가 자동으로 보입니다. "
                                  "상호명을 누르면 상세, 두 번 누르면 집계 제외. 금액은 더블클릭해 적고, "
                                  "체크 칸은 눌러서 바꿉니다.", "muted"))
        self.table = make_check_table(GCOLS, [G_NAME, G_REP], list(range(G_STEP0, G_END)), [G_SEP],
                                      amount_cols=[G_PAY, G_PRE], select_col=G_SEL)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.cellDoubleClicked.connect(self._name_double_clicked)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)

    # ---------- 신고 구분 ----------
    def cur_period(self) -> tuple[int, str]:
        if self.year is None or self.code is None:
            return W.default_period(self.tax, self.month)
        return self.year, self.code

    def period_key(self) -> str:
        return W.period_key(*self.cur_period())

    def period_text(self) -> str:
        y, code = self.cur_period()
        return f"{y}년 {W.period_label(self.tax, code)}"

    def set_period(self, year: int, code: str) -> None:
        self.year, self.code = year, code
        self.refresh()

    def _on_period_seg(self, name: str) -> None:
        code = next((c for c, n in W.PERIODS.get(self.tax, []) if n == name), None)
        if code is not None:
            self.set_period(self.cur_period()[0], code)

    def refresh(self) -> None:
        if self.year is None or self.code is None:     # 처음 열 때는 그 달에 맞는 신고로, 그 뒤로는 고른 기간 유지
            self.year, self.code = W.default_period(self.tax, self.month)
        y, code = self.cur_period()
        self.year_lb.setText(f"{y}년 귀속")
        self.period_seg.set_value(W.period_label(self.tax, code))
        src = W.PREPAID_FROM.get(code)
        self.prepaid_btn.setVisible(src is not None)
        if src is not None:
            self.prepaid_btn.setToolTip(f"{y}년 {W.period_label(self.tax, src)}의 납부 금액을 기납부 금액으로 가져옵니다 "
                                        "(기납부 금액이 비어 있는 줄만)")
        self.no_prepaid = (self.tax, code) in NO_PREPAID
        self.table.setColumnHidden(G_PRE, self.no_prepaid)
        self.table.setColumnHidden(G_PAY, self.tax in NO_AMOUNT)
        self.rows = W.rows_for_month(self.ctx.db, self.period_key(), self.tax)
        self.title.setText(f"{y}년 면세 사업장현황신고" if self.tax == "면세" else f"{self.period_text()} {self.tax}")
        self._update_stats()
        self._fill()

    def pull_prepaid(self, overwrite: bool = False) -> int:
        y, code = self.cur_period()
        n = W.pull_prepaid(self.ctx.db, self.tax, y, code, overwrite)
        src = W.period_label(self.tax, W.PREPAID_FROM.get(code, ""))
        self.ctx.notify.emit(f"{src} 납부 금액을 기납부 금액으로 {n}곳 불러왔습니다." if n
                             else f"불러올 {src} 납부 금액이 없습니다 (이미 적힌 기납부 금액은 그대로 둡니다).")
        self.refresh()
        return n

    def _update_stats(self) -> None:
        s = W.summarize(self.rows)
        self.t_total.set(s.total, s.total, f"{s.total}곳" + (f"  (제외 {s.excluded})" if s.excluded else ""))
        self.t_filed.set(s.filed, s.total)
        self.t_delivered.set(s.delivered, s.total)
        self.t_paid.set(s.paid, s.total)
        pay, pre = W.amount_totals(self.rows)
        if self.tax in NO_AMOUNT:
            self.sum_lb.setText("")
        elif getattr(self, "no_prepaid", False):
            self.sum_lb.setText(f"납부 {pay:,}원" if pay else "")
        else:
            self.sum_lb.setText(f"납부 {pay:,}원 · 기납부 {pre:,}원" if pay or pre else "")

    def visible(self) -> list[W.WhtRow]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if ((mode == "미완료" and (r.done or r.excluded or getattr(r, "half_off", False)))
                    or (mode == "완료" and not r.done)):
                continue
            if q and q not in "".join(r.name.split()).casefold() and q not in r.rep_name.casefold():
                continue
            out.append(r)
        return self.excluded_last(out)

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        bold = theme.sized(QApplication.font(), 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        apply_table_font(t)
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        check = fixed | Qt.ItemFlag.ItemIsUserCheckable
        for i, row in enumerate(rows):
            name = QTableWidgetItem(row.name + ("  (집계 제외)" if row.excluded else ""))
            name.setFlags(fixed)
            name.setFont(bold)
            tip = f"{row.name}\n대표자 {row.rep_name}" + ("" if row.client else "\n(직접 추가한 업체)")
            if row.target.memo:
                tip += "\n\n" + row.target.memo
            name.setToolTip(tip + "\n\n누르면 상세 / 두 번 누르면 집계 " + ("포함" if row.excluded else "제외"))
            t.setItem(i, G_SEL, self.sel_item(row))
            t.setItem(i, G_NAME, name)
            rep = QTableWidgetItem(row.rep_name)
            rep.setFlags(fixed)
            t.setItem(i, G_REP, rep)
            for col, v, tip in ((G_PAY, row.record.pay_amount, "납부 금액 (더블클릭해 입력)"),
                                (G_PRE, row.record.prepaid_amount, "기납부 금액 (더블클릭해 입력 · 위 ‘기납부 불러오기’)")):
                am = QTableWidgetItem(W.amount_text(v))
                am.setFlags(fixed | Qt.ItemFlag.ItemIsEditable)
                am.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                am.setToolTip(tip)
                t.setItem(i, col, am)
            t.setItem(i, G_SEP, sep_item())
            for k, (attr, text) in enumerate(W.STEPS):
                it = QTableWidgetItem("")
                it.setFlags(check)
                it.setCheckState(Qt.CheckState.Checked if getattr(row.record, attr) else Qt.CheckState.Unchecked)
                it.setToolTip(text)
                t.setItem(i, G_STEP0 + k, it)
            if row.done or row.excluded:
                for col in (G_NAME, G_REP):
                    t.item(i, col).setForeground(muted)
        self._filling = False
        fit_columns(t)
        total = len(self.rows)
        self.count_lb.setText(f"{len(rows)}곳" if len(rows) == total else f"{len(rows)}곳 / 전체 {total}곳")
        self.empty.setText(f"{self.tax} 신고 리스트가 비어 있습니다.\n거래처 정보에 맞는 거래처가 없습니다. "
                           "오른쪽 위 ‘추가’로 넣을 수 있습니다." if not self.rows
                           else empty_text(self.view_seg.value(), bool(self.search.text().strip())))
        show_rows(t, self.empty, bool(rows), bool(self.rows))
        self.update_tools_label()

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.shown):
            return
        if self.handle_sel(it):
            return
        row = self.shown[it.row()]
        col = it.column()
        if G_STEP0 <= col < G_END:
            setattr(row.record, W.STEPS[col - G_STEP0][0], _checked(it.checkState()))
        elif col in (G_PAY, G_PRE):
            v = W.parse_amount(it.text())
            setattr(row.record, "pay_amount" if col == G_PAY else "prepaid_amount", v)
            self._filling = True
            it.setText(W.amount_text(v))           # 1,234,000 형식으로
            self._filling = False
        else:
            return
        self.ctx.db.save_filing_record(row.record)
        QTimer.singleShot(0, self._after_change)

    def _after_change(self) -> None:
        self._update_stats()
        if self.view_seg.value() != "전체":
            self._fill()

    def _on_cell_clicked(self, r: int, col: int) -> None:
        self._name_clicked(r, col)           # 한 번: 상세 (두 번 누르면 집계 제외)

    def open_detail(self, row: W.WhtRow) -> None:
        dlg = TargetDialog(row, self.month, self, show_payday=False, tax=self.tax, period_text=self.period_text())
        if dlg.exec():
            self.apply_detail(dlg)

    def apply_detail(self, dlg: "TargetDialog") -> None:
        row = dlg.row
        if dlg.removed:
            self.ctx.db.delete_filing_target(row.target.id)
            self.ctx.notify.emit(f"{row.name}을(를) {self.tax} 신고 리스트에서 뺐습니다.")
        else:
            self.ctx.db.save_filing_target(row.target)
            self.ctx.db.save_filing_record(row.record)
        QTimer.singleShot(0, self.refresh)

    def add_target(self, result: Optional[tuple] = None) -> None:
        if result is None:
            existing = {r.client.id for r in self.rows if r.client is not None}
            dlg = AddTargetDialog(self.tax, self.ctx.db.list_clients(), existing, self)
            if not dlg.exec() or dlg.result_target is None:
                return
            result = dlg.result_target
        cid, name, rep = result
        from ...core.models import FilingTarget
        self.ctx.db.save_filing_target(FilingTarget(tax=self.tax, client_id=cid, name=name, rep_name=rep))
        self.ctx.notify.emit(f"{self.tax} 신고 리스트에 추가했습니다.")
        QTimer.singleShot(0, self.refresh)


PANELS: dict[str, type] = {"원천세": WithholdingPanel, "지급명세서": PaymentStatementPanel,
                           "부가가치세": TaxListPanel, "면세": TaxListPanel, "법인세": TaxListPanel,
                           "종합소득세": TaxListPanel}


class FilingPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.tax = F.TAXES[0]
        self.month = R.month_str(date.today())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label("신고 관리", "pageTitle"))
        top.addStretch(1)
        root.addLayout(top)

        board = QHBoxLayout()
        board.setSpacing(10)
        self.cards: dict[str, BoardCard] = {}
        for t in F.TAXES:
            c = BoardCard(t)
            c.clicked.connect(self.select_tax)
            board.addWidget(c)
            self.cards[t] = c
        board.addStretch(1)
        root.addLayout(board)

        self.stack = QStackedWidget()
        self.panels: dict[str, TaxPanel] = {}
        for t in F.TAXES:
            p = PANELS.get(t, TaxPanel)(ctx, t)
            self.stack.addWidget(p)
            self.panels[t] = p
            p.month_changed.connect(self.set_month)
        root.addWidget(self.stack, 1)
        ctx.clients_changed.connect(self.refresh)
        self.select_tax(self.tax)

    def on_activated(self) -> None:
        self.refresh()

    def set_month(self, month: str) -> None:
        self.month = month
        self.refresh()

    def select_tax(self, tax: str) -> None:
        self.tax = tax
        for t, c in self.cards.items():
            c.set_selected(t == tax)
        self.stack.setCurrentWidget(self.panels[tax])
        self.refresh()

    def refresh(self) -> None:
        dl = W.deadlines(self.month)
        for t, c in self.cards.items():
            c.set_deadline(dl.get(t, []))
        p = self.panels[self.tax]
        p.set_month(self.month)
        p.refresh()
