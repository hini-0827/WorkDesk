"""거래처 사이드바: 법인(공익법인 포함)/개인 그룹, 회사명 강조 + 아래 줄에 대표자명 · 사업자번호."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QLabel, QStyle, QStyledItemDelegate, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from ...core import constants as C
from ...core import query
from ...core.models import Client
from ...core.validators import format_biz_no
from .. import density, theme
from ..widgets import label

ID_ROLE = Qt.ItemDataRole.UserRole
INFO_ROLE = Qt.ItemDataRole.UserRole + 1
EXPANDED_ROLE = Qt.ItemDataRole.UserRole + 2

PUBLIC_TAG_COLORS = ("#6E6866", "#E7E4E2")
# 원천세 신고유형이 '미설정'인 거래처 배경색 (바로 구분되도록)
WHT_UNSET_BG = "#F9EBE9"
WHT_UNSET_HOVER = "#F0CFCC"
WHT_UNSET_MARK = "#BA8C8A"
STATUS_TAG_COLORS = {
    "폐업": ("#8A8482", "#E7E4E2"),
}


class ClientDelegate(QStyledItemDelegate):
    CHILD_H = 50   # 최소 높이
    HEADER_H = 38

    def sizeHint(self, option, index):
        if not index.parent().isValid():
            return QSize(option.rect.width(), self.HEADER_H)
        # 회사명 한 줄 + (대표자명 · 사업자번호) 한 줄, 글자 크기 설정에 맞춰 높이 계산
        name_h = QFontMetrics(theme.sized(QApplication.font(), 2, bold=True)).height()
        sub_h = QFontMetrics(theme.sized(QApplication.font(), -1)).height()
        return QSize(option.rect.width(), max(self.CHILD_H, 8 + name_h + 2 + sub_h + 10))

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base_pt = 0  # 크기는 theme.sized 로 정수 픽셀 지정
        r: QRect = option.rect
        if not index.parent().isValid():
            self._paint_header(p, r, index, option, base_pt)
        else:
            self._paint_client(p, r, index, option, base_pt)
        p.restore()

    def _paint_header(self, p, r, index, option, base_pt):
        title, count = index.data(INFO_ROLE) or ("", 0)
        expanded = bool(index.data(EXPANDED_ROLE))
        f = theme.sized(QApplication.font(), 0, bold=True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_SUB))
        arrow = "▾" if expanded else "▸"
        text_rect = r.adjusted(16, 0, -16, 0)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"{arrow}  {title}")
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_MUTED))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{count}")

    def _paint_client(self, p, r, index, option, base_pt):
        info = index.data(INFO_ROLE) or {}
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        box = r.adjusted(8, 2, -8, -2)
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.PRIMARY_LIGHT))
            p.drawRoundedRect(box, 10, 10)
            p.setBrush(QColor(theme.PRIMARY))
            p.drawRoundedRect(QRect(box.left(), box.top() + 10, 3, box.height() - 20), 1.5, 1.5)
        elif info.get("wht_unset"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(WHT_UNSET_HOVER if hover else WHT_UNSET_BG))
            p.drawRoundedRect(box, 10, 10)
        elif hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.HOVER))
            p.drawRoundedRect(box, 10, 10)

        # 동일 대표자 묶음 표시선 (제목 없이 붙어 있음을 보여줌)
        cluster = info.get("cluster", "single")
        if cluster != "single":
            top = r.top() + (14 if cluster == "first" else 0)
            bottom = r.bottom() - (14 if cluster == "last" else -1)
            p.setPen(QPen(QColor("#F0CFCC"), 2))
            p.drawLine(r.left() + 14, top, r.left() + 14, bottom)

        x = r.left() + 26
        w = r.width() - 26 - 16
        name_font = theme.sized(QApplication.font(), 2, bold=True)
        sub_font = theme.sized(QApplication.font(), -1)

        status = info.get("status", "")
        tags = []
        if status in STATUS_TAG_COLORS:
            tags.append((status,) + STATUS_TAG_COLORS[status])
        tag_w = 0
        tf = theme.sized(QApplication.font(), -2)
        tfm = QFontMetrics(tf)
        for text, fg, bg in reversed(tags):
            tw = tfm.horizontalAdvance(text) + 12
            tag = QRect(x + w - tag_w - tw, r.top() + 11, tw, tfm.height() + 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(tag, 5, 5)
            p.setFont(tf)
            p.setPen(QColor(fg))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)
            tag_w += tw + 4

        fm = QFontMetrics(name_font)
        p.setFont(name_font)
        p.setPen(QColor(theme.TEXT_MUTED if status == "폐업" else theme.TEXT))
        name = fm.elidedText(info.get("name", ""), Qt.TextElideMode.ElideRight, w - tag_w - 6)
        p.drawText(QRect(x, r.top() + 8, w - tag_w - 6, fm.height()), Qt.AlignmentFlag.AlignLeft, name)

        sfm = QFontMetrics(sub_font)
        p.setFont(sub_font)
        y2 = r.top() + 10 + fm.height()
        # 둘째 줄: 대표자명 · 사업자번호 (사업자번호는 항상 다 보이게, 대표자명이 길면 줄임)
        biz = info.get("biz", "")
        biz_text = f"  ·  {biz}" if biz else ""
        biz_w = sfm.horizontalAdvance(biz_text)
        rep_text = sfm.elidedText(info.get("rep", ""), Qt.TextElideMode.ElideRight, max(w - biz_w, 20))
        rep_w = sfm.horizontalAdvance(rep_text)
        p.setPen(QColor(theme.TEXT_SUB))
        p.drawText(QRect(x, y2, rep_w + 2, sfm.height()), Qt.AlignmentFlag.AlignLeft, rep_text)
        p.setPen(QColor(theme.TEXT_MUTED))
        p.drawText(QRect(x + rep_w, y2, w - rep_w, sfm.height()), Qt.AlignmentFlag.AlignLeft, biz_text)


class ClientSidebar(QFrame):
    client_selected = Signal(int)

    def apply_density(self) -> None:
        self.setFixedWidth(density.pick(292, 250, 224))
        self.legend.setWordWrap(theme.DENSITY > 0)
        self.tree.scheduleDelayedItemsLayout()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ClientSidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(292)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 22, 0, 8)
        lay.setSpacing(8)
        self.title = label("거래처", "cardTitle")
        self.title.setContentsMargins(20, 0, 20, 0)
        self.sub = label("", "muted")
        self.sub.setContentsMargins(20, 0, 20, 4)
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setContentsMargins(20, 0, 20, 4)
        self.legend.setProperty("role", "muted")
        lay.addWidget(self.legend)

        self.tree = QTreeWidget()
        self.tree.setObjectName("ClientTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(False)
        self.tree.setMouseTracking(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setItemDelegate(ClientDelegate(self.tree))
        self.tree.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay.addWidget(self.tree, 1)

        self._collapsed: set[str] = {C.TRANSFER_GROUP}    # 이관 묶음은 처음엔 접어 둠
        self._items: dict[int, QTreeWidgetItem] = {}
        self._updating = False
        self.tree.itemClicked.connect(self._on_click)              # 묶음 제목: 한 번 눌러 접기/펼치기
        self.tree.itemActivated.connect(self._on_activated)        # 거래처: 두 번 누르거나 Enter 로 열기
        self.tree.itemExpanded.connect(lambda it: self._set_expanded_flag(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._set_expanded_flag(it, False))

    # ---------- 데이터 ----------
    def changeEvent(self, e):
        """화면 설정에서 글꼴을 바꾸면 거래처 목록 칸 높이·글꼴을 다시 계산해 그린다."""
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange:
            self.tree.setFont(QApplication.font())
            self.tree.scheduleDelayedItemsLayout()
            self.tree.viewport().update()

    def set_clients(self, clients: list[Client], total: int, selected_id: Optional[int]) -> None:
        self._updating = True
        self.tree.setFont(QApplication.font())
        scroll = self.tree.verticalScrollBar().value()
        self.tree.clear()
        self._items.clear()
        ordered = query.sidebar_order(clients)
        for t, clusters in ordered.items():
            n = sum(len(cl) for cl in clusters)
            if t == C.TRANSFER_GROUP and n == 0:
                continue
            head = QTreeWidgetItem([t])
            head.setData(0, INFO_ROLE, (t, n))
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(head)
            for cl in clusters:
                for i, c in enumerate(cl):
                    if len(cl) == 1:
                        pos = "single"
                    elif i == 0:
                        pos = "first"
                    elif i == len(cl) - 1:
                        pos = "last"
                    else:
                        pos = "mid"
                    it = QTreeWidgetItem([c.name])
                    it.setData(0, ID_ROLE, c.id)
                    it.setData(0, INFO_ROLE, {"name": c.name, "rep": c.rep_name,
                                              "biz": format_biz_no(c.biz_no), "status": c.status,
                                              "public": c.client_type == "공익법인", "cluster": pos,
                                              "wht_unset": c.wht_type == C.DEFAULT_WHT})
                    tip = f"{c.name}\n대표자 {c.rep_name}\n{format_biz_no(c.biz_no)}\n코드 {c.code}"
                    if c.wht_type == C.DEFAULT_WHT:
                        tip += "\n원천세 신고유형: 미설정"
                    it.setToolTip(0, tip)
                    head.addChild(it)
                    self._items[c.id] = it
            expanded = t not in self._collapsed
            head.setExpanded(expanded)
            head.setData(0, EXPANDED_ROLE, expanded)
        shown = len(clients)
        self.sub.setText(f"전체 {total}곳" if shown == total else f"검색·필터 결과 {shown}곳 / 전체 {total}곳")
        unset = sum(1 for c in clients if c.wht_type == C.DEFAULT_WHT)
        self.legend.setText(f'<span style="background:{WHT_UNSET_BG}; color:{WHT_UNSET_MARK}">&nbsp;■&nbsp;</span>'
                            f' 원천세 미설정 {unset}곳')
        self.legend.setVisible(unset > 0)
        self.tree.verticalScrollBar().setValue(scroll)
        self._select(selected_id)
        self._updating = False

    def _select(self, client_id: Optional[int]) -> None:
        it = self._items.get(client_id) if client_id is not None else None
        if it is None:
            self.tree.clearSelection()
            self.tree.setCurrentItem(None)
        else:
            if it.parent() and not it.parent().isExpanded():
                it.parent().setExpanded(True)
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)

    def select_client(self, client_id: Optional[int]) -> None:
        self._updating = True
        self._select(client_id)
        self._updating = False

    # ---------- 이벤트 ----------
    def _set_expanded_flag(self, it: QTreeWidgetItem, expanded: bool) -> None:
        if it.parent() is None:
            it.setData(0, EXPANDED_ROLE, expanded)
            t = it.text(0)
            if expanded:
                self._collapsed.discard(t)
            else:
                self._collapsed.add(t)

    def _on_click(self, it: QTreeWidgetItem, _col: int) -> None:
        if it.parent() is None:
            it.setExpanded(not it.isExpanded())

    def _on_activated(self, it: QTreeWidgetItem, _col: int) -> None:
        if it.parent() is None:
            return
        cid = it.data(0, ID_ROLE)
        if cid is not None and not self._updating:
            self.client_selected.emit(int(cid))  # 화면 쪽에서 이미 열린 거래처면 무시한다

    def _on_current_changed(self, cur: Optional[QTreeWidgetItem], _prev) -> None:
        if self._updating or cur is None or cur.parent() is None:
            return
        cid = cur.data(0, ID_ROLE)
        if cid is not None:
            self.client_selected.emit(int(cid))
