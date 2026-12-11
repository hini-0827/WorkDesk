"""OFFICE 실행 파일."""
from __future__ import annotations

import os
import sqlite3
import sys
import traceback
from datetime import datetime


def _install_error_handler(app) -> None:
    from PySide6.QtWidgets import QMessageBox
    from workdesk.core.storage import config_dir

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(config_dir() / "error.log", "a", encoding="utf-8") as f:
                f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}]\n{text}")
        except OSError:
            pass
        QMessageBox.critical(None, "오류", "예기치 않은 오류가 발생했습니다. 데이터는 저장된 상태로 유지됩니다.\n\n"
                                         f"{exc}\n\n자세한 내용: {config_dir() / 'error.log'}")

    sys.excepthook = hook


def _schedule_old_cleanup(updater, tries: int = 20, interval_ms: int = 3000) -> None:
    from PySide6.QtCore import QTimer
    exe = updater.running_exe()
    if exe is None or not updater.leftover_old_files(exe):
        return
    state = {"left": tries}

    def attempt():
        if updater.cleanup_old(exe):
            return
        state["left"] -= 1
        if state["left"] > 0:
            QTimer.singleShot(interval_ms, attempt)

    attempt()


def main() -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from workdesk import APP_NAME
    from workdesk.core.repository import Database
    from workdesk.core.storage import LockFile, load_config, make_backup, save_config
    from workdesk.ui.shell import MainWindow
    from workdesk.ui.startup import DataFileDialog, PasswordDialog, confirm_other_pc
    from workdesk.ui.theme import apply_theme
    from workdesk.ui.widgets import AppContext

    from PySide6.QtCore import QLocale

    QLocale.setDefault(QLocale(QLocale.Language.Korean, QLocale.Country.SouthKorea))
    from workdesk.core import updater

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from workdesk.ui import single_instance
    if not single_instance.claim(sys.argv):     # 이미 켜져 있으면 그 창을 앞으로 띄우고 끝
        return 0
    from workdesk.ui.appearance import load_appearance

    apply_theme(app, load_appearance())  # 이 컴퓨터에 저장된 글꼴·배경색
    _install_error_handler(app)

    cfg = load_config()
    missing = ""
    while True:
        path = cfg.get("db_path", "")
        if not path or not os.path.exists(path):
            if path:
                missing = path
            dlg = DataFileDialog(missing)
            if not dlg.exec() or not dlg.path:
                return 0
            path = dlg.path
            missing = ""
            cfg["db_path"] = path
            save_config(cfg)
        try:
            db = Database(path)
        except (sqlite3.Error, OSError) as e:
            QMessageBox.warning(None, "데이터 파일 오류", f"데이터 파일을 열 수 없습니다.\n{path}\n\n{e}")
            cfg.pop("db_path", None)
            continue

        lock = LockFile(db)
        holder = lock.other_holder()
        if holder and not confirm_other_pc(holder):
            db.close()
            return 0

        pw = PasswordDialog(db)
        if pw.exec():
            break
        db.close()
        if pw.switch_file:
            cfg.pop("db_path", None)
            continue
        return 0

    lock.acquire()
    make_backup(db.conn)
    ctx = AppContext(db)
    win = MainWindow(ctx, lock)
    win.show()
    _schedule_old_cleanup(updater)               # 지난 업데이트 때 남은 예전 실행 파일 정리 (지워질 때까지 재시도)
    from workdesk.ui.update import UpdateNotifier
    UpdateNotifier(win).start()   # 새 버전이 있으면 알림 (인터넷 연결이 없으면 조용히 넘어감)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
