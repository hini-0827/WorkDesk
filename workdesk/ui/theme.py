"""공통 색상·글꼴·스타일시트. 모든 화면이 이 값을 사용해 통일성을 유지한다."""
from __future__ import annotations

import re
import sys

from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

# ── 색상: 흰색 바탕 + 'Cotton Candy' 팔레트(파란색 제외) ──────────────────
#   연회색 E7E4E2 · 연핑크 F0CFCC · 더스티 로즈 BA8C8A  (푸른 기가 있는 색은 쓰지 않음)
#   (글자로 쓰는 색은 같은 색을 진하게 한 톤으로 읽기 쉽게)
DEFAULT_BG = "#FFFFFF"            # 작업 영역 배경: 흰색 (화면 설정에서 변경 가능)
BG = DEFAULT_BG
SURFACE = "#FFFFFF"               # 카드·사이드바
BORDER = "#EDEAE8"                # 연회색 E7E4E2 계열
BORDER_STRONG = "#E7E4E2"
TEXT = "#45403F"
TEXT_SUB = "#6E6866"
TEXT_MUTED = "#AAA4A1"
PRIMARY = "#BA8C8A"               # 더스티 로즈: 강조선·테두리·포인트 글자
PRIMARY_FILL = "#F0CFCC"          # 연핑크: 주요 버튼·선택 상태 바탕
PRIMARY_FILL_HOVER = "#E8BDB9"
ON_PRIMARY = "#5A3B3A"            # 연핑크 바탕 위 글자
PRIMARY_DARK = PRIMARY_FILL_HOVER
PRIMARY_LIGHT = "#F9EBE9"         # 연핑크를 더 옅게
PRIMARY_TINT = "#FCF5F4"
HOVER = "#F5F3F2"                 # 연회색을 더 옅게
DANGER = "#A9605C"                # 미수 (더스티 로즈를 진하게)
DANGER_LIGHT = "#F9EBE9"
SUCCESS = "#7A7270"               # 발급·입금 (따뜻한 회색)
WARN = "#A9726F"                  # 미발급 (더스티 로즈 글자)
SUNDAY = "#BA8C8A"
SATURDAY = "#8A8482"               # 토요일 (따뜻한 회색)

# 캘린더 항목 종류별 색 (글자색, 배경색)
KIND_COLORS = {
    "event": ("#8A5A58", "#F0CFCC"),     # 일정: 연핑크
    "deadline": ("#FFFFFF", "#BA8C8A"),  # 신고기한: 더스티 로즈
    "task": ("#5E5856", "#E7E4E2"),      # 할 일: 연회색
    "task_done": ("#AAA4A1", "#F5F3F2"), # 완료한 할 일: 더 옅은 회색
}
# 범례 점 색 = 캘린더에 표시되는 바탕색과 같게
KIND_DOT = {k: v[1] for k, v in KIND_COLORS.items()}


DEFAULT_FONT_SIZE = 10.0
FONT_SIZE_RANGE = (9, 14)

# 배경색 기본 제공 목록 (이름, 색)
BG_PRESETS = [
    ("흰색 (기본)", DEFAULT_BG),
    ("연회색", "#F5F3F2"),
    ("연핑크", "#FCF5F4"),
    ("따뜻한 베이지", "#F7F4EE"),
]


def default_font_family() -> str:
    return font_family()


def font_family() -> str:
    if sys.platform.startswith("win"):
        return "Malgun Gothic"
    if sys.platform == "darwin":
        return "Apple SD Gothic Neo"
    return "Noto Sans CJK KR"


CURRENT_FAMILY = ""
DENSITY = 0                       # 창 크기에 따른 화면 밀도 단계 (density.py): 0 넓음 · 1 보통 · 2 작은 창
DENSITY_PX = 0                    # 작은 창에서 쓸 글자 크기(px), 0이면 화면 설정 그대로
_LAST_APPEARANCE: dict = {}
_WEIGHTS: dict[str, set[int]] = {}

# 앱 글꼴(QApplication.setFont)만으로는 Windows가 따로 정해 두는 표·목록·메뉴 글꼴이 바뀌지 않아
# (기본 글꼴로 보임) 이 종류들에도 같은 글꼴을 직접 지정한다.
CLASS_FONT_WIDGETS = ("QAbstractItemView", "QHeaderView", "QMenu", "QMenuBar", "QMessageBox", "QToolTip",
                      "QStatusBar", "QComboBox", "QLineEdit", "QTabBar", "QGroupBox", "QCheckBox", "QRadioButton")


