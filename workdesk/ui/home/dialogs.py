"""일정·할 일 추가/수정 창."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTimeEdit, QVBoxLayout)

from ...core import recurrence
from ...core.models import Event, Task
from ..widgets import AppContext, ClientPicker, Segment, from_qdate, label, parse_iso, to_qdate


def _date_edit(d: date) -> QDateEdit:
    de = QDateEdit(to_qdate(d))
    de.setCalendarPopup(True)
    de.setDisplayFormat("yyyy-MM-dd (ddd)")
    return de


class _BaseDialog(QDialog):
    def __init__(self, ctx: AppContext, title: str, editing: bool, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.changed = False
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(22, 20, 22, 18)
        self.lay.setSpacing(14)
        self.lay.addWidget(label(title, "cardTitle"))
        self.form = QFormLayout()
        self.form.setSpacing(10)
        self.lay.addLayout(self.form)
        btns = QHBoxLayout()
        self.del_btn = QPushButton("삭제")
        self.del_btn.setProperty("danger", True)
        self.del_btn.setVisible(editing)
        self.del_btn.clicked.connect(self._delete)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장")
        save.setProperty("primary", True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        btns.addWidget(self.del_btn)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        self._btns = btns

    def finish_layout(self) -> None:
        self.lay.addLayout(self._btns)

    def _confirm_delete(self, what: str) -> bool:
        return QMessageBox.question(self, "삭제 확인", f"이 {what}을(를) 삭제할까요?\n삭제하면 되돌릴 수 없습니다."
                                    ) == QMessageBox.StandardButton.Yes

    def _save(self):  # pragma: no cover - 하위 클래스 구현
        raise NotImplementedError

    def _delete(self):  # pragma: no cover
        raise NotImplementedError


class EventDialog(_BaseDialog):
    """일정·신고기한 등록. 시작일~종료일, 반복(매주·매월·매년), 반복 종료일을 지정한다."""

    def __init__(self, ctx: AppContext, event: Optional[Event] = None, on_date: Optional[date] = None,
                 parent=None):
        super().__init__(ctx, "일정 수정" if event else "일정 추가", editing=event is not None, parent=parent)
        self.setMinimumWidth(520)
        self.ev = event or Event(date=(on_date or date.today()).isoformat())
        ev = self.ev

        self.kind_seg = Segment(list(recurrence.KINDS.values()),
                                recurrence.KINDS.get(ev.kind, recurrence.KINDS[recurrence.KIND_EVENT]))
        self.kind_seg.changed.connect(lambda _v: self._update_hint())
        self.title = QLineEdit(ev.title)
        self.title.setPlaceholderText("예: ○○상사 부가세 자료 수령 / 원천세 신고·납부")

        start = parse_iso(ev.date) or date.today()
        end = parse_iso(ev.end_date) or start
        self.start_de = _date_edit(start)
        self.end_de = _date_edit(max(end, start))
        self._last_start = start
        self.start_de.dateChanged.connect(self._on_start_changed)
        drow = QHBoxLayout()
        drow.addWidget(self.start_de, 1)
        drow.addWidget(QLabel("~"))
        drow.addWidget(self.end_de, 1)

        self.all_day = QCheckBox("종일")
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        if ev.time:
            h, m = (int(x) for x in ev.time.split(":"))
            self.time.setTime(QTime(h, m))
        else:
            self.time.setTime(QTime(10, 0))
        self.all_day.setChecked(not ev.time)
        self.time.setEnabled(bool(ev.time))
        self.all_day.toggled.connect(lambda c: self.time.setEnabled(not c))
        trow = QHBoxLayout()
        trow.addWidget(self.time, 1)
        trow.addWidget(self.all_day)

        self.repeat_cb = QCheckBox("반복")
        self.repeat_cb.setChecked(ev.repeat in recurrence.REPEATS)
        self.repeat_combo = QComboBox()
        for key, name in recurrence.REPEATS.items():
            self.repeat_combo.addItem(name, key)
        self.repeat_combo.setCurrentIndex(max(self.repeat_combo.findData(ev.repeat or "monthly"), 0))
        self.until_cb = QCheckBox("반복 종료일")
        until = parse_iso(ev.repeat_until)
        self.until_cb.setChecked(until is not None)
        self.until_de = _date_edit(until or date(start.year, 12, 31))
        rrow = QHBoxLayout()
        rrow.addWidget(self.repeat_cb)
        rrow.addWidget(self.repeat_combo)
        rrow.addSpacing(8)
        rrow.addWidget(self.until_cb)
        rrow.addWidget(self.until_de, 1)
        for w in (self.repeat_cb, self.until_cb):
            w.toggled.connect(lambda _c: self._update_hint())

        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        self.client = ClientPicker(ctx)
        self.client.set_selected(ev.client_id)
        self.memo = QPlainTextEdit(ev.memo)
        self.memo.setFixedHeight(80)
        self.form.addRow("구분", self.kind_seg)
        self.form.addRow("제목", self.title)
        self.form.addRow("기간", drow)
        self.form.addRow("시간", trow)
        self.form.addRow("반복", rrow)
        self.form.addRow("", self.hint)
        self.form.addRow("거래처", self.client)
        self.form.addRow("메모", self.memo)
        self.finish_layout()
        self._update_hint()
        self.title.setFocus()

    def _kind(self) -> str:
        v = self.kind_seg.value()
        return next((k for k, name in recurrence.KINDS.items() if name == v), recurrence.KIND_EVENT)

    def _on_start_changed(self, qd) -> None:
        """시작일을 옮기면 기간(일수)을 유지하도록 종료일도 함께 옮긴다."""
        new_start = from_qdate(qd)
        dur = (from_qdate(self.end_de.date()) - self._last_start).days
        self.end_de.setDate(to_qdate(new_start + timedelta(days=max(dur, 0))))
        self._last_start = new_start

    def _update_hint(self) -> None:
        rep = self.repeat_cb.isChecked()
        self.repeat_combo.setEnabled(rep)
        self.until_cb.setEnabled(rep)
        self.until_de.setEnabled(rep and self.until_cb.isChecked())
        msgs = []
        if rep and self._kind() == recurrence.KIND_DEADLINE:
            msgs.append("신고기한 반복: 매번의 종료일(기한)이 토·일요일이면 다음 평일(월요일)로 등록됩니다. 공휴일은 반영되지 않습니다.")
        if rep and self.ev.id is not None:
            msgs.append("반복 일정을 수정·삭제하면 모든 반복에 함께 적용됩니다.")
        self.hint.setText("\n".join(msgs))
        self.hint.setVisible(bool(msgs))

    def _save(self):
        title = self.title.text().strip()
        if not title:
            QMessageBox.warning(self, "일정", "제목을 입력하세요.")
            self.title.setFocus()
            return
        start = from_qdate(self.start_de.date())
        end = from_qdate(self.end_de.date())
        if end < start:
            QMessageBox.warning(self, "일정", "종료일은 시작일과 같거나 그 뒤여야 합니다.")
            return
        rep = self.repeat_combo.currentData() if self.repeat_cb.isChecked() else ""
        until = from_qdate(self.until_de.date()) if (rep and self.until_cb.isChecked()) else None
        if until is not None and until < start:
            QMessageBox.warning(self, "일정", "반복 종료일은 시작일과 같거나 그 뒤여야 합니다.")
            return
        e = self.ev
        e.kind = self._kind()
        e.title = title
        e.date = start.isoformat()
        e.end_date = end.isoformat() if end > start else ""
        e.time = "" if self.all_day.isChecked() else self.time.time().toString("HH:mm")
        e.repeat = rep
        e.repeat_until = until.isoformat() if until else ""
        e.client_id = self.client.selected_id()
        e.memo = self.memo.toPlainText()
        self.ctx.db.save_event(e)
        self.changed = True
        self.accept()

    def _delete(self):
        what = "반복 일정(모든 반복)" if self.ev.repeat else "일정"
        if self.ev.id is not None and self._confirm_delete(what):
            self.ctx.db.delete_event(self.ev.id)
            self.changed = True
            self.accept()


class TaskDialog(_BaseDialog):
    def __init__(self, ctx: AppContext, task: Optional[Task] = None, on_date: Optional[date] = None,
                 parent=None):
        super().__init__(ctx, "할 일 수정" if task else "할 일 추가", editing=task is not None, parent=parent)
        self.task = task or Task(due_date=(on_date or date.today()).isoformat())
        self.title = QLineEdit(self.task.title)
        self.title.setPlaceholderText("예: ○○상사 원천세 신고서 작성")
        due = parse_iso(self.task.due_date)
        self.has_due = QCheckBox("마감일 지정")
        self.has_due.setChecked(due is not None)
        self.due = _date_edit(due or on_date or date.today())
        self.due.setEnabled(due is not None)
        self.has_due.toggled.connect(self.due.setEnabled)
        drow = QHBoxLayout()
        drow.addWidget(self.due, 1)
        drow.addWidget(self.has_due)
        self.client = ClientPicker(ctx)
        self.client.set_selected(self.task.client_id)
        self.done_cb = QCheckBox("완료")
        self.done_cb.setChecked(self.task.done)
        self.memo = QPlainTextEdit(self.task.memo)
        self.memo.setFixedHeight(90)
        self.form.addRow("할 일", self.title)
        self.form.addRow("마감일", drow)
        self.form.addRow("거래처", self.client)
        self.form.addRow("상태", self.done_cb)
        self.form.addRow("메모", self.memo)
        self.finish_layout()
        self.title.setFocus()

    def _save(self):
        title = self.title.text().strip()
        if not title:
            QMessageBox.warning(self, "할 일", "할 일 내용을 입력하세요.")
            self.title.setFocus()
            return
        t = self.task
        was_done = t.done
        t.title = title
        t.due_date = from_qdate(self.due.date()).isoformat() if self.has_due.isChecked() else ""
        t.client_id = self.client.selected_id()
        t.memo = self.memo.toPlainText()
        t.done = self.done_cb.isChecked()
        self.ctx.db.save_task(t)
        if t.id is not None and was_done != t.done:
            self.ctx.db.set_task_done(t.id, t.done)
        self.changed = True
        self.accept()

    def _delete(self):
        if self.task.id is not None and self._confirm_delete("할 일"):
            self.ctx.db.delete_task(self.task.id)
            self.changed = True
            self.accept()
