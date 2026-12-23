"""원천세 · 법인세 · 종합소득세 검토: 신고서 읽기, 대조 항목, 검산.

부가가치세(vat.Review)의 대조·저장 방식을 그대로 쓰고 항목과 규칙만 바꾼다.
대조할 값은 파일, 직접 입력, OFFICE의 다른 기록(신고 관리 · 지난달 검토 · 부가세 검토)에서 온다.
"""
from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import ClassVar, Optional

from .. import wht as W
from . import hometax as H
from . import vat
from .tables import ReadError, read_tables
from .taxreturn import TaxReturn, _HANGUL, _NUM, _squash, _to_int, file_rows
from .vat import INFO, WARN, Finding, Item, Review

HALVES = {"상반기": (1, 6), "하반기": (7, 12)}
WHT_TERMS = [f"{m}월" for m in range(1, 13)] + list(HALVES)
REG = "정기신고"


@dataclass(frozen=True)
class FormPeriod:
    year: int
    term: str
    six: bool = False

    @property
    def months(self) -> tuple[int, int]:
        if self.term in HALVES:
            return HALVES[self.term]
        if self.term.endswith("월"):
            return int(self.term[:-1]), int(self.term[:-1])
        return 1, 12

    @property
    def start(self) -> date:
        return date(self.year, self.months[0], 1)

    @property
    def end(self) -> date:
        return date(self.year, self.months[1], monthrange(self.year, self.months[1])[1])

    @property
    def label(self) -> str:
        return f"{self.year}년 {self.term}" + ("" if self.term == REG else " 지급분")

    @property
    def filing_month(self) -> str:
        """원천세를 신고하는 달 (지급한 달의 다음 달)."""
        y, m = (self.year + 1, 1) if self.months[1] == 12 else (self.year, self.months[1] + 1)
        return f"{y}-{m:02d}"


# ======================= 원천세 =======================
PAY, DAILY, RETIRE, BIZ, OTHER, INTEREST, DIVIDEND = \
    "w_pay", "w_daily", "w_retire", "w_biz", "w_other", "w_interest", "w_dividend"
WHT_KINDS = {PAY: "근로", DAILY: "일용근로", RETIRE: "퇴직", BIZ: "사업소득", OTHER: "기타소득", INTEREST: "이자소득",
             DIVIDEND: "배당소득"}
# 파일 이름 · 표 제목에 이 글자가 있으면 그 소득 (위에서부터)
_KIND_WORDS = [(DAILY, "일용"), (RETIRE, "퇴직"), (BIZ, "사업소득"), (OTHER, "기타소득"), (INTEREST, "이자"),
               (DIVIDEND, "배당"), (PAY, "근로"), (PAY, "급여")]
_PAY_COLS = ("총지급액", "지급총액", "지급합계", "지급액계", "급여총액", "급여합계", "급여계", "총급여", "지급금액", "지급액", "과세소득")


def _find_people(rows: list[list[str]]) -> tuple[int, dict]:
    for i, r in enumerate(rows[:40]):
        h = [H.norm(c) for c in r]
        who = H._col(h, "주민등록번호", "주민사업자등록번호", "소득자등록번호")
        name = H._col(h, "성명", "소득자성명", "소득자명", "사원명", "이름", "상호")
        pay = H._col(h, *_PAY_COLS)
        tax = H._col(h, "소득세", "갑근세", "원천징수세액")
        if (who >= 0 or name >= 0) and pay >= 0 and tax >= 0:
            day = H._col(h, "지급연월", "지급년월", "지급일", "지급월", "귀속연월", "귀속년월")
            free = H._col(h, "비과세소득", "비과세") if h[pay].startswith("과세소득") else -1
            return i, {"who": who, "name": name, "pay": pay, "tax": tax, "day": day, "free": free}
    return -1, {}


