"""미수관리 탭: 거래처 기장료 기준 월별 청구 · 세금계산서 발급 · 입금 · 미수."""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDateEdit, QDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...core import receivables as R
from ...core.models import Receivable
from ...core.validators import format_fee, parse_fee
from .. import icons, theme
from ..home.page import _flat_icon_button
from ..widgets import AppContext, BasePage, Card, Segment, from_qdate, label, parse_iso, to_qdate

COLS = ["상호명", "대표자", "공급가액", "부가세", "청구액", "세금계산서", "발급일", "입금액", "입금일", "미수액",
        "누적 미수", "메모"]
C_NAME, C_REP, C_SUPPLY, C_VAT, C_TOTAL, C_INV, C_INVDATE, C_PAID, C_PAIDDATE, C_UNPAID, C_CUM, C_MEMO = range(12)
MONEY_COLS = {C_SUPPLY, C_VAT, C_TOTAL, C_PAID, C_UNPAID, C_CUM}


class _Num(QTableWidgetItem):
    def __lt__(self, other):
        return (self.data(Qt.ItemDataRole.UserRole) or 0) < (other.data(Qt.ItemDataRole.UserRole) or 0)


def _money(v: int) -> str:
    return format_fee(v) if v else "-"


def _short_date(s: str) -> str:
    d = parse_iso(s)
    return f"{d.month}.{d.day}" if d else ""


class _StatCard(Card):
    def __init__(self, title: str, color: str = theme.TEXT):
        super().__init__(margins=(18, 12, 18, 12), spacing=2)
        self.body.addWidget(label(title, "muted"))
        self.value = QLabel("0")
        self.value.setStyleSheet(f"color: {color}; font-weight: 800;")
        self.value.setFont(theme.sized(QApplication.font(), 6, bold=True))
        self.body.addWidget(self.value)
        self.sub = label("", "muted")
        self.body.addWidget(self.sub)


class ReceivablesPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.month = R.month_str(date.today())
        self.vat_on = ctx.db.get_setting("receivable_vat", "1") == "1"
        self.rows: list[R.Row] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        root.addWidget(label("미수관리", "pageTitle"))
        root.addWidget(label("상태가 ‘기장’인 거래처의 기장료를 기준으로 월별 청구, 세금계산서 발급, 입금, 미수를 관리합니다. "
                             "행을 더블클릭하면 자세히 입력합니다.", "sub"))

        # ---- 월 이동 · 설정 ----
        bar = QHBoxLayout()
        bar.setSpacing(6)
        prev_b = _flat_icon_button("chev-left", "이전 달")
        next_b = _flat_icon_button("chev-right", "다음 달")
        prev_b.clicked.connect(lambda: self._shift(-1))
        next_b.clicked.connect(lambda: self._shift(1))
        self.month_lb = label("", "cardTitle")
        this_b = QPushButton("이번 달")
        this_b.clicked.connect(lambda: self._set_month(R.month_str(date.today())))
        bar.addWidget(prev_b)
        bar.addWidget(self.month_lb)
        bar.addWidget(next_b)
        bar.addSpacing(6)
        bar.addWidget(this_b)
        bar.addSpacing(14)
        self.vat_cb = QCheckBox("기장료에 부가세 10% 별도 청구")
        self.vat_cb.setChecked(self.vat_on)
        self.vat_cb.setToolTip("켜면 기장료를 공급가액으로 보고 부가세 10%를 더해 청구합니다.\n"
                               "이미 만든 청구 금액은 바뀌지 않고, 새로 만드는 청구부터 적용됩니다.")
        self.vat_cb.toggled.connect(self._toggle_vat)
        bar.addWidget(self.vat_cb)
        bar.addStretch(1)
        self.create_btn = QPushButton()
        self.create_btn.setProperty("primary", True)
        self.create_btn.setIcon(icons.icon("plus", "#FFFFFF"))
        self.create_btn.setToolTip("이 달 청구 기록이 없는 기장 거래처의 청구를 현재 기장료로 만듭니다.")
        self.create_btn.clicked.connect(self._create_month)
        bar.addWidget(self.create_btn)
        root.addLayout(bar)

        # ---- 요약 ----
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.st_billed = _StatCard("이 달 청구액")
        self.st_paid = _StatCard("입금액", theme.SUCCESS)
        self.st_unpaid = _StatCard("이 달 미수", theme.DANGER)
        self.st_inv = _StatCard("세금계산서 미발급", theme.KIND_COLORS["deadline"][0])
        for w in (self.st_billed, self.st_paid, self.st_unpaid, self.st_inv):
            stats.addWidget(w, 1)
        root.addLayout(stats)

        # ---- 목록 ----
        card = Card(margins=(8, 14, 8, 8), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(12, 0, 12, 0)
        head.addWidget(label("거래처별 청구·입금", "cardTitle"))
        self.count_lb = label("", "count")
        head.addWidget(self.count_lb)
        head.addSpacing(10)
        self.view_seg = Segment(["전체", "미수만", "세금계산서 미발급"], "전체")
        self.view_seg.changed.connect(lambda _v: self._fill())
        head.addWidget(self.view_seg)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("상호명·대표자 검색")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(lambda _t: self._fill())
        head.addWidget(self.search)
        self.full_btn = QPushButton("선택 행 전액 입금")
        self.full_btn.clicked.connect(self._pay_full_selected)
        head.addWidget(self.full_btn)
        card.body.addLayout(head)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_MEMO, QHeaderView.ResizeMode.Stretch)
        hh.setMinimumSectionSize(56)
        self.table.cellClicked.connect(self._on_click)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._open_row(r))
        card.body.addWidget(self.table, 1)
        self.empty = label("이 달 미수관리 대상이 없습니다. 거래처의 상태를 ‘기장’으로 하고 기장료를 입력하면 여기에 나타납니다.",
                           "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        card.body.addWidget(self.empty)
        root.addWidget(card, 1)

        ctx.clients_changed.connect(self.refresh)
        self.refresh()

    # ================= 데이터 =================
    def on_activated(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        y, m = int(self.month[:4]), int(self.month[5:7])
        self.month_lb.setText(f"{y}년 {m}월")
        self.rows = R.build_month(self.ctx.db, self.month, self.vat_on)
        s = R.summarize(self.rows)
        self.st_billed.value.setText(f"{s.billed:,}원")
        self.st_billed.sub.setText(f"{sum(1 for r in self.rows if r.record.total)}곳")
        self.st_paid.value.setText(f"{s.paid:,}원")
        rate = round(s.paid * 100 / s.billed) if s.billed else 0
        self.st_paid.sub.setText(f"입금률 {rate}%")
        self.st_unpaid.value.setText(f"{s.unpaid:,}원")
        self.st_unpaid.sub.setText(f"누적 미수 {s.cumulative_unpaid:,}원")
        self.st_inv.value.setText(f"{s.not_issued}건")
        self.st_inv.sub.setText("청구액이 있는 거래처 기준")
        self.create_btn.setText(f" 이 달 청구 만들기 ({s.not_created}곳)")
        self.create_btn.setVisible(s.not_created > 0)
        self._fill()

    def _visible_rows(self) -> list[R.Row]:
        mode = self.view_seg.value()
        q = "".join(self.search.text().split()).casefold()
        out = []
        for r in self.rows:
            if mode == "미수만" and r.cumulative_unpaid <= 0:
                continue
            if mode == "세금계산서 미발급" and (r.record.invoice_issued or not r.record.total):
                continue
            if q and q not in "".join(r.client.name.split()).casefold() and q not in r.client.rep_name.casefold():
                continue
            out.append(r)
        return out

    def _fill(self) -> None:
        rows = self._visible_rows()
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        muted = QColor(theme.TEXT_MUTED)
        t = self.table
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, row in enumerate(rows):
            rec = row.record
            vals = {
                C_NAME: row.client.name, C_REP: row.client.rep_name,
                C_SUPPLY: rec.supply, C_VAT: rec.vat, C_TOTAL: rec.total, C_PAID: rec.paid_amount,
                C_UNPAID: rec.unpaid, C_CUM: row.cumulative_unpaid,
                C_INV: "", C_INVDATE: _short_date(rec.invoice_date), C_PAIDDATE: _short_date(rec.paid_date),
                C_MEMO: rec.memo,
            }
            for col in range(len(COLS)):
                v = vals[col]
                if col in MONEY_COLS:
                    it = _Num(_money(v))
                    it.setData(Qt.ItemDataRole.UserRole, v)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                else:
                    it = QTableWidgetItem(str(v))
                it.setFont(bold if col in (C_NAME, C_UNPAID, C_CUM) and (col == C_NAME or v) else base)
                if col == C_NAME:
                    it.setData(Qt.ItemDataRole.UserRole, row.client.id)
                    it.setToolTip(row.client.name + ("" if row.saved else "\n(청구 전: 현재 기장료로 표시)"))
                if col == C_INV:
                    it.setText("발급" if rec.invoice_issued else ("미발급" if rec.total else ""))
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    it.setForeground(QColor(theme.SUCCESS if rec.invoice_issued else theme.KIND_COLORS["deadline"][0]))
                    it.setToolTip("클릭하면 발급/미발급이 바뀝니다")
                if col in (C_UNPAID, C_CUM) and v:
                    it.setForeground(QColor(theme.DANGER))
                if not row.saved and col not in (C_UNPAID, C_CUM, C_INV):
                    it.setForeground(muted)
                t.setItem(i, col, it)
        t.setSortingEnabled(True)
        t.verticalHeader().setDefaultSectionSize(max(34, t.fontMetrics().height() + 16))
        self.count_lb.setText(f"{len(rows)}곳")
        self.empty.setVisible(not rows)
        t.setVisible(bool(rows))

    def _row_at(self, table_row: int) -> Optional[R.Row]:
        it = self.table.item(table_row, C_NAME)
        return R.find_row(self.rows, int(it.data(Qt.ItemDataRole.UserRole))) if it else None

    # ================= 동작 =================
    def _shift(self, step: int) -> None:
        self._set_month(R.shift_month(self.month, step))

    def _set_month(self, month: str) -> None:
        self.month = month
        self.refresh()

    def _toggle_vat(self, on: bool) -> None:
        self.vat_on = on
        self.ctx.db.set_setting("receivable_vat", "1" if on else "0")
        self.refresh()

    def _create_month(self) -> None:
        n = R.create_month(self.ctx.db, self.month, self.vat_on)
        self.ctx.notify.emit(f"{self.month_lb.text()} 청구 {n}건을 만들었습니다.")
        self.refresh()

    def _on_click(self, table_row: int, col: int) -> None:
        if col != C_INV:
            return
        row = self._row_at(table_row)
        if row is None or not row.record.total:
            return
        rec = row.record
        rec.invoice_issued = not rec.invoice_issued
        rec.invoice_date = date.today().isoformat() if rec.invoice_issued else ""
        self.ctx.db.save_receivable(rec)
        self.refresh()

    def _pay_full_selected(self) -> None:
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            QMessageBox.information(self, "미수관리", "전액 입금 처리할 거래처 행을 먼저 선택하세요.")
            return
        row = self._row_at(sel[0].row())
        if row is None or not row.record.total:
            return
        row.record.paid_amount = row.record.total
        row.record.paid_date = date.today().isoformat()
        self.ctx.db.save_receivable(row.record)
        self.refresh()

    def _open_row(self, table_row: int) -> None:
        row = self._row_at(table_row)
        if row is None:
            return
        dlg = ReceivableDialog(row, self.vat_on, self)
        if dlg.exec():
            if dlg.deleted:
                self.ctx.db.delete_receivable(row.client.id, self.month)
            else:
                self.ctx.db.save_receivable(dlg.rec)
            self.refresh()


class ReceivableDialog(QDialog):
    def __init__(self, row: R.Row, vat_on: bool, parent=None):
        super().__init__(parent)
        self.row = row
        self.vat_on = vat_on
        self.deleted = False
        r = row.record
        self.rec = Receivable(id=r.id, client_id=r.client_id, month=r.month, supply=r.supply, vat=r.vat,
                              invoice_issued=r.invoice_issued, invoice_date=r.invoice_date,
                              paid_amount=r.paid_amount, paid_date=r.paid_date, memo=r.memo)
        self.setWindowTitle("미수관리")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        y, m = r.month[:4], int(r.month[5:7])
        lay.addWidget(label(f"{row.client.name}", "cardTitle"))
        lay.addWidget(label(f"{y}년 {m}월 청구" + ("" if row.saved else "  (아직 청구 전 · 저장하면 청구가 만들어집니다)"), "sub"))
        form = QFormLayout()
        form.setSpacing(10)
        self.supply = QLineEdit(format_fee(r.supply))
        self.vat = QLineEdit(format_fee(r.vat))
        calc = QPushButton("10% 계산")
        calc.clicked.connect(lambda: self.vat.setText(format_fee(R.vat_of(self._num(self.supply) or 0, True))))
        vrow = QHBoxLayout()
        vrow.addWidget(self.vat, 1)
        vrow.addWidget(calc)
        self.issued = QCheckBox("발급함")
        self.issued.setChecked(r.invoice_issued)
        self.inv_date = self._date_edit(r.invoice_date)
        irow = QHBoxLayout()
        irow.addWidget(self.issued)
        irow.addWidget(self.inv_date, 1)
        self.issued.toggled.connect(self.inv_date.setEnabled)
        self.inv_date.setEnabled(r.invoice_issued)
        self.paid = QLineEdit(format_fee(r.paid_amount))
        full = QPushButton("전액")
        full.clicked.connect(self._fill_full)
        prow = QHBoxLayout()
        prow.addWidget(self.paid, 1)
        prow.addWidget(full)
        self.paid_date = self._date_edit(r.paid_date)
        self.memo = QPlainTextEdit(r.memo)
        self.memo.setFixedHeight(70)
        for w in (self.supply, self.vat, self.paid):
            w.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.addRow("공급가액(원)", self.supply)
        form.addRow("부가세(원)", vrow)
        form.addRow("세금계산서", irow)
        form.addRow("입금액(원)", prow)
        form.addRow("입금일", self.paid_date)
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
    def _date_edit(s: str) -> QDateEdit:
        de = QDateEdit(to_qdate(parse_iso(s) or date.today()))
        de.setCalendarPopup(True)
        de.setDisplayFormat("yyyy-MM-dd (ddd)")
        return de

    @staticmethod
    def _num(w: QLineEdit) -> Optional[int]:
        v, err = parse_fee(w.text())
        return None if err else (v or 0)

    def _fill_full(self) -> None:
        total = (self._num(self.supply) or 0) + (self._num(self.vat) or 0)
        self.paid.setText(format_fee(total))
        self.paid_date.setDate(QDate.currentDate())

    def _save(self) -> None:
        supply, vat, paid = self._num(self.supply), self._num(self.vat), self._num(self.paid)
        if supply is None or vat is None or paid is None:
            QMessageBox.warning(self, "미수관리", "금액은 숫자로 입력하세요. (예: 150,000)")
            return
        self.rec.supply, self.rec.vat, self.rec.paid_amount = supply, vat, paid
        self.rec.invoice_issued = self.issued.isChecked()
        self.rec.invoice_date = from_qdate(self.inv_date.date()).isoformat() if self.rec.invoice_issued else ""
        self.rec.paid_date = from_qdate(self.paid_date.date()).isoformat() if paid else ""
        self.rec.memo = self.memo.toPlainText()
        self.accept()

    def _delete(self) -> None:
        if QMessageBox.question(self, "청구 삭제", "이 달 청구 기록(세금계산서·입금 내용 포함)을 삭제할까요?"
                                ) == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.accept()
