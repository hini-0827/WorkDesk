"""작은 별도 창(앱 모드)으로 웹 페이지 열기.

Windows에 기본으로 깔린 Microsoft Edge(없으면 Chrome)를 '--app' 모드로 실행하면 주소창·탭 없이
작은 창 하나로 열린다. 전용 프로필 폴더를 써서 별도 프로그램으로 실행되므로, 작업이 끝나면
이쪽에서 창을 확실히 닫을 수 있다. 둘 다 없으면 기본 브라우저로 연다.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication

from ..core.storage import config_dir


def _registry_app_path(exe: str) -> Optional[str]:
    try:
        import winreg
    except ImportError:
        return None
    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key_path) as k:
                val, _ = winreg.QueryValueEx(k, "")
                if val and os.path.isfile(val):
                    return val
        except OSError:
            continue
    return None


def find_app_browser() -> Optional[str]:
    """앱 모드 창을 띄울 수 있는 브라우저(Edge → Chrome) 경로."""
    if not sys.platform.startswith("win"):
        return None
    pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    candidates = [_registry_app_path("msedge.exe")]
    candidates += [os.path.join(p, r"Microsoft\Edge\Application\msedge.exe") for p in pf if p]
    candidates += [_registry_app_path("chrome.exe")]
    candidates += [os.path.join(p, r"Google\Chrome\Application\chrome.exe") for p in pf if p]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def open_popup(url: str, width: int = 520, height: int = 640, parent=None) -> Optional[QProcess]:
    """작은 별도 창으로 연다. 닫을 수 있는 QProcess 를 돌려준다(기본 브라우저로 열었으면 None)."""
    browser = find_app_browser()
    if browser is None:
        QDesktopServices.openUrl(QUrl(url))
        return None
    screen = QGuiApplication.primaryScreen()
    x, y = 200, 120
    if screen is not None:
        g = screen.availableGeometry()
        x = g.x() + max((g.width() - width) // 2, 0)
        y = g.y() + max((g.height() - height) // 2, 0)
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    # 예전 검색 창이 화면 없이 남아 있으면 새 창 요청이 거기로 넘어가 창이 안 뜨므로, 먼저 확실히 닫는다
    _kill_profile_browsers(wait=True)
    args = [f"--app={url}", f"--window-size={width},{height}", f"--window-position={x},{y}",
            f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate", "--disable-background-mode", "--new-window"]
    proc = QProcess(parent)
    proc.setProgram(browser)
    proc.setArguments(args)
    proc.start()
    if not proc.waitForStarted(5000):
        QDesktopServices.openUrl(QUrl(url))
        return None
    return proc


def profile_dir() -> Path:
    return Path(config_dir()) / "popup_browser"


def close_popup(proc: Optional[QProcess]) -> None:
    """검색 창을 닫는다. 처음 실행한 프로그램이 이미 끝났어도, 이 창 전용 프로필로 실행 중인
    브라우저 창만 골라 닫는다 (사용자가 쓰는 다른 Edge/Chrome 창에는 영향 없음)."""
    if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
        proc.terminate()
        if proc.waitForFinished(1200):
            return
        proc.kill()
    _kill_profile_browsers(wait=False)


def _kill_profile_browsers(wait: bool) -> None:
    """이 검색 창 전용 프로필로 실행 중인 브라우저만 닫는다 (사용자의 다른 Edge/Chrome 창은 그대로)."""
    if not sys.platform.startswith("win"):
        return
    marker = str(profile_dir()).replace("'", "''")
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
              f"Where-Object {{ $_.CommandLine -like '*{marker}*' }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    args = ["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script]
    if not wait:
        QProcess.startDetached("powershell.exe", args)
        return
    # 기다리지 않고 닫으면, 늦게 실행된 '닫기'가 방금 새로 연 검색 창까지 닫아 버렸음
    p = QProcess()
    p.start("powershell.exe", args)
    if p.waitForStarted(3000):
        p.waitForFinished(6000)