def _styles_weights(family: str) -> set[int]:
    ws: set[int] = set()
    try:
        for st in QFontDatabase.styles(family):
            w = int(QFontDatabase.weight(family, st))
            if w > 0:
                ws.add(w)
    except Exception:  # noqa: BLE001
        pass
    return ws


def _family_weights(family: str) -> set[int]:
    """글꼴에 들어 있는 굵기들. 한글 이름(맑은 고딕 등)으로 못 찾으면 실제로 쓰이는 글꼴 이름으로 다시 찾고,
    그래도 모르면 보통·굵게만 있다고 본다 (없는 굵기를 흉내 내어 깨져 보이는 것을 막기 위해)."""
    key = family.casefold()
    if key not in _WEIGHTS:
        ws = _styles_weights(family)
        if not ws:
            try:
                real = QFontInfo(QFont(family)).family()
            except Exception:  # noqa: BLE001
                real = ""
            if real and real.casefold() != key:
                ws = _styles_weights(real)
        _WEIGHTS[key] = ws or {400, 700}
    return _WEIGHTS[key]


def real_weight(w: int, family: str = "") -> int:
    """글꼴에 실제로 있는 굵기 중 가장 가까운 것 (같으면 더 굵은 쪽).

    맑은 고딕처럼 보통(400)·굵게(700)만 있는 글꼴에 600·800을 쓰면 Windows가 굵기를 흉내 내어
    그리면서 글자가 번지고 깨져 보이므로, 있는 굵기로 바꿔 쓴다.
    """
    ws = _family_weights(family or CURRENT_FAMILY) if (family or CURRENT_FAMILY) else set()
    if not ws or w in ws:
        return w
    return min(ws, key=lambda x: (abs(x - w), -x))


def weight_css(w: int) -> str:
    return f"font-weight: {real_weight(w)};"


def _css_family(family: str) -> str:
    return '"' + str(family).replace('\\', '').replace('"', '') + '"'


def build_stylesheet(bg: str, pt: float, check_path: str, family: str = "") -> str:
    """배경색·기본 글자 크기를 반영한 스타일시트.

    글자 크기는 모두 정수 픽셀(px)로 지정한다. 10pt 같은 값은 13.33px처럼 소수 픽셀이 되어
    Windows에서 글자가 뭉개지거나 이글거려 보이기 때문이다.
    """
    arrow_path = (check_path.rsplit("/", 1)[0] + "/chev_down.png") if "/" in check_path else ""
    BG = bg  # noqa: N806
    px = ui_px(pt, family) if family else base_px(pt)
    css = _build_css(BG, px, check_path, arrow_path, family)
    if DENSITY:
        css = _tighten(css)
    if family:
        css = re.sub(r"font-weight: (\d+)", lambda m: f"font-weight: {real_weight(int(m.group(1)), family)}", css)
    return css


def _tighten(css: str) -> str:
    """작은 창: 단추 · 입력 칸 · 표의 안쪽 여백을 줄인다 (들여쓰기 등 20px 넘는 여백은 그대로)."""
    kv, kh = ((0.8, 0.75), (0.6, 0.55))[DENSITY - 1]

    def pad(m):
        nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
        out = []
        for i, n in enumerate(nums):
            k = kv if (i % 2 == 0 and len(nums) > 1) else kh
            out.append(n if n > 20 else round(n * k))
        return "padding: " + " ".join(f"{n}px" for n in out) + ";"

    return re.sub(r"padding: ((?:\d+px ?)+);", pad, css)


