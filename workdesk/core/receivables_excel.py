"""미수관리 보고용 엑셀 저장.

- 월별: 그 달 거래처별 청구·세금계산서·입금·미수 (+ 위쪽에 요약)
- 연간: '연간 미수'와 '세금계산서 대조' 두 시트
주민등록번호 등 민감한 정보는 넣지 않는다 (상호명·대표자·사업자번호·금액만).
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import receivables as R
from .validators import format_biz_no

MONEY = '#,##0;-#,##0;"-"'          # 0 은 ‘-’ 로
_THIN = Side(style="thin", color="D9D4D2")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = PatternFill("solid", fgColor="F0CFCC")     # 프로그램과 같은 파스텔 톤
_TOTAL_FILL = PatternFill("solid", fgColor="F5F3F2")
_HEAD_FONT = Font(bold=True, color="5A3B3A")
_TITLE_FONT = Font(bold=True, size=15, color="45403F")
_SUB_FONT = Font(color="6E6866")
_RED = "A9605C"
_OK = "7A7270"
_WARN = "A9726F"
CENTER = Alignment(horizontal="center", vertical="center")
RIGHT = Alignment(horizontal="right", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def fee_name(group: Optional[str]) -> str:
    return "기장료" if group in (None, "기장") else "수수료"


def _title(ws, title: str, sub: str, width: int) -> int:
    """제목 두 줄. 다음 쓸 행 번호를 돌려준다."""
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, sub).font = _SUB_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=width)
    ws.row_dimensions[1].height = 26
    return 4


def _summary(ws, row: int, items: list[tuple[str, object]]) -> int:
    """요약: 한 줄에 한 항목 (B칸 = 항목명, C~E칸 합쳐서 = 값)."""
    for name, val in items:
        a = ws.cell(row, 2, name)
        a.font, a.fill, a.alignment, a.border = _HEAD_FONT, _TOTAL_FILL, CENTER, _BORDER
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=5)
        for col in (3, 4, 5):
            ws.cell(row, col).border = _BORDER
        b = ws.cell(row, 3, val)
        b.font, b.alignment = Font(bold=True), RIGHT
        if isinstance(val, int):
            b.number_format = MONEY
        row += 1
    return row + 1


def _header(ws, row: int, cols: list[str]) -> None:
    for i, h in enumerate(cols, 1):
        c = ws.cell(row, i, h)
        c.font, c.fill, c.alignment, c.border = _HEAD_FONT, _HEAD_FILL, CENTER, _BORDER
    ws.row_dimensions[row].height = 22


def _put(ws, row: int, col: int, value, *, money=False, align=None, bold=False, color=None, fill=None):
    c = ws.cell(row, col, value)
    c.border = _BORDER
    if money:
        c.number_format = MONEY
        c.alignment = RIGHT
    elif align is not None:
        c.alignment = align
    if bold or color:
        c.font = Font(bold=bold, color=color)
    if fill is not None:
        c.fill = fill
    return c


def _finish(ws, head_row: int, widths: Iterable[int], landscape: bool = True) -> None:
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(head_row + 1, 3)
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4


def _d(s: str) -> str:
    """보고서 날짜: 화면과 같은 12/31 형식."""
    if s and len(s) >= 10 and s[4] == "-":
        return f"{s[5:7]}/{s[8:10]}"
    return s or ""


# ---------------- 월별 ----------------
def month_rows_for_report(rows: list[R.Row]) -> list[R.Row]:
    """청구도 미수도 없는 빈 행(예: 금액을 아직 넣지 않은 신고대리)은 빼고."""
    return [r for r in rows if r.saved or r.record.total or r.cumulative_unpaid]


def export_month(path: str, rows: list[R.Row], month: str, group: Optional[str] = None,
                 view: str = "전체", today: Optional[date] = None) -> int:
    """월별 보고서를 저장. 저장한 거래처 수."""
    today = today or date.today()
    fn = fee_name(group)
    rows = month_rows_for_report(rows)
    s = R.summarize(rows)
    wb = Workbook()
    ws = wb.active
    y, m = int(month[:4]), int(month[5:7])
    ws.title = f"{y}년 {m}월"
    cols = ["No", "상호명", "대표자", "사업자번호",
            f"{fn}", "세금계산서", "발급일", "입금일", "입금액",
            "조정료", "세금계산서", "발급일", "입금일", "입금액",
            "당월 미수", "누적 미수", "메모"]
    page = f"{group} · " if group else ""
    r0 = _title(ws, f"{y}년 {m}월 미수 관리 ({group or '전체'})",
                f"{page}보기: {view} · {len(rows)}곳 · 작성일 {today.isoformat()}", len(cols))
    r0 = _summary(ws, r0, [("청구액", s.billed), ("입금액", s.paid), ("당월 미수", s.unpaid),
                           ("누적 미수", s.cumulative_unpaid), ("세금계산서 미발급", f"{s.not_issued}건")])
    _header(ws, r0, cols)
    red = _RED
    for i, row in enumerate(rows, 1):
        rec, c = row.record, row.client
        r = r0 + i
        memo = rec.memo if row.saved else ("(청구 전) " + rec.memo).strip()
        vals = [
            (i, dict(align=CENTER)), (c.name, dict(bold=True, align=LEFT)), (c.rep_name, dict(align=CENTER)),
            (format_biz_no(c.biz_no) if c.biz_no else "", dict(align=CENTER)),
            (rec.fee, dict(money=True)),
            ("발급" if rec.invoice_issued else ("미발급" if rec.fee else ""),
             dict(align=CENTER, color=None if rec.invoice_issued else _WARN)),
            (_d(rec.invoice_date), dict(align=CENTER)), (_d(rec.paid_date), dict(align=CENTER)),
            (rec.paid_amount, dict(money=True)),
            (rec.adjust_amount, dict(money=True)),
            ("발급" if rec.adjust_invoice_issued else ("미발급" if rec.adjust_amount else ""),
             dict(align=CENTER, color=None if rec.adjust_invoice_issued else _WARN)),
            (_d(rec.adjust_invoice_date), dict(align=CENTER)), (_d(rec.adjust_paid_date), dict(align=CENTER)),
            (rec.adjust_paid_amount, dict(money=True)),
            (rec.unpaid, dict(money=True, bold=bool(rec.unpaid), color=red if rec.unpaid else None)),
            (row.cumulative_unpaid, dict(money=True, bold=bool(row.cumulative_unpaid),
                                         color=red if row.cumulative_unpaid else None)),
            (memo, dict(align=LEFT)),
        ]
        for col, (v, kw) in enumerate(vals, 1):
            _put(ws, r, col, v, **kw)
    # 합계
    r = r0 + len(rows) + 1
    sums = {5: sum(x.record.fee for x in rows), 9: sum(x.record.paid_amount for x in rows),
            10: sum(x.record.adjust_amount for x in rows), 14: sum(x.record.adjust_paid_amount for x in rows),
            15: s.unpaid, 16: s.cumulative_unpaid}
    for col in range(1, len(cols) + 1):
        if col == 2:
            _put(ws, r, col, "합계", bold=True, align=CENTER, fill=_TOTAL_FILL)
        elif col in sums:
            _put(ws, r, col, sums[col], money=True, bold=True, fill=_TOTAL_FILL,
                 color=red if col in (15, 16) and sums[col] else None)
        else:
            _put(ws, r, col, "", fill=_TOTAL_FILL)
    _finish(ws, r0, [5, 22, 10, 14, 12, 10, 11, 11, 12, 12, 10, 11, 11, 12, 12, 12, 26])
    wb.save(path)
    return len(rows)


def export_agency_month(path: str, rows: list[R.AgencyRow], summary: R.AgencySummary, month: str,
                        view: str = "전체", today: Optional[date] = None) -> int:
    """신고대리 월별 보고서 (상호명·대표자·수수료·세금계산서·입금일·입금액·미수·메모)."""
    today = today or date.today()
    wb = Workbook()
    ws = wb.active
    y, m = int(month[:4]), int(month[5:7])
    ws.title = f"{y}년 {m}월"
    cols = ["No", "상호명", "대표자", "수수료", "세금계산서", "발급일", "입금일", "입금액", "미수", "메모"]
    r0 = _title(ws, f"{y}년 {m}월 미수 관리 (신고대리)",
                f"보기: {view} · {len(rows)}건 · 작성일 {today.isoformat()}", len(cols))
    r0 = _summary(ws, r0, [("청구액", summary.billed), ("입금액", summary.paid), ("이 달 미수", summary.unpaid),
                           ("누적 미수", summary.cumulative_unpaid), ("세금계산서 미발급", f"{summary.not_issued}건")])
    _header(ws, r0, cols)
    for i, row in enumerate(rows, 1):
        r = r0 + i
        inv = row.invoice
        inv_date = row.entry.invoice_date if row.entry else row.legacy.record.invoice_date
        vals = [(i, dict(align=CENTER)), (row.name, dict(bold=True, align=LEFT)), (row.rep_name, dict(align=CENTER)),
                (row.fee, dict(money=True)),
                (inv, dict(align=CENTER, color=None if inv == "발급" else (_WARN if inv == "일부" else _RED))),
                (_d(inv_date), dict(align=CENTER)), (_d(row.paid_date), dict(align=CENTER)),
                (row.paid_amount, dict(money=True)),
                (row.unpaid, dict(money=True, bold=bool(row.unpaid), color=_RED if row.unpaid else None)),
                (row.memo, dict(align=LEFT))]
        for col, (v, kw) in enumerate(vals, 1):
            _put(ws, r, col, v, **kw)
    r = r0 + len(rows) + 1
    sums = {4: sum(x.fee for x in rows), 8: sum(x.paid_amount for x in rows), 9: sum(x.unpaid for x in rows)}
    for col in range(1, len(cols) + 1):
        if col == 2:
            _put(ws, r, col, "합계", bold=True, align=CENTER, fill=_TOTAL_FILL)
        elif col in sums:
            _put(ws, r, col, sums[col], money=True, bold=True, fill=_TOTAL_FILL,
                 color=_RED if col == 9 and sums[col] else None)
        else:
            _put(ws, r, col, "", fill=_TOTAL_FILL)
    _finish(ws, r0, [5, 24, 12, 13, 11, 12, 12, 13, 13, 36])
    wb.save(path)
    return len(rows)


# ---------------- 연간 ----------------
def export_year(path: str, db, year: int, group: Optional[str] = None, today: Optional[date] = None) -> int:
    """연간 보고서(연간 미수 + 세금계산서 대조)를 저장. 거래처 수(연간 미수 기준)."""
    today = today or date.today()
    wb = Workbook()
    months = [f"{m}월" for m in range(1, 13)]
    title = group or "전체"

    # --- 연간 미수 ---
    yrows, s = R.build_year(db, year, group)
    ws = wb.active
    ws.title = "연간 미수"
    cols = ["No", "상호명"] + months + ["연간 청구액", "연간 입금액", "연간 미수"]
    r0 = _title(ws, f"{year}년 연간 미수 ({title})",
                f"{len(yrows)}곳 · 작성일 {today.isoformat()} · 빈 칸 = 그 달 청구 없음", len(cols))
    r0 = _summary(ws, r0, [("연간 청구액", s.billed), ("연간 입금액", s.paid), ("연간 미수", s.unpaid),
                           ("미수 거래처", f"{s.unpaid_clients}곳")])
    _header(ws, r0, cols)
    for i, yr in enumerate(yrows, 1):
        r = r0 + i
        _put(ws, r, 1, i, align=CENTER)
        _put(ws, r, 2, yr.client.name, bold=True, align=LEFT)
        for m in range(12):
            v = yr.monthly_unpaid[m]
            _put(ws, r, 3 + m, "" if v is None else v, money=v is not None, color=_RED if v else None)
        _put(ws, r, 15, yr.billed, money=True)
        _put(ws, r, 16, yr.paid, money=True)
        _put(ws, r, 17, yr.unpaid, money=True, bold=bool(yr.unpaid), color=_RED if yr.unpaid else None)
    r = r0 + len(yrows) + 1
    _put(ws, r, 1, "", fill=_TOTAL_FILL)
    _put(ws, r, 2, "합계", bold=True, align=CENTER, fill=_TOTAL_FILL)
    for m in range(12):
        _put(ws, r, 3 + m, s.monthly_unpaid[m], money=True, bold=True, fill=_TOTAL_FILL,
             color=_RED if s.monthly_unpaid[m] else None)
    _put(ws, r, 15, s.billed, money=True, bold=True, fill=_TOTAL_FILL)
    _put(ws, r, 16, s.paid, money=True, bold=True, fill=_TOTAL_FILL)
    _put(ws, r, 17, s.unpaid, money=True, bold=True, fill=_TOTAL_FILL, color=_RED if s.unpaid else None)
    _finish(ws, r0, [5, 22] + [10] * 12 + [13, 13, 13])

    # --- 세금계산서 대조 ---
    irows, si = R.build_year_invoices(db, year, group)
    ws = wb.create_sheet("세금계산서 대조")
    cols = ["No", "상호명"] + months + ["청구액", "발급액", "미발급액"]
    r0 = _title(ws, f"{year}년 세금계산서 대조 ({title})",
                f"{len(irows)}곳 · 작성일 {today.isoformat()} · 발급 = 전액 발급, 일부 = 일부만 발급", len(cols))
    r0 = _summary(ws, r0, [("연간 청구액", si.billed), ("발급액", si.issued), ("미발급액", si.unissued),
                           ("미발급", f"{si.unissued_count}건")])
    _header(ws, r0, cols)
    for i, yr in enumerate(irows, 1):
        r = r0 + i
        _put(ws, r, 1, i, align=CENTER)
        _put(ws, r, 2, yr.client.name, bold=True, align=LEFT)
        for m in range(12):
            c = yr.months[m]
            if c is None:
                _put(ws, r, 3 + m, "", align=CENTER)
            elif not c.unissued:
                _put(ws, r, 3 + m, "발급", align=CENTER, color=_OK)
            elif c.issued:
                _put(ws, r, 3 + m, "일부", align=CENTER, bold=True, color=_WARN)
            else:
                _put(ws, r, 3 + m, "미발급", align=CENTER, bold=True, color=_RED)
        _put(ws, r, 15, yr.billed, money=True)
        _put(ws, r, 16, yr.issued, money=True)
        _put(ws, r, 17, yr.unissued, money=True, bold=bool(yr.unissued), color=_RED if yr.unissued else None)
    r = r0 + len(irows) + 1
    _put(ws, r, 1, "", fill=_TOTAL_FILL)
    _put(ws, r, 2, "미발급 합계", bold=True, align=CENTER, fill=_TOTAL_FILL)
    for m in range(12):
        x = si.monthly_unissued(m)
        _put(ws, r, 3 + m, x if si.monthly_billed[m] else "", money=bool(si.monthly_billed[m]), bold=True,
             fill=_TOTAL_FILL, color=_RED if x else None)
    _put(ws, r, 15, si.billed, money=True, bold=True, fill=_TOTAL_FILL)
    _put(ws, r, 16, si.issued, money=True, bold=True, fill=_TOTAL_FILL)
    _put(ws, r, 17, si.unissued, money=True, bold=True, fill=_TOTAL_FILL, color=_RED if si.unissued else None)
    _finish(ws, r0, [5, 22] + [8] * 12 + [13, 13, 13])

    wb.save(path)
    return len(yrows)


def default_filename(group: Optional[str], month: Optional[str] = None, year: Optional[int] = None) -> str:
    g = (group or "전체").replace("/", "-")
    if month:
        return f"미수관리_{g}_{month[:4]}년{int(month[5:7])}월.xlsx"
    return f"미수관리_{g}_{year}년_연간.xlsx"
