"""브라우저 조정 구성요소(Playwright 드라이버) 준비.

드라이버(node.exe 등, 약 100MB)를 실행 파일에 넣으면 OFFICE.exe가 켤 때마다 그것까지 풀어야 해서 매우 느려진다.
그래서 실행 파일에는 넣지 않고, 자동 발급을 처음 쓸 때 같은 버전의 릴리스에서 한 번만 내려받아
%APPDATA%\\WorkDesk\\pw_driver 에 두고 쓴다.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

ASSET = "playwright-driver-win.zip"


def _pw_version() -> str:
    try:
        from playwright._repo_version import version
        return str(version)
    except Exception:  # noqa: BLE001
        return "unknown"


def _bundled() -> bool:
    """드라이버가 이미 함께 들어 있는지 (소스로 실행 · 예전 방식 빌드)."""
    try:
        import playwright
        d = Path(playwright.__file__).parent / "driver"
        return (d / "package" / "cli.js").exists()
    except Exception:  # noqa: BLE001
        return False


def driver_dir(base: Path) -> Path:
    return base / "pw_driver" / _pw_version()


def _paths(d: Path) -> tuple[Path, Path]:
    node = d / ("node.exe" if sys.platform.startswith("win") else "node")
    return node, d / "package" / "cli.js"


def ensure_driver(base: Path, log: Callable[[str], None] = lambda _t: None,
                  urls: Optional[list[str]] = None) -> None:
    """필요하면 드라이버를 내려받고, Playwright가 그 위치를 쓰게 한다."""
    if _bundled():
        return
    d = driver_dir(base)
    node, cli = _paths(d)
    if not (node.exists() and cli.exists()):
        _download(d, log, urls or _default_urls())
        node, cli = _paths(d)
        if not (node.exists() and cli.exists()):
            raise RuntimeError("브라우저 조정 구성요소를 준비하지 못했습니다. 인터넷 연결을 확인해 주세요.")
    import playwright._impl._transport as transport
    transport.compute_driver_executable = lambda: (str(node), str(cli))


def _default_urls() -> list[str]:
    from ... import APP_VERSION
    from ..updater import UPDATE_REPO
    return [f"https://github.com/{UPDATE_REPO}/releases/download/v{APP_VERSION}/{ASSET}",
            f"https://github.com/{UPDATE_REPO}/releases/latest/download/{ASSET}"]


def _download(d: Path, log: Callable[[str], None], urls: list[str]) -> None:
    from ..updater import USER_AGENT, _ssl_context
    log("자동 발급 구성요소를 처음 한 번 내려받는 중입니다 (약 40MB, 잠시만 기다려 주세요)…")
    d.parent.mkdir(parents=True, exist_ok=True)
    last: Optional[Exception] = None
    for url in urls:
        tmp_zip = Path(tempfile.mkstemp(suffix=".zip", dir=d.parent)[1])
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as r, open(tmp_zip, "wb") as f:
                shutil.copyfileobj(r, f, 1024 * 1024)
            work = Path(tempfile.mkdtemp(dir=d.parent))
            with zipfile.ZipFile(tmp_zip) as z:
                z.extractall(work)
            root = work
            if not (root / "package").exists():          # 압축 안에 폴더가 하나 더 있는 경우
                subs = [p for p in root.iterdir() if p.is_dir()]
                if len(subs) == 1 and (subs[0] / "package").exists():
                    root = subs[0]
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
            os.replace(root, d)
            shutil.rmtree(work, ignore_errors=True)
            log("자동 발급 구성요소를 준비했습니다.")
            return
        except Exception as e:  # noqa: BLE001
            last = e
        finally:
            try:
                tmp_zip.unlink()
            except OSError:
                pass
    raise RuntimeError(f"자동 발급 구성요소를 내려받지 못했습니다. 인터넷 연결을 확인해 주세요. ({last})")
