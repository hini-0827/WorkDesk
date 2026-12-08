"""일정 반복 계산.

- 일정은 시작일~종료일(여러 날 가능)과 반복(매주·매월·매년, 반복 종료일 선택)을 가진다.
- 종류가 '신고기한'인 반복 일정은 매번의 종료일(기한)이 토·일요일이면 다음 평일로 옮긴다.
  하루짜리 기한은 시작일도 함께 옮긴다. 공휴일은 반영하지 않는다.
"""
from __future__ import annotations

import calendar as pycal
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

KIND_EVENT = "event"
KIND_DEADLINE = "deadline"
KINDS = {KIND_EVENT: "일정", KIND_DEADLINE: "신고기한"}
REPEATS = {"weekly": "매주", "monthly": "매월", "yearly": "매년"}
MAX_OCCURRENCES = 5000


@dataclass
class Occurrence:
    event: object          # models.Event
    start: date
    end: date
    shifted: bool = False  # 주말이라 다음 평일로 옮겨졌는지

    @property
    def multi_day(self) -> bool:
        return self.end > self.start


def next_weekday(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _parse(s: str) -> Optional[date]:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _add_months(d: date, months: int, anchor_day: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(anchor_day, pycal.monthrange(y, m)[1]))


def _nth_start(s0: date, repeat: str, k: int) -> date:
    if repeat == "weekly":
        return s0 + timedelta(days=7 * k)
    if repeat == "monthly":
        return _add_months(s0, k, s0.day)
    if repeat == "yearly":
        y = s0.year + k
        return date(y, s0.month, min(s0.day, pycal.monthrange(y, s0.month)[1]))
    raise ValueError(repeat)


def occurrences(ev, range_start: date, range_end: date) -> list[Occurrence]:
    """기간과 겹치는 일정 발생 목록."""
    s0 = _parse(ev.date)
    if s0 is None:
        return []
    e0 = _parse(getattr(ev, "end_date", "")) or s0
    if e0 < s0:
        e0 = s0
    dur = (e0 - s0).days
    repeat = getattr(ev, "repeat", "") or ""
    deadline = getattr(ev, "kind", KIND_EVENT) == KIND_DEADLINE
    if repeat not in REPEATS:
        return [Occurrence(ev, s0, e0)] if s0 <= range_end and e0 >= range_start else []

    until = _parse(getattr(ev, "repeat_until", ""))
    out: list[Occurrence] = []
    for k in range(MAX_OCCURRENCES):
        start = _nth_start(s0, repeat, k)
        if start > range_end or (until and start > until):
            break
        end = start + timedelta(days=dur)
        shifted = False
        if deadline:
            new_end = next_weekday(end)
            if new_end != end:
                shifted = True
                if dur == 0:
                    start = new_end
                end = new_end
        if end < range_start:
            continue
        if start <= range_end:
            out.append(Occurrence(ev, start, end, shifted))
    return out


def expand(events, range_start: date, range_end: date) -> list[Occurrence]:
    occ = [o for ev in events for o in occurrences(ev, range_start, range_end)]
    occ.sort(key=lambda o: (o.start, getattr(o.event, "kind", "") != KIND_DEADLINE,
                            getattr(o.event, "time", "") != "", getattr(o.event, "time", ""), o.event.id or 0))
    return occ


def on_day(occ: list[Occurrence], d: date) -> list[Occurrence]:
    return [o for o in occ if o.start <= d <= o.end]