def parse_people(path: str, period: FormPeriod) -> H.HomeFile:
    """소득자별 지급 자료(급여대장 · 지급명세서 엑셀). 주민번호는 인원을 셀 때만 쓰고 저장하지 않는다."""
    out = H.HomeFile(Path(path).name)
    found = False
    for rows in read_tables(path):
        at, c = _find_people(rows)
        if at < 0:
            continue
        found = True
        title = H.norm(out.name) + "".join(H.norm(x) for r in rows[:at] for x in r)
        kind = next((k for k, w in _KIND_WORDS if w in title), None)
        if kind is None:
            continue
        out.kinds.append(kind)
        for r in rows[at + 1:]:
            name, who = H._get(r, c["name"]), re.sub(r"[^\dA-Za-z*]", "", H._get(r, c["who"]))
            if H.norm(name) in ("합계", "총계", "소계", "계") or not (name or who):
                continue
            pay, tax = H.to_int(H._get(r, c["pay"])), H.to_int(H._get(r, c["tax"]))
            if c["free"] >= 0:
                pay += H.to_int(H._get(r, c["free"]))
            if not pay and not tax:
                continue
            out.rows.append(H.Tx(kind, H.to_date(H._get(r, c["day"])) or period.end, pay, tax, name, who))
    if found and not out.kinds:
        raise ReadError("어떤 소득인지 알 수 없습니다. 파일 이름에 근로 · 일용 · 사업소득 · 기타소득 · 퇴직을 넣어 주세요")
    if not found:
        raise ReadError("지급 자료의 제목 줄(성명 · 지급액 · 소득세)을 찾지 못했습니다")
    out.kinds = list(dict.fromkeys(out.kinds))
    return out


WHT_CODES = [f"A{n:02d}" for n in (1, 2, 3, 4, 5, 6, 10, 20, 21, 22, 25, 26, 30, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50,
                                   59, 60, 69, 70, 71, 80, 90, 99)]
_A = re.compile(r"(?<![A-Za-z\d])A\s?(\d\d)(?!\d)")


def parse_wht(rows: list[str], name: str = "") -> TaxReturn:
    """원천징수이행상황신고서. 줄마다 코드(A01 …) 뒤의 인원 · 총지급액 · 소득세 등."""
    out = TaxReturn(name)
    whole = "".join(_squash(r)[0] for r in rows)
    if "원천징수이행상황신고서" not in whole:
        raise ReadError("원천징수이행상황신고서로 보이지 않습니다")
    out.digits = re.sub(r"\D", "", whole)
    m = re.search(r"지급[연년]월(20\d\d)[년.\-]?(\d{1,2})", whole)
    if m:
        out.year, out.half = int(m[1]), int(m[2])
    vals: dict[str, tuple] = {}
    for r in rows:
        hits = _A.findall(r)
        if len(hits) != 1 or len(_HANGUL.findall(r)) > 40 or f"A{hits[0]}" not in WHT_CODES:
            continue
        code = f"A{hits[0]}"
        tail = r[_A.search(r).end():]
        cut = _HANGUL.search(tail)
        nums = [_to_int(x) for x in _NUM.findall(tail[:cut.start()] if cut else tail)]
        if code in vals:
            continue
        if len(nums) == 1:                       # 인원 · 지급액 없이 세액만 (수정신고 등)
            vals[code] = (0, 0, nums[0])
        else:
            vals[code] = tuple((nums + [0, 0, 0])[:3])
        if code == "A99" and len(nums) > 3:
            vals["final"] = (0, 0, nums[-1])
            vals["final_n"] = (len(nums), 0, 0)
    if "A99" not in vals and len(vals) < 3:
        raise ReadError("신고서의 소득 코드(A01 …) 줄을 찾지 못했습니다")
    for code in WHT_CODES:
        vals.setdefault(code, (0, 0, 0))
    # 환급세액 조정: ⑫~㉑ 이 모두 숫자로 적힌 줄만 (빈칸이 있으면 어느 칸인지 알 수 없음)
    at = next((i for i, r in enumerate(rows) if "환급세액조정" in _squash(r)[0]), -1)
    for r in rows[at + 1:at + 12] if at >= 0 else []:
        n = [_to_int(x) for x in _NUM.findall(r)] if not _HANGUL.search(r) else []
        if len(n) in (10, 11) and n[2] == n[0] - n[1] and n[9] == n[7] - n[8]:
            vals["X12"], vals["X20"] = (0, 0, n[0]), (0, 0, n[9])
            break
    out.values = vals
    return out


