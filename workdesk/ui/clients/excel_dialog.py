"""엑셀 일괄 업로드: 미리보기 → 검증 결과 확인 → 정상 행만 등록."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...core import excel_io
from ...core.repository import Database
from .. import icons, theme
from ..widgets import Card, label

TEMPLATE_NAME = "OFFICE_거래처_일괄등록_양식.xlsx"


def download_template(parent) -> None:
    path, _ = QFileDialog.getSaveFileName(parent, "엑셀 양식 저장",
                                          os.path.join(os.path.expanduser("~"), TEMPLATE_NAME),
                                          "Excel 파일 (*.xlsx)")
    if not path:
        return
    if not path.lower().endswith(".xlsx"):
        path += ".xlsx"
    try:
        excel_io.write_template(path)
    except OSError as e:
        QMessageBox.warning(parent, "저장 실패", f"양식을 저장하지 못했습니다.\n{e}\n\n"
                                                 "같은 이름의 파일이 엑셀에서 열려 있으면 닫고 다시 시도하세요.")
        return
    QMessageBox.information(parent, "양식 저장 완료",
                            f"표준 양식을 저장했습니다.\n{path}\n\n'작성안내' 시트에 입력 방법이 있습니다.")


def pick_and_parse(parent, db: Database):
    path, _ = QFileDialog.getOpenFileName(parent, "업로드할 엑셀 파일 선택", os.path.expanduser("~"),
                                          "Excel 파일 (*.xlsx)")
    if not path:
        return None
    try:
        return excel_io.parse_upload(path, db.all_biz_nos(), db.all_codes())
    except excel_io.UploadFormatError as e:
        QMessageBox.warning(parent, "업로드할 수 없는 파일", str(e))
    except OSError as e:
        QMessageBox.warning(parent, "파일을 열 수 없습니다", f"{e}\n\n파일이 엑셀에서 열려 있으면 닫고 다시 시도하세요.")
    return None


class ExcelUploadDialog(QDialog):
    def __init__(self, db: Database, result: excel_io.UploadResult, parent=None):
        super().__init__(parent)
        self.db = db
        self.upload = result
        self.registered = False
        self.setWindowTitle("엑셀 일괄 업로드")
        self.resize(1180, 680)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(label("등록 전 미리보기", "pageTitle"))
        self.file_lb = label("", "sub")
        lay.addWidget(self.file_lb)

        card = Card(margins=(8, 14, 8, 8), spacing=8)
        top = QHBoxLayout()
        top.setContentsMargins(12, 0, 12, 0)
        self.summary = label("", "sectionTitle")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        top.addWidget(self.summary)
        top.addStretch(1)
        self.only_err = QCheckBox("오류 행만 보기")
        self.only_err.toggled.connect(self._apply_visibility)
        top.addWidget(self.only_err)
        card.body.addLayout(top)

        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        card.body.addWidget(self.table, 1)
        lay.addWidget(card, 1)

        lay.addWidget(label("오류가 있는 행은 등록되지 않습니다. ‘오류 행 엑셀로 저장’으로 받은 파일을 고친 뒤 "
                            "‘다른 파일 선택’으로 다시 올리면 됩니다. 주민번호는 화면에서 가려 표시합니다.", "muted"))

        btns = QHBoxLayout()
        self.err_btn = QPushButton(" 오류 행 엑셀로 저장")
        self.err_btn.setIcon(icons.icon("download"))
        self.err_btn.clicked.connect(self._export_errors)
        reload_btn = QPushButton(" 다른 파일 선택")
        reload_btn.setIcon(icons.icon("upload"))
        reload_btn.clicked.connect(self._reload)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton()
        self.ok_btn.setProperty("primary", True)
        self.ok_btn.clicked.connect(self._register)
        btns.addWidget(self.err_btn)
        btns.addWidget(reload_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        btns.addWidget(self.ok_btn)
        lay.addLayout(btns)
        self._fill()

    def _fill(self) -> None:
        res = self.upload
        self.file_lb.setText(os.path.basename(res.file_path))
        n_ok, n_err = len(res.ok_rows), len(res.error_rows)
        self.summary.setText(f"총 {len(res.rows)}행 &nbsp; <span style='color:{theme.SUCCESS}'>정상 {n_ok}</span>"
                             f" &nbsp; <span style='color:{theme.DANGER}'>오류 {n_err}</span>")
        headers = ["행", "결과", "오류 사유"] + [c.header for c in excel_io.COLUMNS]
        self.table.clear()
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(res.rows))
        err_bg = QColor(theme.DANGER_LIGHT)
        for r, row in enumerate(res.rows):
            vals = [str(row.row_no), "정상" if row.ok else "오류", " / ".join(row.errors)]
            vals += [row.display(c.key) for c in excel_io.COLUMNS]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if not row.ok:
                    it.setBackground(err_bg)
                if col == 1:
                    it.setForeground(QColor(theme.SUCCESS if row.ok else theme.DANGER))
                if col == 2 and row.errors:
                    it.setForeground(QColor(theme.DANGER))
                    it.setToolTip("\n".join(row.errors))
                self.table.setItem(r, col, it)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, min(max(self.table.columnWidth(2), 160), 420))
        self.err_btn.setEnabled(n_err > 0)
        self.ok_btn.setText(f"정상 {n_ok}건 등록")
        self.ok_btn.setEnabled(n_ok > 0)
        self._apply_visibility()

    def _apply_visibility(self) -> None:
        only = self.only_err.isChecked()
        for r, row in enumerate(self.upload.rows):
            self.table.setRowHidden(r, only and row.ok)

    def _export_errors(self) -> None:
        base = os.path.splitext(self.upload.file_path)[0] + "_오류행.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "오류 행 저장", base, "Excel 파일 (*.xlsx)")
        if not path:
            return
        try:
            excel_io.write_error_rows(path, self.upload.error_rows)
        except OSError as e:
            QMessageBox.warning(self, "저장 실패", str(e))
            return
        QMessageBox.information(self, "저장 완료", f"오류 행 {len(self.upload.error_rows)}건을 저장했습니다.\n{path}\n\n"
                                                   "마지막 ‘오류사유’ 열을 참고해 고친 뒤 다시 업로드하세요.")

    def _reload(self) -> None:
        res = pick_and_parse(self, self.db)
        if res is not None:
            self.upload = res
            self.only_err.setChecked(False)
            self._fill()

    def _register(self) -> None:
        ok_rows = self.upload.ok_rows
        if QMessageBox.question(self, "등록 확인", f"정상 {len(ok_rows)}건을 등록할까요?\n"
                                                  f"(오류 {len(self.upload.error_rows)}건은 등록되지 않습니다)"
                                ) != QMessageBox.StandardButton.Yes:
            return
        success, failed = self.db.add_clients_bulk((r.row_no, r.client) for r in ok_rows)
        fail_total = len(self.upload.error_rows) + len(failed)
        self.registered = success > 0
        msg = f"업로드를 마쳤습니다.\n\n성공 {success}건   ·   실패 {fail_total}건"
        if failed:
            msg += "\n\n등록 중 실패한 행:\n" + "\n".join(f"  {n}행: {why}" for n, why in failed[:20])
        if self.upload.error_rows:
            msg += f"\n\n검증 오류로 제외된 행 {len(self.upload.error_rows)}건은 ‘오류 행 엑셀로 저장’ 후 수정해 다시 올릴 수 있습니다."
        QMessageBox.information(self, "업로드 결과", msg)
        if self.upload.error_rows:
            # 오류 행 내보내기를 할 수 있도록 창을 유지하고, 등록한 행은 목록에서 뺀다
            self.upload = excel_io.UploadResult(rows=self.upload.error_rows, file_path=self.upload.file_path)
            self._fill()
        else:
            self.accept()
