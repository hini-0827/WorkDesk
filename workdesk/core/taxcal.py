"""세무일정 → 일정 관리 캘린더의 '신고기한'.

1) 국세청 '세무일정' 페이지(달마다)에서 그 해 일정을 읽어 온다. 기한이 휴일이면 국세청이 미뤄 둔 날짜 그대로.
2) 읽어 오지 못하면(인터넷 끊김 등) 법정 기한 규칙으로 만든다: 토·일·공휴일·노동절이면 다음 평일.
고른 종류(원천세 · 부가가치세 · …)만 등록하고, 같은 날 같은 이름의 일정이 있으면 다시 넣지 않는다.
"""
from __future__ import annotations

import re
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from html.parser import HTMLParser
from typing import Callable, Optional

from .models import Event

NTS_URL = "https://nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=135747&taxYear={y}&taxMonth={m:02d}"
MEMO_TAG = "국세청 세무일정 자동 등록"
SETTING_CATS = "taxcal_categories"
SETTING_DONE = "taxcal_imported_years"
SETTING_AUTO = "taxcal_auto"

# (종류 이름, 제목에 들어 있으면 그 종류, 처음에 켜 둘지)
CATEGORIES: list[tuple[str, tuple[str, ...], bool]] = [
    ("원천세", ("원천세", "원천징수", "반기별 납부", "연말정산"), True),
    ("지급명세서", ("지급명세서", "용역제공자"), True),
    ("부가가치세", ("부가가치세",), True),
    ("법인세", ("법인세",), True),
    ("종합소득세", ("종합소득세", "성실신고"), True),
    ("사업장현황신고", ("사업장현황",), True),
    ("지방소득세", ("지방소득세",), True),
    ("종합부동산세", ("종합부동산세",), False),
    ("양도소득세", ("양도소득세",), False),
    ("근로 · 자녀장려금", ("장려금",), False),
]
# 세무사무소 일반 업무와 거리가 먼 것 (위 종류에 걸려도 빼기)
EXCLUDE = ("교육세", "개별소비세", "교통", "주세", "증권거래세", "인지세", "학자금", "ICL", "농어촌특별세",
           "담배", "석유", "비거주자", "외국법인")
# 법인세: 12월 결산이 아닌 '○월 결산법인' 일정은 빼기 (12월 결산은 넣음)
_OTHER_FY = re.compile(r"(?<!1)(?:[1-9]|1[01])월\s*결산")

# 관공서 공휴일 (대체공휴일 · 선거일 포함). 국세청 페이지를 못 읽을 때 기한 계산에만 씀.
HOLIDAYS: dict[int, list[str]] = {
    2026: ["01-01", "02-16", "02-17", "02-18", "03-01", "03-02", "05-01", "05-05", "05-24", "05-25", "06-03",
           "06-06", "07-17", "08-15", "08-17", "09-24", "09-25", "09-26", "10-03", "10-05", "10-09", "12-25"],
    2027: ["01-01", "02-06", "02-07", "02-08", "02-09", "03-01", "05-01", "05-03", "05-05", "05-13", "06-06",
           "07-17", "07-19", "08-15", "08-16", "09-14", "09-15", "09-16", "10-03", "10-04", "10-09", "10-11",
           "12-25", "12-27"],
}


@dataclass
class TaxItem:
    day: date
    title: str
    note: str = ""

    @property
    def event_title(self) -> str:
        return f"{self.title} ({self.note})" if self.note else self.title


# ---------------- 종류 ----------------
def category_of(title: str) -> Optional[str]:
    if any(x in title for x in EXCLUDE):
        return None
    for name, keys, _on in CATEGORIES:
        if any(k in title for k in keys):
            if name == "법인세" and _OTHER_FY.search(title):
                return None
            return name
    return None


def default_categories() -> list[str]:
    return [n for n, _k, on in CATEGORIES if on]


