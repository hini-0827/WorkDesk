"""메인 창: 왼쪽 고정 탭 바 + 오른쪽 작업 영역.

새 업무 탭을 추가하려면 BasePage를 상속한 화면을 만들고 PAGES 목록에 한 줄 추가하면 된다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QModelIndex, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QKeySequence, QPainter, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCompleter, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QPushButton, QStackedWidget, QStyle, QStyleOptionButton, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, APP_VERSION
from ..core.storage import LockFile, load_config, save_config
from . import density, icons, theme
from .clients.page import ClientsPage
from .home.page import HomePage
from .schedule.page import SchedulePage
from .tasks.page import TasksPage
from .filings.page import FilingPage
from .memos.page import MemoPage
from .receivables.page import ReceivablesPage
from .autofetch.page import AutoFetchPage
from .review.page import ReviewPage
from .widgets import AppContext, BasePage, label


NAV_W = 196
RAIL_W = 70


class _NavButton(QPushButton):
    """탭 바 단추. 작은 창(좁은 탭 바)에서는 아이콘 아래에 작은 글자로 그린다."""
    rail = False

    def set_rail(self, on: bool) -> None:
        self.rail = on
        if on:
            self.setFixedHeight(QFontMetrics(self._rail_font()).height() + 17 + 12)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
        self.updateGeometry()
        self.update()

    def _rail_font(self):
        base = QApplication.font()
        return theme.sized(base, -1 if theme.font_px(base) <= 12 else -2, bold=True)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0) if self.rail else super().minimumSizeHint()

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return QSize(RAIL_W - 8, s.height()) if self.rail else s

    def paintEvent(self, e):
        if not self.rail:
            super().paintEvent(e)
            return
        p = QPainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        icon, text = self.icon(), self.text().strip()
        opt.icon, opt.text = QIcon(), ""
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, opt, p, self)
        icon.paint(p, QRect((self.width() - 17) // 2, 5, 17, 17))
        p.setFont(self._rail_font())
        p.setPen(QColor(theme.ON_PRIMARY if self.isChecked() else theme.TEXT))
        p.drawText(self.rect().adjusted(0, 23, 0, -3), Qt.AlignmentFlag.AlignCenter, text)


class _FoldButton(QToolButton):
    """탭 버튼 오른쪽 끝의 접기/펼치기 화살표 (하위 항목 숨기기·보이기)."""

    def __init__(self, parent: QPushButton):
        super().__init__(parent)
        self.setObjectName("NavFold")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self.setIconSize(QSize(12, 12))
        self.setFixedSize(22, 22)
        parent.installEventFilter(self)

    def set_open(self, on: bool) -> None:
        self.setIcon(icons.icon("chev-down" if on else "chev-right", theme.TEXT_SUB, 12))
        self.setToolTip("하위 항목 숨기기" if on else "하위 항목 보이기")

    def eventFilter(self, obj, e):
        if obj is self.parent() and e.type() == QEvent.Type.Resize:
            p = self.parent()
            self.move(p.width() - self.width() - 6, (p.height() - self.height()) // 2)
        return False


def load_nav_order() -> list[str]:
    return list(load_config().get("nav_order") or [])


def save_nav_order(keys: list[str]) -> None:
    cfg = load_config()
    cfg["nav_order"] = list(keys)
    save_config(cfg)


def order_from_keys(keys: list[str]) -> list[int]:
    """저장된 탭 순서(key 목록) → 탭 번호 목록. 모르는 key 는 무시, 새로 생긴 탭은 맨 뒤에."""
    known = {sp.key: i for i, sp in enumerate(PAGES)}
    order = [known[k] for k in keys if k in known]
    order = list(dict.fromkeys(order))
    order += [i for i in range(len(PAGES)) if i not in order]
    return order


@dataclass
class PageSpec:
    key: str
    title: str
    icon: str
    factory: Callable[[AppContext], BasePage]


# ── 탭 목록 (위에서부터 표시 순서) ──────────────────────────────
PAGES: list[PageSpec] = [
    PageSpec("home", "HOME", "home", HomePage),
    PageSpec("schedule", "일정 관리", "calendar", SchedulePage),
    PageSpec("tasks", "할 일", "checklist", TasksPage),
    PageSpec("clients", "거래처", "building", ClientsPage),
    PageSpec("receivables", "미수 관리", "receipt", ReceivablesPage),
    PageSpec("memos", "메모", "note", MemoPage),
    PageSpec("filings", "신고 관리", "file", FilingPage),
    PageSpec("review", "신고 검토", "compare", ReviewPage),
    PageSpec("autofetch", "자동 발급", "download", AutoFetchPage),
    # PageSpec("filing", "신고 관리", "file", FilingPage),   ← 추후 탭 추가 예시
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, lock: LockFile):
        super().__init__()
        self.ctx = ctx
        self.lock = lock
        self.setWindowTitle(APP_NAME)
        self._density_timer = QTimer(self)
        self._density_timer.setSingleShot(True)
        self._density_timer.setInterval(200)
        self._density_timer.timeout.connect(self.update_density)
        self._layout_state: tuple = (0, 0, False)
        self._fit_to_screen()

        root = QWidget()
        root.setObjectName("AppRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 맨 위 알림 자리(새 버전 알림 띠 등) + 그 아래 탭 바 · 화면
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.top_bar_lay = QVBoxLayout()
        self.top_bar_lay.setContentsMargins(0, 0, 0, 0)
        self.top_bar_lay.setSpacing(0)
        outer.addLayout(self.top_bar_lay)
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        outer.addLayout(h, 1)
        self.setCentralWidget(root)
        self.root = root

        self.stack = QStackedWidget()
        self.pages: list[BasePage] = []
        self._current: int | None = None
        for spec in PAGES:
            page = spec.factory(ctx)
            self.pages.append(page)
            self.stack.addWidget(page)
        h.addWidget(self._build_nav())
        h.addWidget(self.stack, 1)

        from .appearance import preload_font_families
        preload_font_families()                  # 화면 설정을 빨리 열 수 있게 글꼴 목록을 미리 읽어 둠
        from .taxcal import AutoTaxCal
        self.auto_taxcal = AutoTaxCal(ctx, self)    # 새해 세무일정을 캘린더에 자동으로 (켜고 잠시 뒤)
        QTimer.singleShot(5000, self.auto_taxcal.run)
        ctx.schedule_changed.connect(self._refresh_current_page)
        self.statusBar().setSizeGripEnabled(False)
        ctx.notify.connect(lambda m: self.statusBar().showMessage(m, 3000))
        # Ctrl+숫자: 탭 바에 보이는 순서대로
        for pos in range(len(PAGES)):
            sc = QShortcut(QKeySequence(f"Ctrl+{pos + 1}"), self)
            sc.activated.connect(lambda pos=pos: self.switch_to(self.nav_order[pos]))
        sc = QShortcut(QKeySequence("Ctrl+K"), self)
        sc.activated.connect(self.open_search)
        self.switch_to(self.nav_order[0])  # 실행 시 탭 바 맨 위 화면
        self._dialog_fitter = density.DialogFitter(self)
        QApplication.instance().installEventFilter(self._dialog_fitter)
        self.update_density()

    # ---- 창 크기에 맞춘 화면 (density.py) ----
    def _fit_to_screen(self) -> None:
        """시작 크기는 1440×900, 화면이 그보다 작으면 화면 안에 들어오게."""
        w, h, mw, mh = 1440, 900, density.MIN_W, density.MIN_H
        g = density.available(self)
        if g is not None and g.width() >= 640 and g.height() >= 480:
            w, h = min(w, g.width() - 16), min(h, g.height() - 40)       # 40: 창 제목 줄
            mw, mh = min(mw, g.width() - 16), min(mh, g.height() - 40)
        self.setMinimumSize(mw, mh)
        self.resize(w, h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._density_timer.start()

    def update_density(self) -> None:
        """창 크기에 맞는 단계로 여백 · 글자 · 탭 바를 바꾼다 (단계가 그대로면 아무것도 안 함)."""
        px = theme.appearance_px()
        level = density.level_for(self.width(), self.height(), px)
        small = density.px_for(self.width(), self.height(), px)
        state = (level, small, level == 2)
        if state == self._layout_state:
            return
        self._layout_state = state
        self.setUpdatesEnabled(False)
        try:
            theme.set_density(QApplication.instance(), level, small)
            self._set_rail(level == 2)
            for p in self.pages:
                density.scale_layouts(p)
                density.show_hints(p)
                p.apply_density()
            self.pages[self._current].on_activated()
        finally:
            self.setUpdatesEnabled(True)

    def _set_rail(self, on: bool) -> None:
        """작은 창: 왼쪽 탭 바를 아이콘 + 작은 글자로 좁게. 검색은 돋보기를 누르면 옆에 열린다."""
        self.rail = on
        self.nav.setFixedWidth(RAIL_W if on else NAV_W)
        self.nav_v.setContentsMargins(*((4, 8, 4, 6) if on else (12, 14, 12, 12)))
        for b in self.nav_buttons + [self.settings_b, self.search_b]:
            b.set_rail(on)
        self.search_b.setVisible(on)
        self.data_box.setVisible(not on)
        self.ver_lb.setVisible(not on)
        for i in self.sub_buttons:
            self.set_subs_open(i, self.subs_open(i))
        if on:
            self.nav_v.removeWidget(self.global_search)
            self.global_search.setParent(self.root)
            self.global_search.hide()
        else:
            self.nav_v.insertWidget(0, self.global_search)
            self.global_search.setMinimumWidth(0)
            self.global_search.show()

    def open_search(self) -> None:
        if self.rail:
            self.global_search.setGeometry(RAIL_W + 8, self.nav.y() + 8, 340, self.global_search.sizeHint().height())
            self.global_search.show()
            self.global_search.raise_()
        self.global_search.setFocus()
        self.global_search.selectAll()

    def eventFilter(self, obj, e):
        if obj is self.global_search and self.rail:
            if (e.type() == QEvent.Type.FocusOut
                    and e.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason)):
                self.global_search.hide()
            elif e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
                self.global_search.hide()
                return True
        return super().eventFilter(obj, e)

    def _build_nav(self) -> QFrame:
        nav = QFrame()
        nav.setObjectName("NavRail")
        nav.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        nav.setFixedWidth(NAV_W)
        self.nav = nav
        self.rail = False
        v = QVBoxLayout(nav)
        self.nav_v = v
        v.setContentsMargins(12, 14, 12, 12)
        v.setSpacing(2)

        # ---- 전체 검색 (모든 탭의 내용) ----
        self.global_search = QLineEdit()
        self.global_search.setObjectName("SearchBox")
        self.global_search.setPlaceholderText("전체 검색  (Ctrl+K)")
        self.global_search.setClearButtonEnabled(True)
        self.global_search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.global_search.setMinimumHeight(32)
        self.global_search.setToolTip("거래처 · 일정 · 할 일 · 메모 · 신고대리 미수 · 원천세 메모에서 찾기")
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.run_global_search)
        self.global_search.textChanged.connect(lambda _t: self._search_timer.start())
        self.global_search.returnPressed.connect(self.run_global_search)
        self.search_model = QStandardItemModel(self)
        self.search_completer = QCompleter(self.search_model, self)
        self.search_completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.search_completer.setWidget(self.global_search)
        self.search_completer.setMaxVisibleItems(14)
        try:                                     # 목록에서 고른 줄(QModelIndex)로 받음
            self.search_completer.activated[QModelIndex].connect(self._on_search_activated)
        except (TypeError, KeyError):
            self.search_completer.activated.connect(self._on_search_activated)
        self.search_hits: list = []
        self.global_search.installEventFilter(self)
        v.addWidget(self.global_search)
        self.search_b = _NavButton("검색")        # 좁은 탭 바에서만 보이는 검색 단추
        self.search_b.setObjectName("NavButton")
        self.search_b.setIcon(icons.icon("search", theme.TEXT, 17))
        self.search_b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_b.setToolTip("전체 검색 (Ctrl+K)")
        self.search_b.clicked.connect(self.open_search)
        self.search_b.hide()
        v.addWidget(self.search_b)
        v.addSpacing(8)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self.sub_buttons: dict[int, dict[str, QPushButton]] = {}    # 탭 번호 → {하위 페이지 이름: 버튼}
        self.fold_buttons: dict[int, _FoldButton] = {}
        self.nav_groups: list[QWidget] = []           # 탭마다 (탭 단추 + 하위 항목) 묶음 → 순서 바꾸기용
        self.nav_lay = QVBoxLayout()
        self.nav_lay.setContentsMargins(0, 0, 0, 0)
        self.nav_lay.setSpacing(2)
        v.addLayout(self.nav_lay)
        for i, spec in enumerate(PAGES):
            grp = QWidget()
            gl = QVBoxLayout(grp)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(1)
            self.nav_groups.append(grp)
            b = _NavButton(f"  {spec.title}")
            b.setObjectName("NavButton")
            b.setCheckable(True)
            b.setIcon(icons.icon(spec.icon, theme.TEXT, 17))
            b.setIconSize(QSize(17, 17))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"{spec.title} (Ctrl+{i + 1})")
            b.clicked.connect(lambda _c=False, i=i: self.switch_to(i))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            gl.addWidget(b)
            page = self.pages[i]
            subs = page.subpages()
            if subs:
                self.sub_buttons[i] = {}
                for name in subs:
                    sb = QPushButton(name)
                    sb.setObjectName("NavSubButton")
                    sb.setCheckable(True)
                    sb.setCursor(Qt.CursorShape.PointingHandCursor)
                    sb.setToolTip(f"{spec.title} · {name}")
                    sb.clicked.connect(lambda _c=False, i=i, name=name: self.open_subpage(i, name))
                    self.sub_buttons[i][name] = sb
                    gl.addWidget(sb)
                fold = _FoldButton(b)
                fold.clicked.connect(lambda _c=False, i=i: self.set_subs_open(i, not self.subs_open(i)))
                self.fold_buttons[i] = fold
                self.set_subs_open(i, self.subs_open(i))
                if hasattr(page, "subpage_changed"):
                    page.subpage_changed.connect(lambda _n, i=i: self._sync_sub_buttons())
        self.nav_order: list[int] = list(range(len(PAGES)))
        self.apply_nav_order(load_nav_order())
        v.addStretch(1)

        settings_b = _NavButton("  화면 설정")
        self.settings_b = settings_b
        settings_b.setObjectName("NavButton")
        settings_b.setIcon(icons.icon("sliders", theme.TEXT, 17))
        settings_b.setIconSize(QSize(17, 17))
        settings_b.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_b.setToolTip("글꼴·글자 크기·배경색·탭 순서 바꾸기")
        settings_b.clicked.connect(self.open_appearance)
        v.addWidget(settings_b)
        v.addSpacing(8)

        box = QFrame()
        box.setObjectName("DataFileBox")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(2)
        top = QHBoxLayout()
        lock_ic = QLabel()
        lock_ic.setPixmap(icons.icon("lock", theme.SUCCESS, 12).pixmap(12, 12))
        top.addWidget(lock_ic)
        top.addWidget(label("데이터 파일 · 암호화 사용", "muted"))
        top.addStretch(1)
        bl.addLayout(top)
        name = QLabel(os.path.basename(self.ctx.db.path))
        name.setWordWrap(True)
        name.setStyleSheet(theme.weight_css(600))
        name.setToolTip(self.ctx.db.path)
        bl.addWidget(name)
        v.addWidget(box)
        self.data_box = box
        ver = label(f"v{APP_VERSION}", "muted")
        ver.setContentsMargins(6, 6, 0, 0)
        v.addWidget(ver)
        self.ver_lb = ver
        return nav

    # ---- 탭 순서 (이 컴퓨터의 설정 파일에 기억) ----
    @staticmethod
    def default_tabs() -> list[tuple[str, str]]:
        return [(sp.key, sp.title) for sp in PAGES]

    def nav_tabs(self) -> list[tuple[str, str]]:
        """지금 탭 바 순서의 (key, 이름) 목록."""
        return [(PAGES[i].key, PAGES[i].title) for i in self.nav_order]

    def apply_nav_order(self, keys: list[str]) -> None:
        order = order_from_keys(keys)
        self.nav_order = order
        for g in self.nav_groups:
            self.nav_lay.removeWidget(g)
        for pos, i in enumerate(order):
            self.nav_lay.addWidget(self.nav_groups[i])
            self.nav_buttons[i].setToolTip(f"{PAGES[i].title} (Ctrl+{pos + 1})")

    # ---- 전체 검색 ----
    def run_global_search(self) -> None:
        from ..core import search as S
        q = self.global_search.text().strip()
        self.search_model.clear()
        self.search_hits = []
        if not q:
            self.search_completer.popup().hide()
            return
        hits = S.search(self.ctx.db, q)
        self.search_hits = hits
        bold = theme.sized(QApplication.font(), 0, bold=True)
        counts = S.count_by_kind(hits)
        last = None
        for n, h in enumerate(hits):
            if h.kind != last:
                head = QStandardItem(f"{h.kind}  {counts[h.kind]}")
                head.setFont(bold)
                head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                head.setForeground(QColor(theme.PRIMARY))
                head.setData(-1, Qt.ItemDataRole.UserRole)
                self.search_model.appendRow(head)
                last = h.kind
            it = QStandardItem(f"   {h.title}" + (f"   ·   {h.sub}" if h.sub else ""))
            it.setToolTip(f"{h.title}\n{h.sub}" if h.sub else h.title)
            it.setData(n, Qt.ItemDataRole.UserRole)
            self.search_model.appendRow(it)
        if not hits:
            none = QStandardItem(f"‘{q}’ 검색 결과가 없습니다")
            none.setFlags(Qt.ItemFlag.ItemIsEnabled)
            none.setForeground(QColor(theme.TEXT_MUTED))
            none.setData(-1, Qt.ItemDataRole.UserRole)
            self.search_model.appendRow(none)
        popup = self.search_completer.popup()
        popup.setMinimumWidth(480)
        self.search_completer.setCompletionPrefix("")
        self.search_completer.complete()

    def _on_search_activated(self, index) -> None:
        if not hasattr(index, "data"):
            return
        n = index.data(Qt.ItemDataRole.UserRole)
        if n is None or int(n) < 0 or int(n) >= len(self.search_hits):
            return
        self.open_search_hit(self.search_hits[int(n)])

    def _page_index(self, key: str) -> int:
        return next(i for i, sp in enumerate(PAGES) if sp.key == key)

    def open_search_hit(self, h) -> None:
        """검색 결과를 누르면 그 탭으로 가서 해당 항목을 보여줌."""
        from datetime import date as _d
        t = h.target
        if h.kind == "거래처":
            i = self._page_index("clients")
            self.switch_to(i)
            self.pages[i].open_client(t["client_id"])
        elif h.kind in ("일정", "할 일"):
            i = self._page_index("schedule" if h.kind == "일정" else "tasks")
            self.switch_to(i)
            page = self.pages[i]
            if t.get("date"):
                page.cal.select(_d.fromisoformat(t["date"]))
                page._after_date_change()
            elif hasattr(page, "scope_seg"):
                page.scope_seg.set_value("전체")
                page._set_scope("전체")
        elif h.kind == "메모":
            i = self._page_index("memos")
            self.switch_to(i)
            self.pages[i].jump_to(t["client_id"], t["memo_id"])
        elif h.kind == "신고대리 미수":
            i = self._page_index("receivables")
            self.switch_to(i)
            page = self.pages[i]
            page.mode_seg.set_value("월별")
            page.month = t["month"]
            if page.group != "신고대리":
                page.set_subpage("신고대리")
            page.refresh()
        elif h.kind == "원천세":
            i = self._page_index("filings")
            self.switch_to(i)
            page = self.pages[i]
            page.month = t["month"]
            page.select_tax("원천세")
        self.search_completer.popup().hide()

    def open_appearance(self) -> None:
        from .appearance import AppearanceDialog
        dlg = AppearanceDialog(self)
        dlg.exec()
        self.apply_nav_order(load_nav_order())
        self.update_density()          # 글자 크기를 바꾸면 같은 창이라도 단계가 달라질 수 있음
        for p in self.pages:          # 표 등 글꼴을 직접 지정한 곳도 새 글꼴로 다시 그림
            p.on_activated()
            p.update()

    # ---- 하위 항목 접기/펼치기 (이 컴퓨터의 설정 파일에 기억) ----
    def subs_open(self, index: int) -> bool:
        return PAGES[index].key not in load_config().get("nav_folded", [])

    def set_subs_open(self, index: int, on: bool) -> None:
        if self.subs_open(index) != on:
            cfg = load_config()
            folded = [k for k in cfg.get("nav_folded", []) if k != PAGES[index].key]
            if not on:
                folded.append(PAGES[index].key)
            cfg["nav_folded"] = folded
            save_config(cfg)
        for b in self.sub_buttons.get(index, {}).values():
            b.setVisible(on and not self.rail)        # 좁은 탭 바에서는 화면 안 선택 칸으로 고름
        if index in self.fold_buttons:
            self.fold_buttons[index].setVisible(not self.rail)
            self.fold_buttons[index].set_open(on)

    def open_subpage(self, index: int, name: str) -> None:
        """왼쪽 탭 바의 하위 항목: 그 탭으로 이동한 뒤 하위 페이지를 연다."""
        self.switch_to(index)
        if self._current == index:
            self.pages[index].set_subpage(name)
        self._sync_sub_buttons()

    def _sync_sub_buttons(self) -> None:
        for i, buttons in self.sub_buttons.items():
            cur = self.pages[i].current_subpage() if self._current == i else ""
            for name, b in buttons.items():
                b.setChecked(name == cur)

    def _refresh_current_page(self) -> None:
        """일정이 밖에서(세무일정 자동 불러오기 등) 바뀌면 지금 보는 탭을 새로 그림."""
        cur = self.stack.currentWidget()
        fn = getattr(cur, "on_activated", None)
        if callable(fn):
            fn()

    def switch_to(self, index: int) -> None:
        cur = self._current
        if cur is not None and cur != index and not self.pages[cur].can_leave():
            self.nav_buttons[cur].setChecked(True)
            return
        self._current = index
        self.nav_buttons[index].setChecked(True)
        self.stack.setCurrentIndex(index)
        self.pages[index].on_activated()
        self._sync_sub_buttons()

    def closeEvent(self, e):
        for p in self.pages:
            if not p.can_leave():
                e.ignore()
                return
        self.lock.release()
        self.ctx.db.close()
        e.accept()
