"""미수관리: 거래처 기장료를 기준으로 월별 청구·세금계산서 발급·입금·미수를 계산한다.

- 대상: 상태가 '기장'이고 기장료가 있는 거래처 (+ 그 달 청구 기록이 있거나 지난 미수가 남은 거래처)
- 거래처의 기장료가 곧 그 달 총 청구액이다 (부가세를 따로 더하지 않음).
- 조정료는 거래처·월별로 직접 입력하며, 기장료와 따로 세금계산서 발급 여부를 기록한다.
- 청구 기록이 만들어지면 그때의 금액이 저장되어, 나중에 기장료를 바꿔도 지난 달 금액은 바뀌지 않는다.
- 화면은 거래처의 현재 상태로 나눈다: 기장 / 신고대리 / 폐업·이관 (GROUPS).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import constants as C
from .models import Client, Receivable


def month_str(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def shift_month(month: str, step: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) - 1 + step
    y += m // 12
    return f"{y:04d}-{m % 12 + 1:02d}"


# 미수관리 하위 페이지: (이름, 포함할 거래처 상태)
GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ("기장", ("기장",)),
    ("신고대리", ("신고대리",)),
    ("폐업/이관", ("폐업", "이관")),
]
GROUP_NAMES = [g for g, _ in GROUPS]
# 청구 기록이 없어도 상태만 맞으면 목록에 보여 줄 페이지 (수수료를 바로 입력할 수 있게)
LIST_ALL_GROUPS = ("신고대리",)


def group_statuses(group: Optional[str]) -> Optional[tuple[str, ...]]:
    """페이지 이름 → 포함할 상태들. None 이면 전체."""
    return dict(GROUPS).get(group) if group else None


def _in(c: Client, statuses: Optional[tuple[str, ...]]) -> bool:
    return statuses is None or c.status in statuses


def is_target(c: Client) -> bool:
    return c.status == C.BOOKKEEPING_STATUS and bool(c.bookkeeping_fee)


def new_record(c: Client, month: str) -> Receivable:
    return Receivable(client_id=c.id, month=month, supply=(c.bookkeeping_fee or 0) if is_target(c) else 0)


def not_issued_count(rec: Receivable) -> int:
    """세금계산서 미발급 건수 (기장료·조정료 각각)."""
    n = 0
    if rec.fee and not rec.invoice_issued:
        n += 1
    if rec.adjust_amount and not rec.adjust_invoice_issued:
        n += 1
    return n


@dataclass
class Row:
    client: Client
    record: Receivable
    saved: bool                 # 청구 기록이 저장되어 있는지 (False 면 '청구 전', 현재 기장료로 표시)
    prior_unpaid: int = 0       # 지난 달까지 미수

    @property
    def cumulative_unpaid(self) -> int:
        return self.prior_unpaid + self.record.unpaid


@dataclass
class Summary:
    billed: int = 0
    paid: int = 0
    unpaid: int = 0
    cumulative_unpaid: int = 0
    not_issued: int = 0
    not_created: int = 0
    rows: int = 0


def build_month(db, month: str, group: Optional[str] = None) -> list[Row]:
    statuses = group_statuses(group)
    list_all = group in LIST_ALL_GROUPS
    clients = {c.id: c for c in db.list_clients() if _in(c, statuses)}
    this_month = {r.client_id: r for r in db.list_receivables(month=month)}
    prior: dict[int, int] = {}
    for r in db.list_receivables(until_month=shift_month(month, -1)):
        prior[r.client_id] = prior.get(r.client_id, 0) + r.unpaid
    rows: list[Row] = []
    for cid, c in clients.items():
        rec = this_month.get(cid)
        if rec is not None:
            rows.append(Row(c, rec, True, prior.get(cid, 0)))
        elif is_target(c):
            rows.append(Row(c, new_record(c, month), False, prior.get(cid, 0)))
        elif prior.get(cid, 0) > 0 or list_all:     # 지난 미수가 남은 거래처 (신고대리는 모두)
            rows.append(Row(c, Receivable(client_id=cid, month=month), False, prior.get(cid, 0)))
    rows.sort(key=lambda r: ("".join(r.client.name.split()).casefold(), r.client.code))
    return rows


def summarize(rows: list[Row]) -> Summary:
    s = Summary(rows=len(rows))
    for r in rows:
        rec = r.record
        s.billed += rec.total
        s.paid += rec.paid_total
        s.unpaid += rec.unpaid
        s.cumulative_unpaid += r.cumulative_unpaid
        s.not_issued += not_issued_count(rec)
        if not r.saved and rec.total:
            s.not_created += 1
    return s


def create_month(db, month: str, group: Optional[str] = None) -> int:
    """그 달 청구 기록이 없는 대상 거래처의 청구를 만든다. 만든 건수."""
    n = 0
    for row in build_month(db, month, group):
        if not row.saved and row.record.total:
            db.save_receivable(row.record)
            n += 1
    return n


def find_row(rows: list[Row], client_id: int) -> Optional[Row]:
    return next((r for r in rows if r.client.id == client_id), None)


# ---------------- 연간 ----------------
@dataclass
class YearRow:
    client: Client
    monthly_unpaid: list = field(default_factory=lambda: [None] * 12)   # None = 그 달 청구 없음
    billed: int = 0
    paid: int = 0

    @property
    def unpaid(self) -> int:
        return sum(v for v in self.monthly_unpaid if v)


@dataclass
class YearSummary:
    billed: int = 0
    paid: int = 0
    unpaid: int = 0
    unpaid_clients: int = 0
    monthly_unpaid: list = field(default_factory=lambda: [0] * 12)


def build_year(db, year: int, group: Optional[str] = None) -> tuple[list[YearRow], YearSummary]:
    """그 해 1~12월 청구 기록으로 거래처별·월별 미수와 연간 합계를 만든다."""
    statuses = group_statuses(group)
    clients = {c.id: c for c in db.list_clients() if _in(c, statuses)}
    rows: dict[int, YearRow] = {}
    total = YearSummary()
    for r in db.list_receivables(until_month=f"{year:04d}-12"):
        if not r.month.startswith(f"{year:04d}-") or r.client_id not in clients:
            continue
        m = int(r.month[5:7]) - 1
        yr = rows.setdefault(r.client_id, YearRow(clients[r.client_id]))
        yr.monthly_unpaid[m] = (yr.monthly_unpaid[m] or 0) + r.unpaid
        yr.billed += r.total
        yr.paid += r.paid_total
        total.monthly_unpaid[m] += r.unpaid
    out = sorted(rows.values(), key=lambda y: ("".join(y.client.name.split()).casefold(), y.client.code))
    for y in out:
        total.billed += y.billed
        total.paid += y.paid
        total.unpaid += y.unpaid
        total.unpaid_clients += 1 if y.unpaid else 0
    return out, total


# ---------------- 연간 세금계산서 대조 ----------------
@dataclass
class InvoiceCell:
    billed: int = 0       # 그 달 청구액 (기장료 + 조정료)
    issued: int = 0       # 세금계산서를 발급한 금액

    @property
    def unissued(self) -> int:
        return max(self.billed - self.issued, 0)


@dataclass
class InvoiceYearRow:
    client: Client
    months: list = field(default_factory=lambda: [None] * 12)   # InvoiceCell 또는 None(청구 없음)

    @property
    def billed(self) -> int:
        return sum(c.billed for c in self.months if c)

    @property
    def issued(self) -> int:
        return sum(c.issued for c in self.months if c)

    @property
    def unissued(self) -> int:
        return sum(c.unissued for c in self.months if c)


@dataclass
class InvoiceYearSummary:
    billed: int = 0
    issued: int = 0
    unissued: int = 0
    unissued_count: int = 0       # 미발급 세금계산서 건수 (기장료·조정료 각각)
    monthly_billed: list = field(default_factory=lambda: [0] * 12)
    monthly_issued: list = field(default_factory=lambda: [0] * 12)

    def monthly_unissued(self, m: int) -> int:
        return max(self.monthly_billed[m] - self.monthly_issued[m], 0)


def issued_amount(r: Receivable) -> int:
    return (r.fee if r.invoice_issued else 0) + (r.adjust_amount if r.adjust_invoice_issued else 0)


def build_year_invoices(db, year: int, group: Optional[str] = None
                        ) -> tuple[list[InvoiceYearRow], InvoiceYearSummary]:
    """그 해 거래처별·월별 청구액과 세금계산서 발급 금액을 대조한다."""
    statuses = group_statuses(group)
    clients = {c.id: c for c in db.list_clients() if _in(c, statuses)}
    rows: dict[int, InvoiceYearRow] = {}
    s = InvoiceYearSummary()
    for r in db.list_receivables(until_month=f"{year:04d}-12"):
        if not r.month.startswith(f"{year:04d}-") or r.client_id not in clients or not r.total:
            continue
        m = int(r.month[5:7]) - 1
        row = rows.setdefault(r.client_id, InvoiceYearRow(clients[r.client_id]))
        cell = row.months[m] or InvoiceCell()
        cell.billed += r.total
        cell.issued += issued_amount(r)
        row.months[m] = cell
        s.monthly_billed[m] += r.total
        s.monthly_issued[m] += issued_amount(r)
        s.unissued_count += not_issued_count(r)
    out = sorted(rows.values(), key=lambda y: ("".join(y.client.name.split()).casefold(), y.client.code))
    for y in out:
        s.billed += y.billed
        s.issued += y.issued
        s.unissued += y.unissued
    return out, s
