"""신고관리: 거래처 정보(구분·부가세 구분·결산월·원천세 신고유형·소득 종류)로 그 달의 신고 대상을 추산한다.

- 대상 거래처: 상태가 '기장' 또는 '신고대리' (폐업·이관 제외)
- 신고기한이 그 달에 있는 신고를 보여준다. 기한이 주말이면 다음 월요일로 (공휴일은 반영하지 않음)
- 실제 신고 의무는 거래처 사정에 따라 다를 수 있으므로 '추산'이다.

세목별 규칙
- 원천세: 매월 유형(당월·익월·당월+익월) → 매월 10일 (전월 지급분)
          반기 유형(반기·반기(익월)) → 1월 10일(7~12월분), 7월 10일(1~6월분)
          미설정 → 매월 목록에 '유형 미설정'으로 표시
- 지급명세서: 일용 → 매월 말일 (전월분)
             사업 → 간이지급명세서 매월 말일 (전월분), 연간 지급명세서 3월 10일
             기타 → 간이지급명세서(인적용역) 매월 말일 (전월분), 연간 지급명세서 2월 말일
             근로(상용) → 간이지급명세서 1월 말일(7~12월분)·7월 말일(1~6월분), 연간 지급명세서 3월 10일
             이자배당 → 연간 지급명세서 2월 말일
- 부가가치세: 일반과세 법인 → 1·4·7·10월 25일 (확정·예정), 일반과세 개인 → 1·7월 25일 (확정)
             간이과세 → 1월 25일 (연 1회)
- 면세: 면세 개인사업자 → 2월 10일 사업장현황신고 (전년 귀속)
- 법인세: 법인(공익법인 포함) → 결산월 + 3개월 말일 (12월 결산 → 3월 31일), 중간예납 결산월 + 8개월 말일
- 종합소득세: 개인 → 5월 31일 (전년 귀속)
"""
from __future__ import annotations

import calendar as pycal
from dataclasses import dataclass
from datetime import date
from typing import Optional

from . import constants as C
from .models import Client
from .recurrence import next_weekday

TAXES = ["원천세", "지급명세서", "부가가치세", "면세", "법인세", "종합소득세"]
ACTIVE_STATUSES = ("기장", "신고대리")
MONTHLY_WHT = ("당월", "익월", "당월+익월")
HALF_WHT = ("반기", "반기(익월)")
CORP_TYPES = C.CORP_TYPES          # 법인, 공익법인


@dataclass
class Filing:
    tax: str                # 세목
    client: Client
    title: str              # 신고 항목 (예: '2026년 1기 확정신고')
    period: str             # 귀속 (예: '2026년 1월분')
    due: date               # 신고기한 (주말이면 다음 월요일)
    key: str                # 완료 체크 저장용 (거래처 + 세목 + 항목)
    note: str = ""          # 비고 (유형 미설정 등)

    @property
    def check_key(self) -> tuple[int, str]:
        return (self.client.id, self.key)


def _last_day(y: int, m: int) -> date:
    return date(y, m, pycal.monthrange(y, m)[1])


def _due(y: int, m: int, day: Optional[int]) -> date:
    """그 달 day 일 (None 이면 말일), 주말이면 다음 월요일."""
    d = _last_day(y, m) if day is None else date(y, m, min(day, pycal.monthrange(y, m)[1]))
    return next_weekday(d)


def _prev(y: int, m: int, k: int = 1) -> tuple[int, int]:
    i = y * 12 + (m - 1) - k
    return i // 12, i % 12 + 1


def _add(y: int, m: int, k: int) -> tuple[int, int]:
    return _prev(y, m, -k)


def is_corp(c: Client) -> bool:
    return c.client_type in CORP_TYPES


def active(c: Client) -> bool:
    return c.status in ACTIVE_STATUSES


# ---------------- 세목별 ----------------
def withholding(c: Client, y: int, m: int) -> list[Filing]:
    t = c.wht_type or C.DEFAULT_WHT
    py, pm = _prev(y, m)
    if t in MONTHLY_WHT or t == C.DEFAULT_WHT:
        note = "원천세 신고유형 미설정 (거래처에서 유형을 정하세요)" if t == C.DEFAULT_WHT else ""
        return [Filing("원천세", c, f"원천세 신고 ({t})" if t != C.DEFAULT_WHT else "원천세 신고",
                       f"{py}년 {pm}월 지급분", _due(y, m, 10), f"WHT-{py}-{pm:02d}", note)]
    if t in HALF_WHT and m in (1, 7):
        half = f"{y - 1}년 7~12월" if m == 1 else f"{y}년 1~6월"
        return [Filing("원천세", c, f"원천세 반기 신고 ({t})", f"{half} 지급분", _due(y, m, 10),
                       f"WHT-H-{y}-{m:02d}")]
    return []


