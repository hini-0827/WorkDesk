"""일정·할 일 추가/수정 창."""
from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (QCheckBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QTimeEdit, QVBoxLayout)

from ...core.models import Event, Task
from ..widgets import AppContext, ClientPicker, from_qdate, label, parse_iso, to_qdate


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
    def __init__(self, ctx: AppContext, event: Optional[Event] = None, on_date: Optional[date] = None,
                 parent=None):
        super().__init__(ctx, "일정 수정" if event else "일정 추가", editing=event is not None, parent=parent)
        self.ev = event or Event(date=(on_date or date.today()).isoformat())
        self.title = QLineEdit(self.ev.title)
        self.title.setPlaceholderText("예: ○○상사 부가세 자료 수령")
        self.date = _date_edit(parse_iso(self.ev.date) or date.today())
        self.all_day = QCheckBox("종일")
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        if self.ev.time:
            h, m = (int(x) for x in self.ev.time.split(":"))
            self.time.setTime(QTime(h, m))
            self.all_day.setChecked(False)
        else:
            self.time.setTime(QTime(10, 0))
            self.all_day.setChecked(True)
        self.time.setEnabled(not self.all_day.isChecked())
        self.all_day.toggled.connect(lambda c: self.time.setEnabled(not c))
        trow = QHBoxLayout()
        trow.addWidget(self.time, 1)
        trow.addWidget(self.all_day)
        self.client = ClientPicker(ctx)
        self.client.set_selected(self.ev.client_id)
        self.memo = QPlainTextEdit(self.ev.memo)
        self.memo.setFixedHeight(90)
        self.form.addRow("제목", self.title)
        self.form.addRow("날짜", self.date)
        self.form.addRow("시간", trow)
        self.form.addRow("거래처", self.client)
        self.form.addRow("메모", self.memo)
        self.finish_layout()
        self.title.setFocus()

    def _save(self):
        title = self.title.text().strip()
        if not title:
            QMessageBox.warning(self, "일정", "제목을 입력하세요.")
            self.title.setFocus()
            return
        e = self.ev
        e.title = title
        e.date = from_qdate(self.date.date()).isoformat()
        e.time = "" if self.all_day.isChecked() else self.time.time().toString("HH:mm")
        e.client_id = self.client.selected_id()
        e.memo = self.memo.toPlainText()
        self.ctx.db.save_event(e)
        self.changed = True
        self.accept()

    def _delete(self):
        if self.ev.id is not None and self._confirm_delete("일정"):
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
