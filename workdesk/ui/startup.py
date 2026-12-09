"""시작 화면: 데이터 파일 선택, 비밀번호 설정/입력."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout)

from .. import APP_NAME
from ..core.repository import Database
from ..core.storage import DEFAULT_DB_NAME
from . import icons, theme
from .widgets import Card, label

MIN_PASSWORD = 6


def _cloud_folder_guess() -> str:
    """OneDrive/Google Drive/Dropbox 폴더가 있으면 기본 위치로 제안한다."""
    home = Path.home()
    candidates = [os.environ.get("OneDrive", ""), os.environ.get("OneDriveConsumer", "")]
    candidates += [str(home / n) for n in ("OneDrive", "Dropbox", "Google Drive", "내 드라이브")]
    candidates += [str(p) for p in home.glob("OneDrive*")]
    for c in candidates:
        if c and os.path.isdir(c):
            return c
    return str(home / "Documents") if (home / "Documents").is_dir() else str(home)


class _Frame(QDialog):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(520)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 28, 28, 24)
        outer.setSpacing(16)
        logo = QLabel(f'OFFICE<span style="color:{theme.PRIMARY}">.</span>')
        logo.setObjectName("Logo")
        logo.setTextFormat(Qt.TextFormat.RichText)
        outer.addWidget(logo)
        self.card = Card()
        self.card.body.addWidget(label(title, "cardTitle"))
        outer.addWidget(self.card)


class DataFileDialog(_Frame):
    """처음 실행했거나 데이터 파일을 찾을 수 없을 때."""

    def __init__(self, missing_path: str = "", parent=None):
        super().__init__("데이터 파일 선택", parent)
        self.path: Optional[str] = None
        b = self.card.body
        if missing_path:
            warn = label(f"이전에 쓰던 데이터 파일을 찾을 수 없습니다.\n{missing_path}\n"
                         "동기화 폴더가 아직 내려받는 중이면 잠시 후 다시 실행하세요.", "sub")
            warn.setWordWrap(True)
            b.addWidget(warn)
        info = label("거래처·일정·할 일은 데이터 파일 하나에 저장됩니다.\n"
                     "여러 컴퓨터에서 쓰려면 OneDrive·구글 드라이브 같은 동기화 폴더에 만들고, "
                     "다른 컴퓨터에서는 ‘기존 데이터 파일 열기’로 같은 파일을 선택하세요.", "sub")
        info.setWordWrap(True)
        b.addWidget(info)
        new_b = QPushButton("  새 데이터 파일 만들기")
        new_b.setIcon(icons.icon("plus", theme.ON_PRIMARY))
        new_b.setProperty("primary", True)
        new_b.setMinimumHeight(42)
        new_b.clicked.connect(self._new)
        open_b = QPushButton("  기존 데이터 파일 열기")
        open_b.setIcon(icons.icon("file"))
        open_b.setMinimumHeight(42)
        open_b.clicked.connect(self._open)
        b.addSpacing(6)
        b.addWidget(new_b)
        b.addWidget(open_b)

    def _new(self):
        start = os.path.join(_cloud_folder_guess(), DEFAULT_DB_NAME)
        path, _ = QFileDialog.getSaveFileName(self, "새 데이터 파일 위치", start, "OFFICE 데이터 (*.db)")
        if path:
            if not path.lower().endswith(".db"):
                path += ".db"
            self.path = path
            self.accept()

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "데이터 파일 열기", _cloud_folder_guess(),
                                              "OFFICE 데이터 (*.db)")
        if path:
            self.path = path
            self.accept()


class PasswordDialog(_Frame):
    """비밀번호 최초 설정 또는 입력. 주민번호 암호화 키가 이 비밀번호에서 만들어진다."""

    def __init__(self, db: Database, parent=None):
        creating = not db.has_password
        super().__init__("비밀번호 설정" if creating else "비밀번호 입력", parent)
        self.creating = creating
        self.db = db
        self.switch_file = False
        b = self.card.body
        fname = label(os.path.basename(db.path), "muted")
        fname.setToolTip(db.path)
        b.addWidget(fname)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw.setPlaceholderText("비밀번호")
        self.pw.setMinimumHeight(40)
        b.addWidget(self.pw)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2.setPlaceholderText("비밀번호 확인")
        self.pw2.setMinimumHeight(40)
        if self.creating:
            b.addWidget(self.pw2)
            note = label("이 비밀번호로 대표자 주민번호를 암호화합니다. 다른 컴퓨터에서도 같은 비밀번호로 엽니다.\n"
                         "※ 비밀번호를 잊으면 저장된 주민번호를 복구할 수 없습니다. 안전한 곳에 따로 보관하세요.", "sub")
            note.setWordWrap(True)
            b.addWidget(note)
            self.pw2.returnPressed.connect(self._submit)
        else:
            self.pw.returnPressed.connect(self._submit)
        self.err = QLabel("")
        self.err.setStyleSheet(f"color: {theme.DANGER};")
        b.addWidget(self.err)

        row = QHBoxLayout()
        if not self.creating:
            other = QPushButton("다른 데이터 파일 선택")
            other.setProperty("flat", True)
            other.clicked.connect(self._switch)
            row.addWidget(other)
        row.addStretch(1)
        quit_b = QPushButton("종료")
        quit_b.clicked.connect(self.reject)
        ok = QPushButton("시작하기" if not self.creating else "설정하고 시작")
        ok.setProperty("primary", True)
        ok.setMinimumWidth(120)
        ok.clicked.connect(self._submit)
        row.addWidget(quit_b)
        row.addWidget(ok)
        self.card.body.addLayout(row)
        self.pw.setFocus()

    def _switch(self):
        self.switch_file = True
        self.reject()

    def _submit(self):
        pw = self.pw.text()
        if self.creating:
            if len(pw) < MIN_PASSWORD:
                self.err.setText(f"비밀번호는 {MIN_PASSWORD}자 이상으로 정하세요.")
                return
            if pw != self.pw2.text():
                self.err.setText("비밀번호 확인이 일치하지 않습니다.")
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.db.set_password(pw)
            finally:
                QApplication.restoreOverrideCursor()
            self.accept()
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok = self.db.unlock(pw)
        finally:
            QApplication.restoreOverrideCursor()
        if ok:
            self.accept()
        else:
            self.err.setText("비밀번호가 올바르지 않습니다.")
            self.pw.selectAll()
            self.pw.setFocus()


def confirm_other_pc(holder: dict, parent=None) -> bool:
    r = QMessageBox.warning(
        parent, "다른 컴퓨터에서 사용 중",
        f"이 데이터 파일을 다른 컴퓨터({holder.get('host', '알 수 없음')})에서 "
        f"{holder.get('since', '')}부터 사용 중인 것으로 표시되어 있습니다.\n\n"
        "두 컴퓨터에서 동시에 수정하면 동기화 충돌로 한쪽 변경 내용이 사라질 수 있습니다.\n"
        "다른 컴퓨터에서 프로그램을 종료했다면 계속해도 됩니다.\n\n계속 여시겠습니까?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    return r == QMessageBox.StandardButton.Yes