def payment_statements(c: Client, y: int, m: int) -> list[Filing]:
    kinds = set(c.income_types or [])
    out: list[Filing] = []
    py, pm = _prev(y, m)
    prev_label = f"{py}년 {pm}월 지급분"
    if "일용" in kinds:
        out.append(Filing("지급명세서", c, "일용근로소득 지급명세서", prev_label, _due(y, m, None),
                          f"PS-DAY-{py}-{pm:02d}"))
    if "사업" in kinds:
        out.append(Filing("지급명세서", c, "간이지급명세서 (사업소득)", prev_label, _due(y, m, None),
                          f"PS-BIZ-{py}-{pm:02d}"))
    if "기타" in kinds:
        out.append(Filing("지급명세서", c, "간이지급명세서 (기타소득·인적용역)", prev_label, _due(y, m, None),
                          f"PS-ETC-{py}-{pm:02d}"))
    if "근로(상용)" in kinds and m in (1, 7):
        half = f"{y - 1}년 7~12월" if m == 1 else f"{y}년 1~6월"
        out.append(Filing("지급명세서", c, "간이지급명세서 (근로소득)", f"{half} 지급분", _due(y, m, None),
                          f"PS-WAGE-H-{y}-{m:02d}"))
    if m == 3 and kinds & {"근로(상용)", "사업"}:
        names = "·".join(label for k, label in (("근로(상용)", "근로"), ("사업", "사업")) if k in kinds)
        out.append(Filing("지급명세서", c, f"연간 지급명세서 ({names}·퇴직)", f"{y - 1}년 귀속", _due(y, 3, 10),
                          f"PS-ANNUAL-WB-{y - 1}"))
    if m == 2 and kinds & {"기타", "이자배당"}:
        names = "·".join(label for k, label in (("이자배당", "이자·배당"), ("기타", "기타")) if k in kinds)
        out.append(Filing("지급명세서", c, f"연간 지급명세서 ({names})", f"{y - 1}년 귀속", _due(y, 2, None),
                          f"PS-ANNUAL-IDO-{y - 1}"))
    return out


def vat(c: Client, y: int, m: int) -> list[Filing]:
    t = c.vat_type
    if t == "일반":
        plan = {1: ("2기 확정신고", y - 1), 7: ("1기 확정신고", y)}
        if is_corp(c):
            plan.update({4: ("1기 예정신고", y), 10: ("2기 예정신고", y)})
        if m in plan:
            title, yy = plan[m]
            return [Filing("부가가치세", c, f"부가가치세 {title}", f"{yy}년 {title.split()[0]}", _due(y, m, 25),
                           f"VAT-{yy}-{title}")]
    elif t == "간이" and m == 1:
        return [Filing("부가가치세", c, "부가가치세 확정신고 (간이과세)", f"{y - 1}년", _due(y, 1, 25),
                       f"VAT-S-{y - 1}")]
    return []


def exempt(c: Client, y: int, m: int) -> list[Filing]:
    """면세 개인사업자 사업장현황신고: 2월 10일 (전년 귀속)."""
    if c.vat_type == "면세" and m == 2 and not is_corp(c):
        return [Filing("면세", c, "사업장현황신고 (면세 개인)", f"{y - 1}년", _due(y, 2, 10),
                       f"VAT-EX-{y - 1}")]
    return []


def corporate_tax(c: Client, y: int, m: int) -> list[Filing]:
    if not is_corp(c):
        return []
    fm = c.fiscal_month or 12
    out = []
    # 정기신고: 결산월 + 3개월 말일
    for fy in (y - 1, y):
        dy, dm = _add(fy, fm, 3)
        if (dy, dm) == (y, m):
            out.append(Filing("법인세", c, "법인세 정기신고", f"{fy}년 {fm}월 결산", _due(dy, dm, None),
                              f"CIT-{fy}-{fm:02d}"))
    # 중간예납: 사업연도 시작 후 6개월이 지난 달(결산월 + 6)의 다음 2개월 말일 = 결산월 + 8개월
    for fy in (y - 1, y):
        dy, dm = _add(fy, fm, 8)
        if (dy, dm) == (y, m):
            sy, sm = _add(fy, fm, 1)            # 그 사업연도가 시작한 달
            out.append(Filing("법인세", c, "법인세 중간예납", f"{sy}년 {sm}월 시작 사업연도 (상반기)",
                              _due(dy, dm, None), f"CIT-MID-{dy}-{dm:02d}"))
    return out


def income_tax(c: Client, y: int, m: int) -> list[Filing]:
    if is_corp(c) or m != 5:
        return []
    return [Filing("종합소득세", c, "종합소득세 확정신고", f"{y - 1}년 귀속", _due(y, 5, None), f"PIT-{y - 1}",
                   "성실신고확인 대상이면 6월 말일까지")]


RULES = {"원천세": withholding, "지급명세서": payment_statements, "부가가치세": vat, "면세": exempt,
         "법인세": corporate_tax, "종합소득세": income_tax}


def filings_for_month(clients: list[Client], month: str, tax: Optional[str] = None) -> list[Filing]:
    """그 달(YYYY-MM)에 신고기한이 있는 신고 목록. tax 를 주면 그 세목만. 기한 → 상호명 순."""
    y, m = int(month[:4]), int(month[5:7])
    out: list[Filing] = []
    for c in clients:
        if not active(c):
            continue
        for t in ([tax] if tax else TAXES):
            out.extend(RULES[t](c, y, m))
    out.sort(key=lambda f: (f.due, "".join(f.client.name.split()).casefold(), f.title))
    return out


@dataclass
class TaxSummary:
    tax: str
    total: int = 0
    done: int = 0
    next_due: Optional[date] = None
    unset: int = 0           # 원천세 유형 미설정 거래처 수

    @property
    def left(self) -> int:
        return self.total - self.done


def summarize(filings: list[Filing], done_keys: set, today: Optional[date] = None) -> dict[str, TaxSummary]:
    today = today or date.today()
    out = {t: TaxSummary(t) for t in TAXES}
    for f in filings:
        s = out[f.tax]
        s.total += 1
        is_done = f.check_key in done_keys
        s.done += 1 if is_done else 0
        if f.note.startswith("원천세 신고유형 미설정"):
            s.unset += 1
        if not is_done and (s.next_due is None or f.due < s.next_due):
            s.next_due = f.due
    return out
