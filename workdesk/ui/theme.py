"""공통 색상·글꼴·스타일시트. 모든 화면이 이 값을 사용해 통일성을 유지한다."""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

# ── 색상: 흰색 바탕 + 보내주신 파스텔 색상표에서 고른 조합 ──────────────
#   포인트(로즈): F2D3D5 · E5BBBE · D4A3A1 · C39599
#   일정(세이지): D6E1D6 · 5C6E56   신고기한(살구): F0D8B8 · 8F5E53
#   할 일(라벤더 그레이): DBE6EB · 565D83   완료: F5ECDA · B1A995
#   글자: 444447 · 636464 · B1A995
DEFAULT_BG = "#FFFFFF"            # 작업 영역 배경: 흰색 (화면 설정에서 변경 가능)
BG = DEFAULT_BG
SURFACE = "#FFFFFF"               # 카드·사이드바
BORDER = "#ECE7E5"
BORDER_STRONG = "#DDD6D3"
TEXT = "#444447"
TEXT_SUB = "#636464"
TEXT_MUTED = "#B1A995"
PRIMARY = "#C39599"               # 포인트(글자·테두리·강조선)
PRIMARY_FILL = "#E5BBBE"          # 주요 버튼·선택 상태 바탕
PRIMARY_FILL_HOVER = "#D4A3A1"
ON_PRIMARY = "#4F3A40"            # 포인트 바탕 위 글자 (진한 로즈 브라운)
PRIMARY_DARK = PRIMARY_FILL_HOVER
PRIMARY_LIGHT = "#F9EDEE"         # F2D3D5 보다 한 단계 옅게
PRIMARY_TINT = "#FCF6F6"
HOVER = "#F7F3F2"
DANGER = "#C8685E"                # 미수 (DB7E6A 계열을 글자로 읽히게 조금 진하게)
DANGER_LIGHT = "#FBEDEA"
SUCCESS = "#6A756A"
WARN = "#A8726E"                  # 미발급 등 주의 표시 (더스티 로즈를 글자로 읽히게)               # 발급·입금 (차분한 올리브 그레이)
SUNDAY = "#DB7E6A"
SATURDAY = "#7774B6"

# 캘린더 항목 종류별 색 (글자색, 배경색) — 'Cotton Candy' 팔레트(파란색 제외)
#   회청색 C8CED6 · 연회색 E7E4E2 · 연핑크 F0CFCC · 더스티 로즈 BA8C8A
KIND_COLORS = {
    "event": ("#8A5A58", "#F0CFCC"),     # 일정: 연핑크
    "deadline": ("#FFFFFF", "#BA8C8A"),  # 신고기한: 더스티 로즈 (가장 눈에 띄게)
    "task": ("#4D5562", "#C8CED6"),      # 할 일: 회청색
    "task_done": ("#9A9592", "#E7E4E2"), # 완료한 할 일: 연회색
}
# 범례 점 색 (글자색이 흰색인 종류도 보이도록 바탕색 기준)
KIND_DOT = {"event": "#E3B2AE", "deadline": "#BA8C8A", "task": "#AEB6C2", "task_done": "#D3CFCC"}


DEFAULT_FONT_SIZE = 10.0
FONT_SIZE_RANGE = (9, 14)

# 배경색 기본 제공 목록 (이름, 색)
BG_PRESETS = [
    ("흰색 (기본)", DEFAULT_BG),
    ("파스텔 라벤더", "#F7F5FA"),
    ("연회색", "#F6F6F8"),
    ("따뜻한 베이지", "#F7F4EE"),
    ("연한 파랑", "#F1F5FA"),
    ("연한 초록", "#F1F6F2"),
    ("연한 분홍", "#FAF3F5"),
]


def default_font_family() -> str:
    return font_family()


def font_family() -> str:
    if sys.platform.startswith("win"):
        return "Malgun Gothic"
    if sys.platform == "darwin":
        return "Apple SD Gothic Neo"
    return "Noto Sans CJK KR"


