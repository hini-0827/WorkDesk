"""홈택스에서 내려받은 엑셀의 종류를 제목 줄로 알아보고 거래 목록으로 바꾼다.

세금계산서의 매출·매입은 파일 이름이 아니라 공급자·공급받는자 사업자번호를 거래처 번호와 비교해 정한다.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from .tables import ReadError, read_tables

# 거래 종류
INV_SALE, INV_SALE_ZERO, BILL_SALE = "inv_sale", "inv_sale_zero", "bill_sale"
INV_BUY, BILL_BUY = "inv_buy", "bill_buy"
CARD_SALE, CASH_SALE, CARD_BUY, CASH_BUY = "card_sale", "cash_sale", "card_buy", "cash_buy"

KIND_NAMES = {
    INV_SALE: "매출 세금계산서", INV_SALE_ZERO: "매출 세금계산서(영세율)", BILL_SALE: "매출 계산서",
    INV_BUY: "매입 세금계산서", BILL_BUY: "매입 계산서", CARD_SALE: "신용카드 매출", CASH_SALE: "현금영수증 매출",
    CARD_BUY: "사업용 신용카드 매입", CASH_BUY: "현금영수증 매입",
}


@dataclass(frozen=True)
class Tx:
    kind: str
    day: date
    supply: int
    tax: int
    partner: str = ""
    partner_no: str = ""
    approval: str = ""
    issued: Optional[date] = None


@dataclass
class HomeFile:
    name: str
    kinds: list[str] = field(default_factory=list)      # 이 파일이 담당하는 종류 (0건이어도)
    rows: list[Tx] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)


def norm(s: str) -> str:
    return re.sub(r"[\s\-_·ㆍ:()\[\]/*]+", "", str(s or ""))


def to_int(s: str) -> int:
    t = re.sub(r"[,\s원₩]", "", str(s or ""))
    neg = t.startswith(("-", "△", "▲", "−")) or (t.startswith("(") and t.endswith(")"))
    t = t.strip("-△▲−()")
    try:
        v = int(round(float(t))) if t else 0
    except ValueError:
        return 0
    return -v if neg else v


def to_date(s: str) -> Optional[date]:
    """2026-10-05 · 20261005 · 2026.10 · 2026년 10월 (일이 없으면 1일)."""
    m = re.match(r"\s*(20\d\d)\D{0,2}(\d{1,2})(?:\D{0,2}(\d{1,2}))?", str(s or ""))
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3] or 1))
    except ValueError:
        return None


def _col(head: list[str], *names: str) -> int:
    """제목이 같은 칸 → 그 글자로 시작하는 칸 순서로 찾는다. 없으면 -1."""
    for n in names:
        if n in head:
            return head.index(n)
    for n in names:
        for i, h in enumerate(head):
            if h.startswith(n):
                return i
    return -1


def _find_head(rows: list[list[str]]) -> tuple[int, list[str], str]:
    words = ("작성일자", "승인번호", "공급가액", "세액", "부가세", "합계금액", "승인일자", "매출일시", "거래일시", "매입일시",
             "거래일자", "승인년월", "거래년월", "매출액계", "가맹점명", "카드사", "건수", "발급일자", "봉사료", "공제여부", "거래구분")
    best, at = 0, -1
    for i, r in enumerate(rows[:40]):
        cells = [norm(c) for c in r]
        n = sum(1 for c in cells if any(c.startswith(w) for w in words))
        if n > best:
            best, at = n, i
    if best < 3:
        return -1, [], ""
    return at, [norm(c) for c in rows[at]], "".join(norm(c) for r in rows[:at] for c in r)


def parse_file(path: str, biz_no: str) -> HomeFile:
    """홈택스 엑셀 하나. 알아보지 못하면 ReadError."""
    out = HomeFile(Path(path).name)
    for rows in read_tables(path):
        at, head, title = _find_head(rows)
        if at < 0:
            continue
        _parse_table(out, rows[at + 1:], head, title, re.sub(r"\D", "", biz_no or ""))
    if not out.kinds:
        raise ReadError("홈택스 자료의 제목 줄(공급가액·세액·승인번호 등)을 찾지 못했습니다")
    out.kinds = list(dict.fromkeys(out.kinds))
    return out


def _parse_table(out: HomeFile, rows: list[list[str]], head: list[str], title: str, biz: str) -> None:
    has = lambda *n: _col(head, *n) >= 0  # noqa: E731
    if has("작성일자") and has("공급가액") and (has("공급자사업자등록번호") or has("공급받는자사업자등록번호")):
        _invoices(out, rows, head, title, biz)
    elif has("매출액계") or (has("승인년월", "거래년월") and has("신용카드결제", "신용카드")):
        _card_sales(out, rows, head)
    elif has("공급가액") and has("가맹점", "카드사", "카드번호", "공제여부"):
        card = has("카드사", "카드번호") and not has("거래구분", "발급수단")
        _receipts(out, rows, head, CARD_BUY if card else CASH_BUY)
    elif has("공급가액") and has("승인번호") and has("거래구분", "발급수단", "용도구분", "매출일시"):
        _receipts(out, rows, head, CASH_SALE)


def _get(r: list[str], i: int) -> str:
    return r[i] if 0 <= i < len(r) else ""


def _invoices(out: HomeFile, rows, head, title, biz) -> None:
    c_day, c_iss, c_app = _col(head, "작성일자"), _col(head, "발급일자"), _col(head, "승인번호")
    c_sup, c_tax = _col(head, "공급가액"), _col(head, "세액")
    c_sno, c_bno = _col(head, "공급자사업자등록번호"), _col(head, "공급받는자사업자등록번호")
    c_cls, c_typ = _col(head, "전자세금계산서분류", "전자계산서분류"), _col(head, "전자세금계산서종류", "전자계산서종류")
    names = [i for i, h in enumerate(head) if h == "상호" or h.endswith("상호")]
    s_name = next((i for i in names if i > c_sno), -1)
    b_name = next((i for i in names if i > c_bno), -1)
    bill_file = c_tax < 0 or ("전자계산서" in title and "세금계산서" not in title)
    title_dir = "sale" if "매출" in title and "매입" not in title else \
        "buy" if "매입" in title and "매출" not in title else ""
    other = 0
    dirs = {title_dir} if title_dir else set()
    for r in rows:
        day = to_date(_get(r, c_day))
        if day is None:
            continue
        sno, bno = (re.sub(r"\D", "", _get(r, c)) for c in (c_sno, c_bno))
        if biz and sno == biz:
            way = "sale"
        elif biz and bno == biz:
            way = "buy"
        elif not biz and title_dir:
            way = title_dir
        else:
            other += 1
            continue
        dirs.add(way)
        cls = _get(r, c_cls)
        bill = bill_file or ("계산서" in cls and "세금" not in cls)
        if bill:
            kind = BILL_SALE if way == "sale" else BILL_BUY
        elif way == "sale":
            kind = INV_SALE_ZERO if "영세" in _get(r, c_typ) + cls else INV_SALE
        else:
            kind = INV_BUY
        out.rows.append(Tx(kind, day, to_int(_get(r, c_sup)), to_int(_get(r, c_tax)),
                           _get(r, b_name if way == "sale" else s_name), bno if way == "sale" else sno,
                           _get(r, c_app), to_date(_get(r, c_iss))))
    if other:
        out.warns.append(f"공급자·공급받는자가 모두 이 거래처 사업자번호가 아닌 {other}건은 뺐습니다")
    for way in dirs:
        if bill_file:
            out.kinds.append(BILL_SALE if way == "sale" else BILL_BUY)
        else:
            out.kinds += [INV_SALE, INV_SALE_ZERO] if way == "sale" else [INV_BUY]
    out.kinds += [r.kind for r in out.rows]


def _card_sales(out: HomeFile, rows, head) -> None:
    c_day = _col(head, "승인년월", "거래년월", "승인월", "거래월", "년월")
    c_amt = _col(head, "매출액계", "합계금액", "합계", "신용카드결제", "신용카드")
    c_tip = _col(head, "봉사료")
    tip = 0
    out.kinds.append(CARD_SALE)
    for r in rows:
        day = to_date(_get(r, c_day))
        if day is None:
            continue
        total = to_int(_get(r, c_amt))
        tip += to_int(_get(r, c_tip))
        supply = round(total / 1.1)                  # 홈택스에는 공급대가만 있어 1.1로 나눔
        out.rows.append(Tx(CARD_SALE, day, supply, total - supply, "신용카드 매출"))
    if tip:
        out.warns.append(f"카드 매출에 봉사료 {tip:,}원이 있습니다. 신고서 금액에서 뺐는지 확인하세요")


def _receipts(out: HomeFile, rows, head, kind: str) -> None:
    c_day = _col(head, "승인일자", "승인일시", "매출일시", "매입일시", "거래일시", "거래일자", "사용일자", "이용일자")
    c_sup, c_tax = _col(head, "공급가액"), _col(head, "세액", "부가세", "부가가치세")
    c_app, c_ded = _col(head, "승인번호"), _col(head, "공제여부")
    c_name, c_no = _col(head, "가맹점명", "가맹점상호"), _col(head, "가맹점사업자", "사업자등록번호", "사업자번호")
    c_way = _col(head, "거래구분", "승인구분")
    out.kinds.append(kind)
    skipped_n = skipped_tax = 0
    for r in rows:
        day = to_date(_get(r, c_day))
        if day is None:
            continue
        s, t = to_int(_get(r, c_sup)), to_int(_get(r, c_tax))
        if "취소" in _get(r, c_way):
            s, t = -abs(s), -abs(t)
        if kind in (CARD_BUY, CASH_BUY) and c_ded >= 0 and not norm(_get(r, c_ded)).startswith("공제"):
            skipped_n += 1
            skipped_tax += t
            continue
        out.rows.append(Tx(kind, day, s, t, _get(r, c_name), re.sub(r"\D", "", _get(r, c_no)), _get(r, c_app)))
    if skipped_n:
        out.warns.append(f"{KIND_NAMES[kind]}: 불공제 {skipped_n}건(세액 {skipped_tax:,}원)은 뺐습니다")
    if kind in (CARD_BUY, CASH_BUY) and c_ded < 0:
        out.warns.append(f"{KIND_NAMES[kind]}: 공제 여부 칸이 없어 모두 공제로 보았습니다")


def merge(files: Iterable[HomeFile]) -> tuple[list[Tx], int]:
    """여러 파일을 합친다. 기간이 겹치게 받은 파일의 같은 거래는 한 번만. (거래 목록, 겹쳐서 뺀 건수)"""
    best: Counter = Counter()
    total = 0
    for f in files:
        c = Counter(f.rows)
        total += len(f.rows)
        for tx, n in c.items():
            if tx.approval and tx.kind in (INV_SALE, INV_SALE_ZERO, BILL_SALE, INV_BUY, BILL_BUY):
                n = 1
            best[tx] = max(best[tx], n)
    rows = sorted(best.elements(), key=lambda t: (t.kind, t.day, t.partner))
    return rows, total - len(rows)
