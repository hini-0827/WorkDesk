"""화면 설정: 글꼴, 글자 크기, 배경색.

설정은 이 컴퓨터의 설정 파일(config.json)에 저장된다. 컴퓨터마다 설치된 글꼴이 다를 수 있어서
데이터 파일(.db)에는 넣지 않는다.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import (QApplication, QButtonGroup, QColorDialog, QComboBox, QDialog,
                               QFormLayout, QGridLayout, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QAbstractItemView,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core.storage import load_config, save_config
from . import icons, theme
from .widgets import Card, label


_FAMILIES: list[str] | None = None


def korean_font_families() -> list[str]:
    """한글을 표시할 수 있는 글꼴 이름 목록 (세로쓰기용 '@' 글꼴·숨김 글꼴 제외).

    처음 한 번은 설치된 글꼴을 모두 살펴야 해서 오래 걸리므로, 결과를 기억해 두고
    프로그램이 켜진 뒤 한가할 때 미리 불러 둔다(preload_font_families).
    """
    global _FAMILIES
    if _FAMILIES is None:
        names = [f for f in QFontDatabase.families(QFontDatabase.WritingSystem.Korean)
                 if not f.startswith("@") and not QFontDatabase.isPrivateFamily(f)]
        _FAMILIES = sorted(set(names), key=str.casefold)
    return list(_FAMILIES)


def preload_font_families(delay_ms: int = 2500) -> None:
    """화면 설정을 빨리 열 수 있게, 켜고 잠시 뒤 글꼴 목록을 미리 읽어 둔다."""
    QTimer.singleShot(delay_ms, korean_font_families)


OLD_DEFAULT_BGS = {"#F6F6F8", "#F7F5FA"}


def load_appearance() -> dict:
    cfg = load_config()
    a = dict(cfg.get("appearance") or {})
    # v1.9.0 흰색 기본: 예전 기본 배경(연회색·파스텔 라벤더)으로 저장돼 있으면 한 번만 새 기본(흰색)으로 바꾼다
    if not cfg.get("white_v1"):
        if str(a.get("bg", "")).upper() in OLD_DEFAULT_BGS:
            a["bg"] = theme.DEFAULT_BG
            cfg["appearance"] = a
        cfg["white_v1"] = True
        try:
            save_config(cfg)
        except OSError:
            pass
    return theme.normalize_appearance(a)


def save_appearance(a: dict) -> None:
    cfg = load_config()
    cfg["appearance"] = theme.normalize_appearance(a)
    save_config(cfg)


class AppearanceDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("화면 설정")
        self.setMinimumWidth(520)
        self._original = load_appearance()
        self._bg = self._original["bg"]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(14)
        lay.addWidget(label("화면 설정", "pageTitle"))
        card = Card()
        lay.addWidget(card)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(14)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        # 글꼴 이름만 보이는 드롭다운 (Qt 기본 글꼴 선택 상자는 이름 옆에 '가각갂갃' 같은 예시 글자를 붙임).
        # 칸 어디를 눌러도 목록이 펼쳐지고, 글자를 치면 그 글자로 시작하는 글꼴로 이동한다.
        self.font_box = QComboBox()
        self.font_box.setEditable(False)
        self.font_box.setCursor(Qt.CursorShape.PointingHandCursor)
        # 목록의 각 글꼴 이름을 그 글꼴 모양으로 보여줌 (고르기 전에 모양을 비교).
        # 항목 높이를 모두 같게 해서, 펼칠 때 모든 글꼴을 한꺼번에 재지 않도록 (버벅거림 방지)
        view = QListView()
        view.setUniformItemSizes(True)
        self.font_box.setView(view)
        # 상자 폭을 정할 때 글꼴 수백 개의 이름 폭을 모두 재지 않게 (화면 설정이 늦게 열리던 원인)
        self.font_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.font_box.setMinimumContentsLength(22)
        for fam in korean_font_families():
            self.font_box.addItem(fam)
            self._style_item(self.font_box.count() - 1, fam)
        self.font_box.setMaxVisibleItems(14)
        self.font_box.setMinimumWidth(280)
        self.font_box.setToolTip("눌러서 글꼴 고르기")
        self._set_family(self._original["font_family"])
        self.font_box.currentTextChanged.connect(self._on_family_changed)

        # 미리보기는 바꾼 뒤 잠깐 기다렸다가 한 번만 적용 (연달아 바꿀 때 버벅거리지 않게)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(220)
        self._preview_timer.timeout.connect(self._apply_preview)
        form.addRow(label("글꼴", "fieldLabel"), self.font_box)

        self.size_box = QSpinBox()
        self.size_box.setRange(*theme.FONT_SIZE_RANGE)
        self.size_box.setSuffix(" pt")
        self.size_box.setValue(int(round(self._original["font_size"])))
        self.size_box.valueChanged.connect(lambda _v: self._preview())
        form.addRow(label("글자 크기", "fieldLabel"), self.size_box)

        swatches = QWidget()
        grid = QGridLayout(swatches)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.bg_group = QButtonGroup(self)
        self.bg_group.setExclusive(True)
        self.swatch_buttons: dict[str, QPushButton] = {}
        for i, (name, color) in enumerate(theme.BG_PRESETS):
            b = self._swatch(color, name)
            self.bg_group.addButton(b)
            self.swatch_buttons[color.upper()] = b
            b.clicked.connect(lambda _c=False, col=color: self._set_bg(col))
            cap = label(name, "muted")
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(b, 0, i, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(cap, 1, i)
        custom_row = QHBoxLayout()
        self.custom_btn = QPushButton("직접 선택…")
        self.custom_btn.clicked.connect(self._pick_custom)
        self.custom_lb = label("", "muted")
        custom_row.addWidget(self.custom_btn)
        custom_row.addWidget(self.custom_lb)
        custom_row.addStretch(1)
        bg_box = QVBoxLayout()
        bg_box.setSpacing(10)
        bg_box.addWidget(swatches)
        bg_box.addLayout(custom_row)
        form.addRow(label("배경색", "fieldLabel"), bg_box)

        # ---- 탭 순서 (왼쪽 탭 바) ----
        self.tab_list = QListWidget()
        self.tab_list.setObjectName("TabOrder")
        self.tab_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tab_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.tab_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tabs = parent.nav_tabs() if parent is not None and hasattr(parent, "nav_tabs") else []
        self._default_tabs = list(getattr(parent, "default_tabs", lambda: tabs)()) if tabs else []
        self._fill_tabs(tabs)
        self.tab_list.setFixedHeight(min(max(len(tabs), 3), 8) * 30 + 8)
        up = QPushButton(" 위로")
        up.setIcon(icons.icon("chev-up", theme.TEXT_SUB))
        up.clicked.connect(lambda: self._move_tab(-1))
        down = QPushButton(" 아래로")
        down.setIcon(icons.icon("chev-down", theme.TEXT_SUB))
        down.clicked.connect(lambda: self._move_tab(1))
        reset_tabs = QPushButton("기본 순서")
        reset_tabs.clicked.connect(lambda: self._fill_tabs(self._default_tabs))
        tab_btns = QVBoxLayout()
        tab_btns.setSpacing(6)
        tab_btns.addWidget(up)
        tab_btns.addWidget(down)
        tab_btns.addWidget(reset_tabs)
        tab_btns.addStretch(1)
        tab_row = QHBoxLayout()
        tab_row.addWidget(self.tab_list, 1)
        tab_row.addLayout(tab_btns)
        tab_box = QVBoxLayout()
        tab_box.setSpacing(4)
        tab_box.addLayout(tab_row)
        tab_box.addWidget(label("끌어서 옮기거나 위로/아래로 단추로 순서를 바꿉니다.", "muted"))
        self.tab_row_widget = QWidget()
        self.tab_row_widget.setLayout(tab_box)
        form.addRow(label("탭 순서", "fieldLabel"), self.tab_row_widget)
        self.tab_row_widget.setVisible(bool(tabs))
        form.labelForField(self.tab_row_widget).setVisible(bool(tabs))
        card.body.addLayout(form)

        self.sample = QLabel("가나다라 ABC 123  ·  한빛산업(주)  124-81-00998")
        self.sample.setStyleSheet(f"border: 1px dashed {theme.BORDER_STRONG}; border-radius: 8px; padding: 12px;")
        card.body.addWidget(label("미리보기", "fieldLabel"))
        card.body.addWidget(self.sample)
        note = label("바꾸는 즉시 화면에 반영됩니다. 설정은 이 컴퓨터에만 저장됩니다"
                     "(컴퓨터마다 설치된 글꼴이 다를 수 있어서).", "muted")
        note.setWordWrap(True)
        card.body.addWidget(note)

        # ---- 프로그램 버전 · 업데이트 확인 ----
        ver_card = Card(margins=(20, 14, 20, 14), spacing=6)
        ver_card.body.addWidget(label("프로그램 버전", "sectionTitle"))
        vrow = QHBoxLayout()
        from .. import APP_VERSION
        vrow.addWidget(QLabel(f"현재 v{APP_VERSION}"))
        vrow.addSpacing(10)
        self.ver_status = label("", "muted")
        vrow.addWidget(self.ver_status, 1)
        self.update_btn = QPushButton(" 업데이트")
        self.update_btn.setProperty("primary", True)
        self.update_btn.setIcon(icons.icon("download", theme.ON_PRIMARY))
        self.update_btn.clicked.connect(self._open_update)
        self.update_btn.hide()
        vrow.addWidget(self.update_btn)
        self.check_btn = QPushButton("다시 확인")
        self.check_btn.clicked.connect(self.check_version)
        vrow.addWidget(self.check_btn)
        ver_card.body.addLayout(vrow)
        lay.addWidget(ver_card)
        self._latest = None
        self._ver_worker = None
        QTimer.singleShot(0, self.check_version)        # 열면 바로 최신인지 확인

        btns = QHBoxLayout()
        reset = QPushButton("기본값으로")
        reset.clicked.connect(self._reset)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장")
        save.setProperty("primary", True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        btns.addWidget(reset)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        self._sync_swatches()

    # ---------- 버전 확인 ----------
    def check_version(self) -> None:
        from .update import StatusCheckWorker
        if self._ver_worker is not None and self._ver_worker.isRunning():
            return
        self.ver_status.setText("최신 버전인지 확인하는 중…")
        self.update_btn.hide()
        self.check_btn.setEnabled(False)
        self._ver_worker = StatusCheckWorker(self)
        self._ver_worker.result.connect(self._on_version)
        self._ver_worker.start()

    def _on_version(self, info, ok: bool) -> None:
        self.check_btn.setEnabled(True)
        self._latest = info
        if info is not None:
            self.ver_status.setText(f"새 버전 {info.tag}이(가) 있습니다.")
            self.ver_status.setStyleSheet(f"color: {theme.DANGER}; font-weight: 700;")
            self.update_btn.show()
        elif ok:
            self.ver_status.setText("최신 버전입니다.")
            self.ver_status.setStyleSheet("")
        else:
            self.ver_status.setText("확인하지 못했습니다 (인터넷 연결을 확인하세요).")
            self.ver_status.setStyleSheet("")

    def _open_update(self) -> None:
        if self._latest is None:
            return
        from .update import UpdateDialog
        UpdateDialog(self._latest, self.parent() or self).exec()

    def done(self, r: int) -> None:
        if self._ver_worker is not None and self._ver_worker.isRunning():
            self._ver_worker.wait(3000)
        super().done(r)

    # ---------- 구성 ----------
    @staticmethod
    def _swatch(color: str, tip: str) -> QPushButton:
        b = QPushButton()
        b.setCheckable(True)
        b.setFixedSize(40, 40)
        b.setToolTip(f"{tip} ({color})")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(
            f"QPushButton {{ background: {color}; border: 1px solid {theme.BORDER_STRONG}; border-radius: 10px; }}"
            f"QPushButton:hover {{ border: 1px solid {theme.PRIMARY}; }}"
            f"QPushButton:checked {{ border: 3px solid {theme.PRIMARY}; }}")
        return b

    def current(self) -> dict:
        return {"font_family": self._family,
                "font_size": float(self.size_box.value()), "bg": self._bg}

    def _style_item(self, index: int, family: str) -> None:
        f = QFont(family)
        f.setPixelSize(theme.base_px(theme.DEFAULT_FONT_SIZE) + 2)
        self.font_box.setItemData(index, f, Qt.ItemDataRole.FontRole)

    def _show_family_in_box(self, family: str) -> None:
        """선택 상자에 보이는 글자도 고른 글꼴 모양으로."""
        f = QFont(family)
        f.setPixelSize(theme.font_px(QApplication.font()))
        self.font_box.setFont(f)

    def _set_family(self, family: str) -> None:
        if self.font_box.findText(family) < 0:
            self.font_box.insertItem(0, family)
            self._style_item(0, family)
        self.font_box.setCurrentText(family)
        self._show_family_in_box(family)
        self._family = family

    def _on_family_changed(self, text: str) -> None:
        # 목록에 있는 글꼴 이름을 고른 경우에만 반영 (입력 중인 글자는 무시)
        if self.font_box.findText(text, Qt.MatchFlag.MatchFixedString) >= 0 and text != self._family:
            self._family = self.font_box.itemText(self.font_box.findText(text, Qt.MatchFlag.MatchFixedString))
            self._show_family_in_box(self._family)
            self._preview()

    def _sync_swatches(self) -> None:
        b = self.swatch_buttons.get(self._bg.upper())
        if b is not None:
            b.setChecked(True)
            self.custom_lb.setText("")
        else:
            self.bg_group.setExclusive(False)
            for x in self.swatch_buttons.values():
                x.setChecked(False)
            self.bg_group.setExclusive(True)
            self.custom_lb.setText(f"직접 선택한 색: {self._bg}")

    # ---------- 동작 ----------
    def _preview(self) -> None:
        self._preview_timer.start()

    def _apply_preview(self) -> None:
        self.sample.setFont(theme.make_font(self._family, theme.ui_px(self.size_box.value(), self._family)))
        theme.apply_theme(QApplication.instance(), self.current())

    def flush_preview(self) -> None:
        """기다리는 미리보기를 바로 적용 (저장 직전·테스트용)."""
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self._apply_preview()

    def _set_bg(self, color: str) -> None:
        self._bg = QColor(color).name().upper()
        self._sync_swatches()
        self._preview()

    def _pick_custom(self) -> None:
        c = QColorDialog.getColor(QColor(self._bg), self, "배경색 선택")
        if not c.isValid():
            return
        if not theme.is_light(c):
            QMessageBox.information(self, "배경색", "글자가 잘 보이도록 밝은 색만 선택할 수 있습니다.\n"
                                                    "조금 더 밝은 색을 골라 주세요.")
            return
        self._set_bg(c.name())

    # ---------- 탭 순서 ----------
    def _fill_tabs(self, tabs) -> None:
        self.tab_list.clear()
        for key, title in tabs:
            it = QListWidgetItem(title)
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.tab_list.addItem(it)
        if self.tab_list.count():
            self.tab_list.setCurrentRow(0)

    def _move_tab(self, step: int) -> None:
        r = self.tab_list.currentRow()
        n = r + step
        if r < 0 or not 0 <= n < self.tab_list.count():
            return
        it = self.tab_list.takeItem(r)
        self.tab_list.insertItem(n, it)
        self.tab_list.setCurrentRow(n)

    def tab_order(self) -> list[str]:
        return [self.tab_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.tab_list.count())]

    def _reset(self) -> None:
        d = theme.normalize_appearance({})
        self.font_box.blockSignals(True)
        self.size_box.blockSignals(True)
        self._set_family(d["font_family"])
        self.size_box.setValue(int(round(d["font_size"])))
        self.font_box.blockSignals(False)
        self.size_box.blockSignals(False)
        self._set_bg(d["bg"])

    def _save(self) -> None:
        a = self.current()
        try:
            save_appearance(a)
        except OSError as e:
            QMessageBox.warning(self, "저장 실패", f"설정을 저장하지 못했습니다.\n{e}")
            return
        if self.tab_list.count():
            try:
                from .shell import save_nav_order
                save_nav_order(self.tab_order())
            except OSError as e:
                QMessageBox.warning(self, "저장 실패", f"탭 순서를 저장하지 못했습니다.\n{e}")
        self._preview_timer.stop()
        theme.apply_theme(QApplication.instance(), a)
        self.accept()

    def reject(self) -> None:
        self._preview_timer.stop()
        theme.apply_theme(QApplication.instance(), self._original)  # 미리보기 되돌리기
        super().reject()