# ---------------- 국세청 페이지 ----------------
class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: Optional[list[str]] = None
        self._cell: Optional[list[str]] = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_nts(html: str, year: int, month: int) -> list[TaxItem]:
    """국세청 세무일정 표(월 · 일 · 일정 · 비고 · 보내기)에서 일정. 월 칸이 합쳐져(rowspan) 빠진 줄도 처리."""
    p = _TableParser()
    p.feed(html)
    out: list[TaxItem] = []
    for cells in p.rows:
        cells = [c for c in cells]
        nums = []
        i = 0
        while i < len(cells) and re.fullmatch(r"\d{1,2}(\s*월|\s*일)?", cells[i] or ""):
            nums.append(int(re.sub(r"\D", "", cells[i])))
            i += 1
        if not nums or i >= len(cells):
            m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})", cells[0] if cells else "")
            if not m:
                continue
            nums, i = [int(m.group(1)), int(m.group(2))], 1
        d = nums[-1]
        mm = nums[-2] if len(nums) >= 2 else month
        if mm != month or not 1 <= d <= 31:
            continue
        title = cells[i].strip()
        note = ""
        for c in cells[i + 1:]:
            c = c.strip()
            if c and "캘린더" not in c and "보내기" not in c:
                note = c
                break
        if not title or title in ("일정",):
            continue
        try:
            out.append(TaxItem(date(year, mm, d), title, note))
        except ValueError:
            continue
    return out


def fetch_nts_year(year: int, timeout: float = 15,
                   progress: Callable[[int], None] = lambda _m: None) -> list[TaxItem]:
    """국세청에서 그 해 12달 일정. 한 달이라도 못 읽으면 예외."""
    from .updater import USER_AGENT, _ssl_context
    items: list[TaxItem] = []
    for m in range(1, 13):
        progress(m)
        req = urllib.request.Request(NTS_URL.format(y=year, m=m), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
            html = r.read().decode("utf-8", "replace")
        got = parse_nts(html, year, m)
        if not got and m not in (11,):            # 일정이 하나도 없는 달은 거의 없음 → 읽기 실패로 봄
            raise ValueError(f"{m}월 세무일정을 읽지 못했습니다")
        items += got
    return items


# ---------------- 규칙으로 만들기 (국세청을 못 읽을 때) ----------------
def is_holiday(d: date) -> bool:
    return d.weekday() >= 5 or d.strftime("%m-%d") in HOLIDAYS.get(d.year, []) or d.strftime("%m-%d") == "05-01"


def next_business(d: date) -> date:
    """기한이 토 · 일 · 공휴일 · 노동절이면 그다음 날 (국세기본법)."""
    while is_holiday(d):
        d += timedelta(days=1)
    return d


def _last(y: int, m: int) -> date:
    return (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))


def rule_items(year: int) -> list[TaxItem]:
    y = year
    raw: list[tuple[date, str, str]] = []
    for m in range(1, 13):
        pm, py = (m - 1 or 12), (y if m > 1 else y - 1)
        raw.append((date(y, m, 10), "원천세 신고 · 납부", f"{py}년 {pm}월분"))
        raw.append((_last(y, m), "간이지급명세서(거주자의 사업소득 · 기타소득) 제출", f"{py}년 {pm}월 지급분"))
        raw.append((_last(y, m), "일용근로소득 지급명세서 제출", f"{py}년 {pm}월 지급분"))
    raw += [
        (date(y, 1, 25), "부가가치세 확정 신고 · 납부", f"{y - 1}년 2기"),
        (date(y, 1, 31), "간이지급명세서(근로소득) 제출", f"{y - 1}년 7월~12월 지급분"),
        (date(y, 2, 10), "면세사업자 사업장현황신고", f"{y - 1}년 귀속"),
        (_last(y, 2), "이자 · 배당 · 기타소득 지급명세서 제출", f"{y - 1}년 지급분"),
        (date(y, 3, 10), "근로 · 퇴직 · 사업소득 지급명세서 제출, 연말정산", f"{y - 1}년 귀속"),
        (date(y, 3, 31), "법인세 신고 · 납부 (12월 결산법인)", f"{y - 1}년 사업연도"),
        (date(y, 4, 25), "부가가치세 예정 신고 · 납부", f"{y}년 1기"),
        (date(y, 4, 30), "법인지방소득세 신고 · 납부 (12월 결산법인)", f"{y - 1}년 사업연도"),
        (date(y, 5, 31), "종합소득세 · 개인지방소득세 확정 신고 · 납부", f"{y - 1}년 귀속"),
        (date(y, 6, 30), "성실신고확인대상 종합소득세 확정 신고 · 납부", f"{y - 1}년 귀속"),
        (date(y, 6, 30), "원천세 반기별 납부 신청", f"{y}년 하반기분"),
        (date(y, 7, 25), "부가가치세 확정 신고 · 납부", f"{y}년 1기"),
        (date(y, 7, 31), "간이지급명세서(근로소득) 제출", f"{y}년 1월~6월 지급분"),
        (date(y, 8, 31), "법인세 중간예납 (12월 결산법인)", f"{y}년 1월~6월"),
        (date(y, 10, 25), "부가가치세 예정 신고 · 납부", f"{y}년 2기"),
        (date(y, 11, 30), "종합소득세 중간예납", f"{y}년 귀속"),
        (date(y, 12, 15), "종합부동산세 납부", f"{y}년 귀속"),
        (date(y, 12, 31), "원천세 반기별 납부 신청", f"{y + 1}년 상반기분"),
    ]
    return sorted((TaxItem(next_business(d), t, n) for d, t, n in raw), key=lambda x: (x.day, x.title))


