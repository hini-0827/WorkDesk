"""공통 색상·글꼴·스타일시트. 모든 화면이 이 값을 사용해 통일성을 유지한다."""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

BG = "#F6F6F8"            # 작업 영역 배경
SURFACE = "#FFFFFF"       # 카드·사이드바
BORDER = "#E8E8EC"
BORDER_STRONG = "#D9D9E0"
TEXT = "#1E1F24"
TEXT_SUB = "#5F6270"
TEXT_MUTED = "#9A9CA8"
PRIMARY = "#B24E68"       # 포인트 컬러(차분한 로즈)
PRIMARY_DARK = "#963E56"
PRIMARY_LIGHT = "#F8EEF1"
PRIMARY_TINT = "#FBF4F6"
HOVER = "#F3F3F6"
DANGER = "#D14343"
DANGER_LIGHT = "#FDF0F0"
SUCCESS = "#2F8F5B"
SUNDAY = "#D9534F"
SATURDAY = "#3B6FB6"

# 캘린더 항목 종류별 색 (글자색, 배경색)
KIND_COLORS = {
    "event": ("#2F5E9E", "#EAF1FB"),
    "task": ("#2C7A50", "#E8F5EE"),
    "task_done": ("#9A9CA8", "#F1F1F4"),
    "deadline": ("#A8620F", "#FDF3E4"),
}


def font_family() -> str:
    if sys.platform.startswith("win"):
        return "Malgun Gothic"
    if sys.platform == "darwin":
        return "Apple SD Gothic Neo"
    return "Noto Sans CJK KR"


STYLESHEET = f"""
* {{ color: {TEXT}; }}
QWidget#AppRoot, QWidget#PageRoot {{ background: {BG}; }}
QToolTip {{ background: {TEXT}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}

/* ---------- 왼쪽 탭 바 ---------- */
QFrame#NavRail {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QLabel#Logo {{ font-size: 22px; font-weight: 800; color: {TEXT}; }}
QLabel#LogoSub {{ font-size: 11px; color: {TEXT_MUTED}; }}
QPushButton#NavButton {{
    text-align: left; padding: 10px 14px; border: 1px solid transparent; border-radius: 10px;
    background: transparent; color: {TEXT_SUB}; font-size: 14px;
}}
QPushButton#NavButton:hover {{ background: {HOVER}; }}
QPushButton#NavButton:checked {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; color: {TEXT}; font-weight: 700;
}}
QFrame#DataFileBox {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 10px; }}

/* ---------- 카드 ---------- */
QFrame[card="true"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px; }}
QLabel[role="pageDate"] {{ color: {TEXT_SUB}; font-size: 12px; }}
QLabel[role="pageTitle"] {{ font-size: 24px; font-weight: 800; }}
QLabel[role="cardTitle"] {{ font-size: 16px; font-weight: 700; }}
QLabel[role="sectionTitle"] {{ font-size: 15px; font-weight: 700; }}
QLabel[role="sub"] {{ color: {TEXT_SUB}; }}
QLabel[role="muted"] {{ color: {TEXT_MUTED}; font-size: 12px; }}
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
    background: {PRIMARY}; border: 1px solid {PRIMARY}; color: white; font-weight: 700;
}}
QPushButton[primary="true"]:hover, QToolButton[primary="true"]:hover {{ background: {PRIMARY_DARK}; }}
QToolButton[primary="true"] {{ padding-right: 30px; }}
QToolButton[primary="true"]::menu-button {{
    border: none; border-left: 1px solid rgba(255,255,255,0.35); width: 24px;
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
    background: {PRIMARY}; border-color: {PRIMARY}; color: white; font-weight: 700;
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
QCheckBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; image: url(:/check-white); }}
QProgressBar {{ background: {HOVER}; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 3px; }}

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
    color: {TEXT_SUB}; font-size: 11px;
}}
QLabel[pill="today"] {{ background: {PRIMARY_LIGHT}; color: {PRIMARY}; border-radius: 6px; padding: 1px 6px; font-size: 11px; font-weight: 700; }}
QLabel[pill="overdue"] {{ background: {DANGER_LIGHT}; color: {DANGER}; border-radius: 6px; padding: 1px 6px; font-size: 11px; font-weight: 700; }}
QLabel[pill="date"] {{ color: {TEXT_SUB}; font-size: 12px; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {TEXT_SUB}; }}
QDialog {{ background: {BG}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {PRIMARY_LIGHT}; color: {TEXT}; }}
"""


def apply_theme(app: QApplication) -> None:
    from . import icons
    check_path = icons.register_resources()
    f = QFont(font_family())
    f.setPointSizeF(10)
    app.setFont(f)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET.replace("url(:/check-white)", f'url("{check_path}")'))


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def set_prop(w: QWidget, name: str, value) -> None:
    w.setProperty(name, value)
    repolish(w)
