"""입력값 형식 검사 및 표시 형식 변환."""
from __future__ import annotations

import re
from datetime import date

from . import constants as C


def digits(value) -> str:
    if value is None:
        return ""
    return re.sub(r"\D", "", str(value))


# ---------------- 사업자등록번호 ----------------
_BIZ_WEIGHTS = [1, 3, 7, 1, 3, 7, 1, 3, 5]


def biz_no_checksum_ok(d: str) -> bool:
    if len(d) != 10 or not d.isdigit():
        return False
    nums = [int(c) for c in d]
    total = sum(n * w for n, w in zip(nums[:9], _BIZ_WEIGHTS))
    total += (nums[8] * 5) // 10
    return (10 - total % 10) % 10 == nums[9]


def check_biz_no(value) -> tuple[str, str | None]:
    """(숫자만 남긴 값, 오류메시지 또는 None)"""
    d = digits(value)
    if not d:
        return d, "사업자번호를 입력하세요."
    if len(d) != 10:
        return d, "사업자번호는 숫자 10자리여야 합니다."
    if not biz_no_checksum_ok(d):
        return d, "유효하지 않은 사업자번호입니다(검증번호 불일치). 번호를 다시 확인하세요."
    return d, None


def format_biz_no(d: str) -> str:
    d = digits(d)
    if len(d) == 10:
        return f"{d[:3]}-{d[3:5]}-{d[5:]}"
    return d


# ---------------- 주민등록번호 ----------------
def check_rrn(value) -> tuple[str, str | None]:
    d = digits(value)
    if not d:
        return d, None
    if len(d) != 13:
        return d, "주민등록번호는 숫자 13자리여야 합니다."
    g = int(d[6])
    if g not in range(1, 9) and g not in (0, 9):
        return d, "주민등록번호 7번째 자리가 올바르지 않습니다."
    century = {1: 1900, 2: 1900, 5: 1900, 6: 1900, 3: 2000, 4: 2000, 7: 2000, 8: 2000, 9: 1800, 0: 1800}[g]
    try:
        date(century + int(d[:2]), int(d[2:4]), int(d[4:6]))
    except ValueError:
        return d, "주민등록번호의 생년월일이 올바르지 않습니다."
    return d, None


def format_rrn(d: str) -> str:
    d = digits(d)
    return f"{d[:6]}-{d[6:]}" if len(d) == 13 else d


def mask_rrn(d: str) -> str:
    d = digits(d)
    if len(d) == 13:
        return f"{d[:6]}-{d[6]}******"
    return "*" * len(d)


# ---------------- 법인등록번호 ----------------
def check_corp_no(value) -> tuple[str, str | None]:
    d = digits(value)
    if not d:
        return d, None
    if len(d) != 13:
        return d, "법인등록번호는 숫자 13자리여야 합니다."
    return d, None


def parse_fee(value) -> tuple[int | None, str | None]:
    """'150,000원' 같은 입력을 정수로. (값, 오류메시지)"""
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, "기장료는 숫자로 입력하세요."
    if isinstance(value, int):
        return value, None
    if isinstance(value, float):
        return (int(value), None) if value.is_integer() else (None, "기장료는 원 단위 정수로 입력하세요.")
    s = str(value).replace(",", "").replace("원", "").replace(" ", "").strip()
    if not s:
        return None, None
    if not s.isdigit():
        return None, "기장료는 숫자로 입력하세요. (예: 150000)"
    return int(s), None


def format_fee(fee) -> str:
    return f"{fee:,}" if isinstance(fee, int) else ""


def format_corp_no(d: str) -> str:
    d = digits(d)
    return f"{d[:6]}-{d[6:]}" if len(d) == 13 else d


# ---------------- 거래처 전체 ----------------
def validate_client(c) -> list[tuple[str, str]]:
    """Client 객체를 검사해 [(필드키, 메시지)] 목록을 돌려준다. 값은 정규화된 상태로 수정된다."""
    errors: list[tuple[str, str]] = []

    c.code = (c.code or "").strip()
    if not c.code:
        errors.append(("code", "거래처코드를 입력하세요."))
    elif len(c.code) > 30:
        errors.append(("code", "거래처코드는 30자 이내로 입력하세요."))

    c.biz_no, err = check_biz_no(c.biz_no)
    if err:
        errors.append(("biz_no", err))

    c.name = (c.name or "").strip()
    if not c.name:
        errors.append(("name", "상호명을 입력하세요."))

    if c.client_type not in C.CLIENT_TYPES:
        errors.append(("client_type", "구분(법인/개인/공익법인)을 선택하세요."))

    c.address = (c.address or "").strip()
    c.zip_code = digits(c.zip_code)
    if c.zip_code and len(c.zip_code) not in (5, 6):
        errors.append(("zip_code", "우편번호는 숫자 5자리입니다."))

    c.rep_name = (c.rep_name or "").strip()
    if not c.rep_name:
        errors.append(("rep_name", "대표자명을 입력하세요."))

    if c.vat_type not in C.VAT_TYPES:
        errors.append(("vat_type", "부가세 구분(일반/간이/면세)이 올바르지 않습니다."))
    elif c.client_type in ("법인", "공익법인") and c.vat_type == "간이":
        errors.append(("vat_type", "법인은 간이과세자가 될 수 없습니다."))

    if c.status not in C.STATUSES:
        errors.append(("status", "상태(기장/신고대리/폐업/이관)가 올바르지 않습니다."))

    # rrn: None 은 '기존 값 유지' (수정 시)
    if c.rrn is not None:
        c.rrn, err = check_rrn(c.rrn)
        if err:
            errors.append(("rrn", err))

    if c.client_type in C.CORP_TYPES:
        c.corp_reg_no, err = check_corp_no(c.corp_reg_no)
        if err:
            errors.append(("corp_reg_no", err))
        if c.fiscal_month is not None and not (1 <= int(c.fiscal_month) <= 12):
            errors.append(("fiscal_month", "결산월은 1~12 사이여야 합니다."))
    else:
        # 법인 전용 항목은 법인이 아닐 때 저장하지 않는다
        c.corp_reg_no = ""
        c.fiscal_month = None

    if c.status == C.BOOKKEEPING_STATUS:
        fee = c.bookkeeping_fee
        if fee is not None:
            if not isinstance(fee, int) or fee < 0:
                errors.append(("bookkeeping_fee", "기장료는 0 이상의 숫자(원)로 입력하세요."))
            elif fee > C.MAX_BOOKKEEPING_FEE:
                errors.append(("bookkeeping_fee", "기장료 금액이 너무 큽니다. 월 기장료(원)를 확인하세요."))
    else:
        c.bookkeeping_fee = None  # 기장이 아닐 때는 저장하지 않는다

    if c.wht_type not in C.WHT_TYPES:
        errors.append(("wht_type", "원천세 신고유형이 올바르지 않습니다."))
    bad = [x for x in c.income_types if x not in C.INCOME_TYPES]
    if bad:
        errors.append(("income_types", f"알 수 없는 소득 종류: {', '.join(bad)}"))
    c.income_types = [x for x in C.INCOME_TYPES if x in c.income_types]

    c.memo = c.memo or ""
    return errors
