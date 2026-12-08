"""공통 색상·글꼴·스타일시트. 모든 화면이 이 값을 사용해 통일성을 유지한다."""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

# ── 파스텔 톤 색상 ───────────────────────────────────────────
DEFAULT_BG = "#F7F5FA"            # 아주 연한 라벤더 회색
BG = DEFAULT_BG                   # 작업 영역 배경 (화면 설정에서 변경 가능)
SURFACE = "#FFFFFF"               # 카드·사이드바
BORDER = "#ECE8F2"
BORDER_STRONG = "#DED8E8"
TEXT = "#2A2733"
TEXT_SUB = "#6B6678"
TEXT_MUTED = "#A49FB0"
PRIMARY = "#C27C96"               # 포인트(글자·테두리·강조선): 파스텔 로즈를 조금 진하게
PRIMARY_FILL = "#F4CAD7"          # 주요 버튼·선택 상태 바탕 (파스텔 핑크)
PRIMARY_FILL_HOVER = "#EDB7C8"
ON_PRIMARY = "#5E2D43"            # 파스텔 바탕 위 글자색 (읽기 쉬운 진한 로즈)
PRIMARY_DARK = PRIMARY_FILL_HOVER
PRIMARY_LIGHT = "#FBEFF3"
PRIMARY_TINT = "#FDF6F9"
HOVER = "#F4F1F8"
DANGER = "#D0707A"
DANGER_LIGHT = "#FCEEF0"
SUCCESS = "#857E93"               # 완료·발급·입금 표시 (차분한 회보라)
SUNDAY = "#D77A84"
SATURDAY = "#8E86B0"              # 토요일 (연보라)

# 캘린더 항목 종류별 색 (글자색, 배경색) — 파랑·초록 대신 파스텔 라벤더·연회색
KIND_COLORS = {
    "event": ("#6B5B95", "#EFEBF8"),     # 일정: 파스텔 라벤더
    "task": ("#5E5A68", "#F0EFF3"),      # 할 일: 옅은 회색
    "task_done": ("#ABA7B5", "#F6F5F8"),
    "deadline": ("#B0743A", "#FDEEDD"),
}


DEFAULT_FONT_SIZE = 10.0
FONT_SIZE_RANGE = (9, 14)

# 배경색 기본 제공 목록 (이름, 색)
BG_PRESETS = [
    ("파스텔 라벤더 (기본)", DEFAULT_BG),
    ("연회색", "#F6F6F8"),
    ("흰색", "#FFFFFF"),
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
    # 글자 윤곽을 화면 픽셀 격자에 맞춰 또렷하게 (Windows 기본 프로그램과 같은 방식)
    f.setHintingPreference(QFont.HintingPreference.PreferFullHinting if sys.platform.startswith("win")
                           else QFont.HintingPreference.PreferDefaultHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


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
