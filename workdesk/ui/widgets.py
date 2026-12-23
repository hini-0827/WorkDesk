"""여러 화면에서 함께 쓰는 위젯과 앱 공용 컨텍스트."""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import QDate, QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QCompleter, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionComboBox,
                               QStylePainter,
                               QVBoxLayout, QWidget)

from ..core.repository import Database
from . import density, theme


# ---------------- 앱 공용 컨텍스트 ----------------
class AppContext(QObject):
    """모든 탭이 공유하는 DB와 변경 알림."""
    clients_changed = Signal()
    schedule_changed = Signal()
    notify = Signal(str)

    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self._client_names: dict[int, str] = {}
        self.reload_client_names()
        self.clients_changed.connect(self.reload_client_names)

    def reload_client_names(self) -> None:
        self._client_names = {c.id: c.name for c in self.db.list_clients()}

    def client_name(self, client_id: Optional[int]) -> str:
        if client_id is None:
            return ""
        return self._client_names.get(client_id, "")

    def client_choices(self) -> list[tuple[int, str]]:
        clients = sorted(self.db.list_clients(), key=lambda c: c.name)
        return [(c.id, f"{c.name}  ·  {c.rep_name}") for c in clients]


class BasePage(QWidget):
    """탭 화면의 기본 클래스. 새 업무 탭은 이 클래스를 상속해 shell.PAGES에 등록한다."""

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("PageRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def on_activated(self) -> None:
        """탭이 화면에 표시될 때."""

    def apply_density(self) -> None:
        """창 크기 단계가 바뀐 뒤: 고정 크기 등 화면마다 따로 맞출 것."""

    def can_leave(self) -> bool:
        """다른 탭으로 이동하거나 종료해도 되는지(저장 안 한 변경 확인)."""
        return True

    # ---- 하위 페이지 (왼쪽 탭 바에 들여 쓴 항목으로 보임) ----
    def subpages(self) -> list[str]:
        """하위 페이지 이름 목록. 없으면 빈 목록."""
        return []

    def current_subpage(self) -> str:
        return ""

    def set_subpage(self, name: str) -> None:
        """하위 페이지로 이동."""


# ---------------- 기본 위젯 ----------------
def label(text: str = "", role: str = "", parent=None) -> QLabel:
    lb = QLabel(text, parent)
    if role:
        lb.setProperty("role", role)
    return lb


def hint(text: str = "", role: str = "muted") -> QLabel:
    """사용법 안내 문구: 폭이 모자라면 줄을 바꾸고, 작은 창에서는 숨긴다."""
    lb = label(text, role)
    lb.setProperty("hint", True)
    lb.setWordWrap(True)
    if theme.DENSITY >= 2:           # 화면에 붙기 전에 보이게(setVisible(True)) 하면 따로 창으로 떴다 사라지므로 숨길 때만
        lb.hide()
    return lb


class BoldSafeButton(QPushButton):
    """선택(굵은 글씨) 상태에서도 글자가 잘리지 않도록 굵은 글씨 폭으로 크기를 잡는 버튼."""
    PADDING = 34

    def _bold_width(self) -> int:
        f = QFont(self.font())
        f.setBold(True)
        w = QFontMetrics(f).horizontalAdvance(self.text()) + density.pick(self.PADDING, 27, 20)
        if not self.icon().isNull():
            w += self.iconSize().width() + 4
        return w

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return QSize(max(s.width(), self._bold_width()), s.height())

    def minimumSizeHint(self) -> QSize:
        s = super().minimumSizeHint()
        return QSize(max(s.width(), self._bold_width()), s.height())


class _CenterItemDelegate(QStyledItemDelegate):
    """펼친 목록의 항목도 가운데 정렬."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.displayAlignment = Qt.AlignmentFlag.AlignCenter


class CenterCombo(QComboBox):
    """글자가 가운데 정렬되는 선택 상자 (표 안의 발급/미발급 등).

    편집칸을 쓰지 않고 현재 값을 직접 가운데에 그린다. (표의 좁은 칸에서도 글자가 사라지지 않게)
    """

    def __init__(self, items: list[str], parent=None):
        super().__init__(parent)
        self.addItems(items)
        for i in range(self.count()):
            self.setItemData(i, Qt.AlignmentFlag.AlignCenter, Qt.ItemDataRole.TextAlignmentRole)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(_CenterItemDelegate(self))
        self._color = ""
        self._bold = True

    def set_text_color(self, color: str, bold: bool = True) -> None:
        self._color, self._bold = color, bold
        self.update()

    def paintEvent(self, _e):
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        text = opt.currentText
        opt.currentText = ""                      # 기본 글자는 그리지 않고 아래에서 가운데에 직접 그림
        p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        f = QFont(self.font())
        f.setBold(self._bold)
        p.setFont(f)
        if not self.isEnabled():
            p.setPen(QColor("#BDB8B5"))
        elif self._color:
            p.setPen(QColor(self._color))
        arrow = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                            QStyle.SubControl.SC_ComboBoxArrow, self)
        right = max(arrow.width(), 0)          # 화살표를 숨긴 표 칸에서는 0
        # 상자 전체의 가운데에 그림. 글자가 길어 화살표에 겹칠 때만 화살표를 뺀 칸의 가운데로.
        if QFontMetrics(f).horizontalAdvance(text) + 2 * right + 8 <= self.width():
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)
        else:
            p.drawText(self.rect().adjusted(2, 0, -right - 2, 0), Qt.AlignmentFlag.AlignCenter, text)


class Card(QFrame):
    def __init__(self, parent=None, margins=(22, 20, 22, 20), spacing=14):
        super().__init__(parent)
        self.setProperty("card", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)


class ChoiceButtons(QFrame):
    """드롭다운 대신 쓰는 클릭형 버튼 묶음. multi=False 이면 하나만 선택."""
    changed = Signal()

    def __init__(self, options: list[str], multi: bool = False, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.multi = multi
        self.options = list(options)
        self.group = QButtonGroup(self)
        self.group.setExclusive(not multi)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        self.buttons: dict[str, QPushButton] = {}
        for opt in self.options:
            b = BoldSafeButton(opt)
            b.setCheckable(True)
            b.setProperty("choice", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[opt] = b
            b.toggled.connect(lambda _checked: self.changed.emit())
        lay.addStretch(1)

    def value(self) -> str:
        for opt, b in self.buttons.items():
            if b.isChecked():
                return opt
        return ""

    def set_value(self, value: str) -> None:
        self.blockSignals(True)
        self.group.setExclusive(False)
        for opt, b in self.buttons.items():
            b.setChecked(opt == value)
        self.group.setExclusive(not self.multi)
        self.blockSignals(False)

    def values(self) -> list[str]:
        return [opt for opt, b in self.buttons.items() if b.isChecked()]

    def set_values(self, values) -> None:
        values = set(values or [])
        self.blockSignals(True)
        for opt, b in self.buttons.items():
            b.setChecked(opt in values)
        self.blockSignals(False)


class Segment(QFrame):
    """주/월 같은 작은 전환 버튼 (항상 하나 선택)."""
    changed = Signal(str)

    def __init__(self, options: list[str], current: str, parent=None):
        super().__init__(parent)
        self.setObjectName("SegmentBox")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for opt in options:
            b = BoldSafeButton(opt)
            b.setCheckable(True)
            b.setProperty("segment", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setChecked(opt == current)
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[opt] = b
            b.clicked.connect(lambda _c=False, o=opt: self.changed.emit(o))

    def value(self) -> str:
        for o, b in self.buttons.items():
            if b.isChecked():
                return o
        return ""

    def set_value(self, v: str) -> None:
        if v in self.buttons:
            self.buttons[v].setChecked(True)


class ClientPicker(QComboBox):
    """거래처 선택(입력하면 상호명·대표자명으로 찾기). 선택 안 함 가능."""
    NONE_TEXT = "거래처 선택 안 함"

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.lineEdit().setPlaceholderText("거래처 (선택)")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(180)
        self.reload()

    def reload(self) -> None:
        current = self.selected_id()
        self.blockSignals(True)
        self.clear()
        self.addItem(self.NONE_TEXT, None)
        for cid, text in self.ctx.client_choices():
            self.addItem(text, cid)
        comp = QCompleter([self.itemText(i) for i in range(self.count())], self)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setCompleter(comp)
        self.set_selected(current)
        self.blockSignals(False)

    def selected_id(self) -> Optional[int]:
        text = self.currentText().strip()
        if not text or text == self.NONE_TEXT:
            return None
        idx = self.findText(text, Qt.MatchFlag.MatchExactly)
        if idx < 0:
            return None
        return self.itemData(idx)

    def set_selected(self, client_id: Optional[int]) -> None:
        if client_id is None:
            self.setCurrentIndex(0)
            return
        idx = self.findData(client_id)
        self.setCurrentIndex(idx if idx >= 0 else 0)


# ---------------- 날짜 도우미 ----------------
WEEKDAYS_KR = ["월", "화", "수", "목", "금", "토", "일"]


def to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def from_qdate(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def parse_iso(s: str) -> Optional[date]:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def kr_date(d: date, with_year: bool = False) -> str:
    base = f"{d.month}월 {d.day}일 ({WEEKDAYS_KR[d.weekday()]})"
    return f"{d.year}년 " + base if with_year else base


def hline() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {theme.BORDER}; border: none;")
    return f


# ---------------- 표 안의 둥근 체크 상자 ----------------
from PySide6.QtCore import QEvent, QRect, QRectF
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from . import icons


def _check_on(v) -> bool:
    v = getattr(v, "value", v)
    return int(v or 0) == 2


class CenterCheckDelegate(QStyledItemDelegate):
    """칸 가운데에 체크 상자를 그리고, 누르면 체크/해제."""

    def paint(self, p: QPainter, option, index):
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        o.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        o.text = ""
        style = o.widget.style() if o.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, o, p, o.widget)
        on = _check_on(index.data(Qt.ItemDataRole.CheckStateRole))
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)      # 비활성 칸은 흐리게 (누를 수 없음)
        s = 18
        c = option.rect.center()
        r = QRectF(c.x() - s / 2 + 0.5, c.y() - s / 2 + 0.5, s, s)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not enabled:
            p.setPen(QPen(QColor(theme.BORDER), 1.0, Qt.PenStyle.DashLine))
            p.setBrush(QColor(theme.TEXT_MUTED if on else theme.HOVER))
        else:
            p.setPen(QPen(QColor(theme.PRIMARY if on else theme.BORDER_STRONG), 1.2))
            p.setBrush(QColor(theme.PRIMARY_FILL if on else theme.SURFACE))
        p.drawRoundedRect(r, 5, 5)
        if on:
            pm = icons.icon("check", theme.ON_PRIMARY, 14).pixmap(14, 14)
            p.drawPixmap(QRect(int(c.x() - 7), int(c.y() - 7), 14, 14), pm)
        p.restore()

    def editorEvent(self, event, model, option, index):
        if not (index.flags() & Qt.ItemFlag.ItemIsUserCheckable) or not (index.flags() & Qt.ItemFlag.ItemIsEnabled):
            return False
        t = event.type()
        if t == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if not option.rect.contains(event.position().toPoint()):
                return False
        elif t == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select):
            pass
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return True                     # 누를 때는 아무것도 안 함 (뗄 때 한 번만 바뀜)
        else:
            return False
        on = _check_on(index.data(Qt.ItemDataRole.CheckStateRole))
        return model.setData(index, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked,
                             Qt.ItemDataRole.CheckStateRole)
