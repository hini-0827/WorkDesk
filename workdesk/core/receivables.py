"""미수관리: 거래처 기장료를 기준으로 월별 청구·세금계산서 발급·입금·미수를 계산한다.

- 대상: 상태가 '기장'이고 기장료가 있는 거래처 (+ 그 달 청구 기록이 있거나 지난 미수가 남은 거래처)
- 거래처의 기장료가 곧 그 달 총 청구액이다 (부가세를 따로 더하지 않음).
- 조정료는 거래처·월별로 직접 입력하며, 기장료와 따로 세금계산서 발급 여부를 기록한다.
  한 해 중 어느 달에 조정료를 입력하면 그 해 12월까지 뒤의 달에도 그 조정료(세금계산서·입금일·입금액 포함)를
  이어서 보여준다 (adjust_from). 금액은 입력한 달에만 청구·미수로 세므로 두 번 세지 않는다.
- 청구 기록이 만들어지면 그때의 금액이 저장되어, 나중에 기장료를 바꿔도 지난 달 금액은 바뀌지 않는다.
- 화면은 거래처의 현재 상태로 나눈다: 기장 / 신고대리 / 폐업·이관 (GROUPS).
- 신고대리 페이지는 직접 추가한 '미수 내역'(AgencyFee)을 보여준다. 상태가 신고대리인 거래처에 예전 방식
  (월 청구) 기록이 있으면 그것도 함께 보여준다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import constants as C
from .models import AgencyFee, Client, Receivable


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
AGENCY_GROUP = "신고대리"      # 미수 내역을 직접 추가하는 페이지
# 청구 기록이 없어도 상태만 맞으면 목록에 보여 줄 페이지 (지금은 없음: 신고대리는 내역을 직접 추가)
LIST_ALL_GROUPS: tuple[str, ...] = ()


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
    adjust_from: Optional[Receivable] = None    # 같은 해 앞선 달에 입력한 조정료 기록 (이 달 조정료가 없을 때)

    @property
    def cumulative_unpaid(self) -> int:
        return self.prior_unpaid + self.record.unpaid

    @property
    def adj_record(self) -> Receivable:
        """조정료 칸에 보여줄 기록: 이 달에 조정료가 있으면 이 달, 없으면 같은 해 앞선 달에 입력한 기록."""
        if self.record.adjust_amount or self.adjust_from is None:
            return self.record
        return self.adjust_from

    @property
    def adjust_carried(self) -> bool:
        """조정료 칸이 앞선 달에 입력한 조정료를 이어서 보여주는지."""
        return self.adj_record is not self.record


@dataclass
class Summary:
    billed: int = 0
    paid: int = 0
    unpaid: int = 0
    cumulative_unpaid: int = 0
    not_issued: int = 0
    not_created: int = 0
    rows: int = 0
    billed_count: int = 0       # 이 달 청구한 거래처 수


def build_month(db, month: str, group: Optional[str] = None) -> list[Row]:
    statuses = group_statuses(group)
    list_all = group in LIST_ALL_GROUPS
    clients = {c.id: c for c in db.list_clients() if _in(c, statuses)}
    this_month = {r.client_id: r for r in db.list_receivables(month=month)}
    prior: dict[int, int] = {}
    carried: dict[int, Receivable] = {}        # 같은 해 앞선 달 중 조정료를 입력한 가장 최근 기록
    year_prefix = month[:5]
    for r in db.list_receivables(until_month=shift_month(month, -1)):
        prior[r.client_id] = prior.get(r.client_id, 0) + r.unpaid
        if r.adjust_amount and r.month.startswith(year_prefix) and r.month < month:
            old = carried.get(r.client_id)
            if old is None or r.month > old.month:
                carried[r.client_id] = r
    rows: list[Row] = []
    for cid, c in clients.items():
        rec = this_month.get(cid)
        if rec is not None:
            rows.append(Row(c, rec, True, prior.get(cid, 0)))
        elif is_target(c):
            rows.append(Row(c, new_record(c, month), False, prior.get(cid, 0)))
        elif prior.get(cid, 0) > 0 or list_all:     # 지난 미수가 남은 거래처 (신고대리는 모두)
            rows.append(Row(c, Receivable(client_id=cid, month=month), False, prior.get(cid, 0)))
    for row in rows:
        row.adjust_from = carried.get(row.client.id)
    rows.sort(key=lambda r: ("".join(r.client.name.split()).casefold(), r.client.code))
    return rows


def summarize(rows: list[Row]) -> Summary:
    """집계는 이 달 청구한 거래처만 (청구 전 줄은 지금 기장료로 보여 주기만 하고 청구액 · 미수에 넣지 않음).
    누적 미수에는 청구 전 거래처의 지난 달까지 미수만 들어간다."""
    s = Summary(rows=len(rows))
    for r in rows:
        rec = r.record
        if r.saved:
            s.billed += rec.total
            s.paid += rec.paid_total
            s.unpaid += rec.unpaid
            s.cumulative_unpaid += r.cumulative_unpaid
            s.not_issued += not_issued_count(rec)
            if rec.total:
                s.billed_count += 1
        else:
            s.cumulative_unpaid += r.prior_unpaid
            if rec.total:
                s.not_created += 1
    return s


def diff_text(cur: int, prev: int, unit: str = "원") -> str:
    """전월 대비: '전월 대비 ▲120,000원 (+12%)' · '▼…' · '전월과 같음'."""
    d = cur - prev
    if d == 0:
        return "전월과 같음"
    pct = f" ({'+' if d > 0 else ''}{round(d * 100 / prev)}%)" if prev else ""
    return f"전월 대비 {'▲' if d > 0 else '▼'}{abs(d):,}{unit}{pct}"


def create_month(db, month: str, group: Optional[str] = None) -> int:
    """그 달 청구 기록이 없는 대상 거래처의 청구를 만든다. 만든 건수."""
    n = 0
    for row in build_month(db, month, group):
        if not row.saved and row.record.total:
            db.save_receivable(row.record)
            n += 1
    return n


def bill_rows(db, rows: list[Row]) -> int:
    """체크한 줄 중 이 달 청구 기록이 없는 곳의 청구를 만든다 (현재 기장료로). 만든 건수."""
    n = 0
    for row in rows:
        if not row.saved and row.record.total:
            db.save_receivable(row.record)
            row.saved = True
            n += 1
    return n


def unbill_rows(db, rows: list[Row]) -> int:
    """체크한 줄 중 이 달 청구 기록이 있는 곳의 청구를 지운다 (조정료·세금계산서·입금 내용 포함). 지운 건수."""
    n = 0
    for row in rows:
        if row.saved:
            db.delete_receivable(row.client.id, row.record.month)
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
    all_clients = {c.id: c for c in db.list_clients()}
    clients = {cid: c for cid, c in all_clients.items() if _in(c, statuses)}
    rows: dict[tuple, YearRow] = {}
    total = YearSummary()
    for r in db.list_receivables(until_month=f"{year:04d}-12"):
        if not r.month.startswith(f"{year:04d}-") or r.client_id not in clients:
            continue
        m = int(r.month[5:7]) - 1
        yr = rows.setdefault(("c", r.client_id), YearRow(clients[r.client_id]))
        yr.monthly_unpaid[m] = (yr.monthly_unpaid[m] or 0) + r.unpaid
        yr.billed += r.total
        yr.paid += r.paid_total
        total.monthly_unpaid[m] += r.unpaid
    if group == AGENCY_GROUP:
        for a in _agency_of_year(db, year):
            m = int(a.month[5:7]) - 1
            key, client = _agency_key(a, all_clients)
            yr = rows.setdefault(key, YearRow(client))
            yr.monthly_unpaid[m] = (yr.monthly_unpaid[m] or 0) + a.unpaid
            yr.billed += a.fee
            yr.paid += a.paid_amount
            total.monthly_unpaid[m] += a.unpaid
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
    all_clients = {c.id: c for c in db.list_clients()}
    clients = {cid: c for cid, c in all_clients.items() if _in(c, statuses)}
    rows: dict[tuple, InvoiceYearRow] = {}
    s = InvoiceYearSummary()
    for r in db.list_receivables(until_month=f"{year:04d}-12"):
        if not r.month.startswith(f"{year:04d}-") or r.client_id not in clients or not r.total:
            continue
        m = int(r.month[5:7]) - 1
        row = rows.setdefault(("c", r.client_id), InvoiceYearRow(clients[r.client_id]))
        cell = row.months[m] or InvoiceCell()
        cell.billed += r.total
        cell.issued += issued_amount(r)
        row.months[m] = cell
        s.monthly_billed[m] += r.total
        s.monthly_issued[m] += issued_amount(r)
        s.unissued_count += not_issued_count(r)
    if group == AGENCY_GROUP:
        for a in _agency_of_year(db, year):
            if not a.fee:
                continue
            m = int(a.month[5:7]) - 1
            key, client = _agency_key(a, all_clients)
            row = rows.setdefault(key, InvoiceYearRow(client))
            cell = row.months[m] or InvoiceCell()
            iss = a.fee if a.invoice_issued else 0
            cell.billed += a.fee
            cell.issued += iss
            row.months[m] = cell
            s.monthly_billed[m] += a.fee
            s.monthly_issued[m] += iss
            s.unissued_count += 0 if a.invoice_issued else 1
    out = sorted(rows.values(), key=lambda y: ("".join(y.client.name.split()).casefold(), y.client.code))
    for y in out:
        s.billed += y.billed
        s.issued += y.issued
        s.unissued += y.unissued
    return out, s


# ---------------- 신고대리 미수 내역 ----------------
def _agency_of_year(db, year: int) -> list[AgencyFee]:
    return [a for a in db.list_agency_fees(until_month=f"{year:04d}-12") if a.month.startswith(f"{year:04d}-")]


def _agency_key(a: AgencyFee, clients: dict) -> tuple[tuple, Client]:
    """연간 표에서 한 줄로 묶는 기준: 거래처와 연결돼 있으면 그 거래처, 아니면 상호명."""
    if a.client_id in clients:
        return ("c", a.client_id), clients[a.client_id]
    name = a.name.strip() or "(상호 없음)"
    return ("n", "".join(name.split()).casefold()), Client(name=name, rep_name=a.rep_name)


def _invoice_state(items: list[tuple[int, bool]]) -> str:
    """(금액, 발급 여부) 목록 → '발급' / '일부' / '미발급' / '' (금액 없음)."""
    items = [(v, ok) for v, ok in items if v]
    if not items:
        return ""
    n = sum(1 for _v, ok in items if ok)
    return "발급" if n == len(items) else ("미발급" if n == 0 else "일부")


@dataclass
class AgencyRow:
    """신고대리 페이지의 한 줄: 직접 추가한 내역(entry) 또는 예전 방식 월 청구 기록(legacy)."""
    entry: Optional[AgencyFee] = None
    legacy: Optional[Row] = None

    @property
    def key(self) -> tuple:
        return ("e", self.entry.id) if self.entry else ("r", self.legacy.client.id)

    @property
    def name(self) -> str:
        return self.entry.name if self.entry else self.legacy.client.name

    @property
    def rep_name(self) -> str:
        return self.entry.rep_name if self.entry else self.legacy.client.rep_name

    @property
    def fee(self) -> int:
        return self.entry.fee if self.entry else self.legacy.record.total

    @property
    def invoice(self) -> str:
        if self.entry:
            return _invoice_state([(self.entry.fee, self.entry.invoice_issued)])
        r = self.legacy.record
        return _invoice_state([(r.fee, r.invoice_issued), (r.adjust_amount, r.adjust_invoice_issued)])

    @property
    def not_issued(self) -> int:
        if self.entry:
            return 1 if self.entry.fee and not self.entry.invoice_issued else 0
        return not_issued_count(self.legacy.record)

    @property
    def paid_date(self) -> str:
        if self.entry:
            return self.entry.paid_date
        r = self.legacy.record
        return max(r.paid_date, r.adjust_paid_date)

    @property
    def paid_amount(self) -> int:
        return self.entry.paid_amount if self.entry else self.legacy.record.paid_total

    @property
    def unpaid(self) -> int:
        return self.entry.unpaid if self.entry else self.legacy.record.unpaid

    @property
    def memo(self) -> str:
        return self.entry.memo if self.entry else self.legacy.record.memo


@dataclass
class AgencySummary:
    billed: int = 0
    paid: int = 0
    unpaid: int = 0
    cumulative_unpaid: int = 0    # 지난 달까지 남은 미수 + 이 달 미수
    not_issued: int = 0
    rows: int = 0


def build_agency_month(db, month: str) -> tuple[list[AgencyRow], AgencySummary]:
    """신고대리 페이지: 그 달 직접 추가한 내역 + 상태가 신고대리인 거래처의 예전 방식 청구 기록."""
    legacy = [r for r in build_month(db, month, AGENCY_GROUP) if r.saved or r.cumulative_unpaid]
    rows = [AgencyRow(legacy=r) for r in legacy] + [AgencyRow(entry=a) for a in db.list_agency_fees(month=month)]
    prior = sum(a.unpaid for a in db.list_agency_fees(until_month=shift_month(month, -1)))
    s = AgencySummary(rows=len(rows))
    for r in rows:
        s.billed += r.fee
        s.paid += r.paid_amount
        s.unpaid += r.unpaid
        s.not_issued += r.not_issued
    s.cumulative_unpaid = s.unpaid + prior + sum(r.prior_unpaid for r in legacy)
    return rows, s


def find_client_by_name(clients: list[Client], name: str) -> Optional[Client]:
    """상호명이 거래처 목록과 (띄어쓰기·대소문자 무시) 같으면 그 거래처."""
    key = "".join(name.split()).casefold()
    if not key:
        return None
    return next((c for c in clients if "".join(c.name.split()).casefold() == key), None)
