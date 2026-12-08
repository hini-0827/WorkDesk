"""캘린더에 표시할 주요 세무 신고·납부 기한.

기본 기한이 토·일요일이면 다음 월요일로 미룬다.
공휴일·대체공휴일은 반영하지 않으므로 화면에 '기본 기한'으로 안내한다.
"""
from __future__ import annotations

from datetime import date, timedelta

# (월, 일, 제목)  ─ 매년 반복
_YEARLY = [
    (1, 25, "부가세 2기 확정신고"),
    (2, 10, "사업장현황신고(면세 개인)"),
    (3, 10, "지급명세서 제출(근로·퇴직·사업 등)"),
    (3, 31, "법인세 신고(12월 결산)"),
    (4, 25, "부가세 1기 예정신고(법인)"),
    (4, 30, "공익법인 결산서류 공시(12월 결산)"),
    (5, 31, "종합소득세 신고"),
    (7, 25, "부가세 1기 확정신고"),
    (8, 31, "법인세 중간예납(12월 결산)"),
    (10, 25, "부가세 2기 예정신고(법인)"),
]
_MONTHLY = [(10, "원천세 신고·납부")]


def _shift_weekend(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def deadlines_between(start: date, end: date) -> dict[date, list[str]]:
    out: dict[date, list[str]] = {}
    # 앞뒤 한 달 여유를 두고 생성한 뒤 범위로 자른다(주말 이월 고려)
    y, m = start.year, start.month
    m -= 1
    if m == 0:
        y, m = y - 1, 12
    while date(y, m, 1) <= end:
        for day, title in _MONTHLY:
            d = _shift_weekend(date(y, m, day))
            if start <= d <= end:
                out.setdefault(d, []).append(title)
        for mm, dd, title in _YEARLY:
            if mm == m:
                d = _shift_weekend(date(y, mm, dd))
                if start <= d <= end:
                    out.setdefault(d, []).append(title)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out
