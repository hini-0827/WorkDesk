"""메모 탭: 왼쪽 거래처 목록에서 거래처를 고르고, 오른쪽에 그 거래처 메모를 카드로 보여준다.

- 순서: 고정 메모(최대 3개, 맨 위) → 중요(별표) → 일반, 각 묶음은 날짜 최신순
- 오른쪽 위: 이 거래처 메모 검색 · 상세 검색(모든 거래처) · + (메모 추가)
"""
from __future__ import annotations

import html
import re
from datetime import date
from typing import Optional

from PySide6.QtCore import QDate, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ...core import memos as M
from ...core.models import Client, ClientMemo
from ...core.validators import format_biz_no
from .. import density, icons, theme
from ..clients.sidebar import ClientSidebar
from ..widgets import AppContext, BasePage, from_qdate, label, parse_iso, to_qdate

STAR_COLOR = theme.PRIMARY            # 중요 별 색 (팔레트의 장미색)
SECTION_TITLES = {"고정": "고정 메모", "중요": "중요", "메모": "메모"}
SECTION_ICONS = {"고정": ("pin-fill", theme.PRIMARY), "중요": ("star-fill", theme.PRIMARY), "메모": ("note", theme.TEXT_SUB)}


def highlight(text: str, keyword: str) -> str:
    """메모 내용을 HTML 로 (줄바꿈 유지), 검색어는 연한 분홍으로 표시."""
    out = html.escape(text)
    for w in sorted({w for w in keyword.split() if w}, key=len, reverse=True):
        out = re.sub(re.escape(html.escape(w)), lambda mt: f'<span style="background:{theme.PRIMARY_FILL};">'
                     f'{mt.group(0)}</span>', out, flags=re.IGNORECASE)
    return out.replace("\n", "<br>")


def _tool(icon_name: str, tip: str, color: str = theme.TEXT_SUB) -> QToolButton:
    b = QToolButton()
    b.setIcon(icons.icon(icon_name, color, 16))
    b.setToolTip(tip)
    b.setAutoRaise(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFixedSize(30, 30)
    b.setProperty("iconOnly", True)
    return b


def _toggle(text: str, off_icon: str, on_icon: str, on: bool, tip: str) -> QPushButton:
    """켜고 끄는 버튼 (켜지면 채운 아이콘)."""
    b = QPushButton(text)
    b.setCheckable(True)
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setProperty("segment", True)

    def paint(state: bool) -> None:
        b.setIcon(icons.icon(on_icon if state else off_icon, theme.PRIMARY if state else theme.TEXT_MUTED, 16))
    b.toggled.connect(paint)
    b.setChecked(on)
    paint(on)
    return b


class MemoCard(QFrame):
    """메모 한 건: 날짜 · 고정/중요 단추 · 수정/삭제, 아래에 내용."""
    edit_requested = Signal(object)
    delete_requested = Signal(object)
    pin_toggled = Signal(object)
    star_toggled = Signal(object)

    def __init__(self, memo: ClientMemo, keyword: str = "", parent=None):
        super().__init__(parent)
        self.memo = memo
        self.setObjectName("MemoCard")
        self.setProperty("pinned", memo.pinned)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 12, 12, 14)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(4)
        d = parse_iso(memo.memo_date)
        wd = "월화수목금토일"[d.weekday()] if d else ""
        self.date_lb = QLabel(f"{memo.memo_date} ({wd})" if d else memo.memo_date)
        self.date_lb.setStyleSheet(f"font-weight: 700; color: {theme.TEXT};")
        top.addWidget(self.date_lb)
        if memo.pinned:
            badge = QLabel("고정")
            badge.setObjectName("MemoBadge")
            top.addWidget(badge)
        top.addStretch(1)
        self.star_btn = _tool("star-fill" if memo.important else "star",
                              "중요 해제" if memo.important else "중요로 표시",
                              STAR_COLOR if memo.important else theme.TEXT_MUTED)
        self.star_btn.clicked.connect(lambda: self.star_toggled.emit(self.memo))
        self.pin_btn = _tool("pin-fill" if memo.pinned else "pin",
                             "고정 해제" if memo.pinned else f"맨 위에 고정 (거래처마다 {M.MAX_PINNED}개까지)",
                             theme.PRIMARY if memo.pinned else theme.TEXT_MUTED)
        self.pin_btn.clicked.connect(lambda: self.pin_toggled.emit(self.memo))
        edit_b = _tool("edit", "수정")
        edit_b.clicked.connect(lambda: self.edit_requested.emit(self.memo))
        del_b = _tool("trash", "삭제", theme.DANGER)
        del_b.clicked.connect(lambda: self.delete_requested.emit(self.memo))
        for b in (self.star_btn, self.pin_btn, edit_b, del_b):
            top.addWidget(b)
        lay.addLayout(top)
        self.body = QLabel(highlight(memo.content, keyword))
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setStyleSheet(f"color: {theme.TEXT};")
        lay.addWidget(self.body)

    def mouseDoubleClickEvent(self, e):
        self.edit_requested.emit(self.memo)
        super().mouseDoubleClickEvent(e)


