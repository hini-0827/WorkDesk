"""검토 결과 엑셀 저장: 대조표 · 확인할 점 · 거래처별 합계."""
from __future__ import annotations

from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from ..receivables_excel import (CENTER, LEFT, _RED, _TOTAL_FILL, _finish, _header, _put, _title)
from ..validators import format_biz_no
from . import vat


def export(path: str, client, r: vat.Review) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "대조표"
    k = len(r.names)
    cols = ["구분", "항목"] + [f"{g} {n}" for g in (r.source, "신고서", "차이") for n in r.names] + ["결과", "확인", "메모"]
    st = 3 + 3 * k
    at = _title(ws, f"{client.name} {r.tax} 신고 검토",
                f"{r.period.label} · 사업자번호 {format_biz_no(client.biz_no)} · 작성일 {date.today().isoformat()} · "
                f"차이 = 신고서 − {r.source}", len(cols))
    _header(ws, at, cols)
    n = at
    for ln in r.lines():
        n += 1
        bad = ln.status == vat.DIFF
        _put(ws, n, 1, ln.item.side, align=CENTER)
        _put(ws, n, 2, ln.item.title, align=LEFT)
        both = ln.home is not None and ln.ret is not None
        for j in range(k):
            show = ln.item.only in (-1, j)
            for c, vals in ((3 + j, ln.home), (3 + k + j, ln.ret)):
                _put(ws, n, c, vals[j] if vals and show else None, money=True)
            h, t = get_column_letter(3 + j), get_column_letter(3 + k + j)
            _put(ws, n, 3 + 2 * k + j, f"={t}{n}-{h}{n}" if both and show else None, money=True, bold=bad,
                 color=_RED if bad else None)
        _put(ws, n, st, ln.status, align=CENTER, bold=bad, color=_RED if bad else None)
        _put(ws, n, st + 1, "확인함" if ln.item.key in r.checked else "", align=CENTER)
        _put(ws, n, st + 2, r.notes.get(ln.item.key, ""), align=LEFT)
    _finish(ws, at, [8, 30] + [10 if x == "인원" else 16 for x in r.names] * 3 + [12, 9, 34])

    n += 2
    ws.cell(n, 1, "확인할 점").font = Font(bold=True)
    for f in r.findings(client.client_type) or [vat.Finding("", "없음")]:
        n += 1
        ws.cell(n, 1, "" if f.text.startswith(" ") else f.level).alignment = CENTER
        c = ws.cell(n, 2, f.text.strip())
        c.alignment = LEFT
        ws.merge_cells(start_row=n, start_column=2, end_row=n, end_column=len(cols))
        ws.row_dimensions[n].height = 16 * (1 + len(f.text) // (95 if k > 1 else 70))
    n += 2
    for name, val in (("대조 자료", ", ".join(r.home_names)), ("신고서", r.ret_name)):
        ws.cell(n, 1, f"{name}: {val or '직접 입력'}").font = Font(color="6E6866")
        n += 1

    rows = vat.partners(r.txs) if r.tax == "부가가치세" else []
    if rows:
        ws = wb.create_sheet("거래처별 합계")
        cols = ["종류", "상호", "사업자번호", "건수", "공급가액", "세액"]
        at = _title(ws, "홈택스 자료 거래처별 합계", r.period.label, len(cols))
        _header(ws, at, cols)
        for i, (kind, name, no, cnt, s, t) in enumerate(rows, at + 1):
            _put(ws, i, 1, kind, align=CENTER)
            _put(ws, i, 2, name, align=LEFT)
            _put(ws, i, 3, format_biz_no(no) if len(no) == 10 else no, align=CENTER)
            _put(ws, i, 4, cnt, align=CENTER)
            _put(ws, i, 5, s, money=True)
            _put(ws, i, 6, t, money=True)
        last = at + len(rows)
        for c in range(1, 7):
            _put(ws, last + 1, c, "합계" if c == 1 else f"=SUM({'ABCDEF'[c - 1]}{at + 1}:{'ABCDEF'[c - 1]}{last})"
                 if c >= 4 else None, money=c >= 5, align=CENTER, bold=True, fill=_TOTAL_FILL)
        _finish(ws, at, (22, 30, 16, 8, 16, 14), landscape=False)
    wb.save(path)
