"""선 아이콘 (직접 작성한 간단한 SVG)."""
from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS = {
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/><path d="M10 20v-6h4v6"/>',
    "building": '<rect x="4" y="3" width="11" height="18" rx="1.5"/><path d="M15 9h4.5a.5.5 0 0 1 .5.5V21"/>'
                '<path d="M8 7h3M8 11h3M8 15h3"/><path d="M3 21h18"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "filter": '<path d="M4 5h16l-6 7.5V19l-4 1.5v-8z"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "chev-left": '<path d="m15 18-6-6 6-6"/>',
    "chev-right": '<path d="m9 18 6-6-6-6"/>',
    "chev-down": '<path d="m6 9 6 6 6-6"/>',
    "chev-up": '<path d="m6 15 6-6 6 6"/>',
    "back": '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "checklist": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/>'
                 '<path d="m8.5 12 2 2 4-4"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7 7.5 20h9l1-13"/>',
    "upload": '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M4 16v3.5h16V16"/>',
    "download": '<path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M4 16v3.5h16V16"/>',
    "file": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
    "compare": '<rect x="3.5" y="4" width="7" height="16" rx="1.5"/><rect x="13.5" y="4" width="7" height="16" rx="1.5"/>'
               '<path d="M6 8.5h2M6 12h2M16 8.5h2M16 12h2"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "sliders": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/>'
               '<circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "receipt": '<path d="M6 3h12v18l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5L6 21z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    "arrow-right": '<path d="M5 12h13"/><path d="m13 6 6 6-6 6"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "star": '<path d="M12 3.6l2.6 5.2 5.8.9-4.2 4.1 1 5.7L12 16.8l-5.2 2.7 1-5.7-4.2-4.1 5.8-.9z"/>',
    "star-fill": '<path fill="{c}" d="M12 3.6l2.6 5.2 5.8.9-4.2 4.1 1 5.7L12 16.8l-5.2 2.7 1-5.7-4.2-4.1 5.8-.9z"/>',
    "pin": '<path d="M9 3.5h6l-.8 6 3.3 3.5H6.5L9.8 9.5z"/><path d="M12 13v7.5"/>',
    "pin-fill": '<path fill="{c}" d="M9 3.5h6l-.8 6 3.3 3.5H6.5L9.8 9.5z"/><path d="M12 13v7.5"/>',
    "search-plus": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m20 20-4.8-4.8"/><path d="M8 10.5h5M10.5 8v5"/>',
    "note-plus": '<path d="M5 4h14v8"/><path d="M5 4v16h8"/><path d="M8.5 9h7M8.5 12.5h4"/><path d="M18 15v6M15 18h6"/>',
    "note": '<path d="M5 4h14v11l-5 5H5z"/><path d="M14 20v-5h5"/><path d="M8.5 9h7M8.5 12h4"/>',

}


def _svg(name: str, color: str, stroke: float = 1.8) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
            f'{_PATHS[name].replace("{c}", color)}</svg>'
            ).encode()


def _render(name: str, color: str, px: int, stroke: float = 1.8) -> QImage:
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    r = QSvgRenderer(QByteArray(_svg(name, color, stroke)))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    return img


@lru_cache(maxsize=256)
def icon(name: str, color: str = "#6E6866", size: int = 18) -> QIcon:
    ic = QIcon()
    for scale in (1, 2):
        img = _render(name, color, size * scale)
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm)
    return ic


_RESOURCE_DIR = Path(tempfile.gettempdir()) / "workdesk_ui"
CHECK_WHITE_PATH = ""


def register_resources() -> str:
    """스타일시트에서 쓰는 체크박스 아이콘을 PNG로 만들어 경로를 돌려준다."""
    global CHECK_WHITE_PATH
    if CHECK_WHITE_PATH and Path(CHECK_WHITE_PATH).exists() and (_RESOURCE_DIR / "chev_down.png").exists():
        return CHECK_WHITE_PATH                  # 한 번 만든 뒤에는 다시 그리지 않음 (설정 바꿀 때 빠르게)
    _RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
    path = _RESOURCE_DIR / "check_on_primary.png"
    _render("check", "#5A3B3A", 34, stroke=3).save(str(path), "PNG")
    _render("chev-down", "#6E6866", 32, stroke=2.4).save(str(_RESOURCE_DIR / "chev_down.png"), "PNG")
    CHECK_WHITE_PATH = str(path).replace("\\", "/")
    return CHECK_WHITE_PATH
