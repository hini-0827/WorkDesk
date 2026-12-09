"""신고 관리 · 원천세: 신고 리스트(거래처에서 체크 + 직접 추가)와 그 달 기록, 세목별 그 달 마감일."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from . import filings as F
from .models import Client, FilingRecord, FilingTarget

KINDS = ["근로", "일용", "사업", "퇴직", "이자배당"]
STEPS = [("filed", "신고"), ("delivered", "전달"), ("paid", "납부")]
# 거래처 정보의 소득 종류 → 원천세 화면의 체크 항목 (처음 보일 때 미리 체크)
_FROM_CLIENT = {"근로(상용)": "근로", "일용": "일용", "사업": "사업", "이자배당": "이자배당"}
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


def rows_for_month(db, month: str, tax: str = "원천세") -> list[WhtRow]:
    """그 세목 신고 리스트(거래처 화면에서 체크 + 직접 추가)와 그 달 기록. 집계 제외 줄은 맨 뒤로."""
    clients = {c.id: c for c in db.list_clients()}
    recs = db.filing_records(month)
    out = []
    for t in db.list_filing_targets(tax):
        c = clients.get(t.client_id) if t.client_id else None
        if t.client_id and c is None:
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
