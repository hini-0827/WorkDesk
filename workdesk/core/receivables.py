"""미수관리: 거래처 기장료를 기준으로 월별 청구·세금계산서 발급·입금·미수를 계산한다.

- 대상: 상태가 '기장'이고 기장료가 있는 거래처 (+ 그 달 청구 기록이 있는 거래처)
- 청구 기록이 만들어지면 그때의 금액이 저장되어, 나중에 기장료를 바꿔도 지난 달 금액은 바뀌지 않는다.
- 기장료는 공급가액으로 보고, 설정에 따라 부가세 10%를 더해 청구한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import constants as C
from .models import Client, Receivable

VAT_RATE_DIVISOR = 10   # 부가세 = 공급가액의 10% (원 미만 버림)


def month_str(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def shift_month(month: str, step: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) - 1 + step
    y += m // 12
    return f"{y:04d}-{m % 12 + 1:02d}"


def vat_of(supply: int, vat_on: bool) -> int:
    return supply // VAT_RATE_DIVISOR if vat_on else 0


def is_target(c: Client) -> bool:
    return c.status == C.BOOKKEEPING_STATUS and bool(c.bookkeeping_fee)


def new_record(c: Client, month: str, vat_on: bool) -> Receivable:
    supply = c.bookkeeping_fee or 0
    return Receivable(client_id=c.id, month=month, supply=supply, vat=vat_of(supply, vat_on))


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
    names: list = field(default_factory=list)


def build_month(db, month: str, vat_on: bool) -> list[Row]:
    clients = {c.id: c for c in db.list_clients()}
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
            rows.append(Row(c, new_record(c, month, vat_on), False, prior.get(cid, 0)))
        elif prior.get(cid, 0) > 0:     # 이번 달 대상은 아니어도 지난 미수가 남은 거래처
            rows.append(Row(c, Receivable(client_id=cid, month=month), False, prior[cid]))
    rows.sort(key=lambda r: ("".join(r.client.name.split()).casefold(), r.client.code))
    return rows


def summarize(rows: list[Row]) -> Summary:
    s = Summary(rows=len(rows))
    for r in rows:
        rec = r.record
        if r.saved or rec.total:
            s.billed += rec.total
            s.paid += rec.paid_amount
            s.unpaid += rec.unpaid
        s.cumulative_unpaid += r.cumulative_unpaid
        if rec.total and not rec.invoice_issued:
            s.not_issued += 1
        if not r.saved and rec.total:
            s.not_created += 1
    return s


def create_month(db, month: str, vat_on: bool) -> int:
    """그 달 청구 기록이 없는 대상 거래처의 청구를 만든다. 만든 건수."""
    n = 0
    for row in build_month(db, month, vat_on):
        if not row.saved and row.record.total:
            db.save_receivable(row.record)
            n += 1
    return n


def find_row(rows: list[Row], client_id: int) -> Optional[Row]:
    return next((r for r in rows if r.client.id == client_id), None)
