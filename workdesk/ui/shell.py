"""메인 창: 왼쪽 고정 탭 바 + 오른쪽 작업 영역.

새 업무 탭을 추가하려면 BasePage를 상속한 화면을 만들고 PAGES 목록에 한 줄 추가하면 된다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, APP_VERSION
from ..core.storage import LockFile, load_config, save_config
from . import icons, theme
from .clients.page import ClientsPage
from .home.page import HomePage
from .schedule.page import SchedulePage
from .tasks.page import TasksPage
from .filings.page import FilingPage
from .memos.page import MemoPage
from .receivables.page import ReceivablesPage
from .widgets import AppContext, BasePage, label


class _FoldButton(QToolButton):
    """탭 버튼 오른쪽 끝의 접기/펼치기 화살표 (하위 항목 숨기기·보이기)."""

    def __init__(self, parent: QPushButton):
        super().__init__(parent)
        self.setObjectName("NavFold")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self.setIconSize(QSize(14, 14))
        self.setFixedSize(26, 26)
        parent.installEventFilter(self)

    def set_open(self, on: bool) -> None:
        self.setIcon(icons.icon("chev-down" if on else "chev-right", theme.TEXT_SUB, 14))
        self.setToolTip("하위 항목 숨기기" if on else "하위 항목 보이기")

    def eventFilter(self, obj, e):
        if obj is self.parent() and e.type() == QEvent.Type.Resize:
            p = self.parent()
            self.move(p.width() - self.width() - 6, (p.height() - self.height()) // 2)
        return False


@dataclass
class PageSpec:
    key: str
    title: str
    icon: str
    factory: Callable[[AppContext], BasePage]


# ── 탭 목록 (위에서부터 표시 순서) ──────────────────────────────
PAGES: list[PageSpec] = [
    PageSpec("home", "HOME", "home", HomePage),
    PageSpec("schedule", "일정관리", "calendar", SchedulePage),
    PageSpec("tasks", "할 일", "checklist", TasksPage),
    PageSpec("clients", "거래처", "building", ClientsPage),
    PageSpec("receivables", "미수관리", "receipt", ReceivablesPage),
    PageSpec("memos", "메모", "note", MemoPage),
    PageSpec("filings", "신고관리", "file", FilingPage),
    # PageSpec("filing", "신고 관리", "file", FilingPage),   ← 추후 탭 추가 예시
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, lock: LockFile):
        super().__init__()
        self.ctx = ctx
        self.lock = lock
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.setMinimumSize(1180, 760)

        root = QWidget()
        root.setObjectName("AppRoot")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.setCentralWidget(root)

        self.stack = QStackedWidget()
        self.pages: list[BasePage] = []
        self._current: int | None = None
        for spec in PAGES:
            page = spec.factory(ctx)
            self.pages.append(page)
            self.stack.addWidget(page)
        h.addWidget(self._build_nav())
        h.addWidget(self.stack, 1)

        self.statusBar().setSizeGripEnabled(False)
        ctx.notify.connect(lambda m: self.statusBar().showMessage(m, 3000))
        for i in range(len(PAGES)):
            sc = QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self)
            sc.activated.connect(lambda i=i: self.switch_to(i))
        self.switch_to(0)  # 실행 시 홈 화면

    def _build_nav(self) -> QFrame:
        nav = QFrame()
        nav.setObjectName("NavRail")
        nav.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        nav.setFixedWidth(212)
        v = QVBoxLayout(nav)
        v.setContentsMargins(14, 20, 14, 14)
        v.setSpacing(4)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self.sub_buttons: dict[int, dict[str, QPushButton]] = {}    # 탭 번호 → {하위 페이지 이름: 버튼}
        self.fold_buttons: dict[int, _FoldButton] = {}
        for i, spec in enumerate(PAGES):
            b = QPushButton(f"  {spec.title}")
            b.setObjectName("NavButton")
            b.setCheckable(True)
            b.setIcon(icons.icon(spec.icon, theme.TEXT_SUB, 18))
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"{spec.title} (Ctrl+{i + 1})")
            b.clicked.connect(lambda _c=False, i=i: self.switch_to(i))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            v.addWidget(b)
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
                    v.addWidget(sb)
                fold = _FoldButton(b)
                fold.clicked.connect(lambda _c=False, i=i: self.set_subs_open(i, not self.subs_open(i)))
                self.fold_buttons[i] = fold
                self.set_subs_open(i, self.subs_open(i))
                if hasattr(page, "subpage_changed"):
                    page.subpage_changed.connect(lambda _n, i=i: self._sync_sub_buttons())
        v.addStretch(1)

        settings_b = QPushButton("  화면 설정")
        settings_b.setObjectName("NavButton")
        settings_b.setIcon(icons.icon("sliders", theme.TEXT_SUB, 18))
        settings_b.setIconSize(QSize(18, 18))
        settings_b.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_b.setToolTip("글꼴·글자 크기·배경색 바꾸기")
        settings_b.clicked.connect(self.open_appearance)
        v.addWidget(settings_b)
        v.addSpacing(8)

        box = QFrame()
        box.setObjectName("DataFileBox")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(12, 10, 12, 10)
        bl.setSpacing(2)
        top = QHBoxLayout()
        lock_ic = QLabel()
        lock_ic.setPixmap(icons.icon("lock", theme.SUCCESS, 14).pixmap(14, 14))
        top.addWidget(lock_ic)
        top.addWidget(label("데이터 파일 · 암호화 사용", "muted"))
        top.addStretch(1)
        bl.addLayout(top)
        name = QLabel(os.path.basename(self.ctx.db.path))
        name.setWordWrap(True)
        name.setStyleSheet("font-weight: 600;")
        name.setToolTip(self.ctx.db.path)
        bl.addWidget(name)
        v.addWidget(box)
        ver = label(f"v{APP_VERSION}", "muted")
        ver.setContentsMargins(6, 6, 0, 0)
        v.addWidget(ver)
        return nav

    def open_appearance(self) -> None:
        from .appearance import AppearanceDialog
        AppearanceDialog(self).exec()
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
            b.setVisible(on)
        if index in self.fold_buttons:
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