def build_stylesheet(bg: str, pt: float, check_path: str) -> str:
    """배경색·기본 글자 크기를 반영한 스타일시트.

    글자 크기는 모두 정수 픽셀(px)로 지정한다. 10pt 같은 값은 13.33px처럼 소수 픽셀이 되어
    Windows에서 글자가 뭉개지거나 이글거려 보이기 때문이다.
    """
    BG = bg  # noqa: N806
    px = base_px(pt)
    return f"""
* {{ color: {TEXT}; }}
QWidget#AppRoot, QWidget#PageRoot {{ background: {BG}; }}
QToolTip {{ background: {TEXT}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}

/* ---------- 왼쪽 탭 바 ---------- */
QFrame#NavRail {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QLabel#Logo {{ font-size: {px + 11}px; font-weight: 800; color: {TEXT}; }}
QPushButton#NavButton {{
    text-align: left; padding: 10px 14px; border: 1px solid transparent; border-radius: 10px;
    background: transparent; color: {TEXT_SUB}; font-size: {px + 1}px;
}}
QPushButton#NavButton:hover {{ background: {HOVER}; }}
QPushButton#NavButton:checked {{
    background: {PRIMARY_LIGHT}; border: 1px solid {PRIMARY_FILL}; color: {ON_PRIMARY}; font-weight: 700;
}}
QFrame#DataFileBox {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 10px; }}

/* ---------- 카드 ---------- */
QFrame[card="true"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px; }}
QLabel[role="pageDate"] {{ color: {TEXT_SUB}; font-size: {px - 1}px; }}
QLabel[role="pageTitle"] {{ font-size: {px + 11}px; font-weight: 800; }}
QLabel[role="cardTitle"] {{ font-size: {px + 3}px; font-weight: 700; }}
QLabel[role="sectionTitle"] {{ font-size: {px + 2}px; font-weight: 700; }}
QLabel[role="sub"] {{ color: {TEXT_SUB}; }}
QLabel[role="muted"] {{ color: {TEXT_MUTED}; font-size: {px - 1}px; }}
QLabel[role="count"] {{ color: {TEXT_MUTED}; font-weight: 600; }}
QLabel[role="fieldLabel"] {{ color: {TEXT_SUB}; font-weight: 600; }}
QLabel[role="empty"] {{ color: {TEXT_MUTED}; padding: 18px; }}

/* ---------- 버튼 ---------- */
QPushButton, QToolButton {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    padding: 7px 14px; color: {TEXT};
}}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {TEXT_MUTED}; background: {BG}; }}
QPushButton[primary="true"], QToolButton[primary="true"] {{
    background: {PRIMARY_FILL}; border: 1px solid {PRIMARY_FILL}; color: {ON_PRIMARY}; font-weight: 700;
}}
QPushButton[primary="true"]:hover, QToolButton[primary="true"]:hover {{ background: {PRIMARY_FILL_HOVER}; border-color: {PRIMARY_FILL_HOVER}; }}
QToolButton[primary="true"] {{ padding-right: 30px; }}
QToolButton[primary="true"]::menu-button {{
    border: none; border-left: 1px solid rgba(94,45,67,0.18); width: 24px;
    border-top-right-radius: 8px; border-bottom-right-radius: 8px;
}}
QPushButton[danger="true"] {{ color: {DANGER}; border-color: #EFC9C9; }}
QPushButton[danger="true"]:hover {{ background: {DANGER_LIGHT}; }}
QPushButton[flat="true"], QToolButton[flat="true"] {{ border: none; background: transparent; padding: 4px 6px; }}
QPushButton[flat="true"]:hover, QToolButton[flat="true"]:hover {{ background: {HOVER}; }}
QToolButton[active="true"] {{ border-color: {PRIMARY}; color: {PRIMARY}; background: {PRIMARY_LIGHT}; font-weight: 700; }}

/* 클릭형 선택 버튼 (구분·상태·원천세 등) */
QPushButton[choice="true"] {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    padding: 7px 14px; color: {TEXT_SUB};
}}
QPushButton[choice="true"]:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton[choice="true"]:checked {{
    background: {PRIMARY_FILL}; border-color: {PRIMARY_FILL}; color: {ON_PRIMARY}; font-weight: 700;
}}
QPushButton[choice="true"]:disabled {{ color: {TEXT_MUTED}; background: {BG}; border-color: {BORDER}; }}
QPushButton[segment="true"] {{
    background: transparent; border: none; border-radius: 7px; padding: 6px 14px; color: {TEXT_SUB};
}}
QPushButton[segment="true"]:checked {{ background: {SURFACE}; color: {TEXT}; font-weight: 700; border: 1px solid {BORDER_STRONG}; }}
QFrame#SegmentBox {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 9px; }}

/* ---------- 입력 ---------- */
QLineEdit, QComboBox, QPlainTextEdit, QDateEdit, QTimeEdit, QSpinBox {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 7px 10px;
    selection-background-color: {PRIMARY_LIGHT}; selection-color: {TEXT};
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QDateEdit:focus, QTimeEdit:focus {{ border: 1px solid {PRIMARY}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: {BG}; color: {TEXT_MUTED}; }}
QLineEdit:read-only {{ background: {BG}; }}
QLineEdit[error="true"], QComboBox[error="true"] {{ border: 1px solid {DANGER}; background: {DANGER_LIGHT}; }}
QFrame[error="true"] {{ border: 1px solid {DANGER}; border-radius: 9px; }}
QLineEdit#SearchBox {{ padding-left: 8px; border-radius: 10px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ border: 1px solid {BORDER_STRONG}; selection-background-color: {PRIMARY_LIGHT}; selection-color: {TEXT}; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border-radius: 5px; border: 1px solid {BORDER_STRONG}; background: white; }}
QCheckBox::indicator:checked {{ background: {PRIMARY_FILL}; border-color: {PRIMARY}; image: url("{check_path}"); }}
QProgressBar {{ background: {HOVER}; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {PRIMARY_FILL_HOVER}; border-radius: 3px; }}

/* ---------- 목록·표 ---------- */
QFrame#ClientSidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QTreeWidget#ClientTree {{ border: none; background: transparent; outline: 0; }}
QTreeWidget#ClientTree::item, QTreeWidget#ClientTree::item:selected, QTreeWidget#ClientTree::item:hover {{
    background: transparent; border: none;
}}
QTableWidget {{
    border: none; background: {SURFACE}; gridline-color: transparent; outline: 0;
    selection-background-color: {PRIMARY_LIGHT}; selection-color: {TEXT};
}}
QTableWidget::item {{ padding: 4px 8px; border-bottom: 1px solid {BORDER}; }}
QHeaderView::section {{
    background: {SURFACE}; color: {TEXT_SUB}; font-weight: 600; border: none;
    border-bottom: 1px solid {BORDER_STRONG}; padding: 8px;
}}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #D4D4DB; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #D4D4DB; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QFrame#FilterPopup {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 12px; }}
QFrame#TaskRow {{ background: transparent; border-radius: 10px; }}
QFrame#TaskRow:hover {{ background: {HOVER}; }}
QLabel[tag="true"] {{
    background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; padding: 1px 6px;
    color: {TEXT_SUB}; font-size: {px - 2}px;
}}
QLabel[pill="today"] {{ background: {PRIMARY_LIGHT}; color: {PRIMARY}; border-radius: 6px; padding: 1px 6px; font-size: {px - 2}px; font-weight: 700; }}
QLabel[pill="overdue"] {{ background: {DANGER_LIGHT}; color: {DANGER}; border-radius: 6px; padding: 1px 6px; font-size: {px - 2}px; font-weight: 700; }}
QLabel[pill="date"] {{ color: {TEXT_SUB}; font-size: {px - 1}px; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {TEXT_SUB}; }}
QDialog {{ background: {BG}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {PRIMARY_LIGHT}; color: {TEXT}; }}
"""


