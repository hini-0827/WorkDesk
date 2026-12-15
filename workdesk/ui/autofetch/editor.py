"""기록한 단계 편집: 순서 바꾸기 · 지우기 · 값 고치기 · 단계 넣기 · 변수 넣기."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from ...core.autofetch import catalog, recipes
from .. import theme
from ..widgets import label

COLS = ["종류", "찾을 글자", "위치", "값", "파일 받기"]
C_KIND, C_TEXT, C_SEL, C_VALUE, C_DL = range(5)

KIND_NAMES = {"goto": "이동", "click": "누르기", "fill": "입력", "select": "선택", "press": "키 누르기",
              "wait": "기다리기", "pause": "직접 처리", "save_pdf": "PDF 저장", "close_popups": "다른 창 닫기"}
# 종류마다 '값' 칸이 뜻하는 것
VALUE_KEY = {"goto": "url", "fill": "value", "select": "value", "press": "key", "wait": "ms", "pause": "text",
             "save_pdf": "name"}
TEXT_KINDS = ("click", "select")
SEL_KINDS = ("click", "fill", "select", "press")

NEW_STEPS = [
    ("PDF 저장 (지금 화면)", {"do": "save_pdf", "name": ""}),
    ("기다리기 (1초)", {"do": "wait", "ms": 1000}),
    ("직접 처리 (멈추고 기다림)", {"do": "pause", "text": "여기서 직접 처리한 뒤 [계속]을 눌러 주세요."}),
    ("다른 창 닫기", {"do": "close_popups"}),
    ("누르기", {"do": "click", "sel": "", "text": ""}),
    ("입력", {"do": "fill", "sel": "", "value": ""}),
]

VAR_CHOICES = recipes.CLIENT_VARS + recipes.BIZ_PARTS + ["연도", "전년도", "월", "월1", "연월", "부가세기간",
                                                          "기수", "예정확정", "부가세시작월", "부가세종료월",
                                                          "시작연도", "끝연도", "시작기", "끝기", "시작기명", "끝기명",
                                                          "결산월", "결산월1", "시작일", "종료일", "시작일-", "종료일-",
                                                          "시작연월", "끝연월", "시작월", "끝월"]


class StepEditor(QDialog):
    """한 서류(와 법인·개인 구분)의 단계를 편집. 저장하면 self.steps 를 돌려준다."""

    def __init__(self, doc: catalog.Doc, variant: str, steps: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"단계 편집 — {doc.label} ({variant})")
        self.resize(980, 560)
        self.steps = [dict(s) for s in steps]
        self._filling = False

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)
        root.addWidget(label(f"{doc.label} · {variant} 단계", "cardTitle"))
        root.addWidget(label("칸을 두 번 눌러 고칩니다. '값'에 {사업자번호}처럼 변수를 넣으면 거래처마다 바꿔 넣습니다. "
                             "'위치'는 비워 두면 '찾을 글자'로 찾습니다.", "muted"))

        t = QTableWidget(0, len(COLS))
        t.setHorizontalHeaderLabels(COLS)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                          | QAbstractItemView.EditTrigger.AnyKeyPressed)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(C_KIND, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_TEXT, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(C_SEL, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(C_VALUE, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(C_DL, QHeaderView.ResizeMode.ResizeToContents)
        t.itemChanged.connect(self._on_changed)
        self.table = t
        root.addWidget(t, 1)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.up_b = QPushButton("위로")
        self.down_b = QPushButton("아래로")
        self.del_b = QPushButton("지우기")
        self.add_b = QPushButton("단계 넣기 ▾")
        menu = QMenu(self.add_b)
        for name, step in NEW_STEPS:
            menu.addAction(name, lambda _c=False, s=step: self.add_step(dict(s)))
        self.add_b.setMenu(menu)
        self.up_b.clicked.connect(lambda: self.move(-1))
        self.down_b.clicked.connect(lambda: self.move(1))
        self.del_b.clicked.connect(self.delete)
        for b in (self.up_b, self.down_b, self.del_b, self.add_b):
            bar.addWidget(b)
        bar.addSpacing(16)
        self.var_box = QComboBox()
        self.var_box.addItems(["{" + v + "}" for v in VAR_CHOICES])
        var_b = QPushButton("값에 변수 넣기")
        var_b.setToolTip("고른 줄의 '값'을 이 변수로 바꿉니다.")
        var_b.clicked.connect(self.put_var)
        bar.addWidget(self.var_box)
        bar.addWidget(var_b)
        bar.addStretch(1)
        # 저장할 구분: 공통으로 기록한 단계를 법인 · 개인 단계로 옮기거나 복사
        bar.addWidget(label("저장 구분", "muted"))
        self.variant_box = QComboBox()
        self.variant_box.addItems(list(recipes.VARIANTS))
        self.variant_box.setCurrentText(variant)
        self.variant_box.setToolTip("다른 구분을 고르면 그 구분(법인 · 개인 · 공통)의 단계로 저장합니다.")
        self.keep_src = QCheckBox("원래 단계도 남기기")
        self.keep_src.setToolTip(f"체크하면 '{variant}' 단계는 그대로 두고 복사합니다. 끄면 옮깁니다.")
        self.keep_src.setEnabled(False)
        self.variant_box.currentTextChanged.connect(lambda v: self.keep_src.setEnabled(v != variant))
        bar.addWidget(self.variant_box)
        bar.addWidget(self.keep_src)
        self.orig_variant = variant
        save_b = QPushButton("저장")
        save_b.setProperty("primary", True)
        save_b.clicked.connect(self.accept)
        cancel_b = QPushButton("취소")
        cancel_b.clicked.connect(self.reject)
        bar.addWidget(save_b)
        bar.addWidget(cancel_b)
        root.addLayout(bar)
        self.fill()
        if self.steps:
            t.setCurrentCell(0, C_KIND)

    # ---------------- 표 ----------------
    def fill(self) -> None:
        self._filling = True
        t = self.table
        t.setRowCount(len(self.steps))
        muted = QColor(theme.TEXT_SUB)
        for r, s in enumerate(self.steps):
            do = s.get("do", "")
            kind = QTableWidgetItem(KIND_NAMES.get(do, do))
            kind.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            t.setItem(r, C_KIND, kind)
            cells = {
                C_TEXT: (s.get("text", ""), do in TEXT_KINDS),
                C_SEL: (s.get("sel", ""), do in SEL_KINDS),
                C_VALUE: (str(s.get(VALUE_KEY[do], "")) if do in VALUE_KEY else "", do in VALUE_KEY),
            }
            for c, (text, editable) in cells.items():
                it = QTableWidgetItem(text if editable else "")
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if editable:
                    flags |= Qt.ItemFlag.ItemIsEditable
                else:
                    it.setForeground(muted)
                it.setFlags(flags)
                t.setItem(r, c, it)
            dl = QTableWidgetItem("")
            if do == "click":
                dl.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                dl.setCheckState(Qt.CheckState.Checked if s.get("download") else Qt.CheckState.Unchecked)
                dl.setToolTip("누르면 파일을 내려받는 단추면 체크 (받은 파일을 저장)")
            else:
                dl.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            t.setItem(r, C_DL, dl)
            if do == "goto" and r == 0:
                kind.setToolTip("첫 화면")
        self._filling = False

    def _on_changed(self, it: QTableWidgetItem) -> None:
        if self._filling or not 0 <= it.row() < len(self.steps):
            return
        s = self.steps[it.row()]
        do = s.get("do", "")
        c = it.column()
        if c == C_TEXT and do in TEXT_KINDS:
            s["text"] = it.text().strip()
        elif c == C_SEL and do in SEL_KINDS:
            s["sel"] = it.text().strip()
        elif c == C_VALUE and do in VALUE_KEY:
            key = VALUE_KEY[do]
            if key == "ms":
                try:
                    s["ms"] = max(0, int(it.text().strip() or 0))
                except ValueError:
                    QMessageBox.information(self, "단계 편집", "기다리기는 숫자(1000 = 1초)로 넣어 주세요.")
                    self.fill()
                    return
            else:
                s[key] = it.text() if key in ("value", "text", "name") else it.text().strip()
        elif c == C_DL and do == "click":
            s["download"] = it.checkState() == Qt.CheckState.Checked

    def current(self) -> int:
        return self.table.currentRow()

    def move(self, d: int) -> None:
        r = self.current()
        n = r + d
        if r < 0 or not 0 <= n < len(self.steps):
            return
        self.steps[r], self.steps[n] = self.steps[n], self.steps[r]
        self.fill()
        self.table.setCurrentCell(n, C_KIND)

    def delete(self) -> None:
        r = self.current()
        if r < 0:
            return
        del self.steps[r]
        self.fill()
        if self.steps:
            self.table.setCurrentCell(min(r, len(self.steps) - 1), C_KIND)

    def add_step(self, step: dict) -> None:
        r = self.current()
        at = r + 1 if r >= 0 else len(self.steps)
        self.steps.insert(at, step)
        self.fill()
        self.table.setCurrentCell(at, C_KIND)

    def put_var(self) -> None:
        r = self.current()
        if r < 0:
            return
        do = self.steps[r].get("do", "")
        if do not in ("fill", "select", "goto"):
            QMessageBox.information(self, "단계 편집", "변수는 '입력' · '선택' 단계의 값에 넣을 수 있습니다.")
            return
        self.table.item(r, C_VALUE).setText(self.var_box.currentText())

    def target_variant(self) -> str:
        return self.variant_box.currentText()

    def result_steps(self) -> list[dict]:
        return [dict(s) for s in self.steps]


class CopyDialog(QDialog):
    """한 서류의 단계를 복사할 다른 서류 고르기."""

    def __init__(self, src: catalog.Doc, store: recipes.RecipeStore, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"단계 복사 — {src.label}")
        self.resize(460, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)
        root.addWidget(label(f"'{src.label}' 단계를 복사할 서류", "cardTitle"))
        root.addWidget(label("같은 사이트의 비슷한 서류(다른 민원증명 등)에 복사한 뒤, 메뉴 이름이 다른 곳만 "
                             "[단계 편집]에서 고치면 됩니다.", "muted"))
        self.list = QListWidget()
        for d in catalog.DOCS:
            if d.key == src.key:
                continue
            tag = " · 마감" if store.is_locked(d.key) else (" · 기록됨" if store.variants(d.key) else "")
            it = QListWidgetItem(f"{catalog.site_name(d.site)} · {d.group} · {d.label}{tag}")
            it.setData(Qt.ItemDataRole.UserRole, d.key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            if d.site != src.site:
                it.setForeground(QColor(theme.TEXT_SUB))
            self.list.addItem(it)
        self.list.itemDoubleClicked.connect(lambda it: it.setCheckState(
            Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked))
        root.addWidget(self.list, 1)
        bar = QHBoxLayout()
        same = QPushButton("같은 묶음 모두 체크")
        same.clicked.connect(lambda: self._check_group(src))
        bar.addWidget(same)
        bar.addStretch(1)
        ok = QPushButton("복사")
        ok.setProperty("primary", True)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        bar.addWidget(ok)
        bar.addWidget(cancel)
        root.addLayout(bar)

    def _check_group(self, src: catalog.Doc) -> None:
        for i in range(self.list.count()):
            it = self.list.item(i)
            d = catalog.get(it.data(Qt.ItemDataRole.UserRole))
            if d.site == src.site and d.group == src.group:
                it.setCheckState(Qt.CheckState.Checked)

    def selected(self) -> list[str]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def _accept(self) -> None:
        if not self.selected():
            QMessageBox.information(self, "단계 복사", "복사할 서류를 체크해 주세요.")
            return
        self.accept()