class WhtReview(Review):
    tax: ClassVar[str] = "원천세"
    code: ClassVar[str] = "wht"
    names: ClassVar[tuple] = ("인원", "지급액", "소득세")
    source: ClassVar[str] = "지급자료"
    kind_names: ClassVar[dict] = WHT_KINDS
    zero_ok: ClassVar[bool] = True
    items: ClassVar[list[Item]] = [
        Item("A01", "근로", "간이세액 (A01)", (PAY,), ("A01",),
             help="급여대장 등과 비교합니다. 신고서에는 식대 같은 일부 비과세가 빠질 수 있습니다."),
        Item("A02", "근로", "중도퇴사 (A02)", (), ("A02",)),
        Item("A03", "근로", "일용근로 (A03)", (DAILY,), ("A03",)),
        Item("A04", "근로", "연말정산 (A04)", (), ("A04",)),
        Item("A20", "퇴직", "퇴직소득 (A20)", (RETIRE,), ("A20",)),
        Item("A30", "사업", "사업소득 (A30)", (BIZ,), ("A30",)),
        Item("A40", "기타", "기타소득 (A40)", (OTHER,), ("A40",)),
        Item("A50", "금융", "이자소득 (A50)", (INTEREST,), ("A50",)),
        Item("A60", "금융", "배당소득 (A60)", (DIVIDEND,), ("A60",)),
        Item("X12", "환급", "전월 미환급세액", (), ("X12",), only=2,
             help="지난달 신고서의 차월이월 환급세액과 같아야 합니다. 지난달도 여기서 검토했으면 자동으로 채워집니다."),
    ]

    def _total(self, rows):
        return [len({t.partner_no or t.partner for t in rows}), sum(t.supply for t in rows), sum(t.tax for t in rows)]

    def count(self, kind):
        return self.home_kinds[kind][0]

    def _wrong_period(self, r):
        if r.year and (r.year, r.half) != (self.period.year, self.period.months[1]):
            return f"신고서의 지급연월은 {r.year}년 {r.half}월입니다. 고른 기간({self.period.label})과 다릅니다"
        return ""

    def link(self, db, client) -> None:
        """OFFICE의 다른 기록: 지난달 검토의 차월이월 환급세액, 신고 관리에서 체크한 소득."""
        p = self.period
        self.auto = {}
        if p.term in HALVES:
            prev = (p.year, "상반기") if p.term == "하반기" else (p.year - 1, "하반기")
        else:
            m = p.months[0]
            prev = (p.year, f"{m - 1}월") if m > 1 else (p.year - 1, "12월")
        old = vat.read(db, self.code, client.id, *prev).get("ret_values", {}).get("X20")
        if old:
            self.auto["X12"] = (tuple(old), f"{prev[0]}년 {prev[1]} 지급분 신고서의 차월이월 환급세액")
        self._kinds: Optional[list] = None
        rec = db.filing_records(p.filing_month)
        for t in db.list_filing_targets("원천세"):
            if t.client_id == client.id and t.id in rec:
                self._kinds = rec[t.id].kinds
        self._half = client.wht_type in W.HALF_WHT

    def arithmetic(self, client_type=""):
        v = self.ret_values
        if "A99" not in v:
            return []
        g = lambda k, i: v.get(k, [0, 0, 0])[i]  # noqa: E731
        out = []

        def check(name, calc, shown):
            if abs(calc - shown) > 10:
                out.append(f"신고서 검산: {name}이 맞지 않습니다 (계산 {calc:,} / 신고서 {shown:,}). 신고서와 비교하세요")
        year_end = g("A06", 2) or (g("A04", 2) - g("A05", 2))
        for i, nm in enumerate(self.names):
            last = g("A04", i) if i < 2 else year_end
            check(f"근로소득 가감계(A10) {nm}", g("A01", i) + g("A02", i) + g("A03", i) + last, g("A10", i))
            check(f"퇴직소득 가감계(A20) {nm}", g("A21", i) + g("A22", i), g("A20", i))
            check(f"사업소득 가감계(A30) {nm}", g("A25", i) + g("A26", i), g("A30", i))
            check(f"기타소득 가감계(A40) {nm}", sum(g(k, i) for k in ("A41", "A42", "A43", "A44", "A49", "A59")),
                  g("A40", i))
        tops = ("A10", "A20", "A30", "A40", "A47", "A50", "A60", "A69", "A70", "A71", "A80")
        check("총합계(A99) 지급액", sum(g(k, 1) for k in tops), g("A99", 1))
        # 총합계 세액에는 환급(△) 세액을 넣지 않는다
        check("총합계(A99) 소득세", sum(max(g(k, 2), 0) for k in tops) + max(g("A90", 2), 0), g("A99", 2))
        return out

    def more_findings(self, client_type):
        v = self.ret_values
        out: list[Finding] = []
        if getattr(self, "_half", False) and self.period.term not in HALVES:
            out.append(Finding(INFO, "반기 신고 거래처입니다. 기간에서 상반기 · 하반기를 골랐는지 확인하세요"))
        if "A99" not in v:
            return out
        g = lambda k, i: v.get(k, [0, 0, 0])[i]  # noqa: E731
        kinds = getattr(self, "_kinds", None)
        if kinds is not None:
            for name, codes in (("근로", ("A01", "A02", "A04")), ("일용", ("A03",)), ("사업", ("A30",)),
                                ("퇴직", ("A20",)), ("기타", ("A40",)), ("이자배당", ("A50", "A60"))):
                there = any(any(v.get(c, ())) for c in codes)
                if name in kinds and not there:
                    out.append(Finding(WARN, f"신고 관리({int(self.period.filing_month[5:])}월 신고)에서 ‘{name}’을 "
                                             "체크했는데 신고서에 없습니다"))
                elif there and name not in kinds:
                    out.append(Finding(WARN, f"신고서에 {name} 소득이 있는데 신고 관리에서 체크하지 않았습니다 "
                                             "(지급명세서 리스트에 안 올라감)" if name in W.PS_KINDS else
                                             f"신고서에 {name} 소득이 있는데 신고 관리에서 체크하지 않았습니다"))
        pay, tax = g("A25", 1), g("A25", 2)
        if pay and abs(round(pay * 0.03) - tax) > 10 * max(g("A25", 0), 1):
            out.append(Finding(INFO, f"사업소득 매월징수(A25) 세액이 지급액의 3%({round(pay * 0.03):,}원)와 다릅니다 "
                                     "(봉사료 등 다른 세율이 있으면 정상)"))
        if g("A99", 2):
            out.append(Finding(INFO, f"위택스 지방소득세 특별징수는 소득세 {g('A99', 2):,}원의 10%인 "
                                     f"약 {g('A99', 2) // 10:,}원입니다 (사람별 끝수 차이 있음)"))
        return out


