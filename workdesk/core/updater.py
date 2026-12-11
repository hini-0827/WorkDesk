"""새 버전 확인과 내려받기 (GitHub Releases).

- 실행할 때 UPDATE_REPO 저장소의 최신 릴리스(v1.2.0 같은 태그)를 확인한다.
- 지금 버전보다 높으면 화면에 알림을 띄운다. 인터넷이 안 되거나 확인에 실패하면 조용히 넘어간다.
- 거래처 데이터는 주고받지 않는다. 버전 정보 조회와 실행 파일 다운로드만 한다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

UPDATE_REPO = "hini-0827/WorkDesk"
API_URL = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
# GitHub API는 인터넷 연결(공인 IP)마다 한 시간에 60번까지만 답한다. 사무실 여러 컴퓨터가 15분마다 확인하거나
# 업데이트가 잦은 날에는 금방 막혀 '확인하지 못했습니다'가 뜨므로, 그때는 API가 아닌 릴리스 웹 페이지로 확인한다.
LATEST_PAGE_URL = f"https://github.com/{UPDATE_REPO}/releases/latest"
ASSET_URL = "https://github.com/" + UPDATE_REPO + "/releases/download/{tag}/{name}"
NOTES_URL = "https://raw.githubusercontent.com/" + UPDATE_REPO + "/{tag}/RELEASE_NOTES.md"
ASSET_NAME = "WorkDesk.exe"
TIMEOUT = 6
USER_AGENT = "WorkDesk-Updater"


@dataclass
class ReleaseInfo:
    version: str          # "1.2.0"
    tag: str              # "v1.2.0"
    title: str
    notes: str
    page_url: str         # 릴리스 웹 페이지
    asset_url: str        # 실행 파일 직접 다운로드 주소 ("" 이면 없음)
    asset_name: str
    asset_size: int


def parse_version(s: str) -> tuple[int, ...]:
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", s or "")
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:  # 실행 파일에 포함된 인증서 묶음(certifi)이 있으면 사용
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:  # noqa: BLE001
        pass
    return ctx


def _pick_asset(assets: list, prefer_ext: str) -> dict:
    for a in assets:
        if str(a.get("name", "")).lower().endswith(prefer_ext):
            return a
    return assets[0] if assets else {}


def parse_release(data: dict, prefer_ext: str = ".exe") -> Optional[ReleaseInfo]:
    tag = str(data.get("tag_name") or "")
    if not parse_version(tag) or data.get("draft") or data.get("prerelease"):
        return None
    asset = _pick_asset(data.get("assets") or [], prefer_ext)
    return ReleaseInfo(
        version=".".join(str(x) for x in parse_version(tag)), tag=tag,
        title=str(data.get("name") or tag), notes=str(data.get("body") or "").strip(),
        page_url=str(data.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases/latest"),
        asset_url=str(asset.get("browser_download_url") or ""), asset_name=str(asset.get("name") or ""),
        asset_size=int(asset.get("size") or 0),
    )


def check_latest_status(current_version: str, prefer_ext: str = ".exe") -> tuple[Optional[ReleaseInfo], bool]:
    """(새 버전 ReleaseInfo 또는 None, 확인 성공 여부). 인터넷 연결이 없으면 (None, False)."""
    if os.environ.get("WORKDESK_NO_UPDATE_CHECK"):
        return None, False
    req = urllib.request.Request(API_URL, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as r:
            data = json.loads(r.read().decode("utf-8"))
        info = parse_release(data, prefer_ext)
    except (urllib.error.URLError, OSError, ValueError):
        info = None
    if info is None:                      # API가 막혔거나(횟수 제한) 답이 이상하면 웹 페이지로
        try:
            info = latest_from_page(prefer_ext)
        except (urllib.error.URLError, OSError, ValueError):
            return None, False
        if info is None:
            return None, False
    if info and is_newer(info.version, current_version):
        return info, True
    return None, info is not None


def latest_from_page(prefer_ext: str = ".exe") -> Optional[ReleaseInfo]:
    """API 없이 최신 릴리스 확인: /releases/latest 가 /releases/tag/v1.2.3 으로 넘어가는 주소에서 태그를 읽는다."""
    req = urllib.request.Request(LATEST_PAGE_URL, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as r:
        final = r.geturl()
    m = re.search(r"/releases/tag/([^/?#]+)", final or "")
    if not m:
        return None
    tag = urllib.request.unquote(m.group(1))
    if not parse_version(tag):
        return None
    notes = ""
    try:
        nreq = urllib.request.Request(NOTES_URL.format(tag=tag), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(nreq, timeout=TIMEOUT, context=_ssl_context()) as r:
            notes = r.read().decode("utf-8", "replace").strip()
    except (urllib.error.URLError, OSError, ValueError):
        pass
    name = ASSET_NAME if prefer_ext == ".exe" else ""
    return ReleaseInfo(version=".".join(str(x) for x in parse_version(tag)), tag=tag, title=f"OFFICE {tag}",
                       notes=notes, page_url=final,
                       asset_url=ASSET_URL.format(tag=tag, name=name) if name else "", asset_name=name,
                       asset_size=0)


def check_latest(current_version: str, prefer_ext: str = ".exe") -> Optional[ReleaseInfo]:
    """새 버전이 있으면 ReleaseInfo, 없거나 확인할 수 없으면 None."""
    return check_latest_status(current_version, prefer_ext)[0]


def default_download_dir() -> Path:
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


def download(info: ReleaseInfo, dest_dir: Path,
             progress: Callable[[int, int], None] = lambda done, total: None,
             cancelled: Callable[[], bool] = lambda: False) -> Optional[Path]:
    """실행 파일을 내려받아 경로를 돌려준다. 취소하면 None. 실패하면 OSError."""
    if not info.asset_url:
        raise OSError("이 릴리스에는 내려받을 실행 파일이 없습니다.")
    name = info.asset_name or f"WorkDesk_{info.tag}.exe"
    stem, ext = os.path.splitext(name)
    target = dest_dir / f"{stem}_{info.tag}{ext}" if info.tag not in stem else dest_dir / name
    part = target.with_name(target.name + ".part")
    req = urllib.request.Request(info.asset_url, headers={"User-Agent": USER_AGENT,
                                                          "Accept": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.asset_size or 0)
            done = 0
            while True:
                if cancelled():
                    break
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                progress(done, total)
        if cancelled():
            part.unlink(missing_ok=True)
            return None
        if total and part.stat().st_size != total:
            part.unlink(missing_ok=True)
            raise OSError("다운로드가 중간에 끊겼습니다. 다시 시도해 주세요.")
        if target.exists():
            target.unlink()
        part.rename(target)
        return target
    except urllib.error.URLError as e:
        part.unlink(missing_ok=True)
        raise OSError(f"다운로드하지 못했습니다: {e.reason}") from e


# ---------------- 실행 중인 프로그램 자리에 새 버전 설치 ----------------
def running_exe() -> Optional[Path]:
    """실행 파일(WorkDesk.exe)로 실행 중이면 그 경로, 소스로 실행 중이면 None."""
    if getattr(sys, "frozen", False) and sys.executable.lower().endswith(".exe"):
        return Path(sys.executable)
    return None


def _old_path(current_exe: Path) -> Path:
    """(이전 버전 방식) 실행 파일 옆에 남던 'WorkDesk.exe.old'."""
    return current_exe.with_name(current_exe.name + ".old")


def old_dir() -> Path:
    """교체된 예전 실행 파일을 잠시 두는 곳 (Windows 임시 폴더 안)."""
    return Path(tempfile.gettempdir()) / "WorkDesk_old"


def install_in_place(new_file: Path, current_exe: Path) -> Path:
    """새 실행 파일을 지금 쓰는 WorkDesk.exe 자리로 옮긴다.

    Windows는 실행 중인 exe를 덮어쓸 수 없지만 옮길 수는 있으므로, 지금 파일을 임시 폴더로 옮긴 뒤
    (다른 드라이브라 옮길 수 없으면 옆에 'WorkDesk.exe.old'로) 새 파일을 원래 이름으로 옮긴다.
    바탕화면·작업표시줄 바로가기는 그대로 새 버전을 연다. 실패하면 원래대로 되돌린다.
    예전 파일은 다음 실행 때 cleanup_old 가 지운다.
    """
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    old = None
    try:
        old_dir().mkdir(parents=True, exist_ok=True)
        old = old_dir() / f"WorkDesk_{stamp}.exe.old"
        current_exe.rename(old)
    except OSError:
        old = _old_path(current_exe)
        if old.exists():
            old.unlink()
        current_exe.rename(old)
    try:
        shutil.move(str(new_file), str(current_exe))
    except OSError:
        if not current_exe.exists():
            shutil.move(str(old), str(current_exe))
        raise
    return current_exe


def leftover_old_files(current_exe: Optional[Path]) -> list[Path]:
    files = [p for p in old_dir().glob("*.old")] if old_dir().is_dir() else []
    if current_exe is not None:
        side = _old_path(current_exe)
        if side.exists():
            files.append(side)
    return files


def cleanup_old(current_exe: Optional[Path]) -> bool:
    """지난 업데이트 때 남은 예전 실행 파일을 지운다. 모두 지웠으면 True.

    방금 다시 시작한 경우 예전 프로그램이 아직 끝나는 중이라 지워지지 않을 수 있어,
    호출하는 쪽에서 잠시 뒤 다시 시도한다.
    """
    ok = True
    for f in leftover_old_files(current_exe):
        try:
            f.unlink()
        except OSError:
            ok = False
    return ok
