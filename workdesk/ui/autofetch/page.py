"""자동 발급 탭: 거래처·서류를 고르면 홈택스·위택스·4대보험 EDI에서 발급·저장(날짜별 폴더)·출력.

쓰는 순서
 1) [브라우저 열기·로그인] → 열린 Edge 창에서 세무대리인 인증서로 직접 로그인 (로그인 상태는 유지)
 2) 서류마다 처음 한 번 [단계 기록]: 거래처 하나로 브라우저에서 평소처럼 발급하면 그 순서를 기억
    (사업자번호·주민번호·상호·기간은 거래처마다 바뀌도록 저장)
 3) 거래처·서류를 체크하고 [시작] → 차례로 발급해 '저장 위치/오늘 날짜' 폴더에 저장, 원하면 바로 출력
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox, QProgressBar, QSizePolicy,
                               QPushButton,
                               QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ...core import constants as C
from ...core.autofetch import catalog, files, recipes
from ...core.autofetch.engine import Engine, Job
from ...core.storage import config_dir, load_config, save_config
from .. import density, icons, theme
from ..widgets import AppContext, BasePage, Card, Segment, hint, label

DOC_ROLE = Qt.ItemDataRole.UserRole
CLIENT_COLS = ["", "코드", "상호", "대표자", "사업자번호", "구분", "상태"]
RESULT_COLS = ["거래처", "서류", "상태", "소요 시간", "내용", "저장한 파일"]
R_STATUS, R_TIME, R_DETAIL, R_FILES = 2, 3, 4, 5


def _fmt_secs(s: float) -> str:
    s = int(round(s))
    return f"{s}초" if s < 60 else f"{s // 60}분 {s % 60:02d}초"
INACTIVE = ("폐업", "이관")
RRN_VARS = {"주민번호", "주민번호-", "주민앞", "주민뒤"}


class _Bridge(QObject):
    """작업자 스레드 → 화면 (Qt가 화면 스레드로 넘겨 준다)."""
    event = Signal(str, object)


def _btn(text: str, icon: str = "", primary: bool = False, danger: bool = False) -> QPushButton:
    b = QPushButton(text)
    if icon:
        b.setIcon(icons.icon(icon, theme.ON_PRIMARY if primary else theme.TEXT_SUB))
    if primary:
        b.setProperty("primary", True)
    if danger:
        b.setProperty("danger", True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _fmt_biz(b: str) -> str:
    return f"{b[:3]}-{b[3:5]}-{b[5:]}" if len(b) == 10 else b


def _center(text: str) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return it


class PeriodPicker(QWidget):
    """서류 목록에서 그 서류 옆에 붙는 기간 고르기. 글자 줄 높이에 맞춘 작은 칸.

    year: 0000년 · month: 0000년 00월 · vat: 0000년 0기 예정/확정
    vat_range: 0000년 0기 ~ 0000년 0기 · year_range: 0000년 ~ 0000년 · fs: 00월 결산 0000년 ~ 0000년
    """

    def __init__(self, kind: str, per: catalog.Period, parent=None):
        super().__init__(parent)
        self.kind = kind
        fm = QFontMetrics(QApplication.font())
        self._sized: list = []                          # (칸, 가장 긴 글자들, 여백): 글자 크기가 바뀌면 다시 맞춤
        self._h = fm.height() + 6                       # 옆 서류 이름 글자 높이에 맞춤
        self.setStyleSheet("QSpinBox, QComboBox { padding: 0px 2px; margin: 0px; min-height: 0px; "
                           "border-radius: 4px; }"
                           "QSpinBox::up-button, QSpinBox::down-button { width: 12px; }"
                           "QComboBox::drop-down { width: 14px; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.year = self._spin(2000, 2100, "년", fm.horizontalAdvance("0000년") + 26)
        self.year2 = self.month = self.month2 = self.term = self.half1 = self.half2 = self.fiscal = None
        if kind == "fs":
            self.fiscal = self._combo([f"{m}월 결산" for m in range(1, 13)], fm)
            lay.addWidget(self.fiscal)
        lay.addWidget(self.year)
        if kind == "month":
            self.month = self._spin(1, 12, "월", fm.horizontalAdvance("00월") + 26)
            lay.addWidget(self.month)
        elif kind == "vat":
            self.term = self._combo(catalog.VAT_TERMS, fm)
            lay.addWidget(self.term)
        elif kind == "vat_range":
            self.half1 = self._combo(["1기", "2기"], fm)
            self.year2 = self._spin(2000, 2100, "년", fm.horizontalAdvance("0000년") + 26)
            self.half2 = self._combo(["1기", "2기"], fm)
            lay.addWidget(self.half1)
            lay.addWidget(self._dash())
            lay.addWidget(self.year2)
            lay.addWidget(self.half2)
        elif kind == "month_range":
            self.month = self._spin(1, 12, "월", fm.horizontalAdvance("00월") + 26)
            self.year2 = self._spin(2000, 2100, "년", fm.horizontalAdvance("0000년") + 26)
            self.month2 = self._spin(1, 12, "월", fm.horizontalAdvance("00월") + 26)
            lay.addWidget(self.month)
            lay.addWidget(self._dash())
            lay.addWidget(self.year2)
            lay.addWidget(self.month2)
        elif kind in ("year_range", "fs"):
            self.year2 = self._spin(2000, 2100, "년", fm.horizontalAdvance("0000년") + 26)
            lay.addWidget(self._dash())
            lay.addWidget(self.year2)
        lay.addStretch(1)
        self.set_period(per)

    def _spin(self, lo: int, hi: int, suffix: str, width: int) -> QSpinBox:
        w = QSpinBox()
        w.setRange(lo, hi)
        w.setSuffix(suffix)
        w.setFixedHeight(self._h)
        w.setFixedWidth(width)
        self._sized.append((w, ["0000년" if suffix == "년" else "00월"], 26))
        return w

    def _combo(self, items: list[str], fm: QFontMetrics) -> QComboBox:
        w = QComboBox()
        w.addItems(items)
        w.setFixedHeight(self._h)
        w.setFixedWidth(max(fm.horizontalAdvance(t) for t in items) + 30)
        self._sized.append((w, list(items), 30))
        return w

    def refit(self) -> None:
        """화면 설정이나 창 크기로 글자 크기가 바뀐 뒤 칸 크기를 다시."""
        fm = QFontMetrics(QApplication.font())
        self._h = fm.height() + density.pick(6, 5, 3)
        for w, items, pad in self._sized:
            w.setFixedSize(max(fm.horizontalAdvance(t) for t in items) + pad - density.pick(0, 2, 8), self._h)
        for lb in self.findChildren(QLabel):
            lb.setFixedHeight(self._h)
        lay = self.layout()
        ws = [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]
        need = sum(w.sizeHint().width() if isinstance(w, QLabel) else w.minimumWidth() for w in ws)
        self.setFixedSize(need + max(lay.spacing(), 0) * len(ws) + 2, self._h)

    def _dash(self):
        lb = label("~", "muted")
        lb.setFixedHeight(self._h)
        return lb

    def set_period(self, per: catalog.Period) -> None:
        self.year.setValue(per.year)
        if self.month is not None:
            self.month.setValue(per.month)
        if self.term is not None:
            self.term.setCurrentText(per.vat_term)
        if self.year2 is not None:
            self.year2.setValue(per.end_year)
        if self.half1 is not None:
            self.half1.setCurrentIndex(0 if per.half1 == 1 else 1)
        if self.half2 is not None:
            self.half2.setCurrentIndex(0 if per.half2 == 1 else 1)
        if self.fiscal is not None:
            self.fiscal.setCurrentIndex(max(1, min(12, per.fiscal)) - 1)
        if self.month2 is not None:
            self.month2.setValue(per.end_month)

    def period(self) -> catalog.Period:
        return catalog.Period(
            self.year.value(),
            self.month.value() if self.month is not None else 1,
            self.term.currentText() if self.term is not None else catalog.VAT_TERMS[0],
            year2=self.year2.value() if self.year2 is not None else 0,
            half1=self.half1.currentIndex() + 1 if self.half1 is not None else 1,
            half2=self.half2.currentIndex() + 1 if self.half2 is not None else 2,
            fiscal=self.fiscal.currentIndex() + 1 if self.fiscal is not None else 12,
            month2=self.month2.value() if self.month2 is not None else 0)


class AutoFetchPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.bridge = _Bridge(self)
        self.bridge.event.connect(self._on_event)
        self.engine: Optional[Engine] = None
        self.store = recipes.RecipeStore(Path(ctx.db.path).parent / recipes.RECIPE_FILE_NAME)
        self.checked: set[int] = set()
        self.clients = []
        self.jobs: dict[int, Job] = {}
        self.job_rows: dict[int, int] = {}
        self.run_files: list[str] = []
        self.print_after = False
        self.busy = False
        self.recording: Optional[dict] = None         # {"doc", "variant", "client"}
        self.browser_open = False
        self._job_start: dict[int, float] = {}
        self._running_id: Optional[int] = None
        self._run_start = 0.0
        self._run_total = 0.0
        self._tick = QTimer(self)                     # 진행 중인 서류의 소요 시간을 1초마다
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)
        cfg = load_config()

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 22)
        root.setSpacing(14)
        root.addWidget(label("자동 발급", "pageTitle"))
        root.addWidget(hint("거래처와 서류를 체크하고 [시작]을 누르면 홈택스·위택스·4대보험 EDI에서 차례로 발급해 "
                             "날짜별 폴더에 저장합니다. 서류마다 처음 한 번은 [단계 기록]으로 순서를 알려 주세요.", "sub"))

        top = QHBoxLayout()
        top.setSpacing(14)
        self.top_lay = top
        top.addWidget(self._build_clients_card(), 4)
        top.addWidget(self._build_docs_card(cfg), 5)
        root.addLayout(top, 3)
        root.addWidget(self._build_run_card(), 2)

        ctx.clients_changed.connect(self.reload_clients)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)
        self.reload_clients()
        self.refresh_docs()
        self._sync_buttons()
        self.apply_fonts()

    # ================= 글꼴 (화면 설정) =================
    def on_activated(self) -> None:
        self.apply_fonts()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange and hasattr(self, "steps_list"):
            self.apply_fonts()

    def apply_fonts(self) -> None:
        """화면 설정에서 고른 글꼴·크기를 표·목록·서류 트리에도 (다른 탭과 같게)."""
        base = QApplication.font()
        bold = theme.sized(base, 0, bold=True)
        row_h = density.row_height(QFontMetrics(base).height(), 16, 34)
        for t in (self.client_table, self.result_table):
            t.setFont(base)
            t.horizontalHeader().setFont(bold)
            t.verticalHeader().setDefaultSectionSize(row_h)
        for w in (self.doc_tree, self.steps_list):
            w.setFont(base)
        self.doc_tree.header().setFont(bold)
        for i in range(self.doc_tree.topLevelItemCount()):
            s = self.doc_tree.topLevelItem(i)
            s.setFont(0, bold)                      # 사이트 이름은 굵게
            for j in range(s.childCount()):
                g = s.child(j)
                g.setFont(0, theme.sized(base, 0, bold=False))
                for k in range(g.childCount()):
                    g.child(k).setFont(0, base)
                    g.child(k).setFont(2, base)

        for it in self._doc_items():
            w = self.pickers.get(it.data(0, DOC_ROLE))
            if w is not None:
                w.refit()
                it.setSizeHint(1, w.minimumSize())
        hh = self.doc_tree.header()                 # 기간 칸이 옆 '단계' 칸을 덮지 않게 가장 넓은 기간 칸에 맞춤
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.doc_tree.setColumnWidth(1, max((w.minimumWidth() for w in self.pickers.values()), default=80) + 8)
        density.refit(self.client_table)

    def apply_density(self) -> None:
        self.layout().setStretch(2, density.pick(3, 3, 5))        # 작은 창: 결과 표보다 거래처 · 서류 목록을 크게
        self.doc_tree.setIndentation(density.pick(20, 14, 6))
        self.apply_fonts()
        self._fit_narrow()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_narrow()

    def _fit_narrow(self) -> None:
        """아주 좁은 창: 서류 목록(기간 · 단계)이 다 보이게 자리를 더 주고, 거래처 표의 사업자번호 칸은 숨긴다."""
        narrow = theme.DENSITY == 2 and self.width() < 1100
        self.top_lay.setStretch(0, 4)
        self.top_lay.setStretch(1, 8 if narrow else 6)
        if self.client_table.isColumnHidden(4) != narrow:
            self.client_table.setColumnHidden(4, narrow)
            density.fit_table(self.client_table)

    # ================= 화면 구성 =================
    def _build_clients_card(self) -> Card:
        card = Card(margins=(18, 14, 18, 14), spacing=10)
        head = QHBoxLayout()
        head.addWidget(label("거래처", "cardTitle"))
        self.client_count = label("", "count")
        head.addWidget(self.client_count)
        head.addStretch(1)
        self.kind_seg = Segment(["전체", "법인", "개인"], "전체")
        self.kind_seg.changed.connect(lambda _v: self.apply_client_filter())
        head.addWidget(self.kind_seg)
        card.body.addLayout(head)

        row = QHBoxLayout()
        self.client_search = QLineEdit()
        self.client_search.setPlaceholderText("상호 · 대표자 · 사업자번호 · 코드로 찾기")
        self.client_search.setClearButtonEnabled(True)
        self.client_search.textChanged.connect(lambda _t: self.apply_client_filter())
        row.addWidget(self.client_search, 1)
        self.show_inactive = QCheckBox("폐업·이관 포함")
        self.show_inactive.toggled.connect(lambda _c: self.apply_client_filter())
        row.addWidget(self.show_inactive)
        card.body.addLayout(row)

        t = QTableWidget(0, len(CLIENT_COLS))
        t.setHorizontalHeaderLabels(CLIENT_COLS)
        t.verticalHeader().hide()
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setShowGrid(False)
        hh = t.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        density.setup_fit(t, 2, fixed={0: 34})
        t.itemChanged.connect(self._on_client_item_changed)
        t.cellDoubleClicked.connect(self._toggle_client_row)
        self.client_table = t
        card.body.addWidget(t, 1)

        foot = QHBoxLayout()
        all_b = _btn("보이는 거래처 모두 체크", "check")
        all_b.clicked.connect(lambda: self.check_visible(True))
        none_b = _btn("체크 모두 해제")
        none_b.clicked.connect(lambda: self.check_visible(False, everything=True))
        foot.addWidget(all_b)
        foot.addWidget(none_b)
        foot.addStretch(1)
        self.checked_lb = label("", "count")
        foot.addWidget(self.checked_lb)
        card.body.addLayout(foot)
        return card

    def _build_docs_card(self, cfg: dict) -> Card:
        card = Card(margins=(18, 14, 18, 14), spacing=10)
        head = QHBoxLayout()
        head.addWidget(label("서류", "cardTitle"))
        head.addStretch(1)
        head.addWidget(label("단계 칸이 '기록 필요'인 서류는 먼저 [단계 기록]", "muted"))
        card.body.addLayout(head)

        tree = QTreeWidget()
        tree.setColumnCount(3)
        tree.setHeaderLabels(["서류", "기간", "단계"])
        # 서류 이름이 잘리지 않게: 이름 칸은 글자 길이만큼, 남는 폭은 마지막(단계) 칸이 가짐
        tree.header().setStretchLastSection(True)
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        tree.setRootIsDecorated(True)
        saved = set(cfg.get("autofetch_docs") or [])
        for site in catalog.SITES:
            s_item = QTreeWidgetItem([catalog.site_name(site), "", ""])
            tree.addTopLevelItem(s_item)
            for group in catalog.groups(site):
                g_item = QTreeWidgetItem([group, "", ""])
                s_item.addChild(g_item)
                for d in catalog.docs_in(site, group):
                    it = QTreeWidgetItem([d.label, "", ""])
                    it.setToolTip(0, d.label)
                    it.setData(0, DOC_ROLE, d.key)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(0, Qt.CheckState.Checked if d.key in saved else Qt.CheckState.Unchecked)
                    g_item.addChild(it)
            s_item.setExpanded(True)
            for i in range(s_item.childCount()):
                s_item.child(i).setExpanded(site == "hometax")
        tree.itemChanged.connect(self._on_doc_item_changed)
        tree.currentItemChanged.connect(lambda *_a: hasattr(self, "lock_rec_b") and self._sync_buttons())
        self.doc_tree = tree
        card.body.addWidget(tree, 1)

        # ---- 기간: 서류마다 옆 칸에서 고르고, 아래 줄은 한꺼번에 맞추기 ----
        today = date.today()
        prev = date(today.year - 1, 12, 1) if today.month == 1 else date(today.year, today.month - 1, 1)
        first = catalog.Period(prev.year, prev.month, catalog.VAT_TERMS[0])
        self.pickers: dict[str, PeriodPicker] = {}
        for it in self._doc_items():
            d = catalog.get(it.data(0, DOC_ROLE))
            if d.period != "none":
                w = PeriodPicker(d.period, first)
                w.setEnabled(it.checkState(0) == Qt.CheckState.Checked)
                tree.setItemWidget(it, 1, w)
                it.setSizeHint(1, w.sizeHint())          # 줄 높이를 기간 칸에 맞춤
                self.pickers[d.key] = w
        per = QHBoxLayout()
        per.setSpacing(6)
        per.addWidget(label("기간 한꺼번에", "fieldLabel"))
        self.year_spin = QSpinBox()
        self.year_spin.setRange(2000, 2100)
        self.year_spin.setValue(prev.year)
        self.year_spin.setSuffix("년")
        self.month_spin = QSpinBox()
        self.month_spin.setRange(1, 12)
        self.month_spin.setValue(prev.month)
        self.month_spin.setSuffix("월")
        self.vat_combo = QComboBox()
        self.vat_combo.addItems(catalog.VAT_TERMS)
        per.addWidget(self.year_spin)
        per.addWidget(self.month_spin)
        per.addWidget(label("부가세", "muted"))
        per.addWidget(self.vat_combo)
        apply_b = _btn("체크한 서류에 적용")
        apply_b.setToolTip("체크한 서류의 기간을 모두 이 연도 · 월 · 부가세 기수로 맞춥니다.")
        apply_b.clicked.connect(self.apply_period_to_checked)
        per.addWidget(apply_b)
        per.addStretch(1)
        card.body.addLayout(per)
        card.body.addWidget(hint("서류마다 옆 '기간' 칸에서 따로 고를 수 있습니다. 연도는 귀속연도, 월은 원천세 · "
                                  "지방소득세 · 4대보험 등 월 단위 서류에 씁니다."))

        # ---- 저장 위치 ----
        sv = QHBoxLayout()
        sv.setSpacing(6)
        sv.addWidget(label("저장 위치", "fieldLabel"))
        self.root_edit = QLineEdit(cfg.get("autofetch_root") or str(Path(self.ctx.db.path).parent / "자동발급"))
        self.root_edit.setReadOnly(True)
        self.root_edit.setToolTip("이 폴더 안에 민원증명 · 세목(부가가치세 · 원천세 …) · 신고자료 폴더가 생기고, 그 안의 날짜 폴더(예: 2026-12-11)에 저장됩니다.")
        sv.addWidget(self.root_edit, 1)
        ch = _btn("변경")
        ch.clicked.connect(self.choose_root)
        op = _btn("폴더 열기")
        op.clicked.connect(self.open_root_folder)
        sv.addWidget(ch)
        sv.addWidget(op)
        card.body.addLayout(sv)
        self.print_check = QCheckBox("끝나면 저장한 파일 바로 출력")
        self.print_check.setChecked(bool(cfg.get("autofetch_print")))
        self.print_check.toggled.connect(lambda c: self._save_cfg("autofetch_print", bool(c)))
        card.body.addWidget(self.print_check)
        return card

    def _build_run_card(self) -> Card:
        card = Card(margins=(18, 14, 18, 14), spacing=10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.open_b = _btn("브라우저 열기·로그인", "eye")
        self.open_b.setToolTip("홈택스·위택스·4대보험 EDI를 자동 발급 전용 Edge 창으로 엽니다. 처음 한 번 직접 로그인해 주세요.")
        self.open_b.clicked.connect(self.open_browser)
        self.start_b = _btn("시작", "download", primary=True)
        self.start_b.clicked.connect(self.start_run)
        self.stop_b = _btn("중지", "x", danger=True)
        self.stop_b.clicked.connect(self.stop_run)
        self.rec_b = _btn("단계 기록", "edit")
        self.rec_b.setToolTip("고른 서류(목록에서 한 번 눌러 선택)를 고른 거래처 하나로 직접 발급하며 순서를 기록합니다.")
        self.rec_b.clicked.connect(self.start_record)
        self.edit_rec_b = _btn("단계 편집", "edit")
        self.edit_rec_b.setToolTip("고른 서류의 기록된 단계를 고칩니다 (순서 · 지우기 · 값 · 단계 넣기).")
        self.edit_rec_b.clicked.connect(self.edit_record)
        self.copy_rec_b = _btn("단계 복사", "copy")
        self.copy_rec_b.setToolTip("고른 서류의 단계를 다른 서류(다른 민원증명 등)에도 그대로 쓰도록 복사합니다.")
        self.copy_rec_b.clicked.connect(self.copy_record)
        self.lock_rec_b = _btn("마감", "check")
        self.lock_rec_b.setToolTip("최종으로 정한 단계를 잠급니다. 마감된 단계는 [마감 풀기] 후에만 기록 · 편집 · 삭제할 수 있습니다.")
        self.lock_rec_b.clicked.connect(self.toggle_lock)
        self.del_rec_b = _btn("기록 삭제", "trash")
        self.del_rec_b.clicked.connect(self.delete_record)
        self.print_b = _btn("선택 파일 출력", "file")
        self.print_b.clicked.connect(self.print_selected)
        for w in (self.open_b, self.start_b, self.stop_b):
            bar.addWidget(w)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {theme.BORDER};")
        bar.addWidget(sep)
        bar.addWidget(self.rec_b)
        bar.addWidget(self.edit_rec_b)
        bar.addWidget(self.copy_rec_b)
        bar.addWidget(self.lock_rec_b)
        bar.addWidget(self.del_rec_b)
        bar.addStretch(1)
        self.summary_lb = label("", "count")
        bar.addWidget(self.summary_lb)
        bar.addWidget(self.print_b)
        card.body.addLayout(bar)

        # ---- 지금 하는 일 ----
        self.now_box = QFrame()
        nb = QVBoxLayout(self.now_box)
        nb.setContentsMargins(2, 0, 2, 0)
        nb.setSpacing(4)
        nr = QHBoxLayout()
        self.now_lb = label("", "sectionTitle")
        self.now_step_lb = label("", "sub")
        self.now_count_lb = label("", "count")
        nr.addWidget(self.now_lb)
        nr.addSpacing(10)
        nr.addWidget(self.now_step_lb, 1)
        nr.addWidget(self.now_count_lb)
        nb.addLayout(nr)
        self.now_bar = QProgressBar()
        self.now_bar.setTextVisible(False)
        self.now_bar.setFixedHeight(6)
        nb.addWidget(self.now_bar)
        self.now_box.hide()
        card.body.addWidget(self.now_box)

        # ---- 막혔을 때 묻는 줄 ----
        self.help_box = QFrame()
        self.help_box.setProperty("card", True)
        self.help_box.setStyleSheet(f"QFrame {{ background: {theme.PRIMARY_TINT}; border: 1px solid {theme.PRIMARY_FILL};"
                                    f" border-radius: 10px; }} QLabel {{ border: none; background: transparent; }}")
        hb = QHBoxLayout(self.help_box)
        hb.setContentsMargins(14, 10, 14, 10)
        self.help_lb = label("")
        self.help_lb.setWordWrap(True)
        hb.addWidget(self.help_lb, 1)
        self.retry_b = _btn("다시 시도")
        self.next_b = _btn("이 단계 건너뛰기")
        self.skip_b = _btn("이 거래처 건너뛰기")
        self.halt_b = _btn("중지", danger=True)
        for b, d in ((self.retry_b, "retry"), (self.next_b, "next"), (self.skip_b, "skip"), (self.halt_b, "stop")):
            b.clicked.connect(lambda _c=False, d=d: self.answer(d))
            hb.addWidget(b)
        self.help_box.hide()
        card.body.addWidget(self.help_box)

        # ---- 기록 중 줄 ----
        self.rec_box = QFrame()
        self.rec_box.setStyleSheet(self.help_box.styleSheet())
        rv = QVBoxLayout(self.rec_box)
        rv.setContentsMargins(14, 10, 14, 10)
        rv.setSpacing(8)
        self.rec_lb = label("")
        self.rec_lb.setWordWrap(True)
        rv.addWidget(self.rec_lb)
        rr = QHBoxLayout()
        rr.setSpacing(6)
        self.rec_name = QLineEdit()
        self.rec_name.setPlaceholderText("저장 이름 (선택, 예: 접수증)")
        self.rec_name.setMaximumWidth(220)
        pdf_b = _btn("지금 화면 PDF로 저장", "download")
        pdf_b.setToolTip("가장 최근에 열린 창(증명서·신고서 화면)을 PDF로 저장하는 단계를 넣습니다.")
        pdf_b.clicked.connect(self._rec_add_pdf)
        pause_b = _btn("직접 처리 지점")
        pause_b.setToolTip("반복할 때 여기서 멈추고 사람이 처리한 뒤 [계속]을 누르게 합니다 (보안문자 등).")
        pause_b.clicked.connect(self._rec_add_pause)
        undo_b = _btn("마지막 단계 취소")
        undo_b.clicked.connect(lambda: self.engine and self.engine.record_undo())
        self.rec_variant = QComboBox()
        self.rec_variant.addItems([f"{v} 단계로 저장" for v in recipes.VARIANTS])
        self.rec_variant.setToolTip("법인·개인의 발급 화면이 다르면 따로 기록해 두세요. 없으면 공통 단계를 씁니다.")
        save_b = _btn("기록 저장", "check", primary=True)
        save_b.clicked.connect(lambda: self.finish_record(True))
        cancel_b = _btn("취소")
        cancel_b.clicked.connect(lambda: self.finish_record(False))
        for w in (self.rec_name, pdf_b, pause_b, undo_b):
            rr.addWidget(w)
        rr.addStretch(1)
        for w in (self.rec_variant, save_b, cancel_b):
            rr.addWidget(w)
        rv.addLayout(rr)
        self.rec_box.hide()
        card.body.addWidget(self.rec_box)

        # ---- 결과 표 / 기록한 단계 ----
        self.lower = QStackedWidget()
        self.lower.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.lower.setMinimumHeight(84)
        t = QTableWidget(0, len(RESULT_COLS))
        t.setHorizontalHeaderLabels(RESULT_COLS)
        t.verticalHeader().hide()
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setShowGrid(False)
        hh = t.horizontalHeader()
        for c in range(len(RESULT_COLS)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(R_FILES, QHeaderView.ResizeMode.Stretch)
        t.cellDoubleClicked.connect(self._open_result_files)
        t.setToolTip("두 번 누르면 저장한 파일을 엽니다.")
        self.result_table = t
        self.steps_list = QListWidget()
        self.lower.addWidget(t)
        self.lower.addWidget(self.steps_list)
        card.body.addWidget(self.lower, 1)
        self.log_lb = label("① [브라우저 열기·로그인] → 열린 창에서 로그인   ② 처음 쓰는 서류는 [단계 기록]   "
                            "③ 거래처·서류 체크 후 [시작]", "muted")
        self.log_lb.setWordWrap(True)
        card.body.addWidget(self.log_lb)
        return card

    # ================= 거래처 =================
    def reload_clients(self) -> None:
        self.clients = sorted(self.ctx.db.list_clients(), key=lambda c: (c.code or "~", c.name))
        ids = {c.id for c in self.clients}
        self.checked &= ids
        self.apply_client_filter()

    def _visible_clients(self) -> list:
        q = self.client_search.text().strip().replace("-", "")
        kind = self.kind_seg.value()
        inactive = self.show_inactive.isChecked()
        out = []
        for c in self.clients:
            if not inactive and c.status in INACTIVE:
                continue
            if kind == "법인" and c.client_type not in C.CORP_TYPES:
                continue
            if kind == "개인" and c.client_type in C.CORP_TYPES:
                continue
            if q and not any(q.lower() in (s or "").lower().replace("-", "")
                             for s in (c.name, c.rep_name, c.biz_no, c.code)):
                continue
            out.append(c)
        return out

    def apply_client_filter(self) -> None:
        t = self.client_table
        t.blockSignals(True)
        vis = self._visible_clients()
        t.setRowCount(len(vis))
        for r, c in enumerate(vis):
            chk = QTableWidgetItem("")
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if c.id in self.checked else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, c.id)
            t.setItem(r, 0, chk)
            vals = [c.code, c.name, c.rep_name, _fmt_biz(c.biz_no), c.client_type, c.status]
            for k, v in enumerate(vals, start=1):
                t.setItem(r, k, _center(v or ""))
        t.blockSignals(False)
        density.refit(t)
        self.client_count.setText(f"{len(vis)}곳")
        self._update_checked_label()

    def _client_id_at(self, row: int) -> Optional[int]:
        it = self.client_table.item(row, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _on_client_item_changed(self, it: QTableWidgetItem) -> None:
        if it.column() != 0:
            return
        cid = it.data(Qt.ItemDataRole.UserRole)
        if it.checkState() == Qt.CheckState.Checked:
            self.checked.add(cid)
        else:
            self.checked.discard(cid)
        self._update_checked_label()

    def _toggle_client_row(self, row: int, _col: int) -> None:
        it = self.client_table.item(row, 0)
        if it is not None:
            it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked
                             else Qt.CheckState.Checked)

    def check_visible(self, on: bool, everything: bool = False) -> None:
        if everything and not on:
            self.checked.clear()
        else:
            for c in self._visible_clients():
                (self.checked.add if on else self.checked.discard)(c.id)
        self.apply_client_filter()

    def _update_checked_label(self) -> None:
        self.checked_lb.setText(f"체크 {len(self.checked)}곳")

    def checked_clients(self) -> list:
        return [c for c in self.clients if c.id in self.checked]

    # ================= 서류 =================
    def _doc_items(self) -> list[QTreeWidgetItem]:
        out = []
        tree = self.doc_tree
        for i in range(tree.topLevelItemCount()):
            s = tree.topLevelItem(i)
            for j in range(s.childCount()):
                g = s.child(j)
                for k in range(g.childCount()):
                    out.append(g.child(k))
        return out

    def checked_docs(self) -> list[catalog.Doc]:
        return [catalog.get(it.data(0, DOC_ROLE)) for it in self._doc_items()
                if it.checkState(0) == Qt.CheckState.Checked]

    def current_doc(self) -> Optional[catalog.Doc]:
        it = self.doc_tree.currentItem()
        key = it.data(0, DOC_ROLE) if it is not None else None
        if key:
            return catalog.get(key)
        docs = self.checked_docs()
        return docs[0] if len(docs) == 1 else None

    def refresh_docs(self) -> None:
        self.store.load()
        self.doc_tree.blockSignals(True)
        for it in self._doc_items():
            key = it.data(0, DOC_ROLE)
            vs = self.store.variants(key)
            miss = self.store.missing_variants(key)
            it.setText(2, self.store.status_text(key))
            tip = ("기록된 단계: " + " · ".join(vs)) if vs else "[단계 기록]으로 먼저 알려 주세요"
            if vs and miss:
                tip += f"\n{miss[0]} 거래처는 쓸 단계가 없어 건너뜁니다. {miss[0]} 거래처로 [단계 기록]하거나 공통 단계를 만들어 주세요."
            it.setToolTip(2, tip)
            it.setForeground(2, QColor(theme.WARN if miss else theme.TEXT_SUB))
        self.doc_tree.blockSignals(False)
        if hasattr(self, "lock_rec_b"):
            self._sync_buttons()

    def _save_doc_choice(self) -> None:
        self._save_cfg("autofetch_docs", [d.key for d in self.checked_docs()])

    # ================= 기간·저장 위치 =================
    def period(self) -> catalog.Period:
        """'기간 한꺼번에' 줄의 기간."""
        return catalog.Period(self.year_spin.value(), self.month_spin.value(), self.vat_combo.currentText())

    def doc_period(self, d: catalog.Doc) -> catalog.Period:
        """그 서류 옆에서 고른 기간 (기간 없는 서류는 한꺼번에 줄의 기간)."""
        w = self.pickers.get(d.key)
        return w.period() if w is not None else self.period()

    def apply_period_to_checked(self) -> None:
        per = self.period()
        for d in self.checked_docs():
            w = self.pickers.get(d.key)
            if w is not None:
                w.set_period(per)

    def _on_doc_item_changed(self, it: QTreeWidgetItem, col: int) -> None:
        if col != 0:
            return
        key = it.data(0, DOC_ROLE)
        w = self.pickers.get(key) if key else None
        if w is not None:
            w.setEnabled(it.checkState(0) == Qt.CheckState.Checked)
        self._save_doc_choice()

    def root_folder(self) -> Path:
        return Path(self.root_edit.text())

    def doc_folder(self, d: catalog.Doc) -> Path:
        """저장 위치/민원증명·세목·신고자료/오늘 날짜"""
        return files.doc_folder(self.root_edit.text(), catalog.folder_name(d), date.today())

    def choose_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "저장 위치 고르기", self.root_edit.text())
        if d:
            self.root_edit.setText(d)
            self._save_cfg("autofetch_root", d)

    def open_root_folder(self) -> None:
        folder = self.root_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "폴더", f"폴더를 만들 수 없습니다.\n{folder}\n\n{e}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @staticmethod
    def _save_cfg(key: str, value) -> None:
        cfg = load_config()
        cfg[key] = value
        save_config(cfg)

    # ================= 작업자 =================
    def _engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(lambda k, d: self.bridge.event.emit(k, d), config_dir() / "autofetch_browser")
        return self.engine

    def shutdown(self) -> None:
        if self.engine is not None:
            self.engine.shutdown(3.0)
            self.engine = None

    def _client_values(self, c, need_rrn: bool) -> dict[str, str]:
        rrn = ""
        if need_rrn and c.has_rrn:
            try:
                rrn = self.ctx.db.get_rrn(c.id)
            except Exception:  # noqa: BLE001 - 복호화 실패 시 주민번호 없이
                rrn = ""
        return recipes.client_values(c.name, c.rep_name, c.biz_no, rrn, c.corp_reg_no, c.code)

    def open_browser(self) -> None:
        sites = sorted({d.site for d in self.checked_docs()}, key=list(catalog.SITES).index) or ["hometax"]
        self._engine().open([catalog.site_url(s) for s in sites])
        self._log("브라우저를 여는 중…")

    # ---------------- 실행 ----------------
    def build_jobs(self, start_id: int = 0) -> tuple[list[Job], list[tuple[str, str]]]:
        """체크한 서류 × 거래처 → 작업 목록, (기록이 없어 못 하는 거래처, 서류) 목록."""
        jobs: list[Job] = []
        missing: list[tuple[str, str]] = []
        n = start_id
        for d in self.checked_docs():
            per = self.doc_period(d)
            for c in self.checked_clients():
                steps = self.store.for_client(d.key, c.client_type)
                if not steps:
                    missing.append((c.name, d.label))
                    continue
                need_rrn = bool(recipes.needed_vars(steps) & RRN_VARS)
                vals = recipes.job_values(self._client_values(c, need_rrn), per)
                n += 1
                jobs.append(Job(n, c.name, d.label, steps, vals, per.label(d.period),
                                folder=str(self.doc_folder(d)), save_date=date.today().isoformat(),
                                site_name=catalog.site_name(d.site), login_url=catalog.site_url(d.site),
                                client_id=int(c.id or 0)))
        return jobs, missing

    @staticmethod
    def _job_key(j: Job) -> tuple:
        return (j.client_id or j.client_name, j.doc_label)

    def add_to_run(self) -> None:
        """발급하는 중에 [시작]: 지금 하던 건을 끝낸 뒤 이어서 발급하도록 뒤에 추가 (이미 들어간 거래처·서류는 빼고)."""
        if not self.checked or not self.checked_docs():
            QMessageBox.information(self, "자동 발급", "추가할 거래처와 서류를 체크해 주세요.")
            return
        jobs, missing = self.build_jobs(start_id=max(self.jobs, default=0))
        have = {self._job_key(j) for j in self.jobs.values()}
        new, dup = [], 0
        for j in jobs:
            k = self._job_key(j)
            if k in have:
                dup += 1
                continue
            have.add(k)
            new.append(j)
        if not new:
            QMessageBox.information(self, "자동 발급", "체크한 거래처·서류는 이미 발급 목록에 있습니다."
                                    + (f"\n(단계가 기록되지 않은 서류 {len(missing)}건 제외)" if missing else ""))
            return
        if self.engine is None or not self.engine.add_jobs(new):
            QMessageBox.information(self, "자동 발급", "방금 발급이 끝났습니다. [시작]을 다시 눌러 주세요.")
            return
        t = self.result_table
        for j in new:
            self.jobs[j.id] = j
            r = t.rowCount()
            t.insertRow(r)
            for k, v in enumerate([j.client_name, j.doc_label + (f" ({j.period_label})" if j.period_label else ""),
                                   "대기", "", "", ""]):
                t.setItem(r, k, _center(v) if k <= R_TIME else QTableWidgetItem(v))
            self.job_rows[j.id] = r
        msg = f"{len(new)}건을 발급 목록 뒤에 추가했습니다."
        if dup:
            msg += f" (이미 목록에 있는 {dup}건은 뺐습니다)"
        if missing:
            msg += f" (단계 기록이 없는 {len(missing)}건 제외)"
        self._log(msg)
        self.ctx.notify.emit(msg)
        self._update_summary()

    def start_run(self) -> None:
        if self.recording:
            return
        if self.busy:
            self.add_to_run()
            return
        if not self.checked:
            QMessageBox.information(self, "자동 발급", "거래처를 체크해 주세요.")
            return
        if not self.checked_docs():
            QMessageBox.information(self, "자동 발급", "서류를 체크해 주세요.")
            return
        self.refresh_docs()
        jobs, missing = self.build_jobs()
        if not jobs:
            QMessageBox.information(self, "자동 발급", "체크한 서류의 단계가 아직 기록되지 않았습니다.\n"
                                                   "서류를 고르고 [단계 기록]으로 먼저 한 번 알려 주세요.")
            return
        # 숫자가 그대로 저장된 단계: 기록한 거래처의 번호가 모든 거래처에 들어가 엉뚱한 서류가 발급될 수 있음
        risky = []
        for d in self.checked_docs():
            for v in recipes.VARIANTS:
                st = self.store.get(d.key, v)
                nums = [x for x in recipes.fixed_inputs(st or []) if x.replace("-", "").isdigit() and len(x) >= 3]
                if nums:
                    risky.append(f"· {d.label}: {', '.join(nums[:4])}")
        if risky:
            r = QMessageBox.question(self, "자동 발급", "아래 서류는 기록할 때 입력한 번호가 모든 거래처에 똑같이 "
                                     "들어갑니다. 거래처마다 다른 번호(사업자번호 등)라면 [기록 삭제] 후 다시 기록해 주세요.\n\n"
                                     + "\n".join(risky) + "\n\n그래도 시작할까요?")
            if r != QMessageBox.StandardButton.Yes:
                return
        if missing:
            docs = sorted({d for _c, d in missing})
            r = QMessageBox.question(self, "자동 발급", "단계가 기록되지 않은 서류는 건너뜁니다.\n\n"
                                     + "\n".join(f"· {d}" for d in docs) + f"\n\n나머지 {len(jobs)}건을 시작할까요?")
            if r != QMessageBox.StandardButton.Yes:
                return
        self.jobs = {j.id: j for j in jobs}
        self.run_files = []
        self.print_after = self.print_check.isChecked()
        t = self.result_table
        t.setRowCount(0)
        self.job_rows = {}
        for j in jobs:
            r = t.rowCount()
            t.insertRow(r)
            for k, v in enumerate([j.client_name, j.doc_label + (f" ({j.period_label})" if j.period_label else ""),
                                   "대기", "", "", ""]):
                t.setItem(r, k, _center(v) if k <= R_TIME else QTableWidgetItem(v))
            self.job_rows[j.id] = r
        for name, doc in missing:
            r = t.rowCount()
            t.insertRow(r)
            for k, v in enumerate([name, doc, "기록 필요", "", "단계를 먼저 기록해 주세요", ""]):
                t.setItem(r, k, _center(v) if k <= R_TIME else QTableWidgetItem(v))
        self.lower.setCurrentWidget(self.result_table)
        self.busy = True
        self._job_start = {}
        self._running_id = None
        self._run_start = time.monotonic()
        self._run_total = 0.0
        self._sync_buttons()
        self._show_now("시작하는 중", "브라우저를 준비하고 있습니다")
        folder = self.root_folder()
        self._engine().run(jobs, folder)
        self._log(f"{len(jobs)}건 시작 — 저장 폴더: {folder}")
        self._update_summary()

    def stop_run(self) -> None:
        if self.engine is not None and self.busy:
            self.engine.stop()
            self._log("중지하는 중… (지금 단계가 끝나면 멈춥니다)")

    def answer(self, decision: str) -> None:
        self.help_box.hide()
        if self.engine is not None:
            self.engine.answer(decision)

    # ---------------- 기록 ----------------
    def _blocked_by_lock(self, doc: catalog.Doc, title: str) -> bool:
        if self.store.is_locked(doc.key):
            QMessageBox.information(self, title, f"'{doc.label}' 단계는 마감되어 있습니다.\n"
                                                 "바꾸려면 먼저 [마감 풀기]를 눌러 주세요.")
            return True
        return False

    def start_record(self) -> None:
        if self.busy or self.recording:
            return
        doc = self.current_doc()
        if doc is None:
            QMessageBox.information(self, "단계 기록", "서류 목록에서 기록할 서류를 한 번 눌러 선택해 주세요.")
            return
        self.store.load()
        cl = self.checked_clients()
        if len(cl) != 1:
            row = self.client_table.currentRow()
            cid = self._client_id_at(row) if row >= 0 else None
            cl = [c for c in self.clients if c.id == cid] if cid is not None and len(cl) == 0 else []
        if len(cl) != 1:
            QMessageBox.information(self, "단계 기록", "기록에 쓸 거래처를 하나만 체크해 주세요.")
            return
        c = cl[0]
        variant = self.choose_variant(doc, "단계 기록", "어느 단계로 기록할까요?",
                                      self.store.default_record_variant(doc.key, c.client_type))
        if variant is None:
            return
        if self.store.is_variant_locked(doc.key, variant):
            QMessageBox.information(self, "단계 기록", f"'{doc.label}'의 {variant} 단계는 마감되어 있습니다.\n"
                                                    "다시 기록하려면 먼저 [마감 풀기]를 눌러 주세요.")
            return
        if variant != "공통" and recipes.variant_for(c.client_type) != variant:
            r = QMessageBox.question(self, "단계 기록", f"{variant} 단계를 기록하는데 체크한 거래처 '{c.name}'은(는) "
                                     f"{c.client_type}입니다.\n{variant} 거래처로 기록하는 것이 좋습니다. 그래도 이 거래처로 기록할까요?")
            if r != QMessageBox.StandardButton.Yes:
                return
        self.rec_variant.setCurrentIndex(recipes.VARIANTS.index(variant))
        self.recording = {"doc": doc, "client": c}
        vals = recipes.job_values(self._client_values(c, True), self.doc_period(doc))
        self._engine().record_start(catalog.site_url(doc.site), vals, doc.period)
        self.rec_lb.setText(
            f"<b>기록 중: {doc.label} — {variant} 단계</b> · 거래처 <b>{c.name}</b>"
            + (f" · 기간 {self.doc_period(doc).label(doc.period)}" if doc.period != "none" else "")
            + "<br>로그인은 기록 전에 끝내 주세요 (로그인 과정은 기록하지 않습니다). 열린 브라우저 창에서 평소처럼 메뉴를 눌러 발급까지 진행하세요. 증명서·신고서 화면이 뜨면 "
              "[지금 화면 PDF로 저장]을 누르고(사이트의 내려받기 단추를 눌러도 저장 단계가 됩니다), 끝나면 [기록 저장].")
        self.steps_list.clear()
        self.lower.setCurrentWidget(self.steps_list)
        self.rec_box.show()
        self._sync_buttons()

    def choose_variant(self, doc: catalog.Doc, title: str, question: str, default: str,
                       only: Optional[list[str]] = None) -> Optional[str]:
        """공통 · 법인 · 개인 중 고르기 (지금 상태를 함께 보여 줌). 취소하면 None."""
        from PySide6.QtWidgets import QInputDialog
        names = list(only or recipes.VARIANTS)
        state = []
        for v in names:
            if self.store.get(doc.key, v):
                state.append(f"{v}  — 기록됨" + (" · 마감" if self.store.is_variant_locked(doc.key, v) else ""))
            else:
                state.append(f"{v}  — 없음")
        idx = names.index(default) if default in names else 0
        hint = ("\n\n공통: 법인 · 개인 모두 이 단계를 씀 (따로 기록한 구분이 있으면 그쪽이 먼저)\n"
                "법인 · 개인: 그 구분 거래처만 씀" if not only else "")
        item, ok = QInputDialog.getItem(self, title, question + hint, state, idx, False)
        if not ok:
            return None
        return names[state.index(item)]

    def _rec_add_pdf(self) -> None:
        if self.engine is not None and self.recording:
            self.engine.record_add({"do": "save_pdf", "name": self.rec_name.text().strip()})
            self.rec_name.clear()

    def _rec_add_pause(self) -> None:
        if self.engine is not None and self.recording:
            self.engine.record_add({"do": "pause", "text": "여기서 직접 처리한 뒤 [계속]을 눌러 주세요."})

    def finish_record(self, keep: bool) -> None:
        if not self.recording or self.engine is None:
            return
        if keep:
            n_save = sum(1 for i in range(self.steps_list.count())
                         if "저장" in self.steps_list.item(i).text())
            if n_save == 0:
                r = QMessageBox.question(self, "단계 기록", "파일을 저장하는 단계가 없습니다.\n"
                                         "증명서 화면에서 [지금 화면 PDF로 저장]을 눌러야 파일이 저장됩니다.\n\n그래도 이대로 저장할까요?")
                if r != QMessageBox.StandardButton.Yes:
                    return
        self.recording["variant"] = recipes.VARIANTS[self.rec_variant.currentIndex()]
        self.engine.record_stop(keep)

    def edit_record(self) -> None:
        doc = self.current_doc()
        if doc is None:
            QMessageBox.information(self, "단계 편집", "서류 목록에서 서류를 한 번 눌러 선택해 주세요.")
            return
        self.store.load()
        vs = self.store.variants(doc.key)
        if not vs:
            QMessageBox.information(self, "단계 편집", f"'{doc.label}'은(는) 기록된 단계가 없습니다. 먼저 [단계 기록]을 해 주세요.")
            return
        variant = vs[0]
        if len(vs) > 1:
            variant = self.choose_variant(doc, "단계 편집", "어느 단계를 고칠까요?", vs[0], only=vs)
            if variant is None:
                return
        if self.store.is_variant_locked(doc.key, variant):
            QMessageBox.information(self, "단계 편집", f"'{doc.label}'의 {variant} 단계는 마감되어 있습니다.\n"
                                                    "고치려면 먼저 [마감 풀기]를 눌러 주세요.")
            return
        from .editor import StepEditor
        ed = StepEditor(doc, variant, self.store.get(doc.key, variant) or [], self)
        if ed.exec():
            self.save_edited(doc, variant, ed.target_variant(), ed.result_steps(), ed.keep_src.isChecked())

    def save_edited(self, doc: catalog.Doc, variant: str, target: str, steps: list[dict], keep_src: bool) -> bool:
        """편집한 단계 저장. 구분을 바꿨으면 그 구분으로 옮기기(keep_src면 복사)."""
        self.store.load()
        if target != variant and steps:
            if self.store.is_variant_locked(doc.key, target):
                QMessageBox.information(self, "단계 편집", f"{target} 단계는 마감되어 있어 바꿀 수 없습니다. [마감 풀기] 후 다시 해 주세요.")
                return False
            if self.store.get(doc.key, target):
                r = QMessageBox.question(self, "단계 편집", f"'{doc.label}'에 이미 {target} 단계가 있습니다.\n"
                                                        f"편집한 단계로 바꿀까요?")
                if r != QMessageBox.StandardButton.Yes:
                    return False
            self.store.put(doc.key, steps, target)
            if not keep_src:
                self.store.remove(doc.key, variant)
            self.refresh_docs()
            self._log(f"'{doc.label}' {variant} 단계를 {target} 단계로 " + ("복사했습니다." if keep_src else "옮겼습니다."))
            return True
        if not steps:
            self.store.remove(doc.key, variant)
        else:
            self.store.put(doc.key, steps, variant)
        self.refresh_docs()
        self._log(f"'{doc.label}' 단계를 고쳤습니다 ({len(steps)}단계).")
        return True

    def copy_record(self) -> None:
        doc = self.current_doc()
        if doc is None:
            QMessageBox.information(self, "단계 복사", "서류 목록에서 복사할 단계가 있는 서류를 한 번 눌러 선택해 주세요.")
            return
        self.store.load()
        if not self.store.variants(doc.key):
            QMessageBox.information(self, "단계 복사", f"'{doc.label}'은(는) 기록된 단계가 없습니다.")
            return
        from .editor import CopyDialog
        dlg = CopyDialog(doc, self.store, self)
        if not dlg.exec():
            return
        targets = dlg.selected()
        locked = [catalog.get(k).label for k in targets if self.store.is_locked(k)]
        if locked:
            QMessageBox.information(self, "단계 복사", "마감된 서류에는 복사하지 않았습니다:\n" + "\n".join(f"· {x}" for x in locked))
            targets = [k for k in targets if not self.store.is_locked(k)]
        have = [catalog.get(k).label for k in targets if self.store.variants(k)]
        if have:
            r = QMessageBox.question(self, "단계 복사", "이미 단계가 있는 서류는 복사한 단계로 바뀝니다:\n"
                                     + "\n".join(f"· {x}" for x in have) + "\n\n계속할까요?")
            if r != QMessageBox.StandardButton.Yes:
                return
        for k in targets:
            self.store.copy(doc.key, k)
        self.refresh_docs()
        if targets:
            self._log(f"'{doc.label}' 단계를 {len(targets)}개 서류에 복사했습니다. 서류마다 메뉴가 다르면 [단계 편집]에서 "
                      "고쳐 주세요.")

    def toggle_lock(self) -> None:
        doc = self.current_doc()
        if doc is None:
            QMessageBox.information(self, "마감", "서류 목록에서 서류를 한 번 눌러 선택해 주세요.")
            return
        self.store.load()
        if not self.store.variants(doc.key):
            QMessageBox.information(self, "마감", f"'{doc.label}'은(는) 기록된 단계가 없습니다.")
            return
        on = not self.store.is_locked(doc.key)
        self.store.set_locked(doc.key, on)
        self.refresh_docs()
        self._log(f"'{doc.label}' 단계를 " + ("마감했습니다. 바꾸려면 [마감 풀기]." if on else "마감 풀었습니다. 이제 고칠 수 있습니다."))

    def delete_record(self) -> None:
        doc = self.current_doc()
        if doc is None:
            QMessageBox.information(self, "기록 삭제", "서류 목록에서 서류를 한 번 눌러 선택해 주세요.")
            return
        vs = self.store.variants(doc.key)
        if not vs:
            QMessageBox.information(self, "기록 삭제", f"'{doc.label}'은(는) 기록된 단계가 없습니다.")
            return
        if self._blocked_by_lock(doc, "기록 삭제"):
            return
        r = QMessageBox.question(self, "기록 삭제", f"'{doc.label}'의 기록된 단계({'·'.join(vs)})를 모두 지울까요?")
        if r != QMessageBox.StandardButton.Yes:
            return
        for v in vs:
            self.store.remove(doc.key, v)
        self.refresh_docs()

    # ================= 작업자 알림 =================
    def _on_event(self, kind: str, d: dict) -> None:
        if kind == "log":
            self._log(d.get("text", ""))
        elif kind == "error":
            self._log("오류: " + d.get("text", ""))
            if self.recording:
                self._end_record_ui()
            QMessageBox.warning(self, "자동 발급", d.get("text", ""))
        elif kind == "state":
            self.browser_open = bool(d.get("browser"))
            if not d.get("busy") and self.busy:
                self.busy = False
            # 기록 중에 브라우저 연결이 끊겨도 기록 화면은 그대로 둔다 ([기록 저장] · [취소]로 끝냄)
            self._sync_buttons()
        elif kind == "item":
            self._on_item(d)
        elif kind == "step":
            self._on_step(d)
        elif kind == "help":
            self._on_help(d)
        elif kind == "login":
            self._on_login_wait(d.get("site", ""), bool(d.get("manual")), bool(d.get("again")))
        elif kind == "login_ok":
            self.help_box.hide()
        elif kind == "done":
            self._on_done(bool(d.get("stopped")))
        elif kind == "rec_step":
            self.steps_list.clear()
            for i, s in enumerate(d.get("steps") or [], start=1):
                self.steps_list.addItem(f"{i}. {recipes.describe(s)}")
            self.steps_list.scrollToBottom()
        elif kind == "rec_done":
            rec = self.recording
            if d.get("keep") and rec and not d.get("steps"):
                QMessageBox.warning(self, "단계 기록", "기록된 단계가 없어 저장하지 않았습니다.\n"
                                                    "브라우저에서 메뉴를 눌러 진행한 뒤 [기록 저장]을 눌러 주세요.")
            if d.get("keep") and rec and d.get("steps"):
                variant = rec.get("variant", "공통")
                self.store.load()
                old = self.store.get(rec["doc"].key, variant)
                if old:
                    r = QMessageBox.question(
                        self, "단계 기록",
                        f"'{rec['doc'].label}'에 이미 저장된 {variant} 단계({len(old)}단계)가 있습니다.\n\n"
                        f"방금 기록한 단계({len(d['steps'])}단계)로 새로 저장할까요?\n"
                        "[아니요]를 누르면 기존 단계를 그대로 두고 방금 기록은 버립니다.")
                    if r != QMessageBox.StandardButton.Yes:
                        self._log("기존 단계를 그대로 두었습니다.")
                        self._end_record_ui()
                        self.refresh_docs()
                        return
                try:
                    self.store.put(rec["doc"].key, d["steps"], variant)
                except OSError as e:
                    backup = config_dir() / f"자동발급_저장못한단계_{rec['doc'].key}_{variant}.json"
                    try:
                        import json as _json
                        backup.write_text(_json.dumps(d["steps"], ensure_ascii=False, indent=1), encoding="utf-8")
                    except OSError:
                        pass
                    QMessageBox.warning(self, "단계 기록", f"단계 파일에 저장하지 못했습니다.\n{self.store.path}\n\n{e}\n\n"
                                        "동기화 프로그램이 파일을 쓰는 중일 수 있습니다. 잠시 뒤 다시 기록해 주세요.\n"
                                        f"(방금 기록은 {backup} 에 따로 남겨 두었습니다)")
                    self._end_record_ui()
                    self.refresh_docs()
                    return
                used = sorted(recipes.needed_vars(d["steps"]))
                fixed = recipes.fixed_inputs(d["steps"])
                self._log(f"'{rec['doc'].label}' 단계를 저장했습니다 ({len(d['steps'])}단계). "
                          "이제 거래처를 체크하고 [시작]하면 반복합니다.")
                left = self.store.missing_variants(rec["doc"].key)
                msg = (f"'{rec['doc'].label}' {variant} 단계로 저장했습니다."
                       + (f" ({left[0]} 단계는 아직 없습니다.)" if left else "") + "\n\n"
                       "고칠 곳이 있으면 [단계 편집]에서 순서 · 값을 바꾸거나 지울 수 있습니다.\n\n"
                       "거래처마다 자동으로 바꿔 넣는 값:\n  " + (", ".join(used) if used else "없음"))
                if fixed:
                    msg += ("\n\n모든 거래처에 똑같이 들어가는 값:\n  " + ", ".join(fixed[:12])
                            + "\n\n이 중에 거래처마다 달라야 하는 값(번호·이름 등)이 있으면, 거래처에 등록된 값과 "
                              "똑같이 입력되지 않아 바꿔 넣을 수 없었던 것입니다. [기록 삭제] 후 거래처 등록 정보와 같은 "
                              "모양으로 입력해 다시 기록해 주세요.")
                QMessageBox.information(self, "단계 기록", msg)
            self._end_record_ui()
            self.refresh_docs()

    def _end_record_ui(self) -> None:
        self.recording = None
        self.rec_box.hide()
        self.lower.setCurrentWidget(self.result_table)
        self._sync_buttons()

    # ---------------- 지금 하는 일 ----------------
    def _finished_count(self) -> int:
        n = 0
        for r in self.job_rows.values():
            it = self.result_table.item(r, R_STATUS)
            if it is not None and it.text() in ("완료", "실패", "건너뜀", "중지됨"):
                n += 1
        return n

    def _show_now(self, title: str, step: str = "", step_frac: float = 0.0) -> None:
        total = max(len(self.jobs), 1)
        done = self._finished_count()
        self.now_lb.setText(title)
        self.now_step_lb.setText(step)
        self.now_count_lb.setText(f"{min(done + (1 if self.busy and done < len(self.jobs) else 0), len(self.jobs))}"
                                  f" / {len(self.jobs)}건" if self.jobs else "")
        self.now_bar.setRange(0, 1000)
        self.now_bar.setValue(int(1000 * min((done + step_frac) / total, 1.0)))
        self.now_box.show()

    def _on_tick(self) -> None:
        jid = self._running_id
        if jid is None:
            if not self.busy:
                self._tick.stop()
            return
        r = self.job_rows.get(jid)
        if r is not None and jid in self._job_start:
            self.result_table.setItem(r, R_TIME, _center(_fmt_secs(time.monotonic() - self._job_start[jid])))
        if self._run_start:
            self.now_count_lb.setText(self.now_count_lb.text().split("  ·")[0]
                                      + f"  · 전체 {_fmt_secs(time.monotonic() - self._run_start)}")

    def _on_step(self, d: dict) -> None:
        job = self.jobs.get(d.get("id"))
        if job is None:
            return
        i, n = int(d.get("index", 0)), max(int(d.get("total", 1)), 1)
        self._cur_job = job
        self._show_now(f"{job.client_name} · {job.doc_label}", f"{i + 1}/{n}단계  {d.get('text', '')}", i / n)

    def _on_item(self, d: dict) -> None:
        r = self.job_rows.get(d.get("id"))
        if r is None:
            return
        status = d.get("status", "")
        t = self.result_table
        it = _center(status)
        color = {"완료": theme.SUCCESS, "실패": theme.DANGER, "진행 중": theme.PRIMARY}.get(status, theme.TEXT_SUB)
        it.setForeground(QColor(color))
        t.setItem(r, R_STATUS, it)
        t.setItem(r, R_DETAIL, QTableWidgetItem(d.get("detail", "")))
        fl = d.get("files") or []
        fi = QTableWidgetItem(", ".join(Path(f).name for f in fl))
        fi.setData(Qt.ItemDataRole.UserRole, list(fl))
        t.setItem(r, R_FILES, fi)
        jid = d.get("id")
        now = time.monotonic()
        if status == "진행 중":
            self._job_start[jid] = now
            self._running_id = jid
            t.setItem(r, R_TIME, _center("0초"))
            self._tick.start()
        elif jid in self._job_start:
            t.setItem(r, R_TIME, _center(_fmt_secs(now - self._job_start[jid])))
            if self._running_id == jid:
                self._running_id = None
        if status == "진행 중":
            t.scrollToItem(it)
            t.selectRow(r)
            job = self.jobs.get(d.get("id"))
            if job is not None:
                self._show_now(f"{job.client_name} · {job.doc_label}", "시작하는 중…")
        if status in ("완료", "건너뜀", "중지됨", "실패"):
            self.run_files += [f for f in fl if f not in self.run_files]
        self._update_summary()

    def _on_help(self, d: dict) -> None:
        job = self.jobs.get(d.get("id"))
        if job is not None:
            self.now_step_lb.setText(f"{d.get('step', 0) + 1}단계에서 멈춤 — 아래에서 골라 주세요")
        who = f"<b>{job.client_name}</b> · {job.doc_label}" if job else ""
        pause = bool(d.get("pause"))
        self.help_lb.setText(f"{who} — {d.get('step', 0) + 1}단계 ({d.get('step_text', '')})<br>{d.get('text', '')}"
                             + ("" if pause else "<br>브라우저에서 직접 처리했다면 [이 단계 건너뛰기]로 다음 단계부터 이어 갑니다."))
        self.retry_b.setVisible(not pause)
        self.retry_b.setText("다시 시도")
        self.skip_b.show()
        self.next_b.setText("계속" if pause else "이 단계 건너뛰기")
        self.help_box.show()
        QApplication.alert(self.window())

    def _on_login_wait(self, site: str, manual: bool = False, again: bool = False) -> None:
        self._show_now(f"{site} 로그인 기다리는 중", "열린 브라우저 창에서 로그인해 주세요")
        if manual:
            self.help_lb.setText((f"<b>아직 {site}에 로그인되지 않았습니다.</b>" if again else
                                  f"<b>{site}에 로그인되어 있지 않습니다.</b>")
                                 + "<br>열린 브라우저 창에서 인증서로 로그인한 뒤 <b>[로그인 완료]</b>를 눌러 주세요.")
            self.retry_b.setText("로그인 완료")
            self.retry_b.show()
        else:
            self.help_lb.setText(f"<b>{site}에 로그인되어 있지 않습니다.</b><br>열린 브라우저 창에서 로그인해 주세요. "
                                 "로그인되면 자동으로 이어서 시작합니다.")
            self.retry_b.hide()
        self.skip_b.hide()
        self.next_b.setText("로그인 확인 없이 진행")
        self.help_box.show()
        QApplication.alert(self.window())

    def _on_done(self, stopped: bool) -> None:
        self.busy = False
        self._tick.stop()
        if self._run_start:
            self._run_total = time.monotonic() - self._run_start
        self._update_summary()
        stats = self.summary_lb.text()
        self._show_now("중지했습니다" if stopped else "모두 끝났습니다", stats, 0.0)
        if not stopped:
            self.now_bar.setValue(self.now_bar.maximum())
        self.help_box.hide()
        self._sync_buttons()
        self._update_summary()
        self._log(("중지했습니다. " if stopped else "모두 끝났습니다. ") + f"저장 위치: {self.root_folder()}")
        if self.print_after and self.run_files and not stopped:
            from .printing import print_files
            print_files(list(self.run_files), self)

    def _update_summary(self) -> None:
        t = self.result_table
        stats: dict[str, int] = {}
        for r in range(t.rowCount()):
            it = t.item(r, R_STATUS)
            s = it.text() if it is not None else ""
            stats[s] = stats.get(s, 0) + 1
        parts = [f"{k} {stats[k]}" for k in ("완료", "실패", "건너뜀", "기록 필요", "대기") if stats.get(k)]
        if not self.busy and self._run_total:
            parts.append(f"총 {_fmt_secs(self._run_total)}")
        self.summary_lb.setText(" · ".join(parts))

    # ================= 파일 =================
    def _row_files(self, row: int) -> list[str]:
        it = self.result_table.item(row, R_FILES)
        return list(it.data(Qt.ItemDataRole.UserRole) or []) if it is not None else []

    def _open_result_files(self, row: int, _col: int) -> None:
        for f in self._row_files(row):
            QDesktopServices.openUrl(QUrl.fromLocalFile(f))

    def print_selected(self) -> None:
        rows = sorted({i.row() for i in self.result_table.selectedIndexes()})
        paths: list[str] = []
        for r in rows or range(self.result_table.rowCount()):
            paths += self._row_files(r)
        from .printing import print_files
        print_files(paths, self)

    # ================= 기타 =================
    def _log(self, text: str) -> None:
        self.log_lb.setText(text)
        self.ctx.notify.emit(text)

    def _sync_buttons(self) -> None:
        rec = self.recording is not None
        self.start_b.setEnabled(not rec)          # 발급 중에 누르면 체크한 건을 뒤에 추가
        self.stop_b.setEnabled(self.busy)
        self.rec_b.setEnabled(not self.busy and not rec)
        self.del_rec_b.setEnabled(not self.busy and not rec)
        self.edit_rec_b.setEnabled(not self.busy and not rec)
        self.copy_rec_b.setEnabled(not self.busy and not rec)
        self.lock_rec_b.setEnabled(not self.busy and not rec)
        doc = self.current_doc() if hasattr(self, "doc_tree") else None
        self.lock_rec_b.setText("마감 풀기" if doc is not None and self.store.is_locked(doc.key) else "마감")
        self.open_b.setEnabled(not self.busy)
        self.open_b.setText("브라우저 다시 열기" if self.browser_open else "브라우저 열기·로그인")
