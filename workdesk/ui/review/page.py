"""신고 검토 탭: 대조할 자료와 신고서(부가세 · 원천세 · 법인세 · 종소세)를 넣으면 항목별로 대조한다."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...core.autofetch.catalog import VAT_TERMS
from ...core.review import excel, forms, hometax, vat
from ...core.review.tables import ReadError
from ...core.storage import load_config
from .. import density, icons, theme
from ..widgets import AppContext, BasePage, Card, CenterCheckDelegate, CenterCombo, ClientPicker, Segment, hint, label

C_CHECK, C_SIDE, C_TITLE, C_HOME = range(4)      # 그 뒤로 자료 · 신고서 · 차이 칸이 세목의 값 수만큼, 결과, 메모
HINTS = {
    "부가가치세": ("일반과세자", "홈택스 엑셀을 넣거나 끌어다 놓으세요"),
    "원천세": ("원천징수이행상황신고서", "급여대장 · 지급명세서 엑셀을 넣거나 끌어다 놓으세요 (파일 이름에 근로 · 일용 · 사업소득 등)"),
    "법인세": ("정기신고", "금액을 직접 적거나 신고도움서비스 PDF를 넣으세요"),
    "종합소득세": ("정기신고", "신고도움서비스 PDF를 넣거나 금액을 직접 적으세요"),
}
EXTS = (".pdf", ".xls", ".xlsx", ".csv")


class ReviewPage(BasePage):
    _last_dir = ""

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.setAcceptDrops(True)
        self.review: Optional[vat.Review] = None
        self.client = None
        self._cache: dict[tuple, vat.Review] = {}      # 켜 둔 동안 거래 목록까지 기억
        self._loading = False
        self._periods: dict[str, tuple] = {}           # 세목마다 마지막에 고른 기간

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.addWidget(label("신고 검토", "pageTitle"))
        top.addSpacing(10)
        self.tax_seg = Segment(forms.TAXES, forms.TAXES[0])
        self.tax_seg.changed.connect(lambda _t: self._change_tax())
        top.addWidget(self.tax_seg)
        top.addSpacing(8)
        self.sub = hint("", "sub")
        self.sub.setWordWrap(False)
        top.addWidget(self.sub)
        top.addStretch(1)
        self.reset_btn = self._button("비우기", "trash", self.reset, "이 거래처 · 기간의 검토 내용을 지웁니다")
        self.excel_btn = self._button("엑셀로 저장", "download", lambda: self.export_excel(),
                                      "대조표 · 확인할 점 · 거래처별 합계를 엑셀로 저장합니다")
        top.addWidget(self.reset_btn)
        top.addWidget(self.excel_btn)
        root.addLayout(top)

        y, term = vat.current_term(date.today())
        sel = QHBoxLayout()
        sel.setSpacing(8)
        self.picker = ClientPicker(ctx)
        self.picker.setMaximumWidth(320)
        self.picker.currentIndexChanged.connect(lambda _i: self._open())
        sel.addWidget(self.picker, 1)
        self.year = CenterCombo([f"{n}년" for n in range(y + 1, y - 8, -1)])
        self.year.setCurrentText(f"{y}년")
        self.year.setMinimumWidth(100)
        self.year.currentIndexChanged.connect(lambda _i: self._open())
        sel.addWidget(self.year)
        self.term = Segment(VAT_TERMS, term)
        self.term.changed.connect(lambda _t: self._open())
        sel.addWidget(self.term)
        self.wterm = CenterCombo([f"{t} 지급분" for t in forms.WHT_TERMS])
        self.wterm.setMinimumWidth(130)
        self.wterm.setToolTip("급여 등을 지급한 달 (신고는 다음 달 10일). 반기 신고 거래처는 상반기 · 하반기를 고르세요")
        self.wterm.currentIndexChanged.connect(lambda _i: self._open())
        sel.addWidget(self.wterm)
        self.six = QCheckBox("6개월 전체")
        self.six.setToolTip("예정신고를 하지 않고 확정신고 때 6개월을 한꺼번에 신고하는 경우 (개인 · 예정고지 대상 법인)")
        self.six.toggled.connect(self._on_six)
        sel.addWidget(self.six)
        sel.addStretch(1)
        root.addLayout(sel)

        files = Card(margins=(16, 12, 16, 12), spacing=6)
        fr = QHBoxLayout()
        fr.setSpacing(8)
        self.home_lb = QLabel()
        self.ret_lb = QLabel()
        for lb in (self.home_lb, self.ret_lb):
            lb.setTextFormat(Qt.TextFormat.PlainText)
            lb.setWordWrap(True)
        txt = QVBoxLayout()
        txt.setSpacing(4)
        txt.addWidget(self.home_lb)
        txt.addWidget(self.ret_lb)
        fr.addLayout(txt, 1)
        self.auto_btn = self._button("자동 발급에서", "search", self.load_autofetch,
                                     "자동 발급으로 저장해 둔 이 거래처 · 기간의 신고서와 신고자료를 찾아 넣습니다")
        self.add_btn = self._button("파일 넣기", "plus", self.choose_files,
                                    "홈택스 엑셀과 신고서 PDF를 한꺼번에 골라도 됩니다")
        self.add_btn.setProperty("primary", True)
        fr.addWidget(self.auto_btn)
        fr.addWidget(self.add_btn)
        files.body.addLayout(fr)
        root.addWidget(files)

        self.split = split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.table = QTableWidget(0, 0)
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegateForColumn(C_CHECK, CenterCheckDelegate(self.table))
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        self.table.itemChanged.connect(self._on_edit)
        tc = Card(margins=(10, 8, 10, 8), spacing=4)
        tc.body.addWidget(self.table)
        self.foot = hint("")
        tc.body.addWidget(self.foot)
        split.addWidget(tc)

        fc = Card(margins=(16, 12, 16, 12), spacing=6)
        self.find_title = label("확인할 점", "cardTitle")
        fc.body.addWidget(self.find_title)
        self.find_list = QListWidget()
        self.find_list.setWordWrap(True)
        self.find_list.setMinimumHeight(36)
        self.find_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.find_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.find_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.find_list.setStyleSheet("QListWidget { border: none; background: transparent; }")
        fc.body.addWidget(self.find_list)
        split.addWidget(fc)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self._split_moved = False
        split.splitterMoved.connect(lambda *_a: setattr(self, "_split_moved", True))
        root.addWidget(split, 1)

        ctx.clients_changed.connect(self._clients_changed)
        self._change_tax()

    def _button(self, text: str, icon: str, fn, tip: str) -> QPushButton:
        b = QPushButton(" " + text)
        b.setIcon(icons.icon(icon, theme.TEXT_SUB))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: fn())
        return b

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange and hasattr(self, "find_list"):
            QTimer.singleShot(0, self.refresh)

    # ---- 거래처 · 기간 ----
    @property
    def tax(self) -> str:
        return self.tax_seg.value()

    @property
    def n(self) -> int:
        """세목마다 다른 값 칸 수 (공급가액 · 세액 = 2, 인원 · 지급액 · 소득세 = 3, 금액 = 1)."""
        return len(forms.CLASSES[self.tax].names)

    @property
    def c_ret(self) -> int:
        return C_HOME + self.n

    @property
    def c_diff(self) -> int:
        return C_HOME + 2 * self.n

    @property
    def c_status(self) -> int:
        return C_HOME + 3 * self.n

    @property
    def c_note(self) -> int:
        return self.c_status + 1

    def term_value(self) -> str:
        if self.tax == "부가가치세":
            return self.term.value()
        return self.wterm.currentText().split()[0] if self.tax == "원천세" else forms.REG

    def _change_tax(self) -> None:
        """세목 단추: 기간 고르는 칸과 표의 칸을 그 세목에 맞춘다."""
        self._loading = True
        cls = forms.CLASSES[self.tax]
        vat_on, wht_on = self.tax == "부가가치세", self.tax == "원천세"
        self.sub.setText(HINTS[self.tax][0])
        self.foot.setText(f"차이 = 신고서 − {cls.source} · 금액과 메모는 두 번 눌러 고칩니다")
        self.term.setVisible(vat_on)
        self.six.setVisible(vat_on)
        self.wterm.setVisible(wht_on)
        y, term = self._periods.get(self.tax) or forms.default_year_term(self.tax, date.today())
        self.year.setCurrentText(f"{y}년")
        if wht_on:
            self.wterm.setCurrentText(f"{term} 지급분")
        t = self.table
        t._fit = None                                  # 칸 수를 바꾸는 동안 옛 칸 배치로 다시 맞추지 않게
        t.clear()
        t.setRowCount(0)
        heads = ["확인", "구분", "항목"] + [f"{g}\n{n}" for g in (cls.source, "신고서", "차이") for n in cls.names] + \
            ["결과", "메모"]
        t.setColumnCount(len(heads))
        t.setHorizontalHeaderLabels(heads)
        density.setup_fit(t, C_TITLE, fixed={C_CHECK: 48}, flex=self.c_note,
                          uniform=tuple(c for c in range(C_HOME, self.c_status) if cls.names[(c - C_HOME) % self.n] != "인원"))
        self._loading = False
        self._open()

    def year_value(self) -> int:
        return int(self.year.currentText()[:4])

    def on_activated(self) -> None:
        self._open()

    def _clients_changed(self) -> None:
        ids = {c.id for c in self.ctx.db.list_clients()}
        self._cache = {k: v for k, v in self._cache.items() if k[0] in ids}
        self.picker.reload()
        self._open()

    def _cache_key(self) -> tuple:
        return self.client.id, self.tax, self.year_value(), self.term_value()

    def _open(self) -> None:
        if self._loading:
            return
        self._periods[self.tax] = (self.year_value(), self.term_value())
        cid = self.picker.selected_id()
        self.client = self.ctx.db.get_client(cid) if cid is not None else None
        if self.client is None:
            self.review = None
        else:
            k = self._cache_key()
            if k not in self._cache:
                self._cache[k] = forms.load(self.ctx.db, self.client, self.tax, k[2], k[3])
            self.review = self._cache[k]
            forms.link(self.ctx.db, self.client, self.review)
        self.refresh()

    def _on_six(self, on: bool) -> None:
        r = self.review
        if self._loading or r is None:
            return
        r.period = vat.Period(r.period.year, r.period.term, on)
        if r.files:
            r.refresh_home()
        elif r.home_kinds:                       # 거래 목록이 없으면 기간을 다시 나눌 수 없음
            r.home_kinds, r.home_names = {}, []
            r.data_findings = [[vat.WARN, "신고 기간을 바꿔 홈택스 금액을 비웠습니다. 홈택스 자료를 다시 넣어 주세요"]]
        self._save()

    def _save(self) -> None:
        if self.client is not None and self.review is not None:
            vat.save(self.ctx.db, self.client.id, self.review)
        self.refresh()

    # ---- 파일 ----
    def choose_files(self) -> None:
        if not self._need_client():
            return
        start = ReviewPage._last_dir or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation) or os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, f"{self.tax} 자료 · 신고서 넣기", start,
                                                "자료 · 신고서 (*.pdf *.xls *.xlsx *.csv)")
        if paths:
            ReviewPage._last_dir = os.path.dirname(paths[0])
            self.add_files(paths)

    def load_autofetch(self) -> None:
        if not self._need_client():
            return
        base = load_config().get("autofetch_root") or str(Path(self.ctx.db.path).parent / "자동발급")
        found = vat.find_autofetch(base, self.client.name, self.year_value(), self.term_value(), self.tax)
        if not found:
            QMessageBox.information(self, "신고 검토", "자동 발급 폴더에 이 거래처 · 기간의 신고서나 신고자료가 없습니다.\n"
                                    f"{base}")
            return
        self.add_files([str(p) for p in found])

    def _need_client(self) -> bool:
        if self.client is None:
            QMessageBox.information(self, "신고 검토", "거래처를 먼저 골라 주세요.")
            return False
        return True

    def add_files(self, paths: list[str]) -> list[str]:
        """파일마다 홈택스 자료인지 신고서인지 알아서 넣는다. 못 읽은 파일의 이유 목록."""
        if not self._need_client():
            return []
        failed: list[str] = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for p in paths:
                try:
                    forms.add_file(self.review, p, self.client.biz_no)
                except ReadError as e:
                    failed.append(f"{os.path.basename(p)}\n   {e}")
                except Exception as e:  # noqa: BLE001 - 파일 하나가 이상해도 나머지는 넣는다
                    failed.append(f"{os.path.basename(p)}\n   읽는 중 오류가 났습니다 ({type(e).__name__})")
        finally:
            QApplication.restoreOverrideCursor()
        self._save()
        if failed:
            QMessageBox.warning(self, "신고 검토", "넣지 못한 파일이 있습니다.\n\n" + "\n\n".join(failed))
        return failed

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(EXTS) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(EXTS)]
        e.acceptProposedAction()
        QTimer.singleShot(0, lambda: self.add_files(paths))

    def reset(self) -> None:
        if self.client is None or self.review is None or self.review.is_empty:
            return
        if QMessageBox.question(self, "신고 검토", f"{self.client.name} · {self.tax} {self.review.period.label}\n"
                                "검토 내용(금액 · 확인 · 메모)을 지울까요?") != QMessageBox.StandardButton.Yes:
            return
        self.review = self._cache[self._cache_key()] = forms.blank(self.review)
        forms.link(self.ctx.db, self.client, self.review)
        self._save()

    # ---- 화면 ----
    def refresh(self) -> None:
        r = self.review
        self._loading = True
        try:
            final = self.tax == "부가가치세" and self.term.value().endswith("확정")
            self.six.setEnabled(r is not None and final)
            self.six.setChecked(bool(r and r.period.six))
            for b in (self.reset_btn, self.excel_btn, self.auto_btn, self.add_btn):
                b.setEnabled(r is not None)
            self.home_lb.setText("대조 자료:  " + (self._home_text(r) if r else "거래처를 고르세요"))
            self.ret_lb.setText("신고서:  " + ((r.ret_name or "아직 없음 — PDF 또는 엑셀을 넣거나 끌어다 놓으세요") if r else "-"))
            self._fill_table(r)
            self._fill_findings(r)
            self._share_height()
        finally:
            self._loading = False

    def _share_height(self) -> None:
        """표의 모든 줄이 보이게 높이를 먼저 주고, 남는 높이를 확인할 점에 (직접 나눈 뒤에는 그대로)."""
        total = sum(self.split.sizes())
        if self._split_moved or total <= 0:
            return
        t = self.table
        need = t.horizontalHeader().sizeHint().height() + t.rowCount() * t.verticalHeader().defaultSectionSize() + \
            density.pick(52, 46, 24)
        top = min(need, total - density.pick(150, 120, 76))
        self.split.setSizes([top, total - top])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._share_height)

    @staticmethod
    def _home_text(r: vat.Review) -> str:
        if not r.home_kinds:
            return "아직 없음 — " + HINTS[r.tax][1]
        unit = {"부가가치세": "{}건", "원천세": "{}명"}.get(r.tax, "")
        return " · ".join(f"{name} {unit.format(r.count(k))}".strip() for k, name in r.kind_names.items()
                          if k in r.home_kinds)

    def _fill_table(self, r: Optional[vat.Review]) -> None:
        t = self.table
        lines = r.lines() if r else []
        t.setRowCount(len(lines))
        t.verticalHeader().setDefaultSectionSize(density.row_height(t.fontMetrics().height(), 16, 34))
        t.setFont(QApplication.font())
        bold = QFont(t.font())
        bold.setBold(True)
        t.horizontalHeader().setFont(bold)
        colors = {vat.OK: theme.SUCCESS, vat.DIFF: theme.DANGER}
        for i, ln in enumerate(lines):
            key = ln.item.key

            def put(col, text, align=Qt.AlignmentFlag.AlignCenter, edit=False, color="", b=False, tip=""):
                it = QTableWidgetItem(text)
                it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                it.setFlags(f | Qt.ItemFlag.ItemIsEditable if edit else f)
                if color:
                    it.setForeground(QColor(color))
                if b:
                    it.setFont(bold)
                if tip:
                    it.setToolTip(tip)
                t.setItem(i, col, it)
                return it
            chk = put(C_CHECK, "")
            chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            chk.setCheckState(Qt.CheckState.Checked if key in r.checked else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, key)
            put(C_SIDE, ln.item.side)
            put(C_TITLE, ln.item.title, Qt.AlignmentFlag.AlignLeft, tip=ln.item.help)
            right = Qt.AlignmentFlag.AlignRight
            for col, pair, manual in ((C_HOME, ln.home, r.home_manual), (self.c_ret, ln.ret, r.ret_manual)):
                for j in range(self.n):
                    if ln.item.only not in (-1, j):
                        put(col + j, "")
                        continue
                    by_hand = key in manual
                    tip = "직접 적은 금액" if by_hand else ""
                    if col == C_HOME and not by_hand and key in r.auto and \
                            not any(k in r.home_kinds for k in ln.item.kinds):
                        tip = "자동으로 가져옴: " + r.auto[key][1]
                    put(col + j, "" if pair is None else f"{pair[j]:,}", right, True,
                        theme.PRIMARY if by_hand else "", tip=tip)
            diff = ln.status == vat.DIFF
            known = ln.home is not None and ln.ret is not None
            for j in range(self.n):
                put(self.c_diff + j, f"{ln.diff[j]:+,}" if known and ln.diff[j] else "", right,
                    color=theme.DANGER if diff else theme.TEXT_SUB, b=diff)
            put(self.c_status, ln.status, color=colors.get(ln.status, theme.TEXT_SUB), b=ln.status in colors,
                tip=f"아직 넣지 않은 자료: {ln.lacking}" if ln.lacking else "")
            put(self.c_note, r.notes.get(key, ""), Qt.AlignmentFlag.AlignLeft, True, tip=r.notes.get(key, ""))
        density.refit(t)

    def _fill_findings(self, r: Optional[vat.Review]) -> None:
        self.find_list.clear()
        found = r.findings(self.client.client_type) if r else []
        n = sum(1 for f in found if f.level == vat.WARN)
        self.find_title.setText(f"확인할 점 {n}건" if n else "확인할 점")
        if r and not found:
            self.find_list.addItem("대조할 자료와 신고서를 넣으면 차이와 확인할 점이 여기에 나옵니다."
                                   if r.is_empty else "넣은 자료에서는 확인할 점이 없습니다.")
        for f in found:
            sub = f.text.startswith(" ")
            it = QListWidgetItem(("      → " + f.text.strip()) if sub else f"[{f.level}]  {f.text}")
            it.setForeground(QColor(theme.TEXT if f.level == vat.WARN else theme.TEXT_SUB))
            self.find_list.addItem(it)

    def _on_edit(self, it: QTableWidgetItem) -> None:
        r = self.review
        if self._loading or r is None:
            return
        key, col = self.table.item(it.row(), C_CHECK).data(Qt.ItemDataRole.UserRole), it.column()
        if col == C_CHECK:
            on = it.checkState() == Qt.CheckState.Checked
            r.checked = [k for k in r.checked if k != key] + ([key] if on else [])
        elif col == self.c_note:
            if it.text().strip():
                r.notes[key] = it.text().strip()
            else:
                r.notes.pop(key, None)
        elif C_HOME <= col < self.c_diff:
            home = col < self.c_ret
            first = C_HOME if home else self.c_ret
            item = next(x for x in r.items if x.key == key)
            store, cur = (r.home_manual, r.home_of(item)) if home else (r.ret_manual, r.ret_of(item))
            if not any(self.table.item(it.row(), first + j).text().strip() for j in range(self.n)):
                store.pop(key, None)                      # 그 항목 칸을 다 지우면 파일에서 읽은 값으로
            else:
                vals = list(cur or (0,) * self.n)
                vals[col - first] = hometax.to_int(it.text())
                store[key] = vals
        vat.save(self.ctx.db, self.client.id, r)
        QTimer.singleShot(0, self.refresh)       # 편집 중인 칸을 지우지 않도록 편집이 끝난 뒤 다시 그림

    # ---- 엑셀 ----
    def export_excel(self, path: Optional[str] = None) -> Optional[str]:
        if self.client is None or self.review is None:
            return None
        ask = path is None
        if ask:
            from ...core.autofetch.files import safe_part
            p = self.review.period
            term = "" if p.term == forms.REG else f"_{p.term.replace(' ', '')}"
            name = f"{safe_part(self.client.name)}_{p.year}{term}_{self.tax} 신고 검토.xlsx"
            start = ReviewPage._last_dir or QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation) or os.path.expanduser("~")
            path, _ = QFileDialog.getSaveFileName(self, "신고 검토 엑셀로 저장", os.path.join(start, name),
                                                  "Excel 파일 (*.xlsx)")
            if not path:
                return None
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            excel.export(path, self.client, self.review)
        except OSError:
            QMessageBox.warning(self, "신고 검토", "파일을 저장할 수 없습니다.\n"
                                "같은 이름의 파일이 엑셀에서 열려 있으면 닫고 다시 저장하세요.")
            return None
        self.ctx.notify.emit(f"엑셀로 저장했습니다: {os.path.basename(path)}")
        if ask and QMessageBox.question(self, "신고 검토", f"엑셀로 저장했습니다.\n{path}\n\n지금 파일을 열까요?"
                                        ) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path
