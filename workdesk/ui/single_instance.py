"""한 번만 실행: 이미 켜져 있으면 새로 창을 열지 않고 기존 창을 앞으로 띄운다.

같은 Windows 사용자 안에서 이름 붙은 로컬 통로(QLocalServer)로 '보여 줘' 신호를 보낸다.
"""
from __future__ import annotations

import getpass
import hashlib
import sys
import time
from typing import Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QWidget

RESTART_ARG = "--restarted"       # 업데이트 뒤 다시 시작할 때: 예전 프로그램이 닫힐 때까지 잠깐 기다림


def server_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    return "WorkDesk-" + hashlib.sha1(user.encode("utf-8")).hexdigest()[:12]


def _allow_foreground() -> None:
    """새로 실행된 쪽(지금 앞에 있는 프로그램)이 기존 창에 '앞으로 나와도 된다'고 허락 (Windows)."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:  # noqa: BLE001
            pass


def notify_running(name: Optional[str] = None, timeout_ms: int = 400) -> bool:
    """이미 켜진 OFFICE가 있으면 '보여 줘' 신호를 보내고 True."""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    _allow_foreground()
    sock.write(b"show\n")
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


def wait_until_closed(name: Optional[str] = None, seconds: float = 15.0) -> bool:
    """업데이트 뒤 다시 시작: 예전 프로그램이 닫힐 때까지 기다림. 닫혔으면 True."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        sock = QLocalSocket()
        sock.connectToServer(name or server_name())
        if not sock.waitForConnected(200):
            return True
        sock.disconnectFromServer()
        time.sleep(0.3)
    return False


def bring_to_front(w: Optional[QWidget]) -> None:
    if w is None:
        return
    if w.isMinimized():
        w.showNormal()
    elif not w.isVisible():
        w.show()
    w.setWindowState((w.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
    w.raise_()
    w.activateWindow()


def front_window() -> Optional[QWidget]:
    """지금 앞으로 보여 줄 창: 열린 대화상자(비밀번호 등)가 있으면 그것, 아니면 메인 창."""
    app = QApplication.instance()
    if app is None:
        return None
    modal = app.activeModalWidget()
    if modal is not None:
        return modal
    tops = [w for w in app.topLevelWidgets() if w.isVisible() and w.isWindow()]
    main = next((w for w in tops if w.inherits("QMainWindow")), None)
    return main or (tops[0] if tops else None)


class InstanceServer(QObject):
    """첫 번째 실행: 다른 실행에서 오는 '보여 줘' 신호를 받아 창을 앞으로."""
    activated = Signal()

    def __init__(self, name: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._on_connection)

    def start(self) -> bool:
        if self.server.listen(self.name):
            return True
        QLocalServer.removeServer(self.name)        # 비정상 종료로 남은 이름 정리 후 다시
        return self.server.listen(self.name)

    def close(self) -> None:
        self.server.close()

    def _on_connection(self) -> None:
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            s.readyRead.connect(s.readAll)
            s.disconnected.connect(s.deleteLater)
        QTimer.singleShot(0, self._show)

    def _show(self) -> None:
        self.activated.emit()
        bring_to_front(front_window())


_server: Optional[InstanceServer] = None


def claim(argv: list) -> bool:
    """실행 첫머리에서 호출. 이미 켜져 있으면 그 창을 띄우고 False (이 실행은 끝내야 함)."""
    global _server
    if RESTART_ARG in argv:
        wait_until_closed()
    elif notify_running():
        return False
    _server = InstanceServer(parent=QApplication.instance())
    _server.start()
    return True


def release() -> None:
    """다시 시작하기 직전에: 새 실행이 기다리지 않도록 신호 통로를 닫음."""
    if _server is not None:
        _server.close()
