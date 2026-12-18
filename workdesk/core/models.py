from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import constants as C


@dataclass
class Client:
    id: Optional[int] = None
    code: str = ""
    biz_no: str = ""            # 숫자 10자리
    name: str = ""
    client_type: str = ""
    address: str = ""
    zip_code: str = ""          # 우편번호 (5자리)
    rep_name: str = ""
    vat_type: str = C.DEFAULT_VAT
    status: str = C.DEFAULT_STATUS
    # 주민번호 평문. 저장 시에만 사용되며 DB에는 암호문으로 저장된다.
    # 수정 시 None = 기존 값 유지, "" = 삭제
    rrn: Optional[str] = None
    has_rrn: bool = False
    corp_reg_no: str = ""
    fiscal_month: Optional[int] = None
    bookkeeping_fee: Optional[int] = None   # 월 기장료(원), 상태가 기장일 때만
    wht_type: str = C.DEFAULT_WHT
    income_types: list = field(default_factory=list)
    memo: str = ""
    joint: bool = False         # 공동사업자 (구분이 '개인'일 때)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class Event:
    id: Optional[int] = None
    date: str = ""              # 시작일 YYYY-MM-DD
    time: str = ""              # HH:MM 또는 "" (종일)
    title: str = ""
    client_id: Optional[int] = None
    memo: str = ""
    end_date: str = ""          # 종료일 ("" 이면 시작일과 같음)
    kind: str = "event"         # event(일정) | deadline(신고기한)
    repeat: str = ""            # "" | weekly | monthly | yearly
    repeat_until: str = ""      # 반복 종료일 ("" 이면 계속)


@dataclass
class Task:
    id: Optional[int] = None
    title: str = ""
    due_date: str = ""          # YYYY-MM-DD 또는 ""
    done: bool = False
    client_id: Optional[int] = None
    memo: str = ""
    created_at: str = ""
    done_at: str = ""


@dataclass
class Receivable:
    """거래처별 월 청구(기장료 + 조정료)와 세금계산서·입금 기록."""
    id: Optional[int] = None
    client_id: int = 0
    month: str = ""             # YYYY-MM
    supply: int = 0             # 기장료 청구액 (거래처 기장료 = 총 청구액)
    vat: int = 0                # (이전 버전 호환용, 새 청구는 0)
    invoice_issued: bool = False
    invoice_date: str = ""      # 기장료 세금계산서 발급일
    paid_amount: int = 0        # 기장료 입금액
    paid_date: str = ""         # 기장료 입금일
    memo: str = ""
    adjust_amount: int = 0      # 조정료 (직접 입력)
    adjust_invoice_issued: bool = False
    adjust_invoice_date: str = ""
    adjust_paid_amount: int = 0  # 조정료 입금액
    adjust_paid_date: str = ""   # 조정료 입금일

    @property
    def fee(self) -> int:
        return self.supply + self.vat

    @property
    def total(self) -> int:
        return self.supply + self.vat + self.adjust_amount

    @property
    def unpaid(self) -> int:
        return self.fee_unpaid + self.adjust_unpaid

    @property
    def fee_unpaid(self) -> int:
        return max(self.fee - self.paid_amount, 0)

    @property
    def adjust_unpaid(self) -> int:
        return max(self.adjust_amount - self.adjust_paid_amount, 0)

    @property
    def paid_total(self) -> int:
        return self.paid_amount + self.adjust_paid_amount


@dataclass
class AgencyFee:
    """신고대리 미수 내역 한 건 (직접 추가). 거래처 목록에 없는 상호도 적을 수 있다."""
    id: Optional[int] = None
    month: str = ""             # YYYY-MM (어느 달 내역인지)
    client_id: Optional[int] = None   # 거래처 목록과 연결된 경우
    name: str = ""              # 상호명
    rep_name: str = ""          # 대표자
    fee: int = 0                # 수수료
    invoice_issued: bool = False
    invoice_date: str = ""
    paid_date: str = ""
    paid_amount: int = 0
    memo: str = ""

    @property
    def unpaid(self) -> int:
        return max(self.fee - self.paid_amount, 0)


@dataclass
class ClientMemo:
    """거래처별 메모. 거래처마다 고정 메모는 3개까지 (맨 위), 중요 메모는 별표."""
    id: Optional[int] = None
    client_id: int = 0
    memo_date: str = ""         # YYYY-MM-DD
    content: str = ""
    pinned: bool = False
    important: bool = False
    created_at: str = ""
    updated_at: str = ""


@dataclass
class WhtRecord:
    """원천세: 거래처별 그 달(신고하는 달) 기록 — 소득 종류 체크, 신고·전달·납부 체크, 메모."""
    client_id: int = 0
    month: str = ""             # YYYY-MM (신고하는 달)
    kinds: list = field(default_factory=list)    # 근로 · 일용 · 사업 · 퇴직 · 이자배당
    filed: bool = False         # 신고
    delivered: bool = False     # 전달 (납부서 등 거래처에 전달)
    paid: bool = False          # 납부
    memo: str = ""


@dataclass
class FilingTarget:
    """신고 리스트의 한 줄: 거래처(등록해 둔 거래처에서 체크) 또는 직접 추가한 업체."""
    id: Optional[int] = None
    tax: str = ""                       # 세목 (원천세 · 지급명세서 · 부가가치세 · 법인세 · 종합소득세)
    client_id: Optional[int] = None     # 거래처와 연결 (직접 추가한 업체는 None)
    name: str = ""                      # 직접 추가한 업체의 상호명 (거래처와 연결되면 거래처 상호명을 씀)
    rep_name: str = ""
    pay_day: str = ""                   # 원천세: 급여일 ("1"~"31", "말일", 익월은 앞에 "익": "익10", "익말일")
    memo: str = ""                      # 상세 메모 (늘 쓰는 것)


@dataclass
class FilingRecord:
    """신고 리스트 한 줄의 그 달 기록."""
    target_id: int = 0
    month: str = ""
    kinds: list = field(default_factory=list)   # 원천세: 근로 · 일용 · 사업 · 퇴직 · 이자배당
    filed: bool = False
    delivered: bool = False
    paid: bool = False
    excluded: bool = False              # 이 달 집계에서 제외
    memo: str = ""
    pay_amount: int = 0                 # 납부 금액 (부가세 · 법인세 · 종소세)
    prepaid_amount: int = 0             # 기납부 금액 (예정고지 · 중간예납 등)
