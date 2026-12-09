"""실행 시 새 버전 알림 팝업과 다운로드."""
from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QLabel, QHBoxLayout, QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog,
                               QPushButton, QVBoxLayout)

from .. import APP_VERSION
from ..core import updater
from ..core.storage import load_config, save_config
from . import theme
from .widgets import Card, label


# PyInstaller 단일 실행 파일이 자기 자신을 다시 실행할 때 부모의 임시 폴더(_MEI…)를 함께 쓰지 않도록,
# 내부 환경 변수를 지우고 새 프로그램으로 독립 실행한다. (그대로 두면 종료 시
# "Failed to remove temporary directory" 경고가 뜬다)
_PYI_ENV_VARS = ("_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL",
                 "_PYI_SPLASH_IPC", "_MEIPASS2", "_PYI_LINUX_PROCESS_NAME")


def launch_independent(program: str, args: Optional[list] = None) -> bool:
    env = QProcessEnvironment.systemEnvironment()
    for k in _PYI_ENV_VARS:
        env.remove(k)
    env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
    p = QProcess()
    p.setProgram(program)
    p.setArguments(args or [])
    p.setProcessEnvironment(env)
    r = p.startDetached()
    return bool(r[0] if isinstance(r, tuple) else r)


class _CheckWorker(QThread):
    found = Signal(object)

    def run(self):
        ext = ".exe" if sys.platform.startswith("win") else ""
        info = updater.check_latest(APP_VERSION, prefer_ext=ext or ".exe")
        if info is not None:
            self.found.emit(info)


class _DownloadWorker(QThread):
    progressed = Signal(int, int)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, info: updater.ReleaseInfo, parent=None):
        super().__init__(parent)
        self.info = info
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            path = updater.download(self.info, updater.default_download_dir(),
                                    progress=lambda d, t: self.progressed.emit(d, t),
                                    cancelled=lambda: self._cancel)
        except OSError as e:
            self.failed.emit(str(e))
            return
        self.finished_ok.emit(path)


