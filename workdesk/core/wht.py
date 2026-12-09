"""신고 관리 · 원천세: 신고 리스트(거래처에서 체크 + 직접 추가)와 그 달 기록, 세목별 그 달 마감일."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from . import filings as F
from .models import Client, FilingRecord, FilingTarget

KINDS = ["근로", "일용", "사업", "퇴직", "기타", "이자배당"]
STEPS = [("filed", "신고"), ("delivered", "전달"), ("paid", "납부")]
# 거래처 정보의 소득 종류 → 원천세 화면의 체크 항목 (처음 보일 때 미리 체크)
_FROM_CLIENT = {"근로(상용)": "근로", "일용": "일용", "사업": "사업", "기타": "기타", "이자배당": "이자배당"}
PAYDAY_CHOICES = [""] + [f"{d}" for d in range(1, 32)] + ["말일"]


def payday_text(v: str) -> str:
    if not v:
        return ""
    return "말일" if v == "말일" else f"{v}일"


def default_kinds(c: Client) -> list[str]:
    have = {_FROM_CLIENT[k] for k in (c.income_types or []) if k in _FROM_CLIENT}
    return [k for k in KINDS if k in have]


@dataclass
class WhtRow:
    """원천세 신고 리스트의 한 줄 (거래처에서 체크했거나 직접 추가한 업체) + 그 달 기록."""
    target: FilingTarget
    client: Optional[Client]
    record: FilingRecord
    saved: bool               # 이 달 기록이 저장돼 있는지 (아니면 거래처 정보로 미리 채운 상태)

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


def rows_for_month(db, month: str, tax: str = "원천세", half_filter: bool = True) -> list[WhtRow]:
    """그 세목 신고 리스트(거래처 화면에서 체크 + 직접 추가)와 그 달 기록. 집계 제외 줄은 맨 뒤로.

    원천세: 신고유형이 반기인 거래처는 1월·7월 신고분에만 리스트에 올린다 (half_filter=False 면 모든 달).
    """
    clients = {c.id: c for c in db.list_clients()}
    recs = db.filing_records(month)
    out = []
    for t in db.list_filing_targets(tax):
        c = clients.get(t.client_id) if t.client_id else None
        if t.client_id and c is None:
            continue
        if tax == "원천세" and half_filter and is_half_off_month(c, month):
            continue
        rec = recs.get(t.id)
        saved = rec is not None
        if rec is None:
            rec = FilingRecord(target_id=t.id, month=month, kinds=default_kinds(c) if c else [])
        out.append(WhtRow(t, c, rec, saved))
    out.sort(key=lambda r: (r.excluded, "".join(r.name.split()).casefold()))
    return out


@dataclass
class WhtSummary:
    total: int = 0
    filed: int = 0
    delivered: int = 0
    paid: int = 0
    done: int = 0
    excluded: int = 0


def summarize(rows: list[WhtRow]) -> WhtSummary:
    """집계에서 제외한 줄은 세지 않는다."""
    s = WhtSummary()
    for r in rows:
        if r.excluded:
            s.excluded += 1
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
        out["부가가치세"].append((d(y, 2, 10), "면세 사업장현황신고"))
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
        return self.wht_kinds if self.derived else [k for k in self.record.kinds if k in PS_KINDS]

    @property
    def excluded(self) -> bool:
        return self.record.excluded

    @property
    def done(self) -> bool:
        return self.record.filed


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
            rec = FilingRecord(target_id=t.id, month=month,
                               kinds=[x for x in (default_kinds(c) if c else []) if x in PS_KINDS])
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
    total: int = 0
    filed: int = 0
    excluded: int = 0


def ps_summarize(rows: list[PsRow]) -> PsSummary:
    s = PsSummary()
    for r in rows:
        if r.excluded:
            s.excluded += 1
            continue
        s.total += 1
        s.filed += r.record.filed
    return s