# ======================= 법인세 · 종합소득세 공통 =======================
REV, MID, WH = "rev", "mid", "wh"
YEAR_KINDS = {REV: "수입금액", MID: "중간예납세액", WH: "원천징수세액"}
_FORMULA = re.compile(r"\([^()가-힣]*[-+×=~∼－＋][^()가-힣]*\)|\(\s*\d{1,3}\s*\)|[①-⑳㉑-㉟㊱-㊿]")


def _nums(tail: str) -> tuple[Optional[int], list[int]]:
    """항목 이름 오른쪽의 (항목 번호, 금액들). 번호(200 미만의 쉼표 없는 수)는 금액에서 뺀다."""
    tail = _FORMULA.sub(" ", tail)
    first = re.search(r"\d", tail)
    if first:
        cut = _HANGUL.search(tail, first.start())
        tail = tail[:cut.start()] if cut else tail
    code, out = None, []
    for x in _NUM.findall(tail):
        n = _to_int(x)
        if 1 <= n < 200 and "," not in x:
            code = n if code is None and not out else code
            continue
        out.append(n)
    return code, out


def _hits(rows: list[str], pat: str) -> list[tuple[Optional[int], list[int]]]:
    rx, out = re.compile(pat), []
    for i, r in enumerate(rows):
        text, pos = _squash(r)
        if len(_HANGUL.findall(text)) > 60:
            continue
        for m in rx.finditer(text):
            code, nums = _nums(r[pos[m.end() - 1] + 1:])
            if not nums and i + 1 < len(rows) and not _HANGUL.search(rows[i + 1]):
                code2, nums = _nums(rows[i + 1])
                code = code if code is not None else code2
            out.append((code, nums))
    return out