class UpdateDialog(QDialog):
    def __init__(self, info: updater.ReleaseInfo, parent=None):
        super().__init__(parent)
        self.info = info
        self.setWindowTitle("업데이트 알림")
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addWidget(label("새 버전이 있습니다", "pageTitle"))
        lay.addWidget(label(f"현재 v{APP_VERSION}  →  새 버전 {info.tag}", "sectionTitle"))
        card = Card(margins=(16, 14, 16, 14), spacing=8)
        card.body.addWidget(label("업데이트 내용", "fieldLabel"))
        notes = QPlainTextEdit(info.notes or "변경 내용이 등록되지 않았습니다.")
        notes.setReadOnly(True)
        notes.setMinimumHeight(160)
        card.body.addWidget(notes)
        lay.addWidget(card)
        lay.addWidget(label("데이터 파일은 그대로 두고 프로그램만 바뀝니다. 지금 쓰는 WorkDesk.exe 자리에 새 버전이 설치되므로 "
                            "바탕화면·작업표시줄 아이콘을 그대로 쓰면 됩니다.", "muted"))
        btns = QHBoxLayout()
        skip = QPushButton("이 버전 건너뛰기")
        skip.setProperty("flat", True)
        skip.clicked.connect(self._skip)
        later = QPushButton("다음에")
        later.clicked.connect(self.reject)
        dl = QPushButton("  다운로드")
        dl.setProperty("primary", True)
        dl.setDefault(True)
        dl.clicked.connect(self._download)
        btns.addWidget(skip)
        btns.addStretch(1)
        btns.addWidget(later)
        btns.addWidget(dl)
        lay.addLayout(btns)
        self._worker: Optional[_DownloadWorker] = None
        self._progress: Optional[QProgressDialog] = None

    def _skip(self):
        cfg = load_config()
        cfg["skip_version"] = self.info.version
        save_config(cfg)
        self.reject()

    def _open_page(self):
        QDesktopServices.openUrl(QUrl(self.info.page_url))

    def _download(self):
        if not self.info.asset_url:
            self._open_page()
            self.accept()
            return
        self._progress = QProgressDialog(self)
        self._progress.setWindowTitle("다운로드")
        # 진행 글자(예: 12.3 / 53.2 MB)가 길어져도 잘리지 않게 넉넉한 폭과 줄바꿈
        lb = QLabel("새 버전을 내려받는 중…")
        lb.setWordWrap(True)
        lb.setMinimumWidth(360)
        self._progress.setLabel(lb)
        # 공통 테마의 진행 막대는 높이 6px 짜리 얇은 막대라 안에 그리는 'NN%' 글자가 잘린다.
        # 다운로드 창에는 글자가 다 보이는 높이의 막대를 따로 쓴다.
        bar = QProgressBar()
        bar.setObjectName("UpdateProgress")
        bar.setTextVisible(True)
        bar.setFormat("%p%")
        bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.setFixedHeight(24)
        bar.setStyleSheet(
            f"QProgressBar#UpdateProgress {{ border: none; border-radius: 6px; height: 24px; min-height: 24px;"
            f" background: {theme.HOVER}; color: {theme.TEXT}; font-weight: 600; text-align: center; }}"
            f"QProgressBar#UpdateProgress::chunk {{ border-radius: 6px; background: {theme.PRIMARY_FILL_HOVER}; }}")
        self._progress.setBar(bar)
        self._progress.setCancelButtonText("취소")
        self._progress.setRange(0, 100)
        self._progress.setMinimumWidth(460)
        self._progress.resize(480, 170)
        self._progress.setMinimumDuration(0)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._worker = _DownloadWorker(self.info, self)
        self._worker.progressed.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._progress.canceled.connect(self._worker.cancel)
        self._worker.start()

    def _on_progress(self, done: int, total: int):
        if self._progress is None:
            return
        if total > 0:
            self._progress.setMaximum(100)
            self._progress.setValue(int(done * 100 / total))
            self._progress.setLabelText(f"새 버전을 내려받는 중… {done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self._progress.setMaximum(0)

    def _close_progress(self):
        if self._progress is not None:
            self._progress.close()
            self._progress = None

    def _on_failed(self, msg: str):
        self._close_progress()
        r = QMessageBox.warning(self, "다운로드 실패", f"{msg}\n\n웹 브라우저에서 직접 내려받으시겠습니까?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            self._open_page()

    def _on_done(self, path):
        self._close_progress()
        if path is None:  # 취소
            return
        self.accept()
        win = self.parent()
        current = updater.running_exe()
        if current is not None and str(path).lower().endswith(".exe"):
            try:
                installed = updater.install_in_place(path, current)
            except OSError as e:
                QMessageBox.warning(win, "업데이트", f"새 버전을 지금 프로그램 자리에 설치하지 못했습니다.\n{e}\n\n"
                                                    f"받은 파일을 직접 실행해 주세요:\n{path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
                return
            r = QMessageBox.question(
                win, "업데이트 준비 완료",
                f"새 버전({self.info.tag})을 설치했습니다.\n지금 OFFICE를 다시 시작할까요?\n\n"
                "‘아니요’를 누르면 다음에 실행할 때부터 새 버전이 열립니다.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
            if r == QMessageBox.StandardButton.Yes and win is not None and win.close():
                from .single_instance import RESTART_ARG, release
                release()
                launch_independent(str(installed), [RESTART_ARG])
            return
        QMessageBox.information(win, "다운로드 완료", f"새 버전을 내려받았습니다.\n{path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


class UpdateNotifier(QObject):
    """메인 창이 뜬 뒤 백그라운드에서 새 버전을 확인한다."""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self._worker = _CheckWorker(self)
        self._worker.found.connect(self._on_found)
        # 종료할 때 확인 작업이 아직 돌고 있으면 끝날 때까지 잠시 기다린다 (임시 폴더 정리 오류 방지)
        QCoreApplication.instance().aboutToQuit.connect(lambda: self._worker.wait(8000))

    def start(self, delay_ms: int = 1500):
        QTimer.singleShot(delay_ms, self._worker.start)

    def _on_found(self, info: updater.ReleaseInfo):
        if load_config().get("skip_version") == info.version:
            return
        UpdateDialog(info, self.win).exec()
