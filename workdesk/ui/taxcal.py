"""세무일정 불러오기: 일정 관리 탭의 창 + 프로그램을 켤 때 자동으로 (올해 · 12월이면 내년도)."""
from __future__ import annotations

import os
import threading
from datetime import date

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout)

from ..core import taxcal as T
from .widgets import AppContext, label


class _Loader(QObject):
    """작업자 스레드에서 국세청 일정을 읽고, 화면 스레드로 결과를 넘김."""
    progress = Signal(int)
    done = Signal(int, object, str)

    def start(self, year: int, use_web: bool = True) -> None:
        def work():
            items, src = T.load_year(year, use_web, progress=lambda m: self.progress.emit(m))
            self.done.emit(year, items, src)
        threading.Thread(target=work, name="taxcal", daemon=True).start()


def _web_allowed() -> bool:
    return not os.environ.get("WORKDESK_NO_UPDATE_CHECK")     # 점검(테스트) 중에는 인터넷 안 씀


class TaxCalDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("세무일정 불러오기")
        self.resize(460, 420)
        db = ctx.db
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)
        root.addWidget(label("세무일정 불러오기", "cardTitle"))
        root.addWidget(label("국세청 세무일정을 읽어 와 캘린더에 '신고기한'으로 등록합니다. 기한이 휴일이면 미뤄진 날짜로 "
                             "들어갑니다. 국세청에 연결할 수 없으면 법정 기한 규칙으로 만듭니다. 이미 있는 일정은 다시 넣지 "
                             "않습니다.", "muted"))
        row = QHBoxLayout()
        row.addWidget(label("연도", "fieldLabel"))
        self.year = QSpinBox()
        self.year.setRange(2020, 2100)
        self.year.setValue(date.today().year + (1 if date.today().month == 12 else 0))
        self.year.setSuffix("년")
        row.addWidget(self.year)
        row.addStretch(1)
        root.addLayout(row)
        root.addWidget(label("넣을 종류", "fieldLabel"))
        grid = QGridLayout()
        chosen = set(T.saved_categories(db))
        self.checks: dict[str, QCheckBox] = {}
        for i, (name, _k, _on) in enumerate(T.CATEGORIES):
            cb = QCheckBox(name)
            cb.setChecked(name in chosen)
            grid.addWidget(cb, i // 2, i % 2)
            self.checks[name] = cb
        root.addLayout(grid)
        self.auto = QCheckBox("프로그램을 켤 때 새해 세무일정을 자동으로 불러오기 (12월에는 내년도까지)")
        self.auto.setChecked(db.get_setting(T.SETTING_AUTO, "1") == "1")
        root.addWidget(self.auto)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        root.addStretch(1)
        bar = QHBoxLayout()
        self.remove_b = QPushButton("이 해 자동 등록 지우기")
        self.remove_b.setToolTip("이 창으로 넣은 그 해 세무일정만 지웁니다 (직접 넣은 일정은 그대로).")
        self.remove_b.clicked.connect(self.remove_year)
        bar.addWidget(self.remove_b)
        bar.addStretch(1)
        self.go_b = QPushButton("불러오기")
        self.go_b.setProperty("primary", True)
        self.go_b.clicked.connect(self.run)
        close_b = QPushButton("닫기")
        close_b.clicked.connect(self.accept)
        bar.addWidget(self.go_b)
        bar.addWidget(close_b)
        root.addLayout(bar)
        self.loader = _Loader(self)
        self.loader.progress.connect(lambda m: self.status.setText(f"국세청 세무일정 읽는 중… {m}/12월"))
        self.loader.done.connect(self._done)

    def categories(self) -> list[str]:
        return [n for n, cb in self.checks.items() if cb.isChecked()]

    def _save_settings(self) -> None:
        self.ctx.db.set_setting(T.SETTING_CATS, ",".join(self.categories()))
        self.ctx.db.set_setting(T.SETTING_AUTO, "1" if self.auto.isChecked() else "0")

    def run(self) -> None:
        if not self.categories():
            QMessageBox.information(self, "세무일정", "넣을 종류를 하나 이상 체크해 주세요.")
            return
        self._save_settings()
        self.go_b.setEnabled(False)
        self.status.setText("국세청 세무일정 읽는 중…")
        self.loader.start(self.year.value(), _web_allowed())

    def _done(self, year: int, items: list, source: str) -> None:
        n = T.add_to_calendar(self.ctx.db, items, self.categories())
        T.mark_imported(self.ctx.db, year)
        self.go_b.setEnabled(True)
        self.status.setText(f"{year}년 세무일정 {n}건을 캘린더에 넣었습니다 (출처: {source})."
                            + (" 이미 있는 일정은 건너뛰었습니다." if n < len(items) else ""))
        self.ctx.schedule_changed.emit()
        self.ctx.notify.emit(f"{year}년 세무일정 {n}건 등록")

    def remove_year(self) -> None:
        y = self.year.value()
        r = QMessageBox.question(self, "세무일정", f"이 창으로 넣은 {y}년 세무일정을 모두 지울까요?\n직접 넣은 일정은 그대로입니다.")
        if r != QMessageBox.StandardButton.Yes:
            return
        n = T.remove_year(self.ctx.db, y)
        self.status.setText(f"{y}년 세무일정 {n}건을 지웠습니다.")
        self.ctx.schedule_changed.emit()

    def accept(self) -> None:
        self._save_settings()
        super().accept()


class AutoTaxCal(QObject):
    """프로그램을 켤 때: 올해(12월이면 내년도) 세무일정을 아직 안 넣었으면 조용히 넣는다."""

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.loader = _Loader(self)
        self.loader.done.connect(self._done)
        self.queue: list[int] = []

    def run(self) -> None:
        if not _web_allowed():
            return
        try:
            self.queue = T.years_to_auto_import(self.ctx.db, date.today())
        except Exception:  # noqa: BLE001
            return
        self._next()

    def _next(self) -> None:
        if self.queue:
            self.loader.start(self.queue.pop(0), True)

    def _done(self, year: int, items: list, source: str) -> None:
        try:
            items = [i for i in items if i.day >= date.today()]      # 자동으로는 지난 날짜는 넣지 않음
            n = T.add_to_calendar(self.ctx.db, items, T.saved_categories(self.ctx.db))
            if source == "국세청":            # 규칙으로 만든 경우는 다음에 국세청에서 다시 받아 보도록 표시하지 않음
                T.mark_imported(self.ctx.db, year)
            if n:
                self.ctx.schedule_changed.emit()
                self.ctx.notify.emit(f"{year}년 세무일정 {n}건을 캘린더에 넣었습니다 (일정 관리 → 세무일정 불러오기에서 바꿀 수 있음)")
        except Exception:  # noqa: BLE001 - 다른 PC가 쓰는 중 등
            pass
        self._next()

