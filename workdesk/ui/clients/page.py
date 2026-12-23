"""거래처 관리 탭: 거래처 사이드바 + (검색·필터·거래처 추가) + 목록/상세."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QMenu, QMessageBox, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from ...core import constants as C
from ...core import query
from .. import density, icons, theme
from ..widgets import AppContext, BasePage
from .excel_dialog import ExcelUploadDialog, download_template, pick_and_parse
from .form import ClientForm
from .list_view import ClientTable, FilterPopup
from .sidebar import ClientSidebar


class ClientsPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self._all = []
        self._open_id: Optional[int] = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = ClientSidebar()
        self.sidebar.client_selected.connect(self.open_client)
        root.addWidget(self.sidebar)

        main = QWidget()
        mlay = QVBoxLayout(main)
        mlay.setContentsMargins(28, 22, 28, 18)
        mlay.setSpacing(16)
        root.addWidget(main, 1)

        # ---- 상단: 검색 / 필터 / 거래처 추가 ----
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBox")
        self.search.setPlaceholderText("상호명, 사업자번호, 대표자명, 거래처코드로 검색  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMinimumHeight(38)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.apply_view)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        bar.addWidget(self.search, 1)

        self.filter_btn = QToolButton()
        self.filter_btn.setText(" 필터")
        self.filter_btn.setIcon(icons.icon("filter"))
        self.filter_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.filter_btn.setMinimumHeight(38)
        self.filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_btn.clicked.connect(self._show_filter)
        self.filter_popup = FilterPopup(self)
        self.filter_popup.changed.connect(self.apply_view)
        bar.addWidget(self.filter_btn)

        # 이관한 거래처는 목록에서 빼고, 이 단추를 켜면 이관 거래처만 따로 본다
        self.transfer_btn = QToolButton()
        self.transfer_btn.setText(" 이관 거래처")
        self.transfer_btn.setCheckable(True)
        self.transfer_btn.setMinimumHeight(38)
        self.transfer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.transfer_btn.setToolTip("켜면 이관한 거래처만 목록에 보입니다 (끄면 이관 거래처를 뺀 목록)")
        self.transfer_btn.toggled.connect(lambda _on: self.apply_view())
        bar.addWidget(self.transfer_btn)

        self.add_btn = QToolButton()
        self.add_btn.setText(" 거래처 추가")
        self.add_btn.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        self.add_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_btn.setProperty("primary", True)
        self.add_btn.setMinimumHeight(38)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setToolTip("새 거래처 등록 (Ctrl+N)\n화살표: 엑셀 일괄 업로드 / 양식 다운로드")
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu = QMenu(self.add_btn)
        a1 = QAction(icons.icon("edit"), "직접 등록", menu)
        a1.triggered.connect(self.new_client)
        a2 = QAction(icons.icon("upload"), "엑셀 일괄 업로드…", menu)
        a2.triggered.connect(self.upload_excel)
        a3 = QAction(icons.icon("download"), "엑셀 표준 양식 다운로드…", menu)
        a3.triggered.connect(lambda: download_template(self))
        menu.addAction(a1)
        menu.addSeparator()
        menu.addAction(a2)
        menu.addAction(a3)
        self.add_btn.setMenu(menu)
        self.add_btn.clicked.connect(self.new_client)
        bar.addWidget(self.add_btn)

        # 거래처 추가 옆: 목록에서 체크한 거래처 삭제
        self.del_btn = QToolButton()
        self.del_btn.setText(" 삭제")
        self.del_btn.setIcon(icons.icon("trash", theme.DANGER))
        self.del_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.del_btn.setMinimumHeight(38)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setToolTip("목록 맨 앞 체크 상자로 체크한 거래처를 삭제합니다")
        self.del_btn.setStyleSheet(f"QToolButton {{ color: {theme.DANGER}; }}")
        self.del_btn.clicked.connect(lambda: self.delete_checked())
        bar.addWidget(self.del_btn)
        mlay.addLayout(bar)

        # ---- 목록 / 상세 ----
        self.stack = QStackedWidget()
        self.table = ClientTable()
        self.table.client_activated.connect(self.open_client)
        self.table.checked_changed.connect(self._on_checked_changed)
        self.form = ClientForm(ctx)
        self.form.saved.connect(self._on_saved)
        self.form.back_requested.connect(self.show_list)
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.form)
        mlay.addWidget(self.stack, 1)

        sc_find = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        sc_find.activated.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        sc_new = QShortcut(QKeySequence(QKeySequence.StandardKey.New), self)
        sc_new.activated.connect(self.new_client)

        self.reload()

    def apply_density(self) -> None:
        for w in (self.search, self.filter_btn, self.transfer_btn, self.add_btn, self.del_btn):
            w.setMinimumHeight(density.pick(38, 34, 30))
        self.sidebar.apply_density()
        self.sidebar.setVisible(theme.DENSITY < 2)      # 작은 창: 목록 표와 같은 내용이라 표에 자리를 내줌
        self.form.apply_density()

    # ================= 데이터 =================
    def reload(self) -> None:
        self._all = self.ctx.db.list_clients()
        self.apply_view()

    def apply_view(self) -> None:
        f = self.filter_popup.current()
        n = f.active_count()
        self.filter_btn.setText(f" 필터 {n}" if n else " 필터")
        theme.set_prop(self.filter_btn, "active", bool(n))
        shown = query.apply(self._all, self.search.text(), f)
        self.sidebar.set_clients(shown, len(self._all), self._open_id if self._is_detail() else None)
        transfer_mode = self.transfer_btn.isChecked()
        rows = [c for c in query.flat_sidebar_order(shown)
                if (c.status == C.TRANSFER_STATUS) == transfer_mode]
        n_tr = sum(1 for c in self._all if c.status == C.TRANSFER_STATUS)
        self.transfer_btn.setText(f" 이관 거래처 {n_tr}" if n_tr else " 이관 거래처")
        theme.set_prop(self.transfer_btn, "active", transfer_mode)
        self.table.set_clients(rows, len(self._all))

    def _is_detail(self) -> bool:
        return self.stack.currentWidget() is self.form

    # ================= 화면 전환 =================
    def can_leave(self) -> bool:
        if not (self._is_detail() and self.form.is_dirty()):
            return True
        r = QMessageBox.question(
            self, "저장하지 않은 변경 사항",
            "수정한 내용이 저장되지 않았습니다. 저장할까요?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if r == QMessageBox.StandardButton.Save:
            self._leaving = True           # 다른 곳으로 가면서 저장 → 목록으로 돌아가지 않고 가려던 곳으로
            try:
                return self.form.save()
            finally:
                self._leaving = False
        return r == QMessageBox.StandardButton.Discard

    def open_client(self, client_id: int) -> None:
        if self._is_detail() and self._open_id == client_id:
            return
        if not self.can_leave():
            self.sidebar.select_client(self._open_id if self._is_detail() else None)
            return
        if not self.form.load_client(client_id):
            QMessageBox.warning(self, "거래처", "거래처 정보를 찾을 수 없습니다. 목록을 새로 고칩니다.")
            self.reload()
            return
        self._open_id = client_id
        self.stack.setCurrentWidget(self.form)
        self.sidebar.select_client(client_id)

    def new_client(self) -> None:
        if not self.can_leave():
            return
        self._open_id = None
        self.sidebar.select_client(None)
        self.stack.setCurrentWidget(self.form)
        self.form.load_new()

    def show_list(self) -> None:
        if not self.can_leave():
            return
        self._open_id = None
        self.sidebar.select_client(None)
        self.stack.setCurrentWidget(self.table)

    def _on_saved(self, client_id: int) -> None:
        self._open_id = client_id
        self.reload()                      # 사이드바 회사명·대표자·사업자번호·정렬 자동 갱신
        self.sidebar.select_client(client_id)
        self.ctx.clients_changed.emit()
        self.ctx.notify.emit("저장했습니다.")
        if self._is_detail() and not getattr(self, "_leaving", False):
            self.show_list()               # 저장하면 거래처 목록으로 돌아감 (새 거래처·수정 모두)

    # ================= 체크한 거래처 삭제 =================
    def _on_checked_changed(self, n: int) -> None:
        self.del_btn.setText(f" 삭제 ({n})" if n else " 삭제")

    def delete_checked(self, confirm: bool = True) -> int:
        """목록에서 체크한 거래처를 삭제한다. 삭제한 수."""
        if self._is_detail():
            if not self.can_leave():
                return 0
            self.show_list()
        ids = set(self.table.checked)
        targets = [c for c in self._all if c.id in ids]
        if not targets:
            QMessageBox.information(self, "거래처 삭제", "목록 맨 앞 체크 상자로 삭제할 거래처를 먼저 체크하세요.")
            return 0
        if confirm:
            names = "\n".join(f"· {c.name}" for c in targets[:10])
            more = f"\n· 외 {len(targets) - 10}곳" if len(targets) > 10 else ""
            r = QMessageBox.warning(
                self, "거래처 삭제",
                f"체크한 거래처 {len(targets)}곳을 삭제할까요?\n\n{names}{more}\n\n"
                "그 거래처의 미수 관리 기록 · 메모 · 신고 리스트 기록도 함께 지워지고, "
                "일정·할 일은 거래처 연결만 풀립니다.\n삭제하면 되돌릴 수 없습니다.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if r != QMessageBox.StandardButton.Yes:
                return 0
        n = self.ctx.db.delete_clients([c.id for c in targets])
        self.table.checked -= ids
        self.reload()
        self.ctx.clients_changed.emit()
        self.ctx.notify.emit(f"거래처 {len(targets)}곳을 삭제했습니다.")
        return n

    # ================= 필터·엑셀 =================
    def _show_filter(self) -> None:
        self.filter_popup.adjustSize()
        pos = self.filter_btn.mapToGlobal(QPoint(self.filter_btn.width() - self.filter_popup.width(),
                                                 self.filter_btn.height() + 6))
        self.filter_popup.move(pos)
        self.filter_popup.show()

    def upload_excel(self) -> None:
        if not self.can_leave():
            return
        res = pick_and_parse(self, self.ctx.db)
        if res is None:
            return
        dlg = ExcelUploadDialog(self.ctx.db, res, self)
        dlg.exec()
        if dlg.registered:
            self.reload()
            self.ctx.clients_changed.emit()
