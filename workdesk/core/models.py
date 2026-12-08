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