def _one(rows: list[str], pat: str, code: Optional[int] = None) -> Optional[int]:
    """항목 하나. 서식의 항목 번호가 맞는 줄 → 금액이 있는 첫 줄 → 이름만 있으면 0 → 없으면 None."""
    hits = _hits(rows, pat)
    if code is not None:
        good = [h for h in hits if h[0] == code]
        if good:
            return good[0][1][0] if good[0][1] else 0
    got = next((h[1][0] for h in hits if h[1]), None)
    return got if got is not None else (0 if hits else None)


def _total_of(nums: list[int]) -> int:
    """여러 칸(사업장별)의 합. 마지막 칸이 앞 칸들의 합계이면 그 값."""
    return nums[-1] if len(nums) > 2 and nums[-1] == sum(nums[:-1]) else sum(nums)


# (이름, 항목 글자, 서식 번호)
CORP_FIELDS = [
    ("net", r"결산서상당기순(?:손익|이익)", 1), ("add", r"익금산입", 2), ("sub", r"(?<!이월액)손금산입", 3),
    ("adj", r"차가감소득금액", 4), ("don", r"기부금한도초과액", 5), ("don_c", r"기부금한도초과이월액손금산입", 54),
    ("income", r"각사업연도소득금액", 6), ("loss", r"이월결손금", 7), ("free", r"비과세소득", 8),
    ("ded", r"소득공제", 9), ("base", r"과세표준(?!및|계산|신고)", 10), ("calc", r"산출세액(?!계산)", 12),
    ("due", r"가감계", 21), (MID, r"중간예납세액", 22), ("occ", r"수시부과세액", 23), (WH, r"원천납부세액", 24),
    ("fund", r"외국납부세액", 25), ("sub_pre", r"소계", 26), ("late", r"신고납부전가산세액?", 27),
    ("pre", r"(?<!소)합계", 28), ("extra", r"감면분추가납부세액", 29), ("pay", r"차감납부할세액", 30),
]


def parse_corp(rows: list[str], name: str = "") -> TaxReturn:
    out = TaxReturn(name)
    whole = "".join(_squash(r)[0] for r in rows)
    if "법인세" not in whole or "과세표준" not in whole or \
            not ("세액조정계산서" in whole or "세액신고서" in whole):
        raise ReadError("법인세 과세표준 및 세액조정계산서로 보이지 않습니다")
    out.digits = re.sub(r"\D", "", whole)
    m = re.search(r"20\d\d[.\-년]\d{1,2}[.\-월]\d{1,2}[.일]?[~∼～-](20\d\d)[.\-년]\d{1,2}", whole)
    out.year = int(m[1]) if m else 0
    # 세액조정계산서가 있는 쪽부터 (앞의 신고서 표지와 같은 이름의 항목이 섞이지 않게)
    at = next((i for i, r in enumerate(rows) if "당기순손익" in _squash(r)[0] or "당기순이익" in _squash(r)[0]), 0)
    main = rows[at:] if at else rows
    for key, pat, code in CORP_FIELDS:
        n = _one(main, pat, code)
        if n is not None:
            out.values[key] = (n,)
    # 수입금액: 신고서 표지 → 표준손익계산서 매출액
    for pat in (r"(?<!총)수입금액(?!조정|명세|합계표)", r"매출액"):
        got = next((h[1][0] for h in _hits(rows, pat) if h[1] and h[1][0]), None)
        if got:
            out.values[REV] = (got,)
            break
    if not {"base", "calc", "pay"} & set(out.values):
        raise ReadError("신고서 항목을 찾지 못했습니다")
    return out


INC_FIELDS = [
    ("income", r"종합소득금액(?!및)"), ("ded", r"소득공제(?!명세)"), ("base", r"과세표준(?!확정|신고)"), ("calc", r"산출세액"),
    ("cut", r"세액감면"), ("credit", r"세액공제"), ("penalty", r"가산세(?!액계산|명세)"), ("extra", r"추가납부세액"),
    ("pre", r"기납부세액(?!명세|합계)"), ("pay", r"납부\(환급\)할총세액"),
]


