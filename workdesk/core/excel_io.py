"""엑셀(.xlsx) 표준 양식 생성, 업로드 파싱·검증, 오류 행 내보내기."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import constants as C
from .models import Client
from .validators import format_biz_no, format_corp_no, format_fee, mask_rrn, parse_fee, validate_client

SHEET_NAME = "거래처"
INCOME_PREFIX = "소득_"
MAX_TEMPLATE_ROWS = 2000
_TRUE_MARKS = {"o", "○", "◯", "v", "✓", "✔", "y", "yes", "예", "1", "true", "선택"}


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    required: bool = False
    width: int = 14
    text: bool = False          # 텍스트 서식(앞자리 0 보존)
    choices: Optional[list] = None
    guide: str = ""


COLUMNS: list[Column] = [
    Column("code", "거래처코드", True, 12, True, guide="중복 불가. 숫자·문자 모두 가능"),
    Column("biz_no", "사업자번호", True, 15, True, guide="10자리. 하이픈(-) 있어도 됨"),
    Column("name", "상호명", True, 24, guide="회사명(상호)"),
    Column("client_type", "구분", True, 10, choices=C.CLIENT_TYPES, guide=" / ".join(C.CLIENT_TYPES)),
    Column("zip_code", "우편번호", False, 10, True, guide="숫자 5자리 (선택)"),
    Column("address", "주소", False, 36),
    Column("rep_name", "대표자명", True, 10),
    Column("vat_type", "부가세구분", False, 11, choices=C.VAT_TYPES,
           guide=" / ".join(C.VAT_TYPES) + f" (비우면 {C.DEFAULT_VAT})"),
    Column("status", "상태", False, 10, choices=C.STATUSES,
           guide=" / ".join(C.STATUSES) + f" (비우면 {C.DEFAULT_STATUS})"),
    Column("bookkeeping_fee", "기장료", False, 12,
           guide="상태가 '기장'일 때만 입력. 월 기장료(원), 숫자만 (예: 150000)"),
    Column("rrn", "대표자주민번호", False, 16, True, guide="13자리. 저장 시 암호화됨"),
    Column("corp_reg_no", "법인등록번호", False, 16, True, guide="법인·공익법인만 입력. 13자리"),
    Column("fiscal_month", "결산월", False, 8, guide="법인·공익법인만 입력. 1~12 (비우면 12)"),
    Column("wht_type", "원천세신고유형", False, 14, choices=C.WHT_TYPES,
           guide=" / ".join(C.WHT_TYPES) + f" (비우면 {C.DEFAULT_WHT})"),
] + [
    Column("income:" + t, INCOME_PREFIX + t, False, 11, choices=["O"],
           guide=f"원천세 소득 종류 '{t}' 해당 시 O") for t in C.INCOME_TYPES
] + [
    Column("memo", "메모", False, 30),
]

ERROR_HEADER = "오류사유"


def _norm_header(h) -> str:
    return "".join(str(h or "").replace("*", "").split())


_HEADER_TO_COL = {_norm_header(c.header): c for c in COLUMNS}
# 사용자가 쓰기 쉬운 별칭
_HEADER_TO_COL.update({
    "상호": _HEADER_TO_COL["상호명"], "회사명": _HEADER_TO_COL["상호명"],
    "사업자등록번호": _HEADER_TO_COL["사업자번호"], "대표자": _HEADER_TO_COL["대표자명"],
    "부가세": _HEADER_TO_COL["부가세구분"], "주민번호": _HEADER_TO_COL["대표자주민번호"],
    "주민등록번호": _HEADER_TO_COL["대표자주민번호"], "원천세": _HEADER_TO_COL["원천세신고유형"],
    "신고유형": _HEADER_TO_COL["원천세신고유형"],
    "기장료(월)": _HEADER_TO_COL["기장료"], "월기장료": _HEADER_TO_COL["기장료"],
})
for _t in C.INCOME_TYPES:
    _HEADER_TO_COL[_norm_header(_t)] = _HEADER_TO_COL[_norm_header(INCOME_PREFIX + _t)]


class UploadFormatError(Exception):
    pass


@dataclass
class RowResult:
    row_no: int
    client: Client
    raw: dict                    # key -> 원본 문자열
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def display(self, key: str) -> str:
        """미리보기용 표시값 (주민번호는 가림)."""
        c = self.client
        if key == "biz_no":
            return format_biz_no(c.biz_no) if self.ok else self.raw.get(key, "")
        if key == "rrn":
            return mask_rrn(c.rrn) if c.rrn else ("(형식오류)" if self.raw.get("rrn") else "")
        if key == "corp_reg_no":
            return format_corp_no(c.corp_reg_no)
        if key.startswith("income:"):
            return "O" if key[7:] in c.income_types else ""
        if key == "bookkeeping_fee":
            return format_fee(c.bookkeeping_fee) if c.bookkeeping_fee is not None else self.raw.get(key, "")
        if key == "fiscal_month":
            return str(c.fiscal_month) if c.fiscal_month else self.raw.get(key, "")
        return self.raw.get(key, "")


@dataclass
class UploadResult:
    rows: list
    file_path: str

    @property
    def ok_rows(self) -> list:
        return [r for r in self.rows if r.ok]

    @property
    def error_rows(self) -> list:
        return [r for r in self.rows if not r.ok]


# ---------------- 양식 ----------------
_HEAD_FILL = PatternFill("solid", fgColor="E8EEF9")
_REQ_FILL = PatternFill("solid", fgColor="FDE7D9")
_THIN = Side(style="thin", color="C9CFD8")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _write_headers(ws, extra: Optional[list] = None) -> None:
    headers = [c.header + ("*" if c.required else "") for c in COLUMNS] + (extra or [])
    for i, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=i, value=h)
        col = COLUMNS[i - 1] if i <= len(COLUMNS) else None
        cell.fill = _REQ_FILL if (col and col.required) else _HEAD_FILL
        cell.font = Font(bold=True, color="1F2937")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _BORDER
        ws.column_dimensions[get_column_letter(i)].width = col.width if col else 40
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"


def write_template(path: str) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    _write_headers(ws)
    last = MAX_TEMPLATE_ROWS + 1
    for i, col in enumerate(COLUMNS, start=1):
        letter = get_column_letter(i)
        if col.text:
            for r in range(2, last + 1):
                ws[f"{letter}{r}"].number_format = "@"
        if col.choices:
            dv = DataValidation(type="list", formula1='"' + ",".join(col.choices) + '"', allow_blank=True,
                                showErrorMessage=True, errorTitle="입력 오류",
                                error="목록에 있는 값만 입력할 수 있습니다.")
            dv.add(f"{letter}2:{letter}{last}")
            ws.add_data_validation(dv)

    guide = wb.create_sheet("작성안내")
    guide["A1"] = "OFFICE 거래처 일괄 등록 양식"
    guide["A1"].font = Font(bold=True, size=14)
    guide["A2"] = "'거래처' 시트의 2행부터 한 줄에 거래처 1건씩 입력하세요. 주황색 머리글(*)은 필수 항목입니다."
    guide["A3"] = "사업자번호가 이미 등록된 거래처와 같거나, 형식이 맞지 않는 행은 등록되지 않고 오류 사유가 표시됩니다."
    guide.append([])
    guide.append(["열 이름", "필수", "입력 방법"])
    for c in guide[5]:
        c.font = Font(bold=True)
        c.fill = _HEAD_FILL
    for col in COLUMNS:
        guide.append([col.header, "필수" if col.required else "", col.guide])
    guide.column_dimensions["A"].width = 22
    guide.column_dimensions["B"].width = 8
    guide.column_dimensions["C"].width = 70
    wb.save(path)


# ---------------- 업로드 ----------------
def _cell_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "O" if v else ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, int):
        return str(v)
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v).strip()


def parse_upload(path: str, existing_biz: set, existing_codes: set) -> UploadResult:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # 손상 파일, 암호 걸린 파일, .xls 등
        raise UploadFormatError(f"엑셀 파일을 열 수 없습니다: {e}") from e
    try:
        ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.worksheets[0]
        rows_iter = ws.iter_rows(values_only=True)
        try:
            header_row = next(rows_iter)
        except StopIteration:
            raise UploadFormatError("빈 파일입니다.")
        col_map: dict[int, Column] = {}
        for idx, h in enumerate(header_row):
            col = _HEADER_TO_COL.get(_norm_header(h))
            if col and col not in col_map.values():
                col_map[idx] = col
        found = {c.key for c in col_map.values()}
        missing = [c.header for c in COLUMNS if c.required and c.key not in found]
        if missing:
            raise UploadFormatError(
                "필수 열이 없습니다: " + ", ".join(missing) + "\n표준 양식을 내려받아 사용하세요.")

        results: list[RowResult] = []
        seen_biz: dict[str, int] = {}
        seen_code: dict[str, int] = {}
        for row_no, values in enumerate(rows_iter, start=2):
            raw = {col.key: _cell_str(values[idx]) if idx < len(values) else ""
                   for idx, col in col_map.items()}
            if not any(raw.values()):
                continue
            results.append(_build_row(row_no, raw, existing_biz, existing_codes, seen_biz, seen_code))
        if not results:
            raise UploadFormatError("등록할 데이터가 없습니다. 2행부터 거래처를 입력하세요.")
        return UploadResult(rows=results, file_path=path)
    finally:
        wb.close()


def _build_row(row_no, raw, existing_biz, existing_codes, seen_biz, seen_code) -> RowResult:
    errors: list[str] = []
    fm_raw = raw.get("fiscal_month", "").replace("월", "").strip()
    fiscal_month = None
    if fm_raw:
        try:
            fiscal_month = int(float(fm_raw))
        except ValueError:
            errors.append("결산월은 1~12 숫자로 입력하세요.")
    ctype = raw.get("client_type", "").replace(" ", "")
    if ctype in C.CORP_TYPES and fiscal_month is None and not fm_raw:
        fiscal_month = C.DEFAULT_FISCAL_MONTH
    status = raw.get("status", "").replace(" ", "") or C.DEFAULT_STATUS
    fee, fee_err = parse_fee(raw.get("bookkeeping_fee", ""))
    if fee_err:
        errors.append(fee_err)
    if fee is not None and status != C.BOOKKEEPING_STATUS:
        errors.append("기장료는 상태가 '기장'일 때만 입력할 수 있습니다.")
    c = Client(
        code=raw.get("code", ""), biz_no=raw.get("biz_no", ""), name=raw.get("name", ""),
        client_type=ctype, address=raw.get("address", ""), zip_code=raw.get("zip_code", ""),
        rep_name=raw.get("rep_name", ""),
        vat_type=raw.get("vat_type", "").replace(" ", "") or C.DEFAULT_VAT,
        status=status, bookkeeping_fee=fee,
        rrn=raw.get("rrn", ""), corp_reg_no=raw.get("corp_reg_no", ""), fiscal_month=fiscal_month,
        wht_type=raw.get("wht_type", "").replace(" ", "") or C.DEFAULT_WHT,
        income_types=[t for t in C.INCOME_TYPES if raw.get("income:" + t, "").strip().casefold() in _TRUE_MARKS],
        memo=raw.get("memo", ""),
    )
    if ctype not in C.CORP_TYPES and (raw.get("corp_reg_no") or fm_raw):
        errors.append("법인등록번호·결산월은 구분이 '법인' 또는 '공익법인'일 때만 입력할 수 있습니다.")
    for t in C.INCOME_TYPES:
        v = raw.get("income:" + t, "").strip()
        if v and v.casefold() not in _TRUE_MARKS:
            errors.append(f"소득_{t} 칸에는 O만 입력하세요.")
    errors.extend(msg for _f, msg in validate_client(c))

    if c.biz_no and not any("사업자번호" in e for e in errors):
        if c.biz_no in existing_biz:
            errors.append("이미 등록된 사업자번호입니다.")
        elif c.biz_no in seen_biz:
            errors.append(f"파일 안에서 사업자번호가 중복됩니다({seen_biz[c.biz_no]}행).")
        else:
            seen_biz[c.biz_no] = row_no
    if c.code:
        if c.code in existing_codes:
            errors.append("이미 사용 중인 거래처코드입니다.")
        elif c.code in seen_code:
            errors.append(f"파일 안에서 거래처코드가 중복됩니다({seen_code[c.code]}행).")
        else:
            seen_code[c.code] = row_no
    return RowResult(row_no=row_no, client=c, raw=raw, errors=errors)


def write_error_rows(path: str, rows: list) -> None:
    """오류 행을 양식 그대로 저장(마지막 열에 오류사유). 고친 뒤 그대로 다시 업로드할 수 있다."""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    _write_headers(ws, extra=[ERROR_HEADER])
    red = Font(color="B91C1C")
    for r_i, r in enumerate(rows, start=2):
        for c_i, col in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=r_i, column=c_i, value=r.raw.get(col.key, ""))
            if col.text:
                cell.number_format = "@"
        err = ws.cell(row=r_i, column=len(COLUMNS) + 1, value=" / ".join(r.errors))
        err.font = red
    wb.save(path)
