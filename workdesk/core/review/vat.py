"""부가가치세 대조(다른 세목의 바탕): 홈택스 집계 ↔ 신고서, 차이 원인 후보, 확인할 점, 저장."""
from __future__ import annotations

import json
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import ClassVar, Optional

from ..autofetch import catalog
from ..autofetch.files import safe_part
from . import hometax as H
from .taxreturn import TaxReturn

Vals = tuple                      # 항목 하나의 값들: (공급가액, 세액) · (인원, 지급액, 소득세) · (금액,)
OK, DIFF, NO_HOME, NO_RET, EMPTY = "일치", "차이", "자료 없음", "신고서 없음", "-"
WARN, INFO = "확인", "참고"


@dataclass(frozen=True)
class Item:
    key: str
    side: str
    title: str
    kinds: tuple[str, ...]           # 더할 홈택스 자료
    fields: tuple[str, ...]          # 더할 신고서 칸
    by_total: bool = False           # 공급가액+세액 합계로 비교 (홈택스에 합계만 있는 카드 매출)
    help: str = ""
    only: int = -1                   # 값 하나만 쓰는 항목이면 그 칸 번호


ITEMS: list[Item] = [
    Item("s_inv", "매출", "세금계산서 (과세)", (H.INV_SALE,), ("s_inv",),
         help="신고서에는 종이세금계산서도 들어가므로 신고서가 더 클 수 있습니다."),
    Item("s_inv0", "매출", "세금계산서 (영세율)", (H.INV_SALE_ZERO,), ("s_inv0",)),
    Item("s_card", "매출", "신용카드 · 현금영수증", (H.CARD_SALE, H.CASH_SALE), ("s_card",), True,
         help="공급가액과 세액을 더한 금액으로 비교합니다. 세금계산서를 발급하고 카드로 받은 금액과 면세 매출은 신고서에서 빠집니다."),
    Item("bill_sale", "매출", "계산서 (면세)", (H.BILL_SALE,), ("bill_sale",)),
    Item("p_inv", "매입", "세금계산서 (일반 + 고정자산)", (H.INV_BUY,), ("p_inv", "p_fixed"),
         help="불공제분도 포함한 금액입니다. 종이세금계산서가 있으면 신고서가 더 클 수 있습니다."),
    Item("p_card", "매입", "신용카드 · 현금영수증 (공제)", (H.CARD_BUY, H.CASH_BUY), ("c_inv", "c_fixed"),
         help="홈택스에서 '공제'로 된 것만 더합니다. 미등록 카드 사용분은 신고서에만 있습니다."),
    Item("bill_buy", "매입", "계산서 (면세)", (H.BILL_BUY,), ("bill_buy",)),
    Item("prenotice", "세액", "예정고지세액", (), ("prenotice",), only=1,
         help="홈택스에서 확인한 고지세액을 홈택스 세액 칸에 직접 적습니다."),
]
ITEM = {i.key: i for i in ITEMS}


# ---------------- 신고 기간 ----------------
@dataclass(frozen=True)
class Period:
    year: int
    term: str                        # 1기 예정 · 1기 확정 · 2기 예정 · 2기 확정
    six: bool = False                # 확정: 6개월 전체 (예정신고를 하지 않은 개인·소규모 법인)

    @property
    def half(self) -> int:
        return int(self.term[0])

    @property
    def is_final(self) -> bool:
        return self.term.endswith("확정")

    @property
    def months(self) -> tuple[int, int]:
        base = 1 if self.half == 1 else 7
        if not self.is_final:
            return base, base + 2
        return (base if self.six else base + 3), base + 5

    @property
    def start(self) -> date:
        return date(self.year, self.months[0], 1)

    @property
    def end(self) -> date:
        m = self.months[1]
        return date(self.year, m, monthrange(self.year, m)[1])

    @property
    def label(self) -> str:
        return f"{self.year}년 {self.term} ({self.months[0]}~{self.months[1]}월)"