class MemoPage(BasePage):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(ctx, parent)
        self.client: Optional[Client] = None
        self.memos: list[ClientMemo] = []
        self.cards: list[MemoCard] = []
        self._flash_id: Optional[int] = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = ClientSidebar()
        self.sidebar.client_selected.connect(self.open_client)
        root.addWidget(self.sidebar)

        main = QWidget()
        mlay = QVBoxLayout(main)
        mlay.setContentsMargins(28, 22, 28, 18)
        mlay.setSpacing(14)
        root.addWidget(main, 1)

        # ---- 상단: 제목 · 검색 · 상세 검색 · + ----
        bar = QHBoxLayout()
        bar.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = label("메모", "pageTitle")
        self.sub = label("왼쪽에서 거래처를 고르세요.", "sub")
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        self.sub.setWordWrap(True)
        bar.addLayout(titles, 3)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBox")
        self.search.setPlaceholderText("이 거래처 메모에서 검색  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMinimumHeight(38)
        self.search.setMinimumWidth(130)
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(lambda _t: self._fill())
        bar.addWidget(self.search, 2, Qt.AlignmentFlag.AlignBottom)
        self.adv_btn = QToolButton()
        self.adv_btn.setText(" 상세 검색")
        self.adv_btn.setIcon(icons.icon("search-plus", theme.TEXT_SUB))
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.adv_btn.setMinimumHeight(38)
        self.adv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adv_btn.setToolTip("모든 거래처의 메모를 거래처·내용·기간으로 검색")
        self.adv_btn.clicked.connect(self.open_advanced_search)
        bar.addWidget(self.adv_btn, 0, Qt.AlignmentFlag.AlignBottom)
        self.add_btn = QPushButton(" 메모 추가")
        self.add_btn.setIcon(icons.icon("note-plus", theme.ON_PRIMARY, 18))
        self.add_btn.setIconSize(QSize(18, 18))
        self.add_btn.setProperty("primary", True)
        self.add_btn.setMinimumHeight(38)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setToolTip("메모 추가 (Ctrl+N)")
        self.add_btn.clicked.connect(lambda: self.add_memo())
        bar.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignBottom)
        mlay.addLayout(bar)

        # ---- 메모 카드 목록 ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setObjectName("MemoScroll")
        self.list_w = QWidget()
        self.list_w.setObjectName("MemoList")
        self.list_lay = QVBoxLayout(self.list_w)
        self.list_lay.setContentsMargins(0, 0, 8, 8)
        self.list_lay.setSpacing(10)
        self.list_lay.addStretch(1)
        self.scroll.setWidget(self.list_w)
        mlay.addWidget(self.scroll, 1)
        self.empty = label("", "empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        mlay.addWidget(self.empty, 1)

        sc_find = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        sc_find.activated.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        sc_new = QShortcut(QKeySequence(QKeySequence.StandardKey.New), self)
        sc_new.activated.connect(lambda: self.add_memo())

        ctx.clients_changed.connect(self.reload_clients)
        self.reload_clients()

    def apply_density(self) -> None:
        self.sidebar.apply_density()
        for w in (self.search, self.adv_btn, self.add_btn):
            w.setMinimumHeight(density.pick(38, 34, 30))

    # ================= 데이터 =================
    def on_activated(self) -> None:
        self.reload_clients()

    def reload_clients(self) -> None:
        clients = self.ctx.db.list_clients()
        if self.client is not None:
            self.client = next((c for c in clients if c.id == self.client.id), None)
        self.sidebar.set_clients(clients, len(clients), self.client.id if self.client else None)
        self.refresh()

    def open_client(self, client_id: int) -> None:
        if self.client is not None and self.client.id == client_id:
            return
        self.client = next((c for c in self.ctx.db.list_clients() if c.id == client_id), None)
        self.search.clear()
        self.sidebar.select_client(client_id)
        self.refresh()
        self.scroll.verticalScrollBar().setValue(0)

    def refresh(self) -> None:
        c = self.client
        has = c is not None
        self.search.setEnabled(has)
        self.add_btn.setEnabled(has)
        if not has:
            self.title.setText("메모")
            self._sub_base = "왼쪽 거래처 목록에서 거래처를 고르면 그 거래처의 메모가 보입니다."
            self.memos = []
        else:
            self.memos = M.sort_memos(self.ctx.db.list_memos(c.id))
            self.title.setText(c.name)
            parts = [p for p in (c.rep_name and f"대표자 {c.rep_name}", format_biz_no(c.biz_no) if c.biz_no else "")
                     if p]
            parts.append(f"메모 {len(self.memos)}건")
            self._sub_base = " · ".join(parts)
        self._fill()

    def visible_memos(self) -> list[ClientMemo]:
        q = self.search.text().strip()
        return [m for m in self.memos if not q or M.matches(m, q)]

    def _fill(self) -> None:
        while self.list_lay.count() > 1:            # 마지막 stretch 는 남김
            w = self.list_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.cards = []
        rows = self.visible_memos()
        q = self.search.text().strip()
        last = None
        for m in rows:
            sec = M.section(m)
            if sec != last:
                n = sum(1 for x in rows if M.section(x) == sec)
                head = QWidget()
                hl = QHBoxLayout(head)
                hl.setContentsMargins(4, 6 if last else 0, 0, 0)
                hl.setSpacing(6)
                ic = QLabel()
                name, color = SECTION_ICONS[sec]
                ic.setPixmap(icons.icon(name, color, 15).pixmap(15, 15))
                hl.addWidget(ic)
                tl = label(f"{SECTION_TITLES[sec]}  {n}", "muted")
                tl.setObjectName("MemoSection")
                hl.addWidget(tl)
                hl.addStretch(1)
                self.list_lay.insertWidget(self.list_lay.count() - 1, head)
                last = sec
            card = MemoCard(m, q)
            card.edit_requested.connect(self.edit_memo)
            card.delete_requested.connect(self.delete_memo)
            card.pin_toggled.connect(self.toggle_pin)
            card.star_toggled.connect(self.toggle_star)
            if m.id == self._flash_id:
                card.setProperty("flash", True)
            self.list_lay.insertWidget(self.list_lay.count() - 1, card)
            self.cards.append(card)
        if self.client is None:
            self.empty.setText("왼쪽 거래처 목록에서 거래처를 고르세요.")
        elif not self.memos:
            self.empty.setText("아직 메모가 없습니다.\n오른쪽 위 + 버튼으로 메모를 추가하세요.")
        elif not rows:
            self.empty.setText(f"‘{q}’이(가) 들어간 메모가 없습니다.\n다른 거래처까지 찾으려면 ‘상세 검색’을 쓰세요.")
        self.empty.setVisible(not rows)
        self.scroll.setVisible(bool(rows))
        base = getattr(self, "_sub_base", "")
        self.sub.setText(base + (f"  ·  검색 결과 {len(rows)}건" if self.client is not None and q else ""))

    # ================= 동작 =================
    def new_memo_dialog(self) -> Optional["MemoDialog"]:
        if self.client is None:
            return None
        return MemoDialog(ClientMemo(client_id=self.client.id, memo_date=date.today().isoformat()),
                          self.client.name, self)

    def add_memo(self) -> None:
        dlg = self.new_memo_dialog()
        if dlg is not None and dlg.exec():
            self.save_from_dialog(dlg)

    def edit_memo(self, memo: ClientMemo) -> None:
        dlg = MemoDialog(memo, self.client.name if self.client else "", self)
        if dlg.exec():
            self.save_from_dialog(dlg)

    def save_from_dialog(self, dlg: "MemoDialog") -> None:
        if dlg.deleted:
            self.ctx.db.delete_memo(dlg.memo.id)
            self.ctx.notify.emit("메모를 삭제했습니다.")
        else:
            new = dlg.memo.id is None
            try:
                self.ctx.db.save_memo(dlg.memo)
            except M.PinLimitError as e:
                QMessageBox.information(self, "메모", f"{e}\n다른 고정 메모의 고정을 먼저 풀어 주세요.\n"
                                                    "(이 메모는 고정하지 않고 저장합니다)")
                dlg.memo.pinned = False
                self.ctx.db.save_memo(dlg.memo)
            self._flash_id = dlg.memo.id
            self.ctx.notify.emit("메모를 추가했습니다." if new else "메모를 저장했습니다.")
        self.refresh()

    def delete_memo(self, memo: ClientMemo, confirm: bool = True) -> None:
        if confirm and QMessageBox.question(self, "메모 삭제", "이 메모를 삭제할까요?\n삭제하면 되돌릴 수 없습니다."
                                            ) != QMessageBox.StandardButton.Yes:
            return
        self.ctx.db.delete_memo(memo.id)
        self.ctx.notify.emit("메모를 삭제했습니다.")
        self.refresh()

    def toggle_pin(self, memo: ClientMemo) -> None:
        memo.pinned = not memo.pinned
        try:
            self.ctx.db.save_memo(memo)
        except M.PinLimitError as e:
            memo.pinned = False
            QMessageBox.information(self, "메모", f"{e}\n다른 고정 메모의 고정을 먼저 풀어 주세요.")
            return
        self.refresh()

    def toggle_star(self, memo: ClientMemo) -> None:
        memo.important = not memo.important
        self.ctx.db.save_memo(memo)
        self.refresh()

    def open_advanced_search(self) -> "AdvancedSearchDialog":
        dlg = AdvancedSearchDialog(self.ctx.db, self.client, self)
        dlg.open_memo.connect(self.jump_to)
        dlg.show()
        return dlg

    def jump_to(self, client_id: int, memo_id: int) -> None:
        """상세 검색 결과에서: 그 거래처를 열고 해당 메모로 스크롤."""
        self.client = None
        self.open_client(client_id)
        self._flash_id = memo_id
        self._fill()
        card = next((c for c in self.cards if c.memo.id == memo_id), None)
        if card is not None:
            self.scroll.ensureWidgetVisible(card, 0, 40)


class MemoDialog(QDialog):
    """메모 추가·수정: 날짜 · 중요 · 맨 위 고정 · 내용."""

    def __init__(self, memo: ClientMemo, client_name: str, parent=None):
        super().__init__(parent)
        self.memo = ClientMemo(**{k: getattr(memo, k) for k in ClientMemo.__dataclass_fields__})
        self.deleted = False
        new = memo.id is None
        self.setWindowTitle("메모 " + ("추가" if new else "수정"))
        self.setMinimumSize(520, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addWidget(label("메모 " + ("추가" if new else "수정"), "cardTitle"))
        lay.addWidget(label(client_name, "sub"))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("날짜", "muted"))
        self.date = QDateEdit(to_qdate(parse_iso(memo.memo_date) or date.today()))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("yyyy-MM-dd (ddd)")
        row.addWidget(self.date)
        row.addSpacing(12)
        self.important = _toggle(" 중요", "star", "star-fill", memo.important, "중요 메모로 표시 (별표)")
        self.pinned = _toggle(" 맨 위 고정", "pin", "pin-fill", memo.pinned,
                              f"맨 위에 고정합니다. 거래처마다 {M.MAX_PINNED}개까지 고정할 수 있습니다.")
        row.addWidget(self.important)
        row.addWidget(self.pinned)
        row.addStretch(1)
        lay.addLayout(row)
        self.content = QPlainTextEdit(memo.content)
        self.content.setPlaceholderText("메모 내용을 적으세요.")
        lay.addWidget(self.content, 1)
        btns = QHBoxLayout()
        dele = QPushButton(" 삭제")
        dele.setIcon(icons.icon("trash", theme.DANGER))
        dele.setProperty("danger", True)
        dele.setVisible(not new)
        dele.clicked.connect(self._delete)
        cancel = QPushButton(" 취소")
        cancel.setIcon(icons.icon("x", theme.TEXT_SUB))
        cancel.clicked.connect(self.reject)
        save = QPushButton(" 추가" if new else " 저장")
        save.setIcon(icons.icon("check", theme.ON_PRIMARY))
        save.setProperty("primary", True)
        save.clicked.connect(self._save)
        btns.addWidget(dele)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._save)
        self.content.setFocus()

    def _save(self) -> None:
        text = self.content.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "메모", "메모 내용을 적으세요.")
            self.content.setFocus()
            return
        m = self.memo
        m.content = text
        m.memo_date = from_qdate(self.date.date()).isoformat()
        m.important = self.important.isChecked()
        m.pinned = self.pinned.isChecked()
        self.accept()

    def _delete(self) -> None:
        if QMessageBox.question(self, "메모 삭제", "이 메모를 삭제할까요?") == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.accept()


