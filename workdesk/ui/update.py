"""실행 시 새 버전 알림 팝업과 다운로드."""
from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QLabel, QHBoxLayout, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QSizePolicy, QVBoxLayout)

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


class StatusCheckWorker(QThread):
    """환경 설정의 '업데이트 확인': 새 버전 정보(없으면 None)와 확인 성공 여부를 함께 알려 준다."""
    result = Signal(object, bool)

    def run(self):
        ext = ".exe" if sys.platform.startswith("win") else ""
        info, ok = updater.check_latest_status(APP_VERSION, prefer_ext=ext or ".exe")
        self.result.emit(info, ok)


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


class DownloadDialog(QDialog):
    """내려받는 중 창. (Qt 기본 진행 창은 단추 크기를 제멋대로 잡아 잘리거나 커져서 직접 만든다)"""
    canceled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("다운로드")
        self.setModal(True)
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(12)
        self.text = QLabel("새 버전을 내려받는 중…")
        lay.addWidget(self.text)
        # 공통 테마의 진행 막대는 얇아서 'NN%' 글자가 잘리므로 글자가 다 보이는 높이로
        self.bar = QProgressBar()
        self.bar.setObjectName("UpdateProgress")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setFormat("%p%")
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar.setFixedHeight(24)
        self.bar.setStyleSheet(
            f"QProgressBar#UpdateProgress {{ border: none; border-radius: 6px; height: 24px; min-height: 24px;"
            f" background: {theme.HOVER}; color: {theme.TEXT}; {theme.weight_css(600)} text-align: center; }}"
            f"QProgressBar#UpdateProgress::chunk {{ border-radius: 6px; background: {theme.PRIMARY_FILL_HOVER}; }}")
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton("취소")              # 다른 창의 단추와 같은 크기 (글자에 맞춤)
        self.cancel_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self.resize(440, self.sizeHint().height())

    def set_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.bar.setMaximum(100)
            self.bar.setValue(int(done * 100 / total))
            self.text.setText(f"새 버전을 내려받는 중… {done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self.bar.setMaximum(0)

    def reject(self) -> None:                             # 취소 단추 · Esc · 창 닫기
        self.canceled.emit()
        super().reject()

    def finish(self) -> None:
        self.done(QDialog.DialogCode.Accepted)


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
        lay.addWidget(label("데이터 파일은 그대로 두고 프로그램만 바뀝니다. 지금 쓰는 실행 파일 자리에 새 버전이 설치되므로 "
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
        self._progress: Optional[DownloadDialog] = None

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
        self._progress = DownloadDialog(self)
        self._worker = _DownloadWorker(self.info, self)
        self._worker.progressed.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._progress.canceled.connect(self._worker.cancel)
        self._worker.start()
        self._progress.show()

    def _on_progress(self, done: int, total: int):
        if self._progress is None:
            return
        self._progress.set_progress(done, total)

    def _close_progress(self):
        if self._progress is not None:
            self._progress.finish()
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


class UpdateBanner(QFrame):
    """프로그램을 쓰는 중에 새 버전이 나오면 창 맨 위에 뜨는 알림 띠."""

    def __init__(self, info: updater.ReleaseInfo, on_open, on_close, parent=None):
        super().__init__(parent)
        self.info = info
        self.setObjectName("UpdateBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"QFrame#UpdateBanner {{ background: {theme.PRIMARY_LIGHT}; border-bottom: 1px solid {theme.PRIMARY_FILL}; }}"
            f"QFrame#UpdateBanner QLabel {{ color: {theme.TEXT}; background: transparent; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 8, 12, 8)
        lay.setSpacing(10)
        self.text = QLabel(f"새 버전 {info.tag}이(가) 나왔습니다.  (지금 v{APP_VERSION})")
        self.text.setStyleSheet("font-weight: 700;")
        lay.addWidget(self.text)
        lay.addStretch(1)
        self.open_btn = QPushButton("  업데이트")
        self.open_btn.setProperty("primary", True)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.clicked.connect(on_open)
        lay.addWidget(self.open_btn)
        self.close_btn = QPushButton("닫기")
        self.close_btn.setProperty("flat", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("이번에는 닫기 (다시 켜면 또 알려 줍니다)")
        self.close_btn.clicked.connect(on_close)
        lay.addWidget(self.close_btn)


class UpdateNotifier(QObject):
    """새 버전 확인: 켤 때 한 번(창으로 알림) + 쓰는 동안 주기적으로(창 맨 위 알림 띠)."""

    INTERVAL_MS = 60 * 60 * 1000          # 쓰는 동안 1시간마다 확인 (GitHub 확인 횟수 제한을 아끼려고)

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self._first = True                 # 켤 때 확인은 예전처럼 창으로
        self._shown_version: Optional[str] = None   # 이미 알린 버전 (같은 버전은 다시 띄우지 않음)
        self.banner: Optional[UpdateBanner] = None
        self._worker = _CheckWorker(self)
        self._worker.found.connect(self._on_found)
        self._worker.finished.connect(self._after_check)
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self.check_now)
        # 종료할 때 확인 작업이 아직 돌고 있으면 끝날 때까지 잠시 기다린다 (임시 폴더 정리 오류 방지)
        QCoreApplication.instance().aboutToQuit.connect(self._on_quit)

    def start(self, delay_ms: int = 1500):
        QTimer.singleShot(delay_ms, self.check_now)
        self._timer.start()

    def check_now(self):
        if not self._worker.isRunning():
            self._worker.start()

    def _after_check(self):
        self._first = False                # 켤 때 확인이 끝나면, 그다음부터 찾은 새 버전은 알림 띠로

    def _on_quit(self):
        self._timer.stop()
        self._worker.wait(8000)

    def _on_found(self, info: updater.ReleaseInfo):
        if load_config().get("skip_version") == info.version or info.version == self._shown_version:
            return
        self._shown_version = info.version
        if self._first:
            UpdateDialog(info, self.win).exec()
            return
        self.show_banner(info)

    def show_banner(self, info: updater.ReleaseInfo):
        self.hide_banner()
        lay = getattr(self.win, "top_bar_lay", None)
        if lay is None:                    # 알림 자리가 없는 창이면 예전처럼 창으로
            UpdateDialog(info, self.win).exec()
            return
        self.banner = UpdateBanner(info, lambda: self._open(info), self.hide_banner)
        lay.addWidget(self.banner)

    def hide_banner(self):
        if self.banner is not None:
            self.banner.hide()
            self.banner.deleteLater()
            self.banner = None

    def _open(self, info: updater.ReleaseInfo):
        self.hide_banner()
        UpdateDialog(info, self.win).exec()