def current_term(today: date) -> tuple[int, str]:
    """오늘 준비하는 신고: 분기가 끝난 다음 달까지는 그 분기, 그 밖에는 지금 분기."""
    y, m = (today.year, today.month) if today.month not in (1, 4, 7, 10) else \
        (today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1)
    return y, catalog.VAT_TERMS[(m - 1) // 3]


# ---------------- 한 건의 검토 ----------------
@dataclass
class Finding:
    level: str
    text: str


@dataclass
class Line:
    item: Item
    home: Optional[Vals]
    ret: Optional[Vals]
    status: str
    diff: Vals = ()                  # 신고서 − 홈택스
    lacking: str = ""                # 아직 넣지 않은 홈택스 자료


@dataclass
class Review:
    """부가가치세 검토. 다른 세목(forms.py)은 이 클래스를 이어받아 항목과 검산만 바꾼다."""
    period: Period
    home_kinds: dict[str, list[int]] = field(default_factory=dict)   # 종류 → [공급가액, 세액, 건수]
    home_manual: dict[str, list[int]] = field(default_factory=dict)  # 직접 고친 값
    ret_values: dict[str, list[int]] = field(default_factory=dict)   # 신고서 칸 → [금액, 세액]
    ret_manual: dict[str, list[int]] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    checked: list[str] = field(default_factory=list)
    home_names: list[str] = field(default_factory=list)
    ret_name: str = ""
    data_findings: list[list[str]] = field(default_factory=list)     # 자료를 읽을 때 나온 확인할 점
    ret_findings: list[list[str]] = field(default_factory=list)
    # 저장하지 않음 (프로그램을 켜 둔 동안만): 거래 목록
    files: list[H.HomeFile] = field(default_factory=list)
    txs: list[H.Tx] = field(default_factory=list)
    auto: dict[str, tuple] = field(default_factory=dict)             # 항목 → (값들, 출처): OFFICE의 다른 기록에서

    tax: ClassVar[str] = "부가가치세"
    code: ClassVar[str] = "vat"
    items: ClassVar[list[Item]] = ITEMS
    names: ClassVar[tuple] = ("공급가액", "세액")
    source: ClassVar[str] = "홈택스"
    kind_names: ClassVar[dict] = H.KIND_NAMES
    zero_ok: ClassVar[bool] = False      # 신고서가 0이고 대조할 자료가 없으면 '자료 없음' 대신 '-'

    # ---- 자료 넣기 ----
    def add_home(self, f: H.HomeFile) -> None:
        self.files = [x for x in self.files if x.name != f.name] + [f]
        self.refresh_home()

    def refresh_home(self) -> None:
        if not self.files:
            return
        p = self.period
        rows, dup = H.merge(self.files)
        inside = [t for t in rows if p.start <= t.day <= p.end]
        self.txs = inside
        kinds = {k for f in self.files for k in f.kinds}
        for k in kinds:
            self.home_kinds[k] = self._total([t for t in inside if t.kind == k])
            for it in self.items:
                if k in it.kinds:
                    self.home_manual.pop(it.key, None)
        self.home_names = list(dict.fromkeys([n for n in self.home_names if n not in {f.name for f in self.files}]
                                             + [f.name for f in self.files]))
        out: list[list[str]] = [[INFO, f"{f.name}: {w}"] for f in self.files for w in f.warns]
        if dup:
            out.append([INFO, f"여러 파일에 겹쳐 있는 {dup}건은 한 번만 더했습니다"])
        outside = [t for t in rows if not p.start <= t.day <= p.end]
        if outside:
            amt = sum(t.supply for t in outside)
            out.append([WARN, f"신고 기간({p.start:%m/%d}~{p.end:%m/%d}) 밖의 {len(outside)}건({amt:,}원)은 뺐습니다"])
        for t in inside:
            if t.kind in (H.INV_SALE, H.INV_SALE_ZERO, H.INV_BUY) and t.issued and _late(t.day, t.issued):
                out.append([WARN, f"발급기한이 지난 세금계산서일 수 있습니다: {_tx(t)} · 발급 {t.issued:%m/%d} "
                                  f"(다음 달 10일 기준, 휴일이면 늦춰짐 · 가산세 확인)"])
        self.data_findings = out

    def _total(self, rows: list[H.Tx]) -> list[int]:
        return [sum(t.supply for t in rows), sum(t.tax for t in rows), len(rows)]

    def count(self, kind: str) -> int:
        return self.home_kinds[kind][2]

    def _wrong_period(self, r: TaxReturn) -> str:
        if r.year and (r.year, r.half) != (self.period.year, self.period.half):
            return f"신고서는 {r.year}년 {r.half}기입니다. 고른 기간({self.period.label})과 다릅니다"
        return ""

    def set_return(self, r: TaxReturn, biz_no: str) -> None:
        self.ret_values = {k: list(v) for k, v in r.values.items()}
        self.ret_manual = {}
        self.ret_name = r.name
        out: list[list[str]] = []
        if biz_no and biz_no not in r.digits:
            out.append([WARN, "신고서에서 이 거래처의 사업자번호를 찾지 못했습니다. 다른 거래처 신고서가 아닌지 확인하세요"])
        if self._wrong_period(r):
            out.append([WARN, self._wrong_period(r)])
        miss = [it.title for it in self.items if not any(f in r.values for f in it.fields)]
        if miss:
            out.append([WARN, "신고서에서 읽지 못한 항목이 있습니다. 직접 적어 주세요: " + ", ".join(miss)])
        self.ret_findings = out

    # ---- 대조 ----
    def home_of(self, it: Item) -> Optional[Vals]:
        if it.key in self.home_manual:
            return tuple(self.home_manual[it.key])
        got = [self.home_kinds[k] for k in it.kinds if k in self.home_kinds]
        if got:
            return self._sum(got)
        return tuple(self.auto[it.key][0]) if it.key in self.auto else None

    def _sum(self, got: list) -> Vals:
        return tuple(sum(g[i] for g in got) for i in range(len(self.names)))

    def ret_of(self, it: Item) -> Optional[Vals]:
        if it.key in self.ret_manual:
            return tuple(self.ret_manual[it.key])
        got = [self.ret_values[f] for f in it.fields if f in self.ret_values]
        return self._sum(got) if got else None

    def lines(self) -> list[Line]:
        out = []
        for it in self.items:
            h, r = self.home_of(it), self.ret_of(it)
            lack = "" if it.key in self.home_manual or h is None else \
                " · ".join(self.kind_names[k] for k in it.kinds if k not in self.home_kinds) if self.home_kinds else ""
            if h is None or r is None:
                blank = not any(h or r or ())
                st = EMPTY if h is None and r is None else (EMPTY if blank and (self.zero_ok or not it.kinds) else
                                                            NO_HOME if h is None else NO_RET)
                out.append(Line(it, h, r, st, lacking=lack))
                continue
            d = tuple(x - y for x, y in zip(r, h))
            same = abs(sum(d)) <= 10 if it.by_total else not any(d)
            out.append(Line(it, h, r, OK if same else DIFF, d, lack))
        return out

    def findings(self, client_type: str = "") -> list[Finding]:
        out: list[Finding] = []
        for ln in self.lines():
            if ln.status == DIFF:
                up, down = any(x > 0 for x in ln.diff), any(x < 0 for x in ln.diff)
                side = "항목마다 크고 작음이 다릅니다" if up and down else \
                    "신고서가 더 큽니다" if up else "신고서가 더 작습니다"
                nums = " · ".join(f"{n} {x:+,}" for n, x in zip(self.names, ln.diff) if x)
                txt = f"{ln.item.side} {ln.item.title}: {nums} — {side}"
                if ln.lacking:
                    txt += f" (아직 넣지 않은 자료: {ln.lacking})"
                out.append(Finding(WARN, txt))
                out += [Finding(INFO, "   " + c) for c in self.candidates(ln)]
        out += [Finding(WARN, t) for t in self.arithmetic(client_type)]
        out += [Finding(*f) for f in self.ret_findings + self.data_findings]
        out += self.more_findings(client_type)
        return sorted(out, key=lambda f: f.level != WARN and not f.text.startswith("   ")) if out else out

    def more_findings(self, client_type: str) -> list[Finding]:
        return []

    def candidates(self, ln: Line) -> list[str]:
        """차이 금액과 딱 맞는 거래 (빠짐 · 두 번 넣음 · 음수를 양수로 넣음)."""
        d = ln.diff[self.names.index("지급액") if "지급액" in self.names else 0]
        rows = [t for t in self.txs if t.kind in ln.item.kinds and t.kind != H.CARD_SALE and t.supply]
        if not d or not rows or ln.item.by_total:
            return []
        one = [t for t in rows if t.supply == -d]
        if one:
            return [f"신고서에서 빠졌을 수 있음: {_tx(t)}" for t in one[:3]]
        twice = [t for t in rows if t.supply == d]
        if twice:
            return [f"신고서에 두 번 들어갔을 수 있음: {_tx(t)}" for t in twice[:3]]
        sign = [t for t in rows if t.supply < 0 and -2 * t.supply == d]
        if sign:
            return [f"마이너스 세금계산서를 양수로 넣었을 수 있음: {_tx(t)}" for t in sign[:3]]
        if len(rows) <= 400:
            pairs = [c for c in combinations(rows, 2) if c[0].supply + c[1].supply == -d]
            if len(pairs) == 1:                      # 여러 조합이 맞으면 우연일 수 있어 보여주지 않음
                a, b = pairs[0]
                return [f"두 건을 더하면 차이와 같음 (신고서에서 빠졌는지 확인): {_tx(a)} / {_tx(b)}"]
        return []

    def arithmetic(self, client_type: str = "") -> list[str]:
        """신고서 자체 검산."""
        v = {k: tuple(x) for k, x in self.ret_values.items()}
        tax = lambda k: v.get(k, (0, 0))[1]  # noqa: E731
        out = []

        def check(name: str, need: tuple[str, ...], calc: int, shown: int) -> None:
            if all(k in v for k in need) and abs(calc - shown) > 10:
                out.append(f"신고서 검산: {name}이 맞지 않습니다 (계산 {calc:,} / 신고서 {shown:,}). "
                           f"항목을 잘못 읽었을 수도 있으니 신고서와 비교하세요")
        check("매출세액 합계", ("s_inv", "s_card", "s_sum"),
              sum(tax(k) for k in ("s_inv", "s_buyer", "s_card", "s_etc", "s_miss", "s_bad")), tax("s_sum"))
        check("매입세액 합계", ("p_inv", "p_fixed", "p_etc", "p_sum"),
              tax("p_inv") - tax("p_defer") + sum(tax(k) for k in ("p_fixed", "p_miss", "p_buyer", "p_etc")),
              tax("p_sum"))
        check("매입세액 차감계", ("p_sum", "p_no", "p_net"), tax("p_sum") - tax("p_no"), tax("p_net"))
        check("납부(환급)세액", ("s_sum", "p_net", "pay"), tax("s_sum") - tax("p_net"), abs(tax("pay"))
              if tax("s_sum") >= tax("p_net") else -abs(tax("pay")))
        for k, name in (("s_inv", "매출 세금계산서"), ("s_card", "신용카드 · 현금영수증 매출"), ("s_etc", "기타 매출")):
            if k in v and abs(v[k][0] * 0.1 - v[k][1]) > 1000:
                out.append(f"신고서 검산: {name} 세액이 공급가액의 10%와 {v[k][1] - round(v[k][0] * 0.1):+,}원 차이 납니다")
        if client_type in ("법인", "공익법인") and tax("card_credit"):
            out.append(f"법인인데 신용카드매출전표 발행공제 {tax('card_credit'):,}원이 들어 있습니다 (개인사업자만 대상)")
        return out

    # ---- 저장 ----
    _SAVE = ("home_kinds", "home_manual", "ret_values", "ret_manual", "notes", "checked", "home_names", "ret_name",
             "data_findings", "ret_findings")

    def dump(self) -> str:
        d = {k: getattr(self, k) for k in self._SAVE}
        d["six"] = self.period.six
        return json.dumps(d, ensure_ascii=False)

    @property
    def is_empty(self) -> bool:
        return not (self.home_kinds or self.home_manual or self.ret_values or self.ret_manual or self.notes
                    or self.checked)


def _late(day: date, issued: date) -> bool:
    y, m = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return issued > date(y, m, 10)


def _tx(t: H.Tx) -> str:
    return f"{t.day:%m/%d} {t.partner or t.partner_no} {t.supply:,}원"


def _key(code: str, client_id: int, year: int, term: str) -> str:
    return f"review.{code}.{client_id}.{year}.{term}"


def read(db, code: str, client_id: int, year: int, term: str) -> dict:
    """저장해 둔 검토 기록 그대로 (없으면 빈 dict)."""
    raw = db.get_setting(_key(code, client_id, year, term), "")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def fill(r: Review, d: dict) -> Review:
    for k in Review._SAVE:
        if k in d:
            setattr(r, k, d[k])
    return r


def load(db, client, year: int, term: str) -> Review:
    d = read(db, "vat", client.id, year, term)
    six = bool(d.get("six", client.client_type == "개인")) and term.endswith("확정")
    return fill(Review(Period(year, term, six)), d)


def save(db, client_id: int, r: Review) -> None:
    key = _key(r.code, client_id, r.period.year, r.period.term)
    text = "" if r.is_empty else r.dump()
    if db.get_setting(key, "") != text:
        db.set_setting(key, text)


def partners(txs: list[H.Tx]) -> list[tuple[str, str, str, int, int, int]]:
    """세금계산서·계산서 거래처별 합계 (종류, 상호, 사업자번호, 건수, 공급가액, 세액)."""
    acc: dict = defaultdict(lambda: ["", 0, 0, 0])
    for t in txs:
        if t.kind in (H.CARD_SALE, H.CASH_SALE):
            continue
        a = acc[(t.kind, t.partner_no or t.partner)]
        a[0] = t.partner or a[0]
        a[1] += 1
        a[2] += t.supply
        a[3] += t.tax
    order = list(H.KIND_NAMES)
    return [(H.KIND_NAMES[k], a[0], no, a[1], a[2], a[3])
            for (k, no), a in sorted(acc.items(), key=lambda x: (order.index(x[0][0]), -x[1][2]))]


def find_autofetch(root: str | Path, client_name: str, year: int, term: str, tax: str = "부가가치세") -> list[Path]:
    """자동 발급 폴더에서 이 거래처·기간의 신고서와 신고자료 (서류마다 가장 최근 것)."""
    if tax == "부가가치세":
        label = catalog.Period(year, vat_term=term).label("vat")
    elif tax == "원천세":
        if not term.endswith("월"):
            return []
        label = catalog.Period(year, int(term[:-1])).label("month")
    else:
        label = str(year)
    head = f"{safe_part(client_name)}_{label}_"
    # 신고자료 폴더에는 여러 세목이 함께 있으므로 이 세목의 서류 이름만
    docs = {d.label for d in catalog.DOCS if d.group == catalog.DATA_FOLDER
            and (d.period == "vat" if tax == "부가가치세" else tax in d.label)}
    best: dict[tuple[str, str], Path] = {}
    for folder in (tax, catalog.DATA_FOLDER):
        base = Path(root) / folder
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.suffix.lower() not in (".pdf", ".xls", ".xlsx", ".csv") or not p.name.startswith(head) \
                    or "납부서" in p.name or "접수증" in p.name:
                continue
            doc = p.stem[len(head):].rsplit("_", 1)[0]
            if folder == catalog.DATA_FOLDER and not any(doc.startswith(d) for d in docs):
                continue
            k = (folder, doc)
            if k not in best or p.stat().st_mtime > best[k].stat().st_mtime:
                best[k] = p
    return sorted(best.values())
