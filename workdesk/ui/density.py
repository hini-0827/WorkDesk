"""창 크기에 맞춘 화면 밀도.

창이 작아지면 여백 · 단추 안쪽 여백 · 글자 크기를 단계적으로 줄이고, 표의 칸 폭을 다시 나눠
가로 스크롤이나 잘림 없이 한 화면에 들어오게 한다. 넓은 창(0단계)은 원래 모양 그대로다.

  0단계: 넓은 창 / 1단계: 보통(여백만 줄임) / 2단계: 작은 창(여백 · 글자 줄임, 왼쪽 탭 바는 좁게, 안내 문구 숨김)
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHeaderView, QLabel, QLayout,
                               QTableWidget, QWidget)

from . import theme

MIN_W, MIN_H = 960, 580                 # 창을 줄일 수 있는 최소 크기 (FHD 화면의 절반 폭에도 들어감)
LAYOUT_SCALE = (1.0, 0.7, 0.45)         # 단계별 여백 · 간격 배율
SHORT_ROLE = 0x0100 + 71                # 합계 줄처럼 긴 금액: 자리가 모자랄 때 대신 쓸 짧은 글자 (예: 1,584만)
FULL_ROLE = 0x0100 + 72                 # 그 칸의 원래 글자
MEMO_W = 150                            # 메모처럼 줄어들 수 있는 칸도 되도록 이만큼은 보이게
MIN_PX = 10                             # 표에서 줄이는 글자의 하한


def level_for(width: int, height: int, px: int) -> int:
    """창 크기와 (화면 설정) 글자 크기로 정하는 단계. 글자가 크면 같은 창이라도 더 좁은 것으로 본다."""
    k = 13 / max(px, 8)
    w, h = width * k, height * k
    if w < 1260 or h < 760:
        return 2
    if w < 1400 or h < 840:
        return 1
    return 0


def px_for(width: int, height: int, px: int) -> int:
    """그 단계에서 쓸 글자 크기(px). 2단계에서만 줄인다 (기본 13px → 12px)."""
    if level_for(width, height, px) < 2:
        return px
    return max(11, min(px - 1, int(width * 12 / 940), int(height * 12 / 560)))


def scale_layouts(root: QWidget, level: int | None = None) -> None:
    """root 안의 모든 여백 · 간격을 단계에 맞게. 처음 값을 기억해 두므로 몇 번 불러도 된다."""
    k = LAYOUT_SCALE[theme.DENSITY if level is None else level]
    lays = list(root.findChildren(QLayout))
    if root.layout() is not None:
        lays.append(root.layout())
    for lay in lays:
        orig = lay.property("_dens")
        if orig is None:
            if k == 1.0:
                continue
            m = lay.contentsMargins()
            orig = [m.left(), m.top(), m.right(), m.bottom(), lay.spacing()]
            lay.setProperty("_dens", orig)
        le, to, ri, bo, sp = (int(x) for x in orig)
        lay.setContentsMargins(*(round(x * k) for x in (le, to, ri, bo)))
        if sp > 0:
            lay.setSpacing(max(2, round(sp * k)) if sp > 2 else sp)


def show_hints(root: QWidget) -> None:
    """안내 문구: 작은 창에서는 숨겨 목록 자리를 넓힌다."""
    for lb in root.findChildren(QLabel):
        if lb.property("hint"):
            lb.setVisible(theme.DENSITY < 2)


def pick(*values):
    """단계별 값 고르기: pick(넓은 창, 보통, 작은 창)."""
    return values[theme.DENSITY]


def row_height(fm_height: int, extra: int = 18, low: int = 36) -> int:
    """표 한 줄 높이."""
    return max(low - pick(0, 4, 8), fm_height + extra - pick(0, 5, 9))


# ======================= 표 칸 폭 =======================
class _FitWatcher(QObject):
    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            fit_table(self.parent())
        return False


def setup_fit(t: QTableWidget, name_col: int, fixed: dict | None = None, uniform: tuple = (),
              flex: int | None = None, spread: tuple = (), widget_text: dict | None = None,
              max_name: int = 420, watch: bool = True) -> None:
    """표를 창 폭에 맞추도록 등록 (watch: 표 크기가 바뀔 때마다 다시 맞춤).

    fixed: {칸: 폭} 체크 · 구분선 칸 / uniform: 같은 폭으로 둘 칸들 / flex: 남는 폭을 갖는 칸(메모 등, 줄어들 수 있음) /
    spread: 남는 폭을 고르게 나눌 칸들 (없으면 상호명 칸이 가짐) / widget_text: 칸 안 위젯의 가장 긴 글자
    """
    t._fit = {"name": name_col, "fixed": dict(fixed or {}), "uniform": tuple(uniform), "flex": flex,
              "spread": tuple(spread), "widget_text": dict(widget_text or {}), "max_name": max_name}
    if not hasattr(t, "_fit_texts"):
        t._fit_texts = None
        t._fit_px = None
    if watch and not hasattr(t, "_fit_watcher"):
        t._fit_watcher = _FitWatcher(t)
        t.viewport().installEventFilter(t._fit_watcher)


def refit(t: QTableWidget) -> None:
    """표 내용을 새로 채운 뒤: 글자 폭을 다시 재고 맞춘다."""
    t._fit_texts = None
    t._fit_px = None
    fit_table(t)


def restore(t: QTableWidget) -> None:
    """줄였던 글자 · 여백을 원래대로 (창이 다시 넓어졌을 때)."""
    if getattr(t, "_fit", None) is not None and t._fit_px is not None:
        _apply_px(t, theme.font_px(QApplication.font()), False)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)


def set_short(it, short: str) -> None:
    """자리가 모자랄 때 쓸 짧은 글자를 정해 둔다 (원래 금액은 마우스를 올리면 보임)."""
    it.setData(FULL_ROLE, it.text())
    it.setData(SHORT_ROLE, short)
    if it.text() not in (it.toolTip() or ""):
        it.setToolTip("\n".join(x for x in (it.text(), it.toolTip()) if x))


def _shorts(t: QTableWidget) -> list:
    out = []
    for r in range(max(0, t.rowCount() - 1), t.rowCount()):        # 합계 줄(맨 아래)에만 씀
        for c in range(t.columnCount()):
            it = t.item(r, c)
            if it is not None and it.data(SHORT_ROLE):
                out.append(it)
    return out


def _use_short(t: QTableWidget, items: list, on: bool) -> None:
    t.blockSignals(True)
    for it in items:
        it.setText(it.data(SHORT_ROLE if on else FULL_ROLE))
    t.blockSignals(False)


def _measure(t: QTableWidget) -> dict:
    """칸마다 가장 긴 글자 {칸: (보통 글자, 굵은 글자)}. 폭 계산은 이 글자들만으로 한다."""
    base = QApplication.font()
    fm, bfm = QFontMetrics(base), QFontMetrics(theme.sized(base, 0, bold=True))
    out = {}
    for c in range(t.columnCount()):
        best, bbest, w, bw = "", "", 0, 0
        for r in range(t.rowCount()):
            it = t.item(r, c)
            if it is None or not it.text():
                continue
            s = it.text()
            if it.font().bold():
                n = bfm.horizontalAdvance(s)
                if n > bw:
                    bbest, bw = s, n
            else:
                n = fm.horizontalAdvance(s)
                if n > w:
                    best, w = s, n
        out[c] = (best, bbest)
    return out


def _apply_px(t: QTableWidget, px: int, dense: bool) -> None:
    if t.property("dense") != dense:
        theme.set_prop(t, "dense", dense)
        theme.repolish(t.horizontalHeader())
    if t._fit_px == px:
        return
    base = QApplication.font()
    d = px - theme.font_px(base)
    f, bf = theme.sized(base, d, bold=False), theme.sized(base, d, bold=True)
    t.blockSignals(True)                     # 글꼴만 바꾸는 것이므로 '내용이 바뀜' 처리를 하지 않게
    try:
        t.setFont(f)
        t.horizontalHeader().setFont(bf)
        for r in range(t.rowCount()):
            for c in range(t.columnCount()):
                it = t.item(r, c)
                if it is not None:
                    it.setFont(bf if it.font().bold() else f)
            for c in t._fit["widget_text"]:
                w = t.cellWidget(r, c)
                if w is not None:
                    w.setFont(f)
    finally:
        t.blockSignals(False)
    t._fit_px = px


def fit_table(t: QTableWidget) -> None:
    """칸 폭을 지금 폭에 맞춘다: 칸 여백 → 글자 크기 순으로 줄여 모든 칸이 글자까지 보이게."""
    cfg = getattr(t, "_fit", None)
    if cfg is None or getattr(t, "_fitting", False):
        return
    view = t.viewport().width()
    if view < 100:
        return
    t._fitting = True
    try:
        _fit(t, cfg, view)
    finally:
        t._fitting = False


def _fit(t: QTableWidget, cfg: dict, view: int) -> None:
    shorts = _shorts(t)
    if t._fit_texts is None:
        if shorts:
            _use_short(t, shorts, True)
            brief = _measure(t)
            _use_short(t, shorts, False)
        t._fit_texts = _measure(t)
        t._fit_brief = brief if shorts else None
    base = QApplication.font()
    px0 = theme.font_px(base)
    cols = [c for c in range(t.columnCount()) if not t.isColumnHidden(c)]
    name, flex = cfg["name"], cfg["flex"]
    # (글자 크기, 칸 여백, 메모 칸도 글자가 보이게, 합계를 짧게) 순서대로 해 보고 처음으로 다 들어가는 것
    tries = [(px0, 28, True, False), (px0, 20, True, False), (px0, 12, True, False), (px0, 12, False, False)]
    small = list(range(px0 - 1, MIN_PX - 1, -1))
    if t._fit_brief is not None:
        tries += [(p, 10, False, False) for p in small[:1]] + [(px0, 12, False, True)]
        tries += [(p, 10, False, True) for p in small]
    else:
        tries += [(p, 10, False, False) for p in small]
    widths, px, pad, brief = {}, px0, 28, False
    for px, pad, memo, brief in tries:
        texts = t._fit_brief if brief else t._fit_texts
        fm = QFontMetrics(theme.sized(base, px - px0, bold=False))
        bfm = QFontMetrics(theme.sized(base, px - px0, bold=True))
        widths = {}
        for c in cols:
            if c in cfg["fixed"]:
                w = cfg["fixed"][c]
                widths[c] = w if pad > 12 else max(10, round(w * 0.75))
                continue
            head = t.horizontalHeaderItem(c)
            w = max(bfm.horizontalAdvance(x) for x in head.text().split("\n")) if head is not None else 0
            a, b = texts.get(c, ("", ""))
            if c == flex:                    # 메모처럼 긴 칸은 모자라면 제목 폭까지 줄어듦 (전체 글자는 마우스를 올리면)
                if memo:
                    w = max(w, min(MEMO_W, max(fm.horizontalAdvance(a), bfm.horizontalAdvance(b))))
            else:
                w = max(w, fm.horizontalAdvance(a), bfm.horizontalAdvance(b))
            if c in cfg["widget_text"]:
                w = max(w, bfm.horizontalAdvance(cfg["widget_text"][c]) + 10)
            widths[c] = w + pad
            if c == name:
                widths[c] = min(widths[c], cfg["max_name"])
        uni = [c for c in cfg["uniform"] if c in widths]
        if uni:
            u = max(widths[c] for c in uni)
            for c in uni:
                widths[c] = u
        if sum(widths.values()) <= view:
            break
    left = view - sum(widths.values())
    if left < 0:                             # 가장 작은 글자로도 모자람 → 상호명 칸을 줄임 (끝은 …, 전체는 마우스를 올리면)
        cut = min(-left, max(0, widths[name] - 80))
        widths[name] -= cut
        left += cut
    elif flex is not None:
        widths[flex] += left
    else:
        sp = [c for c in cfg["spread"] if c in widths] or [name]
        for i, c in enumerate(sp):
            widths[c] += left // len(sp) + (1 if i < left % len(sp) else 0)
    if shorts:
        _use_short(t, shorts, brief)
    _apply_px(t, px, pad <= 12)
    hh = t.horizontalHeader()
    hh.setMinimumSectionSize(10)
    hh.setStretchLastSection(False)
    for c, w in widths.items():
        if hh.sectionResizeMode(c) != QHeaderView.ResizeMode.Fixed:
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        t.setColumnWidth(c, w)
    t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if left >= 0
                                   else Qt.ScrollBarPolicy.ScrollBarAsNeeded)


# ======================= 창이 화면보다 커지지 않게 =======================
def available(w: QWidget):
    s = w.screen() or QGuiApplication.primaryScreen()
    return s.availableGeometry() if s is not None else None


class DialogFitter(QObject):
    """대화상자가 화면(작업 표시줄 제외)보다 크면 화면 안으로 줄여서 연다."""

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Show and isinstance(obj, QDialog) and obj.isWindow():
            g = available(obj)
            if g is not None:
                mw, mh = g.width() - 16, g.height() - 48
                if obj.minimumWidth() > mw or obj.minimumHeight() > mh:
                    obj.setMinimumSize(min(obj.minimumWidth(), mw), min(obj.minimumHeight(), mh))
                if obj.width() > mw or obj.height() > mh:
                    obj.resize(min(obj.width(), mw), min(obj.height(), mh))
                    obj.move(g.x() + max(0, (g.width() - obj.width()) // 2), g.y() + 32)
        return False