class AdvancedSearchDialog(QDialog):
    """상세 검색: 거래처(전체 또는 하나) · 거래처 이름 일부 · 내용 · 기간 · 중요만 → 결과 더블클릭으로 이동."""
    open_memo = Signal(int, int)       # client_id, memo_id

    def __init__(self, db, current: Optional[Client] = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.hits: list[M.SearchHit] = []
        self.setWindowTitle("메모 상세 검색")
        self.setMinimumSize(760, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label("메모 상세 검색", "cardTitle"))
        lay.addWidget(label("모든 거래처의 메모에서 찾습니다. 결과를 더블클릭하면 그 거래처의 메모로 이동합니다.", "muted"))

        grid = QVBoxLayout()
        grid.setSpacing(8)
        r1 = QHBoxLayout()
        r1.addWidget(self._cap("거래처"))
        self.client_cb = QComboBox()
        self.client_cb.addItem("전체 거래처", None)
        self.clients = sorted(db.list_clients(), key=lambda c: "".join(c.name.split()).casefold())
        for c in self.clients:
            self.client_cb.addItem(f"{c.name}  ({c.rep_name})" if c.rep_name else c.name, c.id)
        self.client_cb.setEditable(True)
        self.client_cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.client_cb.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.client_cb.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.client_cb.setMinimumWidth(260)
        r1.addWidget(self.client_cb, 1)
        r1.addSpacing(12)
        r1.addWidget(self._cap("내용"))
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("찾을 내용 (여러 단어는 모두 들어간 메모)")
        self.keyword.setClearButtonEnabled(True)
        self.keyword.returnPressed.connect(self.run)
        r1.addWidget(self.keyword, 2)
        grid.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(self._cap("기간"))
        self.use_period = QCheckBox("기간 지정")
        r2.addWidget(self.use_period)
        today = QDate.currentDate()
        self.d_from = QDateEdit(today.addMonths(-3))
        self.d_to = QDateEdit(today)
        for de in (self.d_from, self.d_to):
            de.setCalendarPopup(True)
            de.setDisplayFormat("yyyy-MM-dd")
            de.setEnabled(False)
        self.use_period.toggled.connect(lambda on: (self.d_from.setEnabled(on), self.d_to.setEnabled(on)))
        r2.addWidget(self.d_from)
        r2.addWidget(label("~", "muted"))
        r2.addWidget(self.d_to)
        r2.addSpacing(12)
        self.important_only = QCheckBox("중요·고정 메모만")
        r2.addWidget(self.important_only)
        r2.addStretch(1)
        reset = QPushButton(" 초기화")
        reset.setIcon(icons.icon("x", theme.TEXT_SUB))
        reset.clicked.connect(self.reset)
        go = QPushButton(" 검색")
        go.setIcon(icons.icon("search", theme.ON_PRIMARY))
        go.setProperty("primary", True)
        go.setDefault(True)
        go.clicked.connect(self.run)
        r2.addWidget(reset)
        r2.addWidget(go)
        grid.addLayout(r2)
        lay.addLayout(grid)

        self.count = label("", "count")
        lay.addWidget(self.count)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["날짜", "거래처", "", "내용"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 170)
        self.table.cellDoubleClicked.connect(self._open_row)
        lay.addWidget(self.table, 1)
        close = QPushButton("닫기")
        close.clicked.connect(self.close)
        bot = QHBoxLayout()
        bot.addWidget(label("결과를 더블클릭하면 해당 거래처 메모로 이동합니다.", "muted"))
        bot.addStretch(1)
        bot.addWidget(close)
        lay.addLayout(bot)
        self.keyword.setFocus()           # 기본은 전체 거래처 (거래처를 고르면 그 거래처만)

    @staticmethod
    def _cap(text: str) -> QLabel:
        lb = label(text, "muted")
        lb.setMinimumWidth(40)
        return lb

    def reset(self) -> None:
        self.client_cb.setCurrentIndex(0)
        self.keyword.clear()
        self.use_period.setChecked(False)
        self.important_only.setChecked(False)
        self.table.setRowCount(0)
        self.count.setText("")

    def query(self) -> M.SearchQuery:
        q = M.SearchQuery(keyword=self.keyword.text().strip(), important_only=self.important_only.isChecked())
        cid = self.client_cb.currentData()
        text = self.client_cb.currentText().strip()
        if cid is not None and text == self.client_cb.itemText(self.client_cb.currentIndex()):
            q.client_id = int(cid)
        elif text and text != "전체 거래처":
            q.client_name = text.split("  (")[0]          # 목록에 없는 글자 → 거래처 이름 일부로 찾기
        if self.use_period.isChecked():
            q.date_from = from_qdate(self.d_from.date()).isoformat()
            q.date_to = from_qdate(self.d_to.date()).isoformat()
        return q

    def run(self) -> list[M.SearchHit]:
        q = self.query()
        self.hits = M.search(self.db, q)
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(self.hits))
        for i, h in enumerate(self.hits):
            m = h.memo
            t.setItem(i, 0, QTableWidgetItem(m.memo_date))
            name = QTableWidgetItem(h.client.name)
            name.setToolTip(f"{h.client.name}\n대표자 {h.client.rep_name}")
            f = name.font()
            f.setBold(True)
            name.setFont(f)
            t.setItem(i, 1, name)
            mark = QTableWidgetItem("고정" if m.pinned else ("★" if m.important else ""))
            mark.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            t.setItem(i, 2, mark)
            body = QTableWidgetItem(M.preview(m.content, 90))
            body.setToolTip(m.content)
            t.setItem(i, 3, body)
        t.verticalHeader().setDefaultSectionSize(max(34, t.fontMetrics().height() + 16))
        self.count.setText(f"검색 결과 {len(self.hits)}건" if not q.empty else f"전체 메모 {len(self.hits)}건")
        return self.hits

    def _open_row(self, row: int, _col: int = 0) -> None:
        if 0 <= row < len(self.hits):
            h = self.hits[row]
            self.open_memo.emit(h.client.id, h.memo.id)