def parse_income(rows: list[str], name: str = "") -> TaxReturn:
    out = TaxReturn(name)
    whole = "".join(_squash(r)[0] for r in rows)
    if "종합소득세" not in whole or "납부계산서" not in whole:
        raise ReadError("종합소득세 신고서로 보이지 않습니다")
    out.digits = re.sub(r"\D", "", whole)
    m = re.search(r"(20\d\d)년?귀속", whole)
    out.year = int(m[1]) if m else 0
    for key, pat in INC_FIELDS:
        n = _one(rows, pat)
        if n is not None:
            out.values[key] = (n,)
    # 사업소득명세서 ⑨ 총수입금액 (사업장마다 한 칸, 쪽이 나뉘면 모두 더함)
    revs = [h[1] for h in _hits(rows, r"⑨총수입금액") if h[1]]
    if revs:
        out.values[REV] = (sum(_total_of(n) for n in revs),)
    else:
        got = next((h[1] for h in _hits(rows, r"총수입금액") if h[1]), None)
        if got:
            out.values[REV] = (_total_of(got),)
    mid = _one(rows, r"중간예납세액")
    if mid is not None:
        out.values[MID] = (mid,)
    total = _one(rows, r"기납부세액합계") or out.values.get("pre", (None,))[0]
    direct = next((h[1][0] for h in _hits(rows, r"원천징수세액(?!및)") if h[1]), None)
    if direct is not None:
        out.values[WH] = (direct,)
    elif total is not None and mid is not None:
        rest = sum(_one(rows, p) or 0 for p in (r"예정신고납부세액", r"예정고지세액", r"수시부과세액"))
        out.values[WH] = (total - mid - rest,)
    if not {"base", "calc", "pay"} & set(out.values):
        raise ReadError("신고서 항목을 찾지 못했습니다")
    return out


def parse_help(rows: list[str]) -> dict[str, int]:
    """홈택스 신고도움서비스에서 분명히 읽히는 금액만."""
    whole = "".join(_squash(r)[0] for r in rows)
    if "신고도움" not in whole and "신고안내" not in whole:
        return {}
    out = {}
    for key, pat in ((REV, r"수입금액(?:총계|합계|총액)|총수입금액"), (MID, r"중간예납세액"),
                     (WH, r"원천(?:징수|납부)(?:된)?세액")):
        got = next((h[1] for h in _hits(rows, pat) if h[1]), None)
        if got:
            out[key] = got[0]
    return out


def corp_tax(year: int, base: int, small: bool = False) -> int:
    """일반 법인 산출세액. 2026년 개시 사업연도부터 구간마다 1%p 인상. small: 성실신고확인대상 소규모 법인."""
    up = 1 if year >= 2026 else 0
    steps = [(200_000_000, 9 + up), (20_000_000_000, 19 + up), (300_000_000_000, 21 + up), (None, 24 + up)]
    if small:
        steps = [(20_000_000_000, 19 + up)] + steps[2:]
    return _steps(steps, base)


def income_tax(base: int) -> int:
    """종합소득 기본세율 (2023년 귀속부터)."""
    return _steps([(14_000_000, 6), (50_000_000, 15), (88_000_000, 24), (150_000_000, 35), (300_000_000, 38),
                   (500_000_000, 40), (1_000_000_000, 42), (None, 45)], base)


def _steps(steps, base: int) -> int:
    total = low = 0
    for top, pct in steps:
        part = (base if top is None else min(base, top)) - low
        if part <= 0:
            break
        total += part * pct
        low = top or 0
    return total // 100


