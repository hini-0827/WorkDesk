"""신고 관리 탭: 맨 위 세목 보드(원천세 · 지급명세서 · 부가가치세 · 법인세 · 종합소득세, 그 달 마감일 표시)에서
세목을 고르면 아래에 그 세목 화면이 열린다.

- 원천세: 신고·전달·납부 현황 보드 + 거래처 목록 (급여일 · 소득 종류 체크 · 신고/전달/납부 체크 · 메모)
- 나머지 세목 화면은 이후에 하나씩 채운다 (지금은 빈 칸)

세목 화면을 만들 때는 TaxPanel 을 상속한 클래스를 만들어 PANELS 에 등록하면 된다.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QProgressBar, QPushButton, QStackedWidget, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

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
class CenterCheckDelegate(QStyledItemDelegate):
    """칸 가운데에 체크 상자를 그리고, 누르면 체크/해제."""

    def paint(self, p: QPainter, option, index):
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        o.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        o.text = ""
        style = o.widget.style() if o.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, p, o.widget)
        on = _checked(index.data(Qt.ItemDataRole.CheckStateRole))
        s = 18
        c = option.rect.center()
        r = QRectF(c.x() - s / 2 + 0.5, c.y() - s / 2 + 0.5, s, s)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.PRIMARY if on else theme.BORDER_STRONG), 1.2))
        p.setBrush(QColor(theme.PRIMARY_FILL if on else theme.SURFACE))
        p.drawRoundedRect(r, 5, 5)
        if on:
            pm = icons.icon("check", theme.ON_PRIMARY, 14).pixmap(14, 14)
            p.drawPixmap(QRect(int(c.x() - 7), int(c.y() - 7), 14, 14), pm)
        p.restore()

    def editorEvent(self, event, model, option, index):
        if not (index.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            return False
        t = event.type()
        if t == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if not option.rect.contains(event.position().toPoint()):
                return False
        elif t == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select):
            pass
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return True                     # 누를 때는 아무것도 안 함 (뗄 때 한 번만 바뀜)
        else:
            return False
        on = _checked(index.data(Qt.ItemDataRole.CheckStateRole))
        return model.setData(index, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked,
                             Qt.ItemDataRole.CheckStateRole)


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


class PaydayDialog(QDialog):
    """급여일 입력 (상호명을 누르면)."""

    def __init__(self, client_name: str, current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("급여일")
        self.setMinimumWidth(320)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addWidget(label(client_name, "cardTitle"))
        row = QHBoxLayout()
        row.addWidget(label("급여일", "muted"))
        self.combo = QComboBox()
        for v in W.PAYDAY_CHOICES:
            self.combo.addItem(W.payday_text(v) or "지정 안 함", v)
        i = self.combo.findData(current)
        self.combo.setCurrentIndex(max(i, 0))
        self.combo.setMaxVisibleItems(12)
        row.addWidget(self.combo, 1)
        lay.addLayout(row)
        lay.addWidget(label("매월 이 날짜에 급여를 지급합니다.", "muted"))
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton(" 취소")
        cancel.setIcon(icons.icon("x", theme.TEXT_SUB))
        cancel.clicked.connect(self.reject)
        ok = QPushButton(" 저장")
        ok.setIcon(icons.icon("check", theme.ON_PRIMARY))
        ok.setProperty("primary", True)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def value(self) -> str:
        return self.combo.currentData() or ""


COLS = ["상호명", "대표자", "급여일"] + W.KINDS + [t for _k, t in W.STEPS] + ["메모"]
C_NAME, C_REP, C_PAY = 0, 1, 2
C_KIND0 = 3
C_STEP0 = C_KIND0 + len(W.KINDS)
C_MEMO = C_STEP0 + len(W.STEPS)


class WithholdingPanel(TaxPanel):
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
        card.body.addLayout(head)
        card.body.addWidget(label("  상호명을 누르면 급여일을 입력합니다. 소득 종류와 신고 · 전달 · 납부는 칸을 눌러 체크하고, "
                                  "메모는 더블클릭해 적습니다. (그 달 기록으로 저장)", "muted"))
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_MEMO, QHeaderView.ResizeMode.Stretch)
        hh.setMinimumSectionSize(56)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self.check_delegate = CenterCheckDelegate(self.table)
        for c in range(C_KIND0, C_MEMO):
            self.table.setItemDelegateForColumn(c, self.check_delegate)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(self._on_cell_clicked)
        card.body.addWidget(self.table, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        lay.addWidget(card, 1)

    # ---------- 데이터 ----------
    def refresh(self) -> None:
        self.rows = W.rows_for_month(self.ctx.db, self.month)
        m = int(self.month[5:7])
        pm = int(R.shift_month(self.month, -1)[5:7])
        self.title.setText(f"{m}월 원천세 신고  ·  {pm}월 지급분")
        self._update_stats()
        self._fill()

    def _update_stats(self) -> None:
        s = W.summarize(self.rows)
        self.t_total.set(s.total, s.total, f"{s.total}곳")
        self.t_filed.set(s.filed, s.total)
        self.t_delivered.set(s.delivered, s.total)
        self.t_paid.set(s.paid, s.total)

    def visible(self) -> list[W.WhtRow]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if (mode == "미완료" and r.done) or (mode == "완료" and not r.done):
                continue
            if q and q not in "".join(r.client.name.split()).casefold() and q not in r.client.rep_name.casefold():
                continue
            out.append(r)
        return out

    def _fill(self) -> None:
        rows = self.visible()
        self.shown = rows
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        self._filling = True
        t.setRowCount(0)
        t.setRowCount(len(rows))
        center = Qt.AlignmentFlag.AlignCenter
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        check = fixed | Qt.ItemFlag.ItemIsUserCheckable
        for i, row in enumerate(rows):
            c, rec = row.client, row.record
            name = QTableWidgetItem(c.name)
            name.setFlags(fixed)
            name.setFont(bold)
            tip = f"{c.name}\n대표자 {c.rep_name}\n원천세 신고유형 {c.wht_type}\n누르면 급여일 입력"
            if row.filing.note:
                tip += "\n" + row.filing.note
                name.setForeground(QColor(theme.WARN))
            name.setToolTip(tip)
            t.setItem(i, C_NAME, name)
            rep = QTableWidgetItem(c.rep_name)
            rep.setFlags(fixed)
            t.setItem(i, C_REP, rep)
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
            for k, (attr, text) in enumerate(W.STEPS):
                it = QTableWidgetItem("")
                it.setFlags(check)
                it.setCheckState(Qt.CheckState.Checked if getattr(rec, attr) else Qt.CheckState.Unchecked)
                it.setToolTip(text)
                t.setItem(i, C_STEP0 + k, it)
            memo = QTableWidgetItem(rec.memo)
            memo.setToolTip("더블클릭해 입력")
            t.setItem(i, C_MEMO, memo)
            if row.done:
                for col in (C_NAME, C_REP, C_PAY):
                    t.item(i, col).setForeground(muted)
        t.verticalHeader().setDefaultSectionSize(max(36, t.fontMetrics().height() + 18))
        self._filling = False
        total = len(self.rows)
        self.count_lb.setText(f"{len(rows)}곳" if len(rows) == total else f"{len(rows)}곳 / 전체 {total}곳")
        if not self.rows:
            self.empty.setText(f"{int(self.month[5:7])}월에는 원천세 신고 대상 거래처가 없습니다.\n"
                               "거래처의 원천세 신고유형을 정하면 여기에 나타납니다 (신고안함 제외).")
        else:
            self.empty.setText("조건에 맞는 거래처가 없습니다.")
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))

    # ---------- 동작 ----------
    def _on_cell_clicked(self, r: int, col: int) -> None:
        if col == C_NAME and 0 <= r < len(self.shown):
            self.edit_payday(self.shown[r])

    def edit_payday(self, row: W.WhtRow, value: Optional[str] = None) -> None:
        """급여일 입력 (value 를 주면 창 없이 바로 저장)."""
        if value is None:
            dlg = PaydayDialog(row.client.name, row.payday, self)
            if not dlg.exec():
                return
            value = dlg.value()
        self.ctx.db.set_wht_payday(row.client.id, value)
        self.ctx.notify.emit(f"{row.client.name} 급여일: {W.payday_text(value) or '지정 안 함'}")
        QTimer.singleShot(0, self.refresh)

    def _on_item_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.shown):
            return
        row = self.shown[it.row()]
        rec, col = row.record, it.column()
        if C_KIND0 <= col < C_STEP0:
            kind = W.KINDS[col - C_KIND0]
            on = _checked(it.checkState())
            kinds = [k for k in rec.kinds if k != kind] + ([kind] if on else [])
            rec.kinds = [k for k in W.KINDS if k in kinds]
        elif C_STEP0 <= col < C_MEMO:
            setattr(rec, W.STEPS[col - C_STEP0][0], _checked(it.checkState()))
        elif col == C_MEMO:
            rec.memo = it.text()
        else:
            return
        self.ctx.db.save_wht_record(rec)
        row.saved = True
        QTimer.singleShot(0, self._after_change)

    def _after_change(self) -> None:
        self._update_stats()
        if self.view_seg.value() != "전체":
            self._fill()


PANELS: dict[str, type] = {"원천세": WithholdingPanel}   # 세목 → 화면 (만들어지면 등록)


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
        top.addSpacing(14)
        prev_b = _flat_icon_button("chev-left", "이전 달")
        next_b = _flat_icon_button("chev-right", "다음 달")
        prev_b.clicked.connect(lambda: self.set_month(R.shift_month(self.month, -1)))
        next_b.clicked.connect(lambda: self.set_month(R.shift_month(self.month, 1)))
        self.month_lb = label("", "cardTitle")
        this_b = QPushButton("이번 달")
        this_b.setCursor(Qt.CursorShape.PointingHandCursor)
        this_b.clicked.connect(lambda: self.set_month(R.month_str(date.today())))
        for w in (prev_b, self.month_lb, next_b):
            top.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addSpacing(6)
        top.addWidget(this_b, 0, Qt.AlignmentFlag.AlignVCenter)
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
        y, m = int(self.month[:4]), int(self.month[5:7])
        self.month_lb.setText(f"{y}년 {m}월")
        dl = W.deadlines(self.month)
        for t, c in self.cards.items():
            c.set_deadline(dl.get(t, []))
        p = self.panels[self.tax]
        p.set_month(self.month)
        p.refresh()
