"""자동 발급 서류 목록과 기간 표시."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

SITES: dict[str, tuple[str, str]] = {
    # key: (화면 이름, 시작 주소)
    "hometax": ("홈택스", "https://hometax.go.kr"),
    "wetax": ("위택스", "https://www.wetax.go.kr"),
    "edi": ("4대보험 EDI", "https://edi.nhis.or.kr"),
}

VAT_TERMS = ["1기 예정", "1기 확정", "2기 예정", "2기 확정"]

# 기간 종류: none(기간 없음) · year(귀속연도) · vat(연도 + 부가세 기수) · month(연도 + 월)
#   vat_range(0000년 0기 ~ 0000년 0기) · year_range(0000년 ~ 0000년) · fs(결산월 + 0000년 ~ 0000년)
#   month_range(0000년 00월 ~ 0000년 00월, 납부내역증명 조회기간)
PERIOD_KINDS = ("none", "year", "vat", "month", "vat_range", "year_range", "fs", "month_range")


@dataclass(frozen=True)
class Doc:
    key: str
    site: str
    group: str
    label: str
    period: str = "none"
    tax: str = ""               # 신고서·납부서의 세목 (저장 폴더 이름)


DOCS: list[Doc] = [
    # ---- 홈택스: 민원증명 ----
    Doc("ht_bizreg", "hometax", "민원증명", "사업자등록증명"),
    Doc("ht_taxpaid", "hometax", "민원증명", "납세증명서(국세완납)"),
    Doc("ht_vat_base", "hometax", "민원증명", "부가가치세 과세표준증명", "vat_range"),
    Doc("ht_exempt_income", "hometax", "민원증명", "면세사업자 수입금액증명", "year"),
    Doc("ht_income_cert", "hometax", "민원증명", "소득금액증명", "year_range"),
    Doc("ht_fin_stmt", "hometax", "민원증명", "표준재무제표증명", "fs"),
    Doc("ht_paid_hist", "hometax", "민원증명", "납부내역증명(납세사실증명)", "month_range"),
    # ---- 홈택스: 신고서 ----
    Doc("ht_ret_vat", "hometax", "신고서", "부가가치세 신고서", "vat", tax="부가가치세"),
    Doc("ht_ret_wht", "hometax", "신고서", "원천세 신고서", "month", tax="원천세"),
    Doc("ht_ret_exempt", "hometax", "신고서", "사업장현황신고서", "year", tax="사업장현황신고"),
    Doc("ht_ret_corp", "hometax", "신고서", "법인세 신고서", "year", tax="법인세"),
    Doc("ht_ret_income", "hometax", "신고서", "종합소득세 신고서", "year", tax="종합소득세"),
    # ---- 홈택스: 납부서 ----
    Doc("ht_pay_vat", "hometax", "납부서", "부가가치세 납부서", "vat", tax="부가가치세"),
    Doc("ht_pay_wht", "hometax", "납부서", "원천세 납부서", "month", tax="원천세"),
    Doc("ht_pay_corp", "hometax", "납부서", "법인세 납부서", "year", tax="법인세"),
    Doc("ht_pay_income", "hometax", "납부서", "종합소득세 납부서", "year", tax="종합소득세"),
    Doc("ht_pay_notice", "hometax", "납부서", "고지서(예정고지·중간예납)", "vat", tax="고지서"),
    # ---- 홈택스: 신고자료 ----
    Doc("ht_data_invoice", "hometax", "신고자료", "세금계산서 합계표", "vat"),
    Doc("ht_data_card", "hometax", "신고자료", "신용카드 매출자료", "vat"),
    Doc("ht_data_cash", "hometax", "신고자료", "현금영수증 매출자료", "vat"),
    Doc("ht_data_income", "hometax", "신고자료", "종합소득세 신고도움서비스", "year"),
    Doc("ht_data_corp", "hometax", "신고자료", "법인세 신고도움서비스", "year"),
    # ---- 위택스 ----
    Doc("wt_ret_local", "wetax", "지방세", "지방소득세 신고서", "month", tax="지방소득세"),
    Doc("wt_pay_local", "wetax", "지방세", "지방세 납부서", "month", tax="지방소득세"),
    Doc("wt_taxpaid", "wetax", "지방세", "지방세 납세증명서"),
    # ---- 4대보험 EDI ----
    Doc("edi_notice", "edi", "4대보험", "4대보험 고지서", "month", tax="4대보험"),
    Doc("edi_paid", "edi", "4대보험", "4대보험 납부확인서", "year", tax="4대보험"),
]

_BY_KEY = {d.key: d for d in DOCS}

CERT_FOLDER = "민원증명"
DATA_FOLDER = "신고자료"


def folder_name(d: Doc) -> str:
    """저장 위치 아래 서류 종류 폴더: 민원증명 · 세목(부가가치세 · 원천세 …) · 신고자료."""
    if d.group == "신고자료":
        return DATA_FOLDER
    if d.tax:
        return d.tax
    return CERT_FOLDER            # 민원증명 · 지방세 납세증명서


def get(key: str) -> Optional[Doc]:
    return _BY_KEY.get(key)


def site_name(site: str) -> str:
    return SITES.get(site, (site, ""))[0]


def site_url(site: str) -> str:
    return SITES.get(site, ("", ""))[1]


def groups(site: str) -> list[str]:
    """그 사이트의 서류 묶음 이름 (목록 순서대로)."""
    out: list[str] = []
    for d in DOCS:
        if d.site == site and d.group not in out:
            out.append(d.group)
    return out


def docs_in(site: str, group: str) -> list[Doc]:
    return [d for d in DOCS if d.site == site and d.group == group]


def _last_day(y: int, m: int) -> int:
    import calendar
    return calendar.monthrange(y, max(1, min(12, m)))[1]


@dataclass
class Period:
    year: int
    month: int = 1
    vat_term: str = VAT_TERMS[0]
    year2: int = 0               # 기간 끝 연도 (0이면 year와 같음)
    half1: int = 1               # 부가세 기간: 시작 기 (1 · 2)
    half2: int = 2               # 부가세 기간: 끝 기
    fiscal: int = 12             # 결산월
    month2: int = 0              # 기간 끝 월 (0이면 12월) — 납부내역증명 조회기간

    @property
    def end_year(self) -> int:
        return self.year2 or self.year

    @property
    def end_month(self) -> int:
        return self.month2 or 12

    def label(self, kind: str) -> str:
        """파일 이름에 붙는 기간 표시 (기간 없음이면 "")."""
        if kind == "vat_range":
            return f"{self.year}_{self.half1}기-{self.end_year}_{self.half2}기"
        if kind == "year_range":
            return f"{self.year}" if self.end_year == self.year else f"{self.year}-{self.end_year}"
        if kind == "fs":
            yrs = f"{self.year}" if self.end_year == self.year else f"{self.year}-{self.end_year}"
            return f"{self.fiscal}월결산_{yrs}"
        if kind == "month_range":
            return f"{self.year}{self.month:02d}-{self.end_year}{self.end_month:02d}"
        if kind == "year":
            return f"{self.year}"
        if kind == "vat":
            return f"{self.year}_{self.vat_term.replace(' ', '')}"
        if kind == "month":
            return f"{self.year}-{self.month:02d}"
        return ""

    def values(self) -> dict[str, str]:
        """단계에서 쓰는 기간 변수."""
        term = self.vat_term if self.vat_term in VAT_TERMS else VAT_TERMS[0]
        half = term[0]                          # "1" / "2"
        kind = term.split()[1]                  # 예정 / 확정
        if half == "1":
            start, end = (1, 3) if kind == "예정" else (4, 6)
            hstart = 1
        else:
            start, end = (7, 9) if kind == "예정" else (10, 12)
            hstart = 7
        return {
            "연도": str(self.year),
            "전년도": str(self.year - 1),
            "월": f"{self.month:02d}",
            "월1": str(self.month),
            "연월": f"{self.year}{self.month:02d}",
            "기수": half,
            "예정확정": kind,
            "부가세기간": term,
            "부가세시작월": f"{start:02d}",
            "부가세종료월": f"{end:02d}",
            "반기시작월": f"{hstart:02d}",
            # 기간 (시작 ~ 끝)
            "시작연도": str(self.year),
            "끝연도": str(self.end_year),
            "시작기": str(self.half1),
            "끝기": str(self.half2),
            "시작기명": f"{self.half1}기",
            "끝기명": f"{self.half2}기",
            "결산월": f"{self.fiscal:02d}",
            "결산월1": str(self.fiscal),
            # 조회기간 (0000년 00월 ~ 0000년 00월): 시작일은 그 달 1일, 종료일은 그 달 말일
            "시작연월": f"{self.year}{self.month:02d}",
            "끝연월": f"{self.end_year}{self.end_month:02d}",
            "시작월": f"{self.month:02d}",
            "끝월": f"{self.end_month:02d}",
            "시작일": f"{self.year}{self.month:02d}01",
            "종료일": f"{self.end_year}{self.end_month:02d}{_last_day(self.end_year, self.end_month):02d}",
            "시작일-": f"{self.year}-{self.month:02d}-01",
            "종료일-": f"{self.end_year}-{self.end_month:02d}-{_last_day(self.end_year, self.end_month):02d}",
        }