class YearReview(Review):
    """법인세 · 종합소득세 공통 (금액 한 칸)."""
    names: ClassVar[tuple] = ("금액",)
    kind_names: ClassVar[dict] = YEAR_KINDS
    zero_ok: ClassVar[bool] = True

    def count(self, kind):
        return 1

    def _wrong_period(self, r):
        if r.year and r.year != self.period.year:
            return f"신고서는 {r.year}년 귀속입니다. 고른 연도({self.period.year}년)와 다릅니다"
        return ""

    def set_help(self, name: str, values: dict[str, int]) -> None:
        for k, v in values.items():
            self.home_kinds[k] = [v]
            for it in self.items:
                if k in it.kinds:
                    self.home_manual.pop(it.key, None)
        self.home_names = list(dict.fromkeys(self.home_names + [name]))
        miss = [n for k, n in YEAR_KINDS.items() if k not in values]
        self.data_findings = [[INFO, f"{name}: {', '.join(miss)}은 읽지 못했습니다. 있으면 직접 적어 주세요"]] if miss else []

    def link(self, db, client) -> None:
        self.auto = {}
        year = self.period.year
        if client.client_type == "개인" or (client.fiscal_month or 12) == 12:
            total = vat_year(db, client.id, year)
            if total is not None:
                self.auto[REV] = ((total,), "부가세 신고 검토의 1년 과세표준 + 계산서 발급금액")
        for t in db.list_filing_targets(self.tax):
            if t.client_id != client.id:
                continue
            mid = db.filing_records(W.period_key(year, "MID")).get(t.id)
            reg = db.filing_records(W.period_key(year, "REG")).get(t.id)
            if mid is not None and mid.pay_amount:
                self.auto[MID] = ((mid.pay_amount,), "신고 관리의 중간예납 납부 금액")
            elif reg is not None and reg.prepaid_amount:
                self.auto[MID] = ((reg.prepaid_amount,), "신고 관리의 기납부 금액")

    def _check(self, out, name, need, calc, shown) -> None:
        v = self.ret_values
        if all(k in v for k in need) and abs(calc - v[shown][0]) > 10:
            out.append(f"신고서 검산: {name}이 맞지 않습니다 (계산 {calc:,} / 신고서 {v[shown][0]:,}). "
                       "항목을 잘못 읽었을 수도 있으니 신고서와 비교하세요")

    def _g(self, k: str) -> int:
        return self.ret_values.get(k, [0])[0]


def vat_year(db, client_id: int, year: int) -> Optional[int]:
    """부가세 검토에 1년치 신고서가 다 있으면 과세표준 + 면세 계산서 발급금액, 빠진 기간이 있으면 None."""
    total = 0
    for half in ("1기", "2기"):
        final = vat.read(db, "vat", client_id, year, f"{half} 확정")
        parts = [final] if final.get("six") else [vat.read(db, "vat", client_id, year, f"{half} 예정"), final]
        for d in parts:
            v = d.get("ret_values", {})
            if "s_sum" not in v:
                return None
            total += v["s_sum"][0] + v.get("bill_sale", [0])[0]
    return total


class CorpReview(YearReview):
    tax: ClassVar[str] = "법인세"
    code: ClassVar[str] = "corp"
    items: ClassVar[list[Item]] = [
        Item(REV, "수입", "수입금액", (REV,), (REV,),
             help="부가세 과세표준과 비교합니다. 고정자산 매각 · 간주공급 · 영업외수익 등으로 다를 수 있습니다."),
        Item("loss", "공제", "이월결손금 공제", (), ("loss",), help="지난해 신고서의 이월결손금 잔액 안에서 공제했는지 확인합니다."),
        Item(MID, "기납부", "중간예납세액", (MID,), (MID,), help="신고 관리에 적은 중간예납 납부 금액이 있으면 자동으로 채워집니다."),
        Item(WH, "기납부", "원천납부세액", (WH,), (WH,), help="이자 등에서 원천징수된 법인세. 지방소득세는 빼고 적습니다."),
    ]

    def arithmetic(self, client_type=""):
        g, out = self._g, []
        self._check(out, "차가감소득금액", ("net", "add", "sub", "adj"), g("net") + g("add") - g("sub"), "adj")
        self._check(out, "각 사업연도 소득금액", ("adj", "income"), g("adj") + g("don") - g("don_c"), "income")
        if g("income") >= 0:
            self._check(out, "과세표준", ("income", "loss", "base"),
                        max(g("income") - g("loss") - g("free") - g("ded"), 0), "base")
        self._check(out, "기납부세액 소계", (MID, WH, "sub_pre"), g(MID) + g("occ") + g(WH) + g("fund"), "sub_pre")
        self._check(out, "차감납부할세액", ("due", "pre", "pay"), g("due") - g("pre") + g("extra"), "pay")
        return out

    def more_findings(self, client_type):
        out = []
        if client_type == "개인":
            out.append(Finding(WARN, "구분이 개인인 거래처입니다. 종합소득세를 고르세요"))
        base, calc, y = self._g("base"), self._g("calc"), self.period.year
        if "calc" in self.ret_values and base > 0 and y >= 2023 and \
                min(abs(corp_tax(y, base, s) - calc) for s in (False, True)) > 10:
            out.append(Finding(WARN, f"산출세액이 {y}년 일반세율로 계산한 {corp_tax(y, base):,}원과 다릅니다 "
                                     f"(신고서 {calc:,}원). 사업연도가 1년 미만이거나 특례세율이면 정상입니다"))
        return out


