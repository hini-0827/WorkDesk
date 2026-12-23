"""엑셀(xlsx·xls)·CSV·표 형식 HTML 파일을 글자 표(줄 목록)로 읽는다. 확장자가 아니라 내용으로 판단한다."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path


class ReadError(Exception):
    """파일을 읽지 못한 이유 (화면에 그대로 보임)."""


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def _xlsx(data: bytes) -> list[list[list[str]]]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True)
    return [[[_cell(c) for c in row] for row in ws.iter_rows(values_only=True)] for ws in wb.worksheets]


def _xls(data: bytes) -> list[list[list[str]]]:
    import xlrd
    wb = xlrd.open_workbook(file_contents=data)
    out = []
    for ws in wb.sheets():
        rows = []
        for r in range(ws.nrows):
            line = []
            for c in ws.row(r):
                if c.ctype == xlrd.XL_CELL_DATE:
                    try:
                        line.append(_cell(xlrd.xldate_as_datetime(c.value, wb.datemode)))
                        continue
                    except Exception:  # noqa: BLE001 - 날짜로 못 바꾸면 숫자 그대로
                        pass
                line.append(_cell(c.value))
            rows.append(line)
        out.append(rows)
    return out


class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._in = False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append("")
            self._in = True

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self._in = False

    def handle_data(self, data):
        if self._in:
            self.rows[-1][-1] = (self.rows[-1][-1] + " " + data.strip()).strip()


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def read_tables(path: str | Path) -> list[list[list[str]]]:
    """파일 안의 시트마다 줄 목록."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise ReadError(f"파일을 열 수 없습니다 ({e.strerror or e})") from e
    if not data:
        raise ReadError("빈 파일입니다")
    try:
        if data[:2] == b"PK":
            return _xlsx(data)
        if data[:4] == b"\xd0\xcf\x11\xe0":
            return _xls(data)
        text = _decode(data)
        if text.lstrip()[:1] == "<":
            p = _Html()
            p.feed(text)
            return [p.rows]
        head = text[:2000]
        delim = "\t" if head.count("\t") > head.count(",") else ","
        return [[[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]]
    except Exception as e:  # noqa: BLE001 - 손상·암호 등 형식별 오류가 제각각
        raise ReadError("엑셀을 읽지 못했습니다. 암호가 걸려 있으면 풀어서 다시 저장해 주세요") from e
