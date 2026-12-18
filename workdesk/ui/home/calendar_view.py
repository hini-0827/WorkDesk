"""주별/월별 캘린더 (직접 그리는 위젯). 같은 데이터로 두 보기를 전환한다."""
from __future__ import annotations

import calendar as pycal
from dataclasses import dataclass
from datetime import date, timedelta

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QSizePolicy, QToolTip, QWidget

from .. import theme

WEEK_HEAD = ["일", "월", "화", "수", "목", "금", "토"]


@dataclass
class CalItem:
    kind: str          # event(일정) | deadline(신고기한) | task(할 일)
    item_id: int
    text: str
    time: str = ""
    done: bool = False
    tooltip: str = ""


def week_start(d: date) -> date:
    """일요일 시작."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def visible_range(mode: str, anchor: date) -> tuple[date, date, int]:
    """(시작일, 종료일, 주 수)"""
    if mode == "week":
        s = week_start(anchor)
        return s, s + timedelta(days=6), 1
    first = anchor.replace(day=1)
    s = week_start(first)
    days_in = pycal.monthrange(anchor.year, anchor.month)[1]
    weeks = -(-((first - s).days + days_in) // 7)
    return s, s + timedelta(days=weeks * 7 - 1), weeks


class CalendarView(QWidget):
    date_selected = Signal(object)          # date
    item_activated = Signal(str, int)       # kind, id
    day_open_requested = Signal(object)     # date (날짜 칸 더블클릭 → 그 날 크게 보기)

    HEAD_H = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = "week"
        self.anchor = date.today()
        self.selected = date.today()
        self.items: dict[date, list[CalItem]] = {}
        self._hits: list[tuple[QRect, date, CalItem | None]] = []
        self._more_hits: list[tuple[QRect, date]] = []
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(300)

    # ---------- 상태 ----------
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.anchor = self.selected
        self.update()

    def set_items(self, items: dict[date, list[CalItem]]) -> None:
        self.items = items
        self.update()

    def range(self) -> tuple[date, date]:
        s, e, _ = visible_range(self.mode, self.anchor)
        return s, e

    def shift(self, step: int) -> None:
        if self.mode == "week":
            self.anchor += timedelta(days=7 * step)
            self.selected += timedelta(days=7 * step)
        else:
            y, m = self.anchor.year, self.anchor.month + step
            while m < 1:
                y, m = y - 1, m + 12
            while m > 12:
                y, m = y + 1, m - 12
            self.anchor = date(y, m, 1)
            day = min(self.selected.day, pycal.monthrange(y, m)[1])
            self.selected = date(y, m, day)
        self.update()

    def go_today(self) -> None:
        self.anchor = self.selected = date.today()
        self.update()

    def select(self, d: date) -> None:
        self.selected = d
        s, e = self.range()
        if not (s <= d <= e):
            self.anchor = d
        self.update()

    # ---------- 그리기 ----------
    def _cell_rects(self) -> list[tuple[date, QRect]]:
        s, _e, weeks = visible_range(self.mode, self.anchor)
        w = self.width() - 1
        top = self.HEAD_H
        h = self.height() - top - 1
        cw = w / 7
        rh = h / weeks
        out = []
        for i in range(weeks * 7):
            r, c = divmod(i, 7)
            rect = QRect(int(c * cw), int(top + r * rh), int((c + 1) * cw) - int(c * cw),
                         int(top + (r + 1) * rh) - int(top + r * rh))
            out.append((s + timedelta(days=i), rect))
        return out

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._hits.clear()
        self._more_hits.clear()
        base = QApplication.font()   # 화면 설정의 현재 글꼴
        pt = 0  # 크기는 base 글꼴 기준 정수 픽셀 차이로 지정 (theme.sized)
        today = date.today()
        week = self.mode == "week"

        # 요일 머리글
        hf = theme.sized(base, -1)
        p.setFont(hf)
        cw = (self.width() - 1) / 7
        for i, name in enumerate(WEEK_HEAD):
            color = theme.SUNDAY if i == 0 else theme.SATURDAY if i == 6 else theme.TEXT_SUB
            p.setPen(QColor(color))
            p.drawText(QRect(int(i * cw), 0, int(cw), self.HEAD_H), Qt.AlignmentFlag.AlignCenter, name)

        cells = self._cell_rects()
        grid_pen = QPen(QColor(theme.BORDER), 1)
        for d, rect in cells:
            in_month = week or d.month == self.anchor.month
            if d == today:
                p.fillRect(rect, QColor(theme.PRIMARY_TINT))
            if d == self.selected:
                p.setPen(QPen(QColor(theme.PRIMARY), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(rect).adjusted(2, 2, -2, -2), 8, 8)
            p.setPen(grid_pen)
            p.drawLine(rect.topLeft(), rect.topRight())
            if rect.left() > 0:
                p.drawLine(rect.topLeft(), rect.bottomLeft())
            y = self._paint_day_number(p, d, rect, in_month, today, week, base, pt)
            self._paint_items(p, d, rect, y, week, base, pt, in_month)
        p.end()

    def _paint_day_number(self, p, d, rect, in_month, today, week, base, pt) -> int:
        wd = (d.weekday() + 1) % 7
        color = theme.SUNDAY if wd == 0 else theme.SATURDAY if wd == 6 else theme.TEXT
        if not in_month:
            color = "#CFCAC7"
        nf = theme.sized(base, 7 if week else 1, bold=week or d == today)
        p.setFont(nf)
        fm = QFontMetrics(nf)
        if week:
            size = fm.height() + 10
            circle = QRect(rect.center().x() - size // 2, rect.top() + 10, size, size)
            if d == today:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.PRIMARY_FILL))
                p.drawEllipse(circle)
                color = theme.ON_PRIMARY
            p.setPen(QColor(color))
            p.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(d.day))
            y = circle.bottom() + 4
            if d == today:
                pf = theme.sized(base, -3, bold=True)
                p.setFont(pf)
                pfm = QFontMetrics(pf)
                pw = pfm.horizontalAdvance("오늘") + 12
                pill = QRect(rect.center().x() - pw // 2, y, pw, pfm.height() + 2)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.PRIMARY_LIGHT))
                p.drawRoundedRect(pill, 6, 6)
                p.setPen(QColor(theme.PRIMARY))
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "오늘")
                y = pill.bottom()
            return y + 10
        size = fm.height() + 4
        circle = QRect(rect.left() + 6, rect.top() + 5, max(size, fm.horizontalAdvance("30") + 10), size)
        if d == today:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.PRIMARY_FILL))
            p.drawRoundedRect(circle, size / 2, size / 2)
            color = theme.ON_PRIMARY
        p.setPen(QColor(color))
        p.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(d.day))
        return circle.bottom() + 4

    def _paint_items(self, p, d, rect, y, week, base, pt, in_month) -> None:
        items = self.items.get(d, [])
        if not items:
            return
        f = theme.sized(base, -1 if week else -2)
        p.setFont(f)
        fm = QFontMetrics(f)
        chip_h = fm.height() + (8 if week else 4)
        gap = 3
        left, width = rect.left() + 5, rect.width() - 10
        avail = rect.bottom() - y - 4
        fit = max(0, (avail + gap) // (chip_h + gap))
        show = items if len(items) <= fit else items[:max(fit - 1, 0)]
        for it in show:
            kind = "task_done" if (it.kind == "task" and it.done) else it.kind
            fg, bg = theme.KIND_COLORS[kind]
            chip = QRect(left, y, width, chip_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(chip, 5, 5)
            p.setBrush(QColor(fg))
            p.drawRoundedRect(QRect(chip.left(), chip.top() + 3, 3, chip_h - 6), 1.5, 1.5)
            prefix = ""
            if it.kind == "task":
                prefix = "✓ " if it.done else "□ "
            elif it.time:
                prefix = it.time + " "
            text = fm.elidedText(prefix + it.text, Qt.TextElideMode.ElideRight, width - 12)
            tf = QFont(f)
            tf.setStrikeOut(it.kind == "task" and it.done)
            p.setFont(tf)
            p.setPen(QColor(fg if in_month else theme.TEXT_MUTED))
            p.drawText(chip.adjusted(8, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            p.setFont(f)
            self._hits.append((chip, d, it))
            y += chip_h + gap
        rest = len(items) - len(show)
        if rest > 0:
            more = QRect(left, y, width, chip_h)
            p.setPen(QColor(theme.TEXT_SUB))
            p.drawText(more.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       f"+{rest}개 더 보기")
            self._more_hits.append((more, d))

    # ---------- 마우스 ----------
    def _date_at(self, pos: QPoint):
        for d, rect in self._cell_rects():
            if rect.contains(pos):
                return d
        return None

    def _item_at(self, pos: QPoint):
        for rect, _d, it in self._hits:
            if rect.contains(pos):
                return it
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position().toPoint()
        d = self._date_at(pos)
        if d is None:
            return
        self.selected = d
        self.update()
        self.date_selected.emit(d)

    def mouseDoubleClickEvent(self, e):
        # 일정·할 일은 한 번 누르면 날짜만 고르고, 두 번 눌러야 수정 창이 열린다 (잘못 눌러 열리지 않게)
        pos = e.position().toPoint()
        it = self._item_at(pos)
        if it is not None and it.kind in ("event", "deadline", "task"):
            self.item_activated.emit(it.kind, it.item_id)
            return
        d = self._date_at(pos)
        if d is not None:
            self.day_open_requested.emit(d)

    def mouseMoveEvent(self, e):
        it = self._item_at(e.position().toPoint())
        clickable = it is not None and it.kind in ("event", "deadline", "task")
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            it = self._item_at(e.pos())
            if it is not None:
                QToolTip.showText(e.globalPos(), it.tooltip or it.text, self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)