# ---------------- 캘린더에 넣기 ----------------
def load_year(year: int, use_web: bool = True, progress: Callable[[int], None] = lambda _m: None
              ) -> tuple[list[TaxItem], str]:
    """(일정, 출처: '국세청' · '법정 기한 규칙')"""
    if use_web:
        try:
            return fetch_nts_year(year, progress=progress), "국세청"
        except Exception:  # noqa: BLE001 - 인터넷 끊김 · 페이지 바뀜 → 규칙으로
            pass
    return rule_items(year), "법정 기한 규칙"


def add_to_calendar(db, items: list[TaxItem], categories: list[str]) -> int:
    """고른 종류만 '신고기한'으로 등록. 같은 날 같은 이름이 이미 있으면 건너뜀. 넣은 개수."""
    cats = set(categories)
    n = 0
    by_day: dict[str, set[str]] = {}
    for it in items:
        if category_of(it.title) not in cats:
            continue
        ds = it.day.isoformat()
        if ds not in by_day:
            by_day[ds] = {e.title for e in db.list_events(ds, ds) if e.date == ds}
        title = it.event_title
        if title in by_day[ds]:
            continue
        db.save_event(Event(date=ds, end_date=ds, title=title, kind="deadline", memo=MEMO_TAG))
        by_day[ds].add(title)
        n += 1
    return n


def remove_year(db, year: int) -> int:
    """자동으로 넣은 그 해 세무일정 지우기 (직접 넣거나 고친 일정은 그대로)."""
    n = 0
    for e in db.list_events(f"{year}-01-01", f"{year}-12-31"):
        if e.memo == MEMO_TAG and e.date.startswith(str(year)) and not e.repeat:
            db.delete_event(e.id)
            n += 1
    return n


def imported_years(db) -> set[int]:
    raw = db.get_setting(SETTING_DONE, "")
    return {int(x) for x in raw.split(",") if x.strip().isdigit()}


def mark_imported(db, year: int) -> None:
    ys = imported_years(db) | {year}
    db.set_setting(SETTING_DONE, ",".join(str(y) for y in sorted(ys)))


def years_to_auto_import(db, today: date) -> list[int]:
    """자동 불러오기: 올해(12월이면 내년도)를 아직 안 불러왔으면."""
    if db.get_setting(SETTING_AUTO, "1") != "1":
        return []
    want = [today.year] + ([today.year + 1] if today.month == 12 else [])
    done = imported_years(db)
    return [y for y in want if y not in done]


def saved_categories(db) -> list[str]:
    raw = db.get_setting(SETTING_CATS, "")
    names = [n for n, _k, _o in CATEGORIES]
    got = [x for x in raw.split(",") if x in names]
    return got if raw else default_categories()