def apply_theme(app: QApplication, appearance: dict | None = None) -> None:
    """글꼴·글자 크기·배경색을 적용한다. 실행 중에 다시 불러도 즉시 반영된다."""
    global BG
    from . import icons
    a = normalize_appearance(appearance or {})
    BG = a["bg"]
    check_path = icons.register_resources()
    app.setFont(make_font(a["font_family"], base_px(a["font_size"])))
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet(a["bg"], a["font_size"], check_path))


def base_px(pt: float) -> int:
    """화면 설정의 pt 값을 정수 픽셀로 (9pt→12px, 10pt→13px, 11pt→15px …)."""
    return int(round(float(pt) * 4 / 3))


def make_font(family: str, pixel_size: int, bold: bool = False) -> QFont:
    """선명하게 보이도록 정수 픽셀 크기와 글꼴 힌팅을 적용한 글꼴."""
    f = QFont(family)
    f.setPixelSize(max(8, int(pixel_size)))
    f.setBold(bold)
    f.setHintingPreference(hinting_for(family))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


# 글자 윤곽을 화면 픽셀에 딱 맞추는 '완전 힌팅'은 Windows 기본 글꼴(맑은 고딕 등)처럼 힌팅 정보가 충실한 글꼴에서만
# 선명하고, 다른 글꼴(OTF·웹폰트 등)에서는 획이 뭉개지거나 깨져 보일 수 있어 그 외 글꼴은 글꼴 기본값을 쓴다.
FULL_HINTING_FONTS = {"malgun gothic", "맑은 고딕", "gulim", "굴림", "dotum", "돋움", "batang", "바탕",
                      "segoe ui", "arial", "tahoma", "verdana"}


