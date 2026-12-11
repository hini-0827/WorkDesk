"""PC별 설정(데이터 파일 위치), 동시 사용 잠금 파일, 자동 백업."""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

DEFAULT_DB_NAME = "OFFICE_데이터.db"
BACKUP_KEEP = 20


def config_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        d = base / "WorkDesk"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "WorkDesk"
    else:
        d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "workdesk"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _config_file() -> Path:
    return config_dir() / "config.json"


def load_config() -> dict:
    try:
        return json.loads(_config_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    _config_file().write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------- 동시 사용 잠금 ----------------
class LockFile:
    """같은 데이터 파일을 두 PC에서 동시에 열면 동기화 충돌이 생길 수 있어 '사용 중' 표시를 남긴다.

    표시는 별도 파일(.lock) 대신 데이터 파일 안(meta)에 기록해, 폴더에 파일이 따로 생기지 않는다.
    예전 버전이 만든 '*.db.lock' 파일은 열 때 지운다.
    """
    KEY = "in_use"

    def __init__(self, db):
        self.db = db
        self.host = socket.gethostname()
        self.pid = os.getpid()
        self.owned = False
        self._remove_legacy_file()

    def _remove_legacy_file(self) -> None:
        try:
            Path(self.db.path + ".lock").unlink(missing_ok=True)
        except OSError:
            pass

    def _read(self) -> Optional[dict]:
        try:
            raw = self.db.get_setting(self.KEY, "")
            return json.loads(raw) if raw else None
        except (ValueError, Exception):  # noqa: BLE001 - 손상된 값은 무시
            return None

    def other_holder(self) -> Optional[dict]:
        """다른 컴퓨터가 사용 중이면 그 정보를, 아니면 None."""
        info = self._read()
        if not info or info.get("host") == self.host:
            return None  # 같은 PC에서 비정상 종료 후 남은 표시 → 무시
        return info

    def acquire(self) -> None:
        info = {"host": self.host, "pid": self.pid, "since": datetime.now().strftime("%Y-%m-%d %H:%M")}
        try:
            self.db.set_setting(self.KEY, json.dumps(info, ensure_ascii=False))
            self.owned = True
        except Exception:  # noqa: BLE001
            self.owned = False

    def release(self) -> None:
        if not self.owned:
            return
        info = self._read()
        try:
            if info and info.get("host") == self.host and info.get("pid") == self.pid:
                self.db.set_setting(self.KEY, "")
        except Exception:  # noqa: BLE001
            pass
        self.owned = False


# ---------------- 자동 백업 ----------------
def backup_dir() -> Path:
    d = config_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_backup(conn: sqlite3.Connection) -> Optional[Path]:
    """이 PC의 설정 폴더에 데이터 파일 사본을 남긴다(최근 20개 보관)."""
    try:
        target = backup_dir() / f"backup_{datetime.now():%Y%m%d_%H%M%S}.db"
        dst = sqlite3.connect(str(target))
        with dst:
            conn.backup(dst)
        dst.close()
        olds = sorted(backup_dir().glob("backup_*.db"))
        for p in olds[:-BACKUP_KEEP]:
            try:
                p.unlink()
            except OSError:
                pass
        return target
    except (OSError, sqlite3.Error):
        return None
