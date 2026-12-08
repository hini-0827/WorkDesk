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

DEFAULT_DB_NAME = "업무데스크_데이터.db"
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
    """같은 데이터 파일을 두 PC에서 동시에 열면 동기화 충돌이 생길 수 있어 경고용 잠금 파일을 둔다."""

    def __init__(self, db_path: str):
        self.path = Path(db_path + ".lock")
        self.host = socket.gethostname()
        self.pid = os.getpid()
        self.owned = False

    def other_holder(self) -> Optional[dict]:
        """다른 컴퓨터가 사용 중이면 그 정보를, 아니면 None."""
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if info.get("host") == self.host:
            return None  # 같은 PC에서 비정상 종료 후 남은 잠금 → 무시
        return info

    def acquire(self) -> None:
        info = {"host": self.host, "pid": self.pid, "since": datetime.now().strftime("%Y-%m-%d %H:%M")}
        try:
            self.path.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            self.owned = True
        except OSError:
            self.owned = False

    def release(self) -> None:
        if not self.owned:
            return
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            if info.get("host") == self.host and info.get("pid") == self.pid:
                self.path.unlink()
        except (OSError, ValueError):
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