def _build_css(BG: str, px: int, check_path: str, arrow_path: str, family: str) -> str:  # noqa: N803
    return f"""
* {{ color: {TEXT};{(" font-family: " + ", ".join(_css_family(x) for x in font_families(family)) + ";") if family else ""} }}
QWidget#AppRoot, QWidget#PageRoot {{ background: {BG}; }}
QToolTip {{ background: {TEXT}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}

/* ---------- 왼쪽 탭 바 ---------- */
QFrame#NavRail {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QLabel#Logo {{ font-size: {px + 11}px; font-weight: 800; color: {TEXT}; }}
/* 탭 단추는 투명 대신 탭 바와 같은 흰 바탕: 투명 바탕 위 글자는 Windows가 흐리게(회색 번짐) 그려
   누르기 전·후 글자가 달라 보이던 문제. 굵기도 글꼴에 실제로 있는 굵게(700)로 같게. */
QPushButton#NavButton {{
    text-align: left; padding: 8px 12px; border: 1px solid {SURFACE}; border-radius: 8px;
    background: {SURFACE}; color: {TEXT}; font-size: {px}px; font-weight: 700;
}}
QPushButton#NavButton:hover {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#NavButton:checked {{
    background: {PRIMARY_LIGHT}; border: 1px solid {PRIMARY_FILL}; color: {ON_PRIMARY}; font-weight: 700;
}}
QPushButton#NavSubButton {{
    text-align: left; padding: 7px 12px 7px 39px; border: none; border-radius: 6px;
    background: {SURFACE}; color: {TEXT}; font-size: {px + 1}px; font-weight: 400;
}}
QPushButton#NavSubButton:hover {{ background: {HOVER}; color: {TEXT}; }}
QToolButton#NavFold {{ border: none; border-radius: 5px; background: transparent; padding: 0px; }}
QToolButton#NavFold:hover {{ background: {PRIMARY_FILL}; }}
QPushButton#NavSubButton:checked {{ background: {PRIMARY_TINT}; color: {ON_PRIMARY}; font-weight: 700; }}
QLineEdit#SearchBox {{ font-size: {max(px - 1, 11)}px; }}
QFrame#DataFileBox QLabel {{ font-size: {max(px - 2, 10)}px; }}
QFrame#StatTile {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#StatDivider {{ background: {BORDER}; margin: 10px 0px; }}
QFrame#BoardCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#BoardCard:hover {{ border: 1px solid {PRIMARY_FILL}; }}
QFrame#BoardCard[selected="true"] {{ background: {PRIMARY_TINT}; border: 2px solid {PRIMARY}; }}
QFrame#MemoCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#MemoCard:hover {{ border: 1px solid {BORDER_STRONG}; }}
QFrame#MemoCard[pinned="true"] {{ background: {PRIMARY_TINT}; border: 1px solid {PRIMARY_FILL}; }}
QFrame#MemoCard[flash="true"] {{ border: 1px solid {PRIMARY}; }}
QLabel#MemoBadge {{ background: {PRIMARY_FILL}; color: {ON_PRIMARY}; border-radius: 8px; padding: 1px 8px;
    font-weight: 700; font-size: {px - 1}px; }}
QLabel#MemoSection {{ font-weight: 700; }}
QScrollArea#MemoScroll, QWidget#MemoList {{ background: transparent; }}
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
/* 아이콘만 있는 작은 단추: 기본 여백(7px 14px) 때문에 아이콘이 가려지지 않게 여백 0 */
QToolButton[iconOnly="true"] {{ border: none; background: transparent; padding: 0px; border-radius: 7px; }}
QToolButton[iconOnly="true"]:hover {{ background: {HOVER}; }}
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
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{arrow_path}"); width: 11px; height: 11px; }}
QComboBox::down-arrow:on {{ top: 1px; }}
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
QTableWidget[dense="true"]::item {{ padding: 2px 1px; }}
QHeaderView::section {{
    background: {SURFACE}; color: {TEXT_SUB}; font-weight: 600; border: none;
    border-bottom: 1px solid {BORDER_STRONG}; padding: 8px;
}}
QTableWidget[dense="true"] QHeaderView::section {{ padding: 5px 1px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #DAD6D4; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #DAD6D4; border-radius: 4px; min-width: 30px; }}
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
    global BG, CURRENT_FAMILY, _LAST_APPEARANCE
    from . import icons
    a = normalize_appearance(appearance or {})
    _LAST_APPEARANCE = dict(a)
    BG = a["bg"]
    CURRENT_FAMILY = a["font_family"]
    check_path = icons.register_resources()
    font = make_font(a["font_family"], ui_px(a["font_size"], a["font_family"]))
    if app.font() != font:
        app.setFont(font)
    for cls in CLASS_FONT_WIDGETS:
        if app.font(cls) != font:
            QApplication.setFont(font, cls)
    if app.style().name().lower() != "fusion":
        app.setStyle("Fusion")
    # 글꼴 이름도 스타일시트에 넣는다: 스타일시트로 크기·굵기를 정한 곳(왼쪽 탭 바·제목 등)이 예전 글꼴로
    # 남아 글꼴이 섞여 보이던 문제를 막는다. 스타일시트 전체 적용은 오래 걸리므로 바뀐 경우에만.
    css = build_stylesheet(a["bg"], a["font_size"], check_path, a["font_family"])
    if app.styleSheet() != css:
        app.setStyleSheet(css)


def appearance_px() -> int:
    """화면 설정에서 고른 글자 크기(px). 작은 창에서 줄이기 전 값."""
    a = _LAST_APPEARANCE or normalize_appearance({})
    return _setting_px(a["font_size"], a["font_family"])


def set_density(app: QApplication, level: int, px: int) -> bool:
    """창 크기 단계가 바뀌었을 때 글꼴 · 스타일을 다시 적용. 바뀐 것이 있으면 True."""
    global DENSITY, DENSITY_PX
    want = px if level == 2 else 0
    if (level, want) == (DENSITY, DENSITY_PX):
        return False
    DENSITY, DENSITY_PX = level, want
    apply_theme(app, _LAST_APPEARANCE)
    return True


def base_px(pt: float) -> int:
    """화면 설정의 pt 값을 정수 픽셀로 (9pt→12px, 10pt→13px, 11pt→15px …)."""
    return int(round(float(pt) * 4 / 3))


# ---------- 글꼴별 최적화 ----------
# 같은 13px이라도 글꼴마다 한글이 차지하는 높이가 달라(나눔·프리텐다드·Noto 등) 글자가 너무 크거나 작아 보인다.
# 기준 글꼴(맑은 고딕)의 한글 높이에 맞춰 글꼴마다 크기 배율을 자동으로 정한다.
REF_FONTS = ("Malgun Gothic", "맑은 고딕")
_SCALE: dict[str, float] = {}
_HANGUL_SAMPLE = "가각나한글월"


def _hangul_height(family: str) -> float:
    f = QFont(family)
    f.setPixelSize(100)
    fm = QFontMetricsF(f)
    if not all(fm.inFont(c) for c in "가한"):
        return 0.0
    return fm.tightBoundingRect(_HANGUL_SAMPLE).height()


def _ref_family() -> str:
    fams = {x.casefold() for x in QFontDatabase.families()}
    for r in REF_FONTS:
        if r.casefold() in fams:
            return r
    return ""


def font_scale(family: str) -> float:
    """기준 글꼴과 한글 크기가 비슷해 보이도록 곱할 배율 (0.85~1.2, 0.05 단위)."""
    if not family or QGuiApplication.instance() is None:
        return 1.0
    key = family.casefold()
    if key in _SCALE:
        return _SCALE[key]
    scale = 1.0
    try:
        ref = _ref_family()
        if ref and key not in {r.casefold() for r in REF_FONTS}:
            mine, base = _hangul_height(family), _hangul_height(ref)
            if mine > 0 and base > 0:
                scale = min(1.2, max(0.85, round(base / mine * 20) / 20))
    except Exception:  # noqa: BLE001
        scale = 1.0
    _SCALE[key] = scale
    return scale


def ui_px(pt: float, family: str = "") -> int:
    """화면 설정 크기(pt) → 그 글꼴에 맞춘 정수 픽셀. 작은 창에서는 줄인 크기."""
    px = _setting_px(pt, family)
    return min(px, DENSITY_PX) if DENSITY_PX else px


def _setting_px(pt: float, family: str = "") -> int:
    return max(8, int(round(base_px(pt) * font_scale(family or CURRENT_FAMILY))))


def font_families(family: str) -> list[str]:
    """한글이 없는 글꼴(Segoe UI 등)을 골라도 한글은 늘 같은 글꼴(맑은 고딕)로 보이도록 대체 글꼴을 붙인다."""
    out = [family] if family else []
    if not family or QGuiApplication.instance() is None:
        return out
    try:
        has_hangul = _hangul_height(family) > 0
    except Exception:  # noqa: BLE001
        has_hangul = True
    ref = "" if has_hangul else _ref_family()      # 한글이 있는 글꼴은 그 글꼴 하나만 쓴다
    if ref and ref.casefold() != family.casefold():
        out.append(ref)
    return out


def make_font(family: str, pixel_size: int, bold: bool = False) -> QFont:
    """선명하게 보이도록 정수 픽셀 크기와 글꼴 힌팅을 적용한 글꼴."""
    f = QFont(family)
    fams = font_families(family)
    if len(fams) > 1:
        f.setFamilies(fams)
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
    # 힌팅 정보가 충실한 Windows 기본 글꼴만 완전 힌팅, 나머지(나눔·프리텐다드·Noto 등)는 세로 방향만 맞춰
    # 가로획은 선명하게 하되 글자 모양(획 굵기·간격)은 원래대로 유지한다.
    # 그 외 글꼴에 '세로 힌팅'을 쓰면 Windows에서 프리텐다드 같은 가변(Variable) 글꼴의 글자가 깨져 보여
    # 글꼴 기본값을 쓴다 (v1.30.4 문제)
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
