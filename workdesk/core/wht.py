"""신고 관리 · 원천세: 신고 리스트(거래처에서 체크 + 직접 추가)와 그 달 기록, 세목별 그 달 마감일."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import filings as F
from .models import Client, FilingRecord, FilingTarget

KINDS = ["근로", "일용", "사업", "퇴직", "기타", "이자배당"]
STEPS = [("filed", "신고"), ("delivered", "전달"), ("paid", "납부")]
# 거래처 정보의 소득 종류 → 원천세 화면의 체크 항목 (처음 보일 때 미리 체크)
_FROM_CLIENT = {"근로(상용)": "근로", "일용": "일용", "사업": "사업", "기타": "기타", "이자배당": "이자배당"}
PAYDAY_DAYS = [f"{d}" for d in range(1, 32)] + ["말일"]
NEXT_MONTH = "익"           # 급여일 앞에 붙으면 익월 (예: '익10' = 익월 10일, '익말일' = 익월 말일)
PAYDAY_CHOICES = [""] + PAYDAY_DAYS + [NEXT_MONTH + d for d in PAYDAY_DAYS]


def split_payday(v: str) -> tuple[bool, str]:
    """급여일 → (익월인지, 날: '1'~'31' · '말일' · '')."""
    v = (v or "").strip()
    if v.startswith(NEXT_MONTH):
        return True, v[len(NEXT_MONTH):]
    return False, v


def join_payday(next_month: bool, day: str) -> str:
    if not day:
        return ""
    return (NEXT_MONTH if next_month else "") + day


def payday_text(v: str) -> str:
    nxt, day = split_payday(v)
    if not day:
        return ""
    text = "말일" if day == "말일" else f"{day}일"
    return f"익월 {text}" if nxt else text


def default_kinds(c: Client) -> list[str]:
    have = {_FROM_CLIENT[k] for k in (c.income_types or []) if k in _FROM_CLIENT}
    return [k for k in KINDS if k in have]


@dataclass
class WhtRow:
    """원천세 신고 리스트의 한 줄 (거래처에서 체크했거나 직접 추가한 업체) + 그 달 기록."""
    target: FilingTarget
    client: Optional[Client]
    record: FilingRecord
    saved: bool               # 이 달 기록이 저장돼 있는지 (아니면 아무것도 체크 안 된 빈 상태)
    half_off: bool = False    # 반기 신고 업체의 신고 달(1·7월)이 아닌 달: 소득 체크만, 신고·전달·납부 없음 · 집계 안 함

    @property
    def name(self) -> str:
        return self.client.name if self.client else self.target.name

    @property
    def rep_name(self) -> str:
        return self.client.rep_name if self.client else self.target.rep_name

    @property
    def payday(self) -> str:
        return self.target.pay_day

    @property
    def manual(self) -> bool:
        return self.client is None

    @property
    def excluded(self) -> bool:
        return self.record.excluded

    @property
    def done(self) -> bool:
        r = self.record
        return r.filed and r.delivered and r.paid


HALF_WHT = F.HALF_WHT
HALF_MONTHS = (1, 7)          # 반기 원천세는 1월(7~12월분)·7월(1~6월분)에만 신고


def is_half_off_month(c: Optional[Client], month: str) -> bool:
    """원천세 신고유형이 반기인 거래처이고, 그 달이 반기 신고 달(1·7월)이 아니면 True."""
    return bool(c is not None and c.wht_type in HALF_WHT and int(month[5:7]) not in HALF_MONTHS)


# ---------------- 거래처 정보로 신고 리스트에 자동으로 올리기 ----------------
AUTO_TAXES = ("원천세", "부가가치세", "면세", "법인세", "종합소득세")


def auto_reason(c: Client, tax: str) -> str:
    """거래처가 그 세목 리스트에 자동으로 올라오지 않는 이유 ('' 이면 올라옴)."""
    if c.status not in F.ACTIVE_STATUSES:
        return f"상태가 {c.status}"
    if tax == "원천세":
        return "원천신고유형이 신고안함" if c.wht_type == "신고안함" else ""
    if tax == "부가가치세":
        if c.client_type == "공익법인":
            return "공익법인"
        return "부가세 구분이 면세" if c.vat_type == "면세" else ""
    if tax == "면세":            # 면세 사업장현황신고: 면세 개인사업자
        if c.client_type in F.CORP_TYPES:
            return f"구분이 {c.client_type} (사업장현황신고는 개인사업자)"
        return "" if c.vat_type == "면세" else f"부가세 구분이 {c.vat_type or '미지정'}"
    if tax == "법인세":
        return "" if c.client_type in F.CORP_TYPES else f"구분이 {c.client_type or '미지정'}"
    if tax == "종합소득세":
        return "" if c.client_type == "개인" else f"구분이 {c.client_type or '미지정'}"
    return "자동 대상 세목이 아님"


def auto_eligible(c: Client, tax: str) -> bool:
    """원천세: 신고안함이 아니면 / 부가가치세: 면세·공익법인 제외 / 면세: 면세 개인사업자 /
    법인세: 법인(공익법인 포함) / 종합소득세: 개인.
    모두 상태가 기장·신고대리인 거래처만."""
    return tax in AUTO_TAXES and not auto_reason(c, tax)


def sync_auto_targets(db, tax: str, clients: Optional[list] = None) -> None:
    """자동 대상 거래처 중 리스트 대상(급여일·기록을 붙이는 줄)이 아직 없는 곳은 만든다. 지우지는 않는다."""
    if tax not in AUTO_TAXES:
        return
    clients = db.list_clients() if clients is None else clients
    have = {t.client_id for t in db.list_filing_targets(tax) if t.client_id}
    for c in clients:
        if c.id not in have and auto_eligible(c, tax):
            db.save_filing_target(FilingTarget(tax=tax, client_id=c.id))


def rows_for_month(db, month: str, tax: str = "원천세", half_filter: bool = True) -> list[WhtRow]:
    """그 세목 신고 리스트와 그 달 기록. 집계 제외 줄은 맨 뒤로.

    - 원천세 · 부가가치세 · 법인세 · 종합소득세: 거래처 정보로 자동 (auto_eligible) + 직접 추가한 업체
    - 원천세: 신고유형이 반기인 거래처도 매달 리스트에 올라오지만(소득 체크 → 지급명세서),
      1월·7월이 아닌 달은 half_off 로 표시해 신고·전달·납부를 받지 않고 집계에서 뺀다. 이런 줄은 집계되는 줄 아래로.
      (half_filter 는 예전 호출과의 호환을 위해 남겨 둔 인자로, 이제 줄을 거르지 않는다)
    """
    client_list = db.list_clients()
    clients = {c.id: c for c in client_list}
    sync_auto_targets(db, tax, client_list)
    recs = db.filing_records(month)
    out = []
    seen = set()
    for t in db.list_filing_targets(tax):
        c = clients.get(t.client_id) if t.client_id else None
        if t.client_id and c is None:
            continue
        if c is not None and tax in AUTO_TAXES:
            if not auto_eligible(c, tax) or c.id in seen:
                continue
            seen.add(c.id)
        rec = recs.get(t.id)
        saved = rec is not None
        if rec is None:
            # 소득 종류(근로·일용·사업 …)는 그 달에 직접 체크한다 (거래처 등록의 소득 종류로 미리 체크하지 않음)
            rec = FilingRecord(target_id=t.id, month=month, kinds=[])
        out.append(WhtRow(t, c, rec, saved, half_off=tax == "원천세" and is_half_off_month(c, month)))
    out.sort(key=lambda r: (r.excluded, r.half_off, "".join(r.name.split()).casefold()))
    return out


@dataclass
class WhtSummary:
    total: int = 0
    filed: int = 0
    delivered: int = 0
    paid: int = 0
    done: int = 0
    excluded: int = 0
    half_off: int = 0         # 반기 업체 (신고 달이 아니라 집계 안 함)


def summarize(rows: list[WhtRow]) -> WhtSummary:
    """집계에서 제외한 줄과 반기 업체의 신고 달이 아닌 줄은 세지 않는다."""
    s = WhtSummary()
    for r in rows:
        if r.excluded:
            s.excluded += 1
            continue
        if r.half_off:
            s.half_off += 1
            continue
        s.total += 1
        s.filed += r.record.filed
        s.delivered += r.record.delivered
        s.paid += r.record.paid
        s.done += r.done
    return s


# ---------------- 보드: 세목별 그 달 마감일 ----------------
def deadlines(month: str) -> dict[str, list[tuple[date, str]]]:
    """세목 → [(마감일, 무엇)] (그 달에 마감이 있는 것만, 주말이면 다음 월요일)."""
    y, m = int(month[:4]), int(month[5:7])
    d = F._due      # (y, m, day|None) → 주말 보정된 날짜
    out: dict[str, list[tuple[date, str]]] = {t: [] for t in F.TAXES}
    out["원천세"].append((d(y, m, 10), "매월 신고" + (" · 반기 신고" if m in (1, 7) else "")))
    ps = []
    if m == 2:
        ps.append((d(y, 2, None), "이자·배당·기타 연간 지급명세서"))
    if m == 3:
        ps.append((d(y, 3, 10), "근로·사업·퇴직 연간 지급명세서"))
    ps.append((d(y, m, None), "일용·간이지급명세서" + (" (근로 반기 포함)" if m in (1, 7) else "")))
    out["지급명세서"] = sorted(ps)
    if m in (1, 4, 7, 10):
        out["부가가치세"].append((d(y, m, 25), {1: "2기 확정", 4: "1기 예정", 7: "1기 확정", 10: "2기 예정"}[m]))
    if m == 2:
        out["면세"].append((d(y, 2, 10), "사업장현황신고"))
    if m == 3:
        out["법인세"].append((d(y, 3, None), "12월 결산 정기신고"))
    if m == 8:
        out["법인세"].append((d(y, 8, None), "12월 결산 중간예납"))
    if m == 5:
        out["종합소득세"].append((d(y, 5, None), "확정신고"))
    if m == 6:
        out["종합소득세"].append((d(y, 6, None), "성실신고확인 대상"))
    return out


def first_deadline(month: str, tax: str) -> Optional[tuple[date, str]]:
    lst = deadlines(month).get(tax) or []
    return lst[0] if lst else None


# ---------------- 지급명세서 (월별: 간이지급명세서 · 일용근로소득) ----------------
PS_KINDS = ["근로", "일용", "사업", "기타"]      # 원천세에서 이 소득을 체크하면 같은 달 지급명세서 월별에 자동으로


def _key(client: Optional[Client], name: str) -> tuple:
    return ("c", client.id) if client is not None else ("n", "".join(name.split()).casefold())


@dataclass
class PsRow:
    """지급명세서 월별 리스트의 한 줄.

    derived: 원천세 리스트에서 근로·일용·사업·기타를 체크해 자동으로 올라온 줄 (소득 종류는 원천세 체크를 따름)
    target: 지급명세서 리스트의 대상 (자동으로 올라온 줄은 처음 체크할 때 만들어짐)
    kinds: 신고 대상 소득 (자동 줄은 원천세에서 체크한 소득) / record.kinds: 그중 제출을 체크한 소득
    """
    name: str
    rep_name: str
    client: Optional[Client]
    target: Optional[FilingTarget]
    record: FilingRecord
    derived: bool
    wht_kinds: list

    @property
    def kinds(self) -> list:
        """신고 대상 소득: 자동 줄은 원천세에서 체크한 소득, 직접 넣은 줄은 거래처 소득 종류 + 체크한 소득."""
        if self.derived:
            return list(self.wht_kinds)
        have = set(self.record.kinds) | set(default_kinds(self.client) if self.client else [])
        return [k for k in PS_KINDS if k in have]

    @property
    def submitted(self) -> list:
        """신고 대상 소득 중 제출을 체크한 것."""
        return [k for k in self.kinds if k in self.record.kinds]

    @property
    def excluded(self) -> bool:
        return self.record.excluded

    @property
    def done(self) -> bool:
        """신고 대상 소득을 모두 제출 체크 (대상 소득이 없으면 근로내용 체크)."""
        ks = self.kinds
        return set(ks) <= set(self.record.kinds) if ks else self.record.filed


def ps_rows_for_month(db, month: str) -> list[PsRow]:
    """그 달 지급명세서 월별 리스트: 원천세에서 근로·일용·사업·기타를 체크한 업체(자동) + 지급명세서 리스트(체크·직접 추가)."""
    clients = {c.id: c for c in db.list_clients()}
    recs = db.filing_records(month)
    own = {}
    for t in db.list_filing_targets("지급명세서"):
        c = clients.get(t.client_id) if t.client_id else None
        if t.client_id and c is None:
            continue
        own[_key(c, t.name)] = (t, c)
    out: list[PsRow] = []
    used = set()
    # 반기 원천세 업체도 일용·사업·기타 간이지급명세서는 매월 내므로, 여기서는 반기 거르기를 하지 않는다
    for w in rows_for_month(db, month, "원천세", half_filter=False):
        kinds = [k for k in w.record.kinds if k in PS_KINDS]
        if not kinds:
            continue
        k = _key(w.client, w.name)
        t = own.get(k, (None, None))[0]
        used.add(k)
        rec = recs.get(t.id) if t else None
        rec = rec or FilingRecord(target_id=t.id if t else 0, month=month)
        out.append(PsRow(w.name, w.rep_name, w.client, t, rec, True, kinds))
    for k, (t, c) in own.items():
        if k in used:
            continue
        rec = recs.get(t.id)
        if rec is None:
            rec = FilingRecord(target_id=t.id, month=month)
        out.append(PsRow(c.name if c else t.name, c.rep_name if c else t.rep_name, c, t, rec, False, []))
    out.sort(key=lambda r: (r.excluded, "".join(r.name.split()).casefold()))
    return out


def ensure_ps_target(db, row: PsRow) -> FilingTarget:
    """자동으로 올라온 줄을 처음 고칠 때 지급명세서 리스트 대상을 만든다."""
    if row.target is None:
        t = FilingTarget(tax="지급명세서", client_id=row.client.id if row.client else None,
                         name="" if row.client else row.name, rep_name="" if row.client else row.rep_name)
        db.save_filing_target(t)
        row.target = t
        row.record.target_id = t.id
    return row.target


@dataclass
class PsSummary:
    total: int = 0            # 업체 수
    filed: int = 0            # 근로내용 체크
    excluded: int = 0
    kind_total: dict = field(default_factory=lambda: {k: 0 for k in PS_KINDS})   # 소득별 신고 대상 수
    kind_done: dict = field(default_factory=lambda: {k: 0 for k in PS_KINDS})    # 소득별 제출 체크 수

    @property
    def targets(self) -> int:
        """신고 대상 건수 (근로 · 일용 · 사업 · 기타를 모두 더한 수)."""
        return sum(self.kind_total.values())

    @property
    def submitted(self) -> int:
        return sum(self.kind_done.values())


def ps_summarize(rows: list[PsRow]) -> PsSummary:
    s = PsSummary()
    for r in rows:
        if r.excluded:
            s.excluded += 1
            continue
        s.total += 1
        s.filed += r.record.filed
        for k in r.kinds:
            s.kind_total[k] += 1
            s.kind_done[k] += k in r.record.kinds
    return s


# ---------------- 지급명세서 (연간) ----------------
PS_ANNUAL_KINDS = ["근로", "의료비", "사업", "기타", "퇴직", "이자배당"]


def annual_key(year: int) -> str:
    """연간 지급명세서 기록을 저장하는 month 칸 값 (월별 기록 'YYYY-MM' 과 겹치지 않게)."""
    return f"{year}-AN"


def annual_months(year: int) -> list[str]:
    """그 귀속연도의 월별 신고 달: 2월(1월 지급분) ~ 다음 해 1월(12월 지급분)."""
    return [f"{year}-{m:02d}" for m in range(2, 13)] + [f"{year + 1}-01"]


@dataclass
class PsAnnualRow:
    """연간 지급명세서 리스트의 한 줄: 그 귀속연도 월별 리스트에 한 번이라도 신고내역이 있던 업체."""
    name: str
    rep_name: str
    client: Optional[Client]
    target: Optional[FilingTarget]
    record: FilingRecord        # kinds = 연간 제출을 체크한 소득 (근로·의료비·사업·기타·퇴직·이자배당)
    months: list                # 신고내역이 있던 월별 신고 달 ('YYYY-MM')
    monthly_kinds: list         # 월별에서 나온 소득 종류 (근로·일용·사업·기타)


def _has_history(r: PsRow) -> bool:
    return not r.excluded and bool(r.kinds or r.record.filed)


def ps_annual_rows(db, year: int, upto: Optional[str] = None) -> list[PsAnnualRow]:
    """year 귀속 연간 지급명세서 리스트. 월별(2월~다음 해 1월 신고분)에 한 번이라도 신고내역이 있으면 올라온다.

    upto: 이 달('YYYY-MM')까지의 월별만 본다 (기본: 이번 달). 아직 오지 않은 달은 세지 않는다.
    """
    if upto is None:
        upto = f"{date.today():%Y-%m}"
    found: dict = {}
    for month in annual_months(year):
        if month > upto:
            break
        for r in ps_rows_for_month(db, month):
            if not _has_history(r):
                continue
            k = _key(r.client, r.name)
            e = found.setdefault(k, {"row": r, "months": [], "kinds": set()})
            if e["row"].target is None and r.target is not None:
                e["row"] = r
            e["months"].append(month)
            e["kinds"].update(r.kinds)
    # 연간 기록이 이미 있는 대상도 남겨 둔다 (월별 체크를 나중에 풀었어도)
    recs = db.filing_records(annual_key(year))
    clients = {c.id: c for c in db.list_clients()}
    targets = {}
    for t in db.list_filing_targets("지급명세서"):
        c = clients.get(t.client_id) if t.client_id else None
        if t.client_id and c is None:
            continue
        targets[_key(c, t.name)] = (t, c)
    for k, (t, c) in targets.items():
        if k not in found and t.id in recs and recs[t.id].kinds:
            found[k] = {"row": PsRow(c.name if c else t.name, c.rep_name if c else t.rep_name, c, t,
                                     FilingRecord(target_id=t.id), False, []), "months": [], "kinds": set()}
    out = []
    for k, e in found.items():
        r = e["row"]
        t = r.target or targets.get(k, (None, None))[0]
        rec = recs.get(t.id) if t else None
        rec = rec or FilingRecord(target_id=t.id if t else 0, month=annual_key(year))
        out.append(PsAnnualRow(r.name, r.rep_name, r.client, t, rec, e["months"],
                               [x for x in PS_KINDS if x in e["kinds"]]))
    out.sort(key=lambda r: "".join(r.name.split()).casefold())
    return out


def save_annual(db, row: PsAnnualRow) -> None:
    """연간 체크 저장 (대상이 없으면 지급명세서 리스트 대상을 만든다)."""
    if row.target is None:
        t = FilingTarget(tax="지급명세서", client_id=row.client.id if row.client else None,
                         name="" if row.client else row.name, rep_name="" if row.client else row.rep_name)
        db.save_filing_target(t)
        row.target = t
    row.record.target_id = row.target.id
    row.record.kinds = [k for k in PS_ANNUAL_KINDS if k in row.record.kinds]
    db.save_filing_record(row.record)


def default_annual_year(month: str) -> int:
    """연간 화면을 처음 열 때 보여줄 귀속연도: 1~3월이면 전년(제출 시기), 그 밖에는 그 해."""
    y, m = int(month[:4]), int(month[5:7])
    return y - 1 if m <= 3 else y


# ---------------- 부가가치세 · 법인세 · 종합소득세: 신고 구분(메뉴) · 납부 금액 · 기납부 금액 ----------------
PERIODS: dict[str, list[tuple[str, str]]] = {
    "부가가치세": [("V1P", "1기 예정"), ("V1F", "1기 확정"), ("V2P", "2기 예정"), ("V2F", "2기 확정")],
    "면세": [("REG", "사업장현황신고")],
    "법인세": [("MID", "중간예납"), ("REG", "정기신고")],
    "종합소득세": [("MID", "중간예납"), ("REG", "정기신고")],
}
# 기납부 금액을 끌어오는 직전 신고: 확정 ← 같은 기의 예정(예정고지 · 예정신고), 정기신고 ← 같은 해 중간예납
PREPAID_FROM = {"V1F": "V1P", "V2F": "V2P", "REG": "MID"}


def period_key(year: int, code: str) -> str:
    """기록을 저장하는 month 칸 값 (예: '2026-V1P'). 귀속연도 + 신고 구분."""
    return f"{year}-{code}"


def period_label(tax: str, code: str) -> str:
    return dict(PERIODS.get(tax, [])).get(code, code)


def default_period(tax: str, month: str) -> tuple[int, str]:
    """그 달에 맞는 (귀속연도, 신고 구분).

    부가가치세: 1월 → 전년 2기 확정, 2~4월 1기 예정, 5~7월 1기 확정, 8~10월 2기 예정, 11~12월 2기 확정
    법인세: 1~5월 → 전년 정기신고, 6~12월 그 해 중간예납 (8월)
    종합소득세: 1~6월 → 전년 정기신고, 7~12월 그 해 중간예납 (11월)
    """
    y, m = int(month[:4]), int(month[5:7])
    if tax == "면세":            # 2월 신고 (전년 귀속): 1~6월은 전년, 7~12월은 그 해
        return (y - 1 if m <= 6 else y), "REG"
    if tax == "부가가치세":
        if m == 1:
            return y - 1, "V2F"
        return y, ("V1P" if m <= 4 else "V1F" if m <= 7 else "V2P" if m <= 10 else "V2F")
    last_reg = 5 if tax == "법인세" else 6
    return (y - 1, "REG") if m <= last_reg else (y, "MID")


def parse_amount(text: str) -> int:
    """'1,234,000' · '1234000원' → 1234000 (숫자가 없으면 0, 앞의 - 는 음수)."""
    t = (text or "").strip()
    digits = "".join(ch for ch in t if ch.isdigit())
    if not digits:
        return 0
    return -int(digits) if t.startswith("-") else int(digits)


def amount_text(v: int) -> str:
    return f"{v:,}" if v else ""


def pull_prepaid(db, tax: str, year: int, code: str, overwrite: bool = False) -> int:
    """직전 예정(고지) · 중간예납 기록의 납부 금액을 이번 신고의 기납부 금액으로 가져온다.

    overwrite=False 면 기납부 금액이 비어 있는 줄만 채운다. 채운 줄 수를 돌려준다.
    """
    src = PREPAID_FROM.get(code)
    if src is None:
        return 0
    prev = db.filing_records(period_key(year, src))
    n = 0
    for r in rows_for_month(db, period_key(year, code), tax):
        p = prev.get(r.target.id)
        if p is None or not p.pay_amount:
            continue
        if r.record.prepaid_amount and not overwrite:
            continue
        if r.record.prepaid_amount == p.pay_amount:
            continue
        r.record.prepaid_amount = p.pay_amount
        db.save_filing_record(r.record)
        n += 1
    return n


def amount_totals(rows: list[WhtRow]) -> tuple[int, int]:
    """(납부 금액 합계, 기납부 금액 합계) — 집계 제외 줄은 빼고."""
    pay = sum(r.record.pay_amount for r in rows if not r.excluded)
    pre = sum(r.record.prepaid_amount for r in rows if not r.excluded)
    return pay, pre
