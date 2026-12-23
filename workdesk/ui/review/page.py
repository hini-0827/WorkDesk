"""신고 검토 탭: 홈택스 자료와 부가가치세 신고서를 넣으면 항목별로 대조한다."""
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
from ...core.review import excel, hometax, taxreturn, vat
from ...core.review.tables import ReadError
from ...core.storage import load_config
from .. import density, icons, theme
from ..widgets import AppContext, BasePage, Card, CenterCheckDelegate, CenterCombo, ClientPicker, Segment, hint, label

COLS = ["확인", "구분", "항목", "홈택스\n공급가액", "홈택스\n세액", "신고서\n공급가액", "신고서\n세액",
        "차이\n공급가액", "차이\n세액", "결과", "메모"]
C_CHECK, C_SIDE, C_TITLE, C_HS, C_HT, C_RS, C_RT, C_DS, C_DT, C_ST, C_NOTE = range(len(COLS))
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

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(12)

        top = QHBoxLayout()
        top.addWidget(label("신고 검토", "pageTitle"))
        top.addSpacing(10)
        top.addWidget(label("부가가치세 · 일반과세자", "sub"), 0, Qt.AlignmentFlag.AlignBottom)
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

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegateForColumn(C_CHECK, CenterCheckDelegate(self.table))
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        density.setup_fit(self.table, C_TITLE, fixed={C_CHECK: 48}, flex=C_NOTE,
                          uniform=(C_HS, C_HT, C_RS, C_RT, C_DS, C_DT))
        self.table.itemChanged.connect(self._on_edit)
        tc = Card(margins=(10, 8, 10, 8), spacing=4)
        tc.body.addWidget(self.table)
        tc.body.addWidget(hint("차이 = 신고서 − 홈택스 · 금액과 메모는 두 번 눌러 고칩니다"))
        split.addWidget(tc)

        fc = Card(margins=(16, 12, 16, 12), spacing=6)
        self.find_title = label("확인할 점", "cardTitle")
        fc.body.addWidget(self.find_title)
        self.find_list = QListWidget()
        self.find_list.setWordWrap(True)
        self.find_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.find_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.find_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.find_list.setStyleSheet("QListWidget { border: none; background: transparent; }")
        fc.body.addWidget(self.find_list)
        split.addWidget(fc)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        root.addWidget(split, 1)

        ctx.clients_changed.connect(self._clients_changed)
        self._open()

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
    def year_value(self) -> int:
        return int(self.year.currentText()[:4])

    def on_activated(self) -> None:
        self._open()

    def _clients_changed(self) -> None:
        ids = {c.id for c in self.ctx.db.list_clients()}
        self._cache = {k: v for k, v in self._cache.items() if k[0] in ids}
        self.picker.reload()
        self._open()

    def _open(self) -> None:
        cid = self.picker.selected_id()
        self.client = self.ctx.db.get_client(cid) if cid is not None else None
        if self.client is None:
            self.review = None
        else:
            k = (cid, self.year_value(), self.term.value())
            if k not in self._cache:
                self._cache[k] = vat.load(self.ctx.db, self.client, k[1], k[2])
            self.review = self._cache[k]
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
        paths, _ = QFileDialog.getOpenFileNames(self, "홈택스 자료 · 신고서 넣기", start,
                                                "홈택스 자료 · 신고서 (*.pdf *.xls *.xlsx *.csv)")
        if paths:
            ReviewPage._last_dir = os.path.dirname(paths[0])
            self.add_files(paths)

    def load_autofetch(self) -> None:
        if not self._need_client():
            return
        base = load_config().get("autofetch_root") or str(Path(self.ctx.db.path).parent / "자동발급")
        found = vat.find_autofetch(base, self.client.name, self.year_value(), self.term.value())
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
                    self._add_one(p)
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

    def _add_one(self, path: str) -> None:
        biz = self.client.biz_no
        if path.lower().endswith(".pdf"):
            self.review.set_return(taxreturn.parse_file(path), biz)
            return
        try:
            self.review.add_home(hometax.parse_file(path, biz))
        except ReadError as first:
            try:
                ret = taxreturn.parse_file(path)      # 신고서를 엑셀로 저장한 경우
            except ReadError:
                raise first from None
            self.review.set_return(ret, biz)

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
        if QMessageBox.question(self, "신고 검토", f"{self.client.name} · {self.review.period.label}\n"
                                "검토 내용(금액 · 확인 · 메모)을 지울까요?") != QMessageBox.StandardButton.Yes:
            return
        k = (self.client.id, self.year_value(), self.term.value())
        self.review = self._cache[k] = vat.Review(self.review.period)
        self._save()

    # ---- 화면 ----
    def refresh(self) -> None:
        r = self.review
        self._loading = True
        try:
            final = self.term.value().endswith("확정")
            self.six.setEnabled(r is not None and final)
            self.six.setChecked(bool(r and r.period.six))
            for b in (self.reset_btn, self.excel_btn, self.auto_btn, self.add_btn):
                b.setEnabled(r is not None)
            self.home_lb.setText("홈택스 자료:  " + (self._home_text(r) if r else "거래처를 고르세요"))
            self.ret_lb.setText("신고서:  " + ((r.ret_name or "아직 없음 — PDF 또는 엑셀을 넣거나 끌어다 놓으세요") if r else "-"))
            self._fill_table(r)
            self._fill_findings(r)
        finally:
            self._loading = False

    @staticmethod
    def _home_text(r: vat.Review) -> str:
        if not r.home_kinds:
            return "아직 없음 — 홈택스 엑셀을 넣거나 끌어다 놓으세요"
        return " · ".join(f"{name} {r.home_kinds[k][2]}건" for k, name in hometax.KIND_NAMES.items()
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
            for col, pair, manual in ((C_HS, ln.home, r.home_manual), (C_RS, ln.ret, r.ret_manual)):
                for j in (0, 1):
                    if key == "prenotice" and j == 0:
                        put(col, "")
                        continue
                    by_hand = key in manual
                    put(col + j, "" if pair is None else f"{pair[j]:,}", right, True,
                        theme.PRIMARY if by_hand else "", tip="직접 적은 금액" if by_hand else "")
            diff = ln.status == vat.DIFF
            known = ln.home is not None and ln.ret is not None
            for j in (0, 1):
                put(C_DS + j, f"{ln.diff[j]:+,}" if known and ln.diff[j] else "", right,
                    color=theme.DANGER if diff else theme.TEXT_SUB, b=diff)
            put(C_ST, ln.status, color=colors.get(ln.status, theme.TEXT_SUB), b=ln.status in colors,
                tip=f"아직 넣지 않은 자료: {ln.lacking}" if ln.lacking else "")
            put(C_NOTE, r.notes.get(key, ""), Qt.AlignmentFlag.AlignLeft, True, tip=r.notes.get(key, ""))
        density.refit(t)

    def _fill_findings(self, r: Optional[vat.Review]) -> None:
        self.find_list.clear()
        found = r.findings(self.client.client_type) if r else []
        n = sum(1 for f in found if f.level == vat.WARN)
        self.find_title.setText(f"확인할 점 {n}건" if n else "확인할 점")
        if r and not found:
            self.find_list.addItem("홈택스 자료와 신고서를 넣으면 차이와 확인할 점이 여기에 나옵니다."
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
        elif col == C_NOTE:
            if it.text().strip():
                r.notes[key] = it.text().strip()
            else:
                r.notes.pop(key, None)
        elif col in (C_HS, C_HT, C_RS, C_RT):
            home = col in (C_HS, C_HT)
            store, cur = (r.home_manual, r.home_of(vat.ITEM[key])) if home else (r.ret_manual, r.ret_of(vat.ITEM[key]))
            j = col - (C_HS if home else C_RS)
            other = self.table.item(it.row(), col + (1 if j == 0 else -1)).text()
            if not it.text().strip() and (not other.strip() or key == "prenotice"):
                store.pop(key, None)                      # 두 칸을 다 지우면 파일에서 읽은 값으로
            else:
                pair = list(cur or (0, 0))
                pair[j] = hometax.to_int(it.text())
                store[key] = pair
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
            name = f"{safe_part(self.client.name)}_{p.year}_{p.term.replace(' ', '')}_부가가치세 신고 검토.xlsx"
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
