"""거래처 등록·상세정보 수정 화면 (한 페이지: 기본정보 → 원천세 설정 → 메모)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...core import constants as C
from ...core.models import Client
from ...core.repository import DuplicateError
from ...core.validators import (digits, format_biz_no, format_corp_no, format_fee, format_rrn, mask_rrn,
                                parse_fee, validate_client)
from .. import density, icons, theme
from ..widgets import AppContext, BoldSafeButton, Card, ChoiceButtons, hint, label

RRN_AUTO_HIDE_MS = 30_000


def _field_label(text: str, required: bool = False) -> QLabel:
    lb = QLabel(text + (f' <span style="color:{theme.DANGER}">*</span>' if required else ""))
    lb.setProperty("role", "fieldLabel")
    lb.setTextFormat(Qt.TextFormat.RichText)
    lb.setMinimumWidth(96)
    return lb


class ClientForm(QWidget):
    saved = Signal(int)
    back_requested = Signal()

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.client_id: Optional[int] = None
        self._rrn_original = ""
        self._rrn_revealed = True
        self._snapshot = None
        self._build()
        sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Save), self)
        sc.activated.connect(self.save)

    # ================= 화면 구성 =================
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        head = QHBoxLayout()
        self.back_btn = QPushButton(" 목록")
        self.back_btn.setIcon(icons.icon("back"))
        self.back_btn.setProperty("flat", True)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self.back_requested.emit)
        self.title = label("", "pageTitle")
        self.subtitle = label("", "sub")
        self.save_btn = QPushButton("저장")
        self.save_btn.setProperty("primary", True)
        self.save_btn.setIcon(icons.icon("check", theme.ON_PRIMARY))
        self.save_btn.setMinimumWidth(110)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setToolTip("저장 (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        tbox.addWidget(self.title)
        tbox.addWidget(self.subtitle)
        head.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignTop)
        head.addSpacing(6)
        head.addLayout(tbox, 1)
        head.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 8, 16)
        col.setSpacing(16)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        col.addWidget(self._build_basic())
        row = QHBoxLayout()                 # 원천세 설정과 메모는 나란히 (세로로 길어져 스크롤이 생기지 않게)
        row.setSpacing(16)
        row.addWidget(self._build_wht())
        row.addWidget(self._build_memo(), 1)
        col.addLayout(row)
        col.addStretch(1)

    def _build_basic(self) -> Card:
        self._field_labels: list[QLabel] = []
        card = Card()
        self.basic_title = label("기본정보", "sectionTitle")
        card.body.addWidget(self.basic_title)
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(12)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)

        self.code = QLineEdit()
        self.code.setPlaceholderText("예: 1001")
        self.biz_no = QLineEdit()
        self.biz_no.setPlaceholderText("000-00-00000")
        self.biz_no.editingFinished.connect(lambda: self._reformat(self.biz_no, format_biz_no))
        self.name = QLineEdit()
        self.name.setPlaceholderText("회사명(상호)")
        # 구분은 법인/개인, 공익법인은 부가세 구분 옆 체크로 (저장 값은 기존과 같이 '공익법인')
        self.client_type = ChoiceButtons(["법인", "개인"])
        self.client_type.changed.connect(self._update_corp_fields)
        # 일반/간이/면세와 같은 모양의 클릭 버튼 (누르면 켜짐/꺼짐)
        self.public_cb = BoldSafeButton("공익법인")
        self.public_cb.setCheckable(True)
        self.public_cb.setProperty("choice", True)
        self.public_cb.setToolTip("공익법인이면 누르세요 (구분이 ‘법인’일 때 선택 가능)")
        self.public_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        # 개인: 공동사업자 여부 (공익법인 버튼과 같은 모양, 구분이 ‘개인’일 때만 보임)
        self.joint_cb = BoldSafeButton("공동사업자")
        self.joint_cb.setCheckable(True)
        self.joint_cb.setProperty("choice", True)
        self.joint_cb.setToolTip("공동사업자이면 누르세요 (구분이 ‘개인’일 때 선택 가능)")
        self.joint_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.address = QLineEdit()
        self.address.setPlaceholderText("‘주소 검색’으로 찾은 뒤 동·호수 등 나머지 주소를 입력")
        self.zip_code = QLineEdit()
        self.zip_code.setPlaceholderText("우편번호")
        self.zip_code.setMaxLength(7)
        self.zip_code.setFixedWidth(96)
        self.zip_code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.addr_btn = QPushButton(" 주소 검색")
        self.addr_btn.setIcon(icons.icon("search"))
        self.addr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.addr_btn.setToolTip("주소 검색 화면(카카오 우편번호 서비스)을 열어 우편번호와 주소를 입력합니다")
        self.addr_btn.clicked.connect(self._search_address)
        addr_box = QWidget()
        al = QHBoxLayout(addr_box)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(6)
        al.addWidget(self.zip_code)
        al.addWidget(self.address, 1)
        al.addWidget(self.addr_btn)
        self._addr_server = None
        self._addr_proc = None
        self._addr_timer = QTimer(self)
        self._addr_timer.setInterval(150)       # 주소를 누르면 지체 없이 반영
        self._addr_timer.timeout.connect(self._poll_address)
        self.rep_name = QLineEdit()
        self.vat_type = ChoiceButtons(C.VAT_TYPES)
        vat_box = QWidget()
        vl = QHBoxLayout(vat_box)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(6)
        vl.addWidget(self.vat_type)
        vl.addWidget(self.public_cb)
        vl.addWidget(self.joint_cb)
        vl.addStretch(1)
        self.status = ChoiceButtons(C.STATUSES)
        self.status.changed.connect(self._update_fee_field)

        self.rrn = QLineEdit()
        self.rrn.setPlaceholderText("000000-0000000")
        self.rrn.editingFinished.connect(
            lambda: self._reformat(self.rrn, format_rrn) if self._rrn_revealed else None)
        self.rrn_btn = QPushButton("보기")
        self.rrn_btn.setIcon(icons.icon("eye"))
        self.rrn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rrn_btn.setToolTip("암호화되어 저장된 주민번호를 잠시 표시합니다 (30초 후 자동으로 가림)")
        self.rrn_btn.clicked.connect(self._toggle_rrn)
        rrn_box = QWidget()
        rl = QHBoxLayout(rrn_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        lock = QLabel()
        lock.setPixmap(icons.icon("lock", theme.TEXT_MUTED, 16).pixmap(16, 16))
        lock.setToolTip("암호화하여 저장됩니다")
        rl.addWidget(self.rrn, 1)
        rl.addWidget(self.rrn_btn)
        rl.addWidget(lock)
        self._rrn_timer = QTimer(self)
        self._rrn_timer.setSingleShot(True)
        self._rrn_timer.timeout.connect(self._auto_hide_rrn)

        self.corp_reg_no = QLineEdit()
        self.corp_reg_no.setPlaceholderText("000000-0000000")
        self.corp_reg_no.editingFinished.connect(lambda: self._reformat(self.corp_reg_no, format_corp_no))
        self.fiscal_month = QComboBox()
        self.fiscal_month.addItem("선택 안 함", None)
        for m in range(1, 13):
            self.fiscal_month.addItem(f"{m}월", m)

        self.fee = QLineEdit()
        self.fee.setPlaceholderText("예: 150,000")
        self.fee.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fee.setMaxLength(14)
        self.fee.editingFinished.connect(self._reformat_fee)
        fee_box = QWidget()
        fl = QHBoxLayout(fee_box)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(6)
        fl.addWidget(self.fee, 1)
        fl.addWidget(label("원 / 월", "sub"))
        self.fee_hint = label("상태가 ‘기장’일 때 입력합니다.", "muted")
        fl.addWidget(self.fee_hint)

        rows = [
            [("거래처코드", True, self.code), ("사업자번호", True, self.biz_no)],
            [("상호명", True, self.name), ("구분", True, self.client_type)],
            [("주소", False, addr_box)],
            [("대표자명", True, self.rep_name), ("부가세 구분", False, vat_box)],
            [("상태", False, self.status), ("대표자 주민번호", False, rrn_box)],
            [("법인등록번호", False, self.corp_reg_no), ("결산월", False, self.fiscal_month)],
            [("기장료", False, fee_box)],
        ]
        for r, pairs in enumerate(rows):
            if len(pairs) == 1:
                t, req, w = pairs[0]
                lb = _field_label(t, req)
                self._field_labels.append(lb)
                g.addWidget(lb, r, 0)
                g.addWidget(w, r, 1, 1, 3)
            else:
                for i, (t, req, w) in enumerate(pairs):
                    lb = _field_label(t, req)
                    self._field_labels.append(lb)
                    g.addWidget(lb, r, i * 2)
                    g.addWidget(w, r, i * 2 + 1)
        card.body.addLayout(g)
        self.corp_hint = hint("법인등록번호와 결산월은 구분이 ‘법인’일 때 입력할 수 있습니다(공익법인 포함).")
        card.body.addWidget(self.corp_hint)

        self._fields = {
            "code": self.code, "biz_no": self.biz_no, "name": self.name, "client_type": self.client_type,
            "address": self.address, "zip_code": self.zip_code, "rep_name": self.rep_name, "vat_type": self.vat_type,
            "status": self.status, "rrn": self.rrn, "corp_reg_no": self.corp_reg_no,
            "fiscal_month": self.fiscal_month, "bookkeeping_fee": self.fee,
        }
        for key, w in self._fields.items():
            if isinstance(w, QLineEdit):
                w.textEdited.connect(lambda _t, k=key: self._clear_error(k))
            elif isinstance(w, ChoiceButtons):
                w.changed.connect(lambda k=key: self._clear_error(k))
        return card

    def _build_wht(self) -> Card:
        card = Card()
        self.wht_title = label("원천세 설정", "sectionTitle")
        card.body.addWidget(self.wht_title)
        row1 = QHBoxLayout()
        row1.addWidget(_field_label("원천세 신고유형"))
        row1.addWidget(label("하나만 선택", "muted"))
        row1.addStretch(1)
        card.body.addLayout(row1)
        self.wht_type = ChoiceButtons(C.WHT_TYPES)
        card.body.addWidget(self.wht_type)
        card.body.addSpacing(4)
        row2 = QHBoxLayout()
        row2.addWidget(_field_label("소득 종류"))
        row2.addWidget(label("여러 개 선택 가능", "muted"))
        row2.addStretch(1)
        card.body.addLayout(row2)
        self.income_types = ChoiceButtons(C.INCOME_TYPES, multi=True)
        card.body.addWidget(self.income_types)
        card.body.addStretch(1)
        self._fields["wht_type"] = self.wht_type
        self._fields["income_types"] = self.income_types
        return card

    def _build_memo(self) -> Card:
        card = Card()
        card.body.addWidget(label("메모", "sectionTitle"))
        self.memo = QPlainTextEdit()
        self.memo.setPlaceholderText("거래처 관련 메모를 자유롭게 입력하세요.")
        self.memo.setMinimumHeight(110)
        self.memo.setMinimumWidth(180)
        card.body.addWidget(self.memo)
        return card

    def apply_density(self) -> None:
        for w in (self.basic_title, self.subtitle):         # 작은 창: 아래 칸에 다 있는 내용이라 자리를 내줌
            w.setVisible(theme.DENSITY < 2)
        self.wht_title.setVisible(theme.DENSITY < 2)
        self.memo.setMinimumHeight(density.pick(110, 80, 54))
        for lb in self._field_labels:
            lb.setMinimumWidth(density.pick(96, 84, 72))
        self.zip_code.setFixedWidth(density.pick(96, 84, 72))

    # ================= 불러오기 =================
    def load_new(self) -> None:
        self.client_id = None
        self.title.setText("거래처 등록")
        self.subtitle.setText("필수 항목(*)을 입력한 뒤 저장하세요.")
        for w in (self.code, self.biz_no, self.name, self.address, self.zip_code, self.rep_name, self.corp_reg_no, self.fee):
            w.setText("")
        self.client_type.set_value("")
        self.public_cb.setChecked(False)
        self.joint_cb.setChecked(False)
        self.vat_type.set_value(C.DEFAULT_VAT)
        self.status.set_value(C.DEFAULT_STATUS)
        self.fiscal_month.setCurrentIndex(0)
        self.wht_type.set_value(C.DEFAULT_WHT)
        self.income_types.set_values([])
        self.memo.setPlainText("")
        self._set_rrn_state(original="")
        self._clear_all_errors()
        self._update_corp_fields()
        self._update_fee_field()
        self._snapshot = self._state()
        self.code.setFocus()

    def load_client(self, client_id: int) -> bool:
        c = self.ctx.db.get_client(client_id)
        if c is None:
            return False
        self.client_id = c.id
        self.title.setText(c.name)
        self.subtitle.setText(f"{c.client_type} · 대표자 {c.rep_name} · {format_biz_no(c.biz_no)}"
                              f"   |   최종 수정 {c.updated_at[:16]}")
        self.code.setText(c.code)
        self.biz_no.setText(format_biz_no(c.biz_no))
        self.name.setText(c.name)
        self.client_type.set_value("법인" if c.client_type == "공익법인" else c.client_type)
        self.public_cb.setChecked(c.client_type == "공익법인")
        self.joint_cb.setChecked(bool(c.joint) and c.client_type == "개인")
        self.address.setText(c.address)
        self.zip_code.setText(c.zip_code)
        self.rep_name.setText(c.rep_name)
        self.vat_type.set_value(c.vat_type)
        self.status.set_value(c.status)
        self.corp_reg_no.setText(format_corp_no(c.corp_reg_no))
        idx = self.fiscal_month.findData(c.fiscal_month) if c.fiscal_month else 0
        self.fiscal_month.setCurrentIndex(max(idx, 0))
        self.fee.setText(format_fee(c.bookkeeping_fee))
        self.wht_type.set_value(c.wht_type)
        self.income_types.set_values(c.income_types)
        self.memo.setPlainText(c.memo)
        self._set_rrn_state(original=self.ctx.db.get_rrn(c.id) if c.has_rrn else "")
        self._clear_all_errors()
        self._update_corp_fields()
        self._update_fee_field()
        self._snapshot = self._state()
        return True

    # ================= 주소 검색 =================
    def _search_address(self) -> None:
        """주소 검색 화면을 브라우저로 열고, 고른 주소를 받아 우편번호·주소 칸에 넣는다."""
        from ...core.address_search import AddressSearchServer
        self._stop_address_search()
        try:
            self._addr_server = AddressSearchServer().start()
        except OSError as e:
            QMessageBox.warning(self, "주소 검색", f"주소 검색을 시작하지 못했습니다.\n{e}")
            return
        self._addr_left = int(10 * 60 * 1000 / self._addr_timer.interval())   # 최대 10분 대기
        self._addr_timer.start()
        from ..popup_browser import open_popup
        self._addr_proc = open_popup(self._addr_server.url, 520, 640, self)   # 작은 별도 창
        # 6초 안에 검색 화면이 열리지 않으면(창이 안 뜸) 기본 브라우저로 다시 연다
        srv = self._addr_server
        QTimer.singleShot(6000, lambda s=srv: self._addr_fallback(s))
        # 주의: Edge는 창을 띄운 뒤 처음 실행한 프로그램이 바로 끝날 수 있어, 그것으로 '창 닫힘'을 판단하지 않는다.
        # 결과를 받거나(최대 10분), 다시 검색하거나, 다른 화면으로 갈 때까지 기다린다.
        self.addr_btn.setText(" 검색 중…")
        self.addr_btn.setToolTip("브라우저에서 주소를 고르면 자동으로 입력됩니다. 다시 누르면 검색 창을 새로 엽니다.")
        self.ctx.notify.emit("브라우저에서 주소를 검색해 고르면 우편번호와 주소가 자동으로 입력됩니다.")

    def _addr_fallback(self, srv) -> None:
        if srv is not self._addr_server or srv is None or srv.opened:
            return
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(srv.url))

    def _poll_address(self) -> None:
        if self._addr_server is None:
            self._addr_timer.stop()
            return
        res = self._addr_server.poll()
        if res is None:
            self._addr_left -= 1
            if self._addr_left <= 0:
                self._stop_address_search()
            return
        self.apply_address(res)
        proc = getattr(self, "_addr_proc", None)
        self._addr_proc = None
        from ..popup_browser import close_popup
        close_popup(proc)                       # 주소를 누르면 바로 닫음
        self._stop_address_search(close_window=False)

    def apply_address(self, res: dict) -> None:
        self.zip_code.setText(res.get("zonecode", ""))
        self.address.setText(res.get("address") or res.get("roadAddress") or res.get("jibunAddress", ""))
        self._clear_error("zip_code")
        self._clear_error("address")
        self.address.setFocus()
        self.address.end(False)
        self.address.insert(" ")                      # 이어서 동·호수 입력
        self.ctx.notify.emit("주소를 입력했습니다. 동·호수 등 나머지 주소를 이어서 입력하세요.")
        w = self.window()
        if w is not None:
            w.raise_()
            w.activateWindow()

    def _stop_address_search(self, close_window: bool = True) -> None:
        self._addr_timer.stop()
        if close_window and self._addr_server is not None:
            from ..popup_browser import close_popup
            close_popup(self._addr_proc)
            self._addr_proc = None
        if self._addr_server is not None:
            self._addr_server.stop()
            self._addr_server = None
        self.addr_btn.setText(" 주소 검색")

    def hideEvent(self, e):
        # 탭 이동 등으로 화면이 바뀔 때만 검색을 끝냄 (창 최소화는 계속 기다림)
        if not e.spontaneous():
            self._stop_address_search()
        super().hideEvent(e)

    # ================= 주민번호 표시 제어 =================
    def _set_rrn_state(self, original: str) -> None:
        self._rrn_timer.stop()
        self._rrn_original = original
        if original:
            self._rrn_revealed = False
            self.rrn.setText(mask_rrn(original))
            self.rrn.setReadOnly(True)
            self.rrn_btn.setText("보기")
            self.rrn_btn.show()
        else:
            self._rrn_revealed = True
            self.rrn.setText("")
            self.rrn.setReadOnly(False)
            self.rrn_btn.hide()

    def _toggle_rrn(self) -> None:
        if not self._rrn_revealed:
            self._rrn_revealed = True
            self.rrn.setReadOnly(False)
            self.rrn.setText(format_rrn(self._rrn_original))
            self.rrn_btn.setText("가리기")
            self._rrn_timer.start(RRN_AUTO_HIDE_MS)
        else:
            if digits(self.rrn.text()) == self._rrn_original:
                self._mask_rrn()
            else:
                QMessageBox.information(self, "주민번호", "변경한 주민번호는 저장하면 다시 가려집니다.")

    def _auto_hide_rrn(self) -> None:
        if self._rrn_revealed and self._rrn_original and digits(self.rrn.text()) == self._rrn_original \
                and not self.rrn.hasFocus():
            self._mask_rrn()

    def _mask_rrn(self) -> None:
        self._rrn_timer.stop()
        self._rrn_revealed = False
        self.rrn.setText(mask_rrn(self._rrn_original))
        self.rrn.setReadOnly(True)
        self.rrn_btn.setText("보기")

    def _rrn_value(self) -> Optional[str]:
        """None: 기존 값 유지 / "": 삭제 또는 없음 / 그 외: 새 값."""
        if not self._rrn_revealed:
            return None
        d = digits(self.rrn.text())
        if self._rrn_original and d == self._rrn_original:
            return None
        return d if (d or self._rrn_original) else ""

    # ================= 상태 =================
    def _update_fee_field(self) -> None:
        on = self.status.value() == C.BOOKKEEPING_STATUS
        self.fee.setEnabled(on)
        self.fee_hint.setVisible(not on)

    def _reformat_fee(self) -> None:
        v, err = parse_fee(self.fee.text())
        if not err and v is not None:
            self.fee.setText(format_fee(v))

    def _fee_value(self):
        """정수(원) 또는 None. 숫자가 아니면 문자열 그대로 돌려 검사에서 오류가 나게 한다."""
        if self.status.value() != C.BOOKKEEPING_STATUS:
            return None
        v, err = parse_fee(self.fee.text())
        return self.fee.text() if err else v

    def _update_corp_fields(self) -> None:
        is_corp = self.client_type.value() in C.CORP_TYPES
        self.public_cb.setEnabled(self.client_type.value() == "법인")
        if self.client_type.value() != "법인" and self.public_cb.isChecked():
            self.public_cb.setChecked(False)
        t = self.client_type.value()
        self.joint_cb.setEnabled(t == "개인")
        if t != "개인" and self.joint_cb.isChecked():
            self.joint_cb.setChecked(False)
        self.public_cb.setVisible(t != "개인")       # 법인이면 공익법인, 개인이면 공동사업자만 보임
        self.joint_cb.setVisible(t != "법인")
        self.corp_reg_no.setEnabled(is_corp)
        self.fiscal_month.setEnabled(is_corp)
        self.corp_hint.setVisible(not is_corp and theme.DENSITY < 2)
        if is_corp and self.fiscal_month.currentIndex() == 0 and self.client_id is None:
            self.fiscal_month.setCurrentIndex(C.DEFAULT_FISCAL_MONTH)

    def _client_type(self) -> str:
        t = self.client_type.value()
        return "공익법인" if t == "법인" and self.public_cb.isChecked() else t

    def _collect(self) -> Client:
        is_corp = self.client_type.value() in C.CORP_TYPES
        return Client(
            id=self.client_id, code=self.code.text(), biz_no=self.biz_no.text(), name=self.name.text(),
            client_type=self._client_type(), address=self.address.text(), zip_code=self.zip_code.text(),
            rep_name=self.rep_name.text(), vat_type=self.vat_type.value(), status=self.status.value(),
            rrn=self._rrn_value(), corp_reg_no=self.corp_reg_no.text() if is_corp else "",
            fiscal_month=self.fiscal_month.currentData() if is_corp else None,
            bookkeeping_fee=self._fee_value(),
            wht_type=self.wht_type.value(), income_types=self.income_types.values(),
            memo=self.memo.toPlainText(),
            joint=self.client_type.value() == "개인" and self.joint_cb.isChecked(),
        )

    def _state(self):
        c = self._collect()
        return (c.code.strip(), digits(c.biz_no), c.name.strip(), c.client_type, c.address.strip(),
                digits(c.zip_code),
                c.rep_name.strip(), c.vat_type, c.status, c.rrn, digits(c.corp_reg_no), c.fiscal_month,
                str(c.bookkeeping_fee),
                c.wht_type, tuple(c.income_types), c.memo, c.joint)

    def is_dirty(self) -> bool:
        return self._snapshot is not None and self._state() != self._snapshot

    # ================= 오류 표시 =================
    def _target(self, key: str):
        return self._fields.get(key)

    def _clear_error(self, key: str) -> None:
        w = self._target(key)
        if w is not None and w.property("error"):
            theme.set_prop(w, "error", False)

    def _clear_all_errors(self) -> None:
        for k in self._fields:
            self._clear_error(k)

    def _show_errors(self, errors: list[tuple[str, str]]) -> None:
        first = None
        for key, _msg in errors:
            w = self._target(key)
            if w is not None:
                theme.set_prop(w, "error", True)
                first = first or w
        if first is not None:
            first.setFocus()
        QMessageBox.warning(self, "입력 내용을 확인하세요",
                            "\n".join(f"• {m}" for _k, m in errors))

    @staticmethod
    def _reformat(w: QLineEdit, fn) -> None:
        if not w.isReadOnly():
            w.setText(fn(w.text()))

    # ================= 저장 =================
    def save(self) -> bool:
        if not self.isVisible():
            return False
        c = self._collect()
        errors = validate_client(c)
        keys = {k for k, _ in errors}
        db = self.ctx.db
        if "biz_no" not in keys and db.biz_no_exists(c.biz_no, exclude_id=c.id):
            errors.append(("biz_no", "이미 등록된 사업자번호입니다."))
        if "code" not in keys and db.code_exists(c.code, exclude_id=c.id):
            errors.append(("code", "이미 사용 중인 거래처코드입니다."))
        if errors:
            self._show_errors(errors)
            return False
        try:
            if c.id is None:
                new_id = db.add_client(c)
            else:
                db.update_client(c)
                new_id = c.id
        except DuplicateError as e:
            self._show_errors([(e.field, str(e))])
            return False
        self.load_client(new_id)
        self.saved.emit(new_id)
        return True
