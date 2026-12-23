"""부가가치세 신고서(일반과세자, PDF·엑셀)에서 항목별 금액·세액을 읽는다.

서식의 항목 번호는 개정 때마다 밀리므로 항목 이름으로 찾고, 줄이 나뉘어 이름을 못 찾는 매출 (1)~(9)만 번호로 찾는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .tables import ReadError, read_tables

Pair = tuple[int, ...]
_DOT = r"[ㆍ·‧・･.,]?"

# (이름, 항목 글자 정규식(띄어쓰기 없음), 몇 번째로 나오는 것, 번호로도 찾기, 세액만 있는 칸)
FIELDS: list[tuple[str, str, int, int, bool]] = [
    ("s_inv", r"(?<!발행)세금계산서(?:발급|교부)분", 1, 1, False),
    ("s_buyer", r"매입자발행세금계산서", 1, 2, False),
    ("s_card", rf"신용카드{_DOT}현금영수증발행분", 1, 3, False),
    ("s_etc", r"기타\(?정규영수증외매출분", 1, 4, False),
    ("s_inv0", r"(?<!발행)세금계산서(?:발급|교부)분", 2, 5, False),
    ("s_etc0", r"$^", 1, 6, False),
    ("s_miss", r"예정신고누락분(?!명세)", 1, 7, False),
    ("s_bad", r"대손세액가감", 1, 8, True),
    ("s_sum", r"합계(?!표|액)", 1, 9, False),
    ("p_inv", r"일반매입", 1, 0, False),
    ("p_defer", r"납부유예", 1, 0, True),
    ("p_fixed", r"고정자산매입", 1, 0, False),
    ("p_miss", r"예정신고누락분(?!명세)", 2, 0, False),
    ("p_buyer", r"매입자발행세금계산서", 2, 0, False),
    ("p_etc", r"그밖의공제매입세액(?!명세)", 1, 0, False),
    ("p_sum", r"합계(?!표|액)", 2, 0, False),
    ("p_no", r"공제받지못할매입세액(?!명세)", 1, 0, False),
    ("p_net", r"차감계", 1, 0, False),
    ("pay", r"납부\(환급\)세액", 1, 0, True),
    ("card_credit", r"신용카드매출전표등발행공제", 1, 0, True),
    ("prenotice", r"예정고지세액", 1, 0, True),
    ("penalty", r"가산세액계", 1, 0, True),
    ("final", r"차(?:가)?감(?:하여)?납부할세액", 1, 0, True),
    ("c_inv", r"일반매입", 2, 0, False),
    ("c_fixed", r"고정자산매입", 2, 0, False),
    ("bill_sale", r"(?<!세금)계산서발급금액", 1, 0, False),
    ("bill_buy", r"(?<!세금)계산서수취금액", 1, 0, False),
]


@dataclass
class TaxReturn:
    name: str
    values: dict[str, Pair] = field(default_factory=dict)   # 신고서에 그 칸이 있으면 (비어 있으면 0)
    digits: str = ""                                        # 신고서의 숫자만 (사업자번호 확인용)
    year: int = 0
    half: int = 0                                           # 부가세: 기 · 원천세: 지급월


_NUM = re.compile(r"[-△▲−]?\s?\d[\d,]*")
_RATE = re.compile(r"\d+\s*/\s*[\d,]+")
_CODE = re.compile(r"\(\s*\d{1,2}(?:\s*-\s*\d)?\s*\)|[①-⑳㉑-㉟㊱-㊿]")
_HANGUL = re.compile(r"[가-힣]")


def _to_int(t: str) -> int:
    neg = t[0] in "-△▲−"
    d = re.sub(r"\D", "", t)
    return (-1 if neg else 1) * int(d or 0)


def _amounts(tail: str) -> tuple[list[int], Optional[int]]:
    """항목 이름 오른쪽의 숫자들과, 세율(10/100)이 몇 번째 숫자 뒤에 있는지."""
    tail = _CODE.sub(" ", tail)
    # 첫 숫자 뒤에 한글이 다시 나오면 옆 칸의 다른 항목이므로 거기까지만
    first = re.search(r"\d", tail)
    if first:
        nxt = _HANGUL.search(tail, first.start())
        if nxt:
            tail = tail[:nxt.start()]
    rate = _RATE.search(tail)
    before = [_to_int(x) for x in _NUM.findall(tail[:rate.start()] if rate else tail)]
    after = [_to_int(x) for x in _NUM.findall(tail[rate.end():])] if rate else []
    if before and 1 <= before[0] <= 99:             # 괄호 없이 적힌 항목 번호
        before = before[1:]
    return before + after, (len(before) if rate else None)


def _pair(nums: list[int], rate_at: Optional[int], tax_only: bool) -> Pair:
    if not nums:
        return 0, 0
    if tax_only:
        return 0, nums[-1]
    if rate_at is not None:
        return (nums[0] if rate_at else 0), (nums[-1] if len(nums) > rate_at else 0)
    return nums[0], (nums[1] if len(nums) > 1 else 0)


def _squash(row: str) -> tuple[str, list[int]]:
    """띄어쓰기를 뺀 글자와 원래 위치."""
    keep = [i for i, ch in enumerate(row) if not ch.isspace()]
    return "".join(row[i] for i in keep), keep


def parse_rows(rows: list[str], name: str = "") -> TaxReturn:
    """신고서의 줄(왼쪽→오른쪽 글자) 목록에서 항목을 찾는다. 신고서가 아니면 ReadError."""
    out = TaxReturn(name)
    whole = "".join(_squash(r)[0] for r in rows)
    if "부가가치세" not in whole or "매출세액" not in whole:
        raise ReadError("부가가치세 신고서로 보이지 않습니다")
    if "간이과세자부가가치세" in whole and "일반과세자부가가치세" not in whole:
        raise ReadError("간이과세자 신고서는 아직 대조할 수 없습니다 (일반과세자만)")
    out.digits = re.sub(r"\D", "", whole)
    m = re.search(r"(20\d\d)년제?([12])기", whole)
    if m:
        out.year, out.half = int(m[1]), int(m[2])
    sq = [_squash(r) for r in rows]
    for key, pat, nth, code, tax_only in FIELDS:
        rx, n = re.compile(pat), 0
        for i, (text, pos) in enumerate(sq):
            if len(_HANGUL.findall(text)) > 70:       # 작성방법 설명 문장
                continue
            for hit in rx.finditer(text):
                n += 1
                if n < nth:
                    continue
                nums, rate_at = _amounts(rows[i][pos[hit.end() - 1] + 1:])
                if not nums and i + 1 < len(rows) and not _HANGUL.search(rows[i + 1]):
                    nums, rate_at = _amounts(rows[i + 1])     # 이름이 두 줄이라 금액이 아랫줄로 밀린 경우
                out.values[key] = _pair(nums, rate_at, tax_only)
                break
            if key in out.values:
                break
        if code and not any(out.values.get(key, (0, 0))):
            got = _by_code(rows, code)
            if got is not None:
                out.values[key] = _pair(*got, tax_only)
    if not ({"s_inv", "s_sum", "p_inv"} & set(out.values)):
        raise ReadError("신고서 항목을 찾지 못했습니다")
    return out


def _by_code(rows: list[str], code: int):
    for r in rows:
        if r.count("(") > 6:                          # 합계 계산식 등
            continue
        m = re.search(rf"\(\s*{code}\s*\)", r)
        if m and "+" not in r:
            return _amounts(r[m.end():])
    return None


# ---------------- 파일 읽기 ----------------
def pdf_rows(path: str) -> list[str]:
    """PDF 글자를 화면 위치(위→아래, 왼쪽→오른쪽) 순서의 줄로. 그림뿐인 PDF면 빈 목록."""
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument(None)
    err = doc.load(path)
    if err != QPdfDocument.Error.None_:
        locked = err in (QPdfDocument.Error.IncorrectPassword, QPdfDocument.Error.UnsupportedSecurityScheme)
        doc.close()
        raise ReadError("암호가 걸린 PDF입니다. 암호를 풀어 저장한 뒤 넣어 주세요" if locked else "PDF를 열지 못했습니다")
    out: list[str] = []
    try:
        for pg in range(min(doc.pageCount(), 40)):
            text = doc.getAllText(pg).text()
            words = []
            for m in re.finditer(r"\S+", text):
                b = doc.getSelectionAtIndex(pg, m.start(), m.end() - m.start()).boundingRectangle()
                if b.height() > 0:
                    words.append((b.center().y(), b.left(), b.height(), m.group()))
            words.sort()
            line: list[tuple] = []
            for w in words:
                if line and w[0] - line[0][0] > max(2.0, min(line[0][2], w[2]) * 0.6):
                    out.append(" ".join(x[3] for x in sorted(line, key=lambda x: x[1])))
                    line = []
                line.append(w)
            if line:
                out.append(" ".join(x[3] for x in sorted(line, key=lambda x: x[1])))
    finally:
        doc.close()
    return out


def file_rows(path: str) -> list[str]:
    """PDF · 엑셀을 줄(왼쪽→오른쪽 글자) 목록으로."""
    if Path(path).suffix.lower() == ".pdf":
        rows = pdf_rows(path)
        if sum(len(r) for r in rows) < 50:
            raise ReadError("글자가 없는 그림 PDF라 읽을 수 없습니다. 금액을 직접 적어 주세요")
        return rows
    rows = [" ".join(c for c in r if c) for t in read_tables(path) for r in t]
    return [r for r in rows if r]


def parse_file(path: str) -> TaxReturn:
    return parse_rows(file_rows(path), Path(path).name)