def hinting_for(family: str):
    if sys.platform.startswith("win") and family.strip().casefold() in FULL_HINTING_FONTS:
        return QFont.HintingPreference.PreferFullHinting
    return QFont.HintingPreference.PreferDefaultHinting


def font_px(font: QFont) -> int:
    if font.pixelSize() > 0:
        return font.pixelSize()
    if font.pointSizeF() > 0:
        return base_px(font.pointSizeF())
    return 13


def sized(font: QFont, delta_px: int = 0, bold=None) -> QFont:
    """기준 글꼴에서 크기만 정수 픽셀로 바꾼 글꼴 (직접 그리는 화면용)."""
    f = QFont(font)
    f.setPixelSize(max(8, font_px(font) + int(delta_px)))
    f.setHintingPreference(hinting_for(f.family()))
    if bold is not None:
        f.setBold(bold)
    return f


def normalize_appearance(a: dict) -> dict:
    """저장된 화면 설정을 검사해 안전한 값으로 바꾼다."""
    from PySide6.QtGui import QColor
    family = str(a.get("font_family") or default_font_family())
    try:
        size = float(a.get("font_size", DEFAULT_FONT_SIZE))
    except (TypeError, ValueError):
        size = DEFAULT_FONT_SIZE
    size = min(max(size, FONT_SIZE_RANGE[0]), FONT_SIZE_RANGE[1])
    c = QColor(str(a.get("bg") or DEFAULT_BG))
    if not c.isValid() or not is_light(c):
        c = QColor(DEFAULT_BG)
    return {"font_family": family, "font_size": size, "bg": c.name().upper()}


def is_light(c) -> bool:
    """진한 글자가 잘 보이는 밝은 배경인지."""
    lum = 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
    return lum >= 0.82


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def set_prop(w: QWidget, name: str, value) -> None:
    w.setProperty(name, value)
    repolish(w)