class IncomeReview(YearReview):
    tax: ClassVar[str] = "종합소득세"
    code: ClassVar[str] = "inc"
    items: ClassVar[list[Item]] = [
        Item(REV, "수입", "사업소득 총수입금액", (REV,), (REV,),
             help="신고도움서비스의 수입금액이나 부가세 과세표준과 비교합니다. 사업장이 여럿이면 모두 더한 금액입니다."),
        Item(MID, "기납부", "중간예납세액", (MID,), (MID,), help="신고 관리에 적은 중간예납 납부 금액이 있으면 자동으로 채워집니다."),
        Item(WH, "기납부", "원천징수세액", (WH,), (WH,), help="3.3% 사업소득 · 근로 · 이자 등에서 뗀 소득세. 지방소득세는 빼고 적습니다."),
    ]

    def arithmetic(self, client_type=""):
        g, out = self._g, []
        self._check(out, "과세표준", ("income", "ded", "base"), max(g("income") - g("ded"), 0), "base")
        return out

    def more_findings(self, client_type):
        out = []
        if client_type in ("법인", "공익법인"):
            out.append(Finding(WARN, "구분이 법인인 거래처입니다. 법인세를 고르세요"))
        base, calc, y = self._g("base"), self._g("calc"), self.period.year
        if "calc" in self.ret_values and base > 0 and y >= 2023 and abs(income_tax(base) - calc) > 10:
            out.append(Finding(WARN, f"산출세액이 기본세율로 계산한 {income_tax(base):,}원과 다릅니다 (신고서 {calc:,}원). "
                                     "금융소득 비교과세 · 부동산매매업 등이면 정상입니다"))
        return out


# ======================= 화면에서 쓰는 입구 =======================
CLASSES = {c.tax: c for c in (Review, WhtReview, CorpReview, IncomeReview)}
TAXES = list(CLASSES)


def default_year_term(tax: str, today: date) -> tuple[int, str]:
    """오늘 준비하는 신고. 원천세: 10일까지는 지난달 지급분 · 그 뒤에는 이번 달, 법인세·종소세: 6월까지는 전년 귀속."""
    if tax == "부가가치세":
        return vat.current_term(today)
    if tax == "원천세":
        y, m = today.year, today.month
        if today.day <= 10:
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        return y, f"{m}월"
    return (today.year - 1 if today.month <= 6 else today.year), REG


def load(db, client, tax: str, year: int, term: str) -> Review:
    if tax == "부가가치세":
        return vat.load(db, client, year, term)
    cls = CLASSES[tax]
    return vat.fill(cls(FormPeriod(year, term)), vat.read(db, cls.code, client.id, year, term))


def link(db, client, r: Review) -> None:
    if isinstance(r, (WhtReview, YearReview)):
        r.link(db, client)


def blank(r: Review) -> Review:
    return type(r)(r.period)


def add_file(r: Review, path: str, biz_no: str) -> None:
    """파일 하나를 알아보고 넣는다. 못 읽으면 ReadError."""
    from . import taxreturn
    pdf = path.lower().endswith(".pdf")
    if r.tax == "부가가치세":
        read_data, read_ret = (lambda: r.add_home(H.parse_file(path, biz_no))), taxreturn.parse_rows
    elif r.tax == "원천세":
        read_data, read_ret = (lambda: r.add_home(parse_people(path, r.period))), parse_wht
    else:
        read_data, read_ret = None, parse_corp if r.tax == "법인세" else parse_income
    first: Optional[ReadError] = None
    if read_data is not None and not pdf:
        try:
            read_data()
            return
        except ReadError as e:
            first = e
    rows = file_rows(path)
    name = Path(path).name
    if read_data is None:
        got = parse_help(rows)
        whole = "".join(_squash(x)[0] for x in rows)
        if got and "납부계산서" not in whole and "세액조정계산서" not in whole:
            r.set_help(name, got)
            return
    try:
        ret = read_ret(rows, name)
    except ReadError:
        if first is not None:
            raise first from None
        raise
    r.set_return(ret, biz_no)
