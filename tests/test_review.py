"""신고 검토: 홈택스 엑셀 · 신고서 PDF 읽기와 대조 (모두 지어낸 자료)."""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("WORKDESK_NO_UPDATE_CHECK", "1")

from openpyxl import Workbook, load_workbook

from workdesk.core.models import Client
from workdesk.core.repository import Database
from workdesk.core.review import excel, forms as F, hometax as H, taxreturn as T, vat
from workdesk.core.review.tables import ReadError

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False

BIZ = "1234567891"
INV_HEAD = ["작성일자", "승인번호", "발급일자", "전송일자", "공급자사업자등록번호", "종사업장번호", "상호", "대표자명", "주소",
            "공급받는자사업자등록번호", "종사업장번호", "상호", "대표자명", "주소", "합계금액", "공급가액", "세액",
            "전자세금계산서분류", "전자세금계산서종류", "발급유형", "비고"]


def invoice(day, no, sup, buy, supply, tax, kind="일반", issued=None):
    return [day, no, issued or day, day, sup[0], "", sup[1], "", "", buy[0], "", buy[1], "", "", supply + tax, supply,
            tax, "세금계산서", kind, "인터넷발급", ""]


ME = ("123-45-67891", "가나상사")
A, B = ("222-22-22222", "에이"), ("333-33-33333", "비")

# (글자, 가로 위치) 줄: 실제 서식처럼 세로로 합친 칸은 줄이 어긋나고, 항목 이름이 두 줄로 나뉜 곳이 있음
FORM = [
    [("일반과세자 부가가치세", 60), ("[ ]예정 [√]확정 신고서", 300)],
    [("신고기간 2026년 제2기 (10월 1일 ~ 12월 31일)", 60)],
    [("상호(법인명)", 40), ("가나상사", 140), ("사업자등록번호", 260), ("123 - 45 - 67891", 380)],
    [("구 분", 60), ("금 액", 330), ("세 율", 420), ("세 액", 500)],
    [("세금계산서 발급분", 150), ("(1)", 290), ("3,000,000", 330), ("10 / 100", 420), ("300,000", 500)],
    [("과세", 40), ("매입자발행 세금계산서", 150), ("(2)", 290), ("10 / 100", 420)],
    [("신용카드ㆍ현금영수증", 150)],
    [("(3)", 290), ("1,000,000", 330), ("10 / 100", 420), ("100,000", 500)],
    [("발행분", 150)],
    [("기타(정규영수증 외 매출분)", 150), ("(4)", 290), ("10 / 100", 420)],
    [("영세율", 40), ("세금계산서 발급분", 150), ("(5)", 290), ("500,000", 330), ("0 / 100", 420)],
    [("기 타", 150), ("(6)", 290), ("0 / 100", 420)],
    [("예정신고 누락분", 100), ("(7)", 290)],
    [("대손세액 가감", 100), ("(8)", 290)],
    [("과세표준 및 매출세액 합계", 100), ("(9)", 290), ("4,500,000", 330), ("㉮", 420), ("400,000", 500)],
    [("일 반 매 입", 150), ("(10)", 290), ("1,200,000", 330), ("120,000", 500)],
    [("세금계산서 수취분", 40), ("수출기업 수입분 납부유예", 150), ("(11)", 290)],
    [("고정자산 매입", 150), ("(12)", 290), ("800,000", 330), ("80,000", 500)],
    [("예정신고 누락분", 100), ("(13)", 290)],
    [("매입자발행 세금계산서", 100), ("(14)", 290)],
    [("그 밖의 공제매입세액", 100), ("(15)", 290), ("50,000", 330), ("5,000", 500)],
    [("합계(10)-(11)+(12)+(13)+(14)+(15)", 100), ("(16)", 290), ("2,050,000", 330), ("205,000", 500)],
    [("공제받지 못할 매입세액", 100), ("(17)", 290), ("100,000", 330), ("10,000", 500)],
    [("차 감 계 (16)-(17)", 100), ("(18)", 290), ("1,950,000", 330), ("㉯", 420), ("195,000", 500)],
    [("납부(환급)세액 (매출세액㉮-매입세액㉯)", 100), ("㉰", 420), ("205,000", 500)],
    [("신용카드매출전표등 발행공제 등", 100), ("(20)", 290), ("1,100,000", 330), ("14,300", 500)],
    [("예정고지세액", 100), ("(23)", 290), ("㉳", 420), ("70,000", 500)],
    [("신용카드매출전표등", 40), ("일반매입", 200), ("(42)", 290), ("50,000", 330), ("5,000", 500)],
    [("수령명세서 제출분", 40), ("고정자산매입", 200), ("(43)", 290)],
    [("계산서 발급금액", 100), ("(85)", 290), ("0", 500)],
    [("계산서 수취금액", 100), ("(86)", 290), ("300,000", 500)],
]


WHT = [
    [("[√]원천징수이행상황신고서", 60), ("② 귀속연월 2026년 11월", 380)],
    [("매월 반기 수정", 60), ("③ 지급연월 2026년 11월", 380)],
    [("사업자(주민)등록번호", 60), ("123-45-67891", 200)],
    [("소득자 소득구분", 60), ("코드", 150), ("④인원", 190), ("⑤총지급액", 240), ("⑥소득세 등", 330)],
    [("간이세액", 80), ("A01", 150), ("3", 200), ("9,000,000", 240), ("150,000", 330)],
    [("중도퇴사", 80), ("A02", 150), ("1", 200), ("2,000,000", 240), ("△30,000", 330)],
    [("일용근로", 80), ("A03", 150), ("2", 200), ("1,000,000", 240)],
    [("가감계", 80), ("A10", 150), ("6", 200), ("12,000,000", 240), ("120,000", 330), ("120,000", 500)],
    [("사업 매월징수", 80), ("A25", 150), ("2", 200), ("3,000,000", 240), ("90,000", 330)],
    [("소득 가감계", 80), ("A30", 150), ("2", 200), ("3,000,000", 240), ("90,000", 330), ("90,000", 500)],
    [("총합계", 80), ("A99", 150), ("8", 200), ("15,000,000", 240), ("210,000", 330), ("50,000", 440), ("160,000", 500)],
    [("② 환급세액 조정 (단위: 원)", 60)],
    [("⑫전월미환급세액", 40), ("⑱조정대상 환급세액", 330)],
    [(t, 40 + i * 48) for i, t in enumerate(["80,000", "0", "80,000", "0", "0", "0", "0", "80,000", "50,000", "30,000", "0"])],
    [("원천징수의무자는 위의 내용을 제출합니다", 60)],
]

CORP = [
    [("사업연도 2026.01.01 ~ 2026.12.31", 40), ("법인세 과세표준 및 세액조정계산서", 200)],
    [("사업자등록번호 123-45-67891", 40), ("수입금액 ( 500,000,000 )", 300)],
    [("결산서상 당기순손익", 40), ("01", 150), ("250,000,000", 180), ("감면분 추가납부세액", 300), ("29", 440)],
    [("익금산입", 40), ("02", 150), ("20,000,000", 180), ("차감납부할세액 (125-132+133)", 300), ("30", 440), ("31,000,000", 470)],
    [("손금산입", 40), ("03", 150), ("10,000,000", 180), ("양도차익 등기자산", 300), ("31", 440)],
    [("차가감소득금액 (101+102-103)", 40), ("04", 180), ("260,000,000", 200)],
    [("기부금한도초과액", 40), ("05", 150)],
    [("각 사업연도 소득금액", 40), ("06", 150), ("260,000,000", 180), ("과세표준 (135+136)", 300), ("34", 440), ("77,777", 470)],
    [("이월결손금", 40), ("07", 150), ("10,000,000", 180)],
    [("과세표준 (112-113)", 40), ("10", 150), ("250,000,000", 180)],
    [("산출세액", 40), ("12", 150), ("30,000,000", 180)],
    [("가감계", 40), ("21", 150), ("40,000,000", 180)],
    [("기납부세액 중간예납세액", 40), ("22", 180), ("8,000,000", 200)],
    [("수시부과세액", 40), ("23", 150)],
    [("원천납부세액", 40), ("24", 150), ("1,000,000", 180)],
    [("소계 (126+127+128+129)", 40), ("26", 180), ("9,000,000", 200)],
    [("합계 (130+131)", 40), ("28", 150), ("9,000,000", 180)],
]

INC = [
    [("( 2026년 귀속)종합소득세ㆍ농어촌특별세 과세표준확정신고 및 납부계산서", 40)],
    [("종합소득금액", 60), ("⑲", 200), ("60,000,000", 240)],
    [("소득공제", 60), ("⑳", 200), ("5,000,000", 240)],
    [("과세표준(⑲-⑳)", 60), ("㉑", 200), ("55,000,000", 240)],
    [("세율", 60), ("㉒", 200), ("24%", 240)],
    [("산출세액", 60), ("㉓", 200), ("7,440,000", 240)],
    [("기납부세액", 60), ("㉜", 200), ("3,000,000", 240)],
    [("사업자등록번호", 60), ("123-45-67891", 200), ("222-22-22222", 300)],
    [("⑨ 총수입금액", 60), ("200,000,000", 200), ("100,000,000", 300)],
    [("⑩ 필요경비", 60), ("150,000,000", 200), ("90,000,000", 300)],
    [("중간예납세액", 60), ("①", 200), ("2,000,000", 240)],
    [("기납부세액 합계", 60), ("⑪", 200), ("3,000,000", 240)],
]


def write_xlsx(path, head, rows, title=()):
    wb = Workbook()
    ws = wb.active
    for r in [*title, head, *rows]:
        ws.append(list(r))
    wb.save(path)
    return str(path)


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)          # 데이터 파일을 닫은 뒤에 지움 (Windows는 열린 파일을 못 지움)
        self.dir = Path(self._t.name)

    def period(self, six=False):
        return vat.Period(2026, "2기 확정", six)

    def sales(self, name="매출.xlsx"):
        return write_xlsx(self.dir / name, INV_HEAD, [
            invoice("2026-10-05", "a1", ME, A, 2_000_000, 200_000),
            invoice("2026-11-05", "a2", ME, B, 1_000_000, 100_000),
            invoice("2026-12-01", "a3", ME, B, 700_000, 70_000, issued="2027-01-20"),
            invoice("2026-12-02", "a4", ME, B, 500_000, 0, "영세율"),
            invoice("2026-09-30", "a5", ME, B, 9_000_000, 900_000),
            invoice("2026-12-02", "a6", A, B, 1, 0),
        ], [["매출 전자세금계산서 목록조회"], ["사업자등록번호", BIZ]])

    def test_invoices(self):
        f = H.parse_file(self.sales(), BIZ)
        self.assertEqual(set(f.kinds), {H.INV_SALE, H.INV_SALE_ZERO})
        self.assertEqual(len(f.rows), 5)
        self.assertEqual(f.rows[0].partner, "에이")
        self.assertTrue(any("1건" in w for w in f.warns))
        r = vat.Review(self.period())
        r.add_home(f)
        self.assertEqual(r.home_kinds[H.INV_SALE], [3_700_000, 370_000, 3])
        self.assertEqual(r.home_kinds[H.INV_SALE_ZERO], [500_000, 0, 1])
        r.add_home(H.parse_file(self.sales("매출 다시.xlsx"), BIZ))        # 겹쳐 받은 파일은 한 번만
        self.assertEqual(r.home_kinds[H.INV_SALE], [3_700_000, 370_000, 3])
        texts = [f.text for f in r.findings()]
        self.assertTrue(any("발급기한" in t for t in texts))
        self.assertTrue(any("밖의 1건" in t for t in texts))
        r.period = self.period(True)
        r.refresh_home()
        self.assertEqual(r.home_kinds[H.INV_SALE][0], 12_700_000)

    def test_cards_and_cash(self):
        p = write_xlsx(self.dir / "c.xlsx", ["승인일자", "카드사", "카드번호", "가맹점사업자번호", "가맹점명", "공급가액", "세액",
                                             "봉사료", "합계금액", "공제여부결정"],
                       [["2026-10-01", "가", "1", "2222222222", "문구", "10,000", "1,000", 0, "11,000", "공제"],
                        ["2026-10-01", "가", "1", "2222222222", "문구", "10,000", "1,000", 0, "11,000", "공제"],
                        ["2026-10-02", "가", "1", "3333333333", "식당", "20,000", "2,000", 0, "22,000", "선택불공제"]])
        f = H.parse_file(p, BIZ)
        self.assertEqual(f.kinds, [H.CARD_BUY])
        self.assertEqual(sum(t.supply for t in H.merge([f])[0]), 20_000)      # 같은 날 같은 금액 두 건은 그대로
        p = write_xlsx(self.dir / "s.xlsx", ["승인년월", "건수", "매출액계", "신용카드결제", "구매전용카드결제", "봉사료"],
                       [["2026-10", 3, "110,000", "110,000", 0, 0], ["합계", 3, "110,000", "110,000", 0, 0]])
        f = H.parse_file(p, BIZ)
        self.assertEqual([(t.supply, t.tax) for t in f.rows], [(100_000, 10_000)])
        (self.dir / "h.csv").write_bytes(
            "매출일시,공급가액,부가세,봉사료,총금액,승인번호,발급수단,거래구분\n"
            "2026-10-03 10:00:00,\"50,000\",\"5,000\",0,\"55,000\",G1,휴대전화,승인거래\n"
            "2026-10-03 11:00:00,\"50,000\",\"5,000\",0,\"55,000\",G2,휴대전화,취소거래\n".encode("cp949"))
        f = H.parse_file(str(self.dir / "h.csv"), BIZ)
        self.assertEqual((f.kinds, sum(t.supply for t in f.rows)), ([H.CASH_SALE], 0))
        with self.assertRaises(ReadError):
            H.parse_file(write_xlsx(self.dir / "x.xlsx", ["이름", "전화"], [["가", "1"]]), BIZ)

    def form_rows(self):
        return [" ".join(t for t, _x in r) for r in FORM]

    def check_return(self, r):
        v = r.values
        self.assertEqual(v["s_inv"], (3_000_000, 300_000))
        self.assertEqual(v["s_card"], (1_000_000, 100_000))
        self.assertEqual(v["s_etc"], (0, 0))
        self.assertEqual(v["s_inv0"], (500_000, 0))
        self.assertEqual(v["s_sum"], (4_500_000, 400_000))
        self.assertEqual(v["p_inv"], (1_200_000, 120_000))
        self.assertEqual(v["p_fixed"], (800_000, 80_000))
        self.assertEqual(v["p_sum"], (2_050_000, 205_000))
        self.assertEqual(v["p_no"], (100_000, 10_000))
        self.assertEqual(v["p_net"][1], 195_000)
        self.assertEqual(v["pay"][1], 205_000)
        self.assertEqual(v["prenotice"], (0, 70_000))
        self.assertEqual(v["c_inv"], (50_000, 5_000))
        self.assertEqual(v["c_fixed"], (0, 0))
        self.assertEqual(v["bill_buy"][0], 300_000)
        self.assertEqual((r.year, r.half), (2026, 2))
        self.assertIn(BIZ, r.digits)

    def test_return_rows(self):
        self.check_return(T.parse_rows(self.form_rows()))
        with self.assertRaises(ReadError):
            T.parse_rows(["사업자등록증명", "상호 가나"])

    @unittest.skipUnless(HAVE_QT, "PySide6 not installed")
    def test_return_pdf(self):
        self.check_return(T.parse_file(self.pdf()))

    def pdf(self, form=FORM):
        from PySide6.QtCore import QMarginsF, QPointF
        from PySide6.QtGui import QFont, QFontDatabase, QPainter, QPageSize, QPdfWriter
        QApplication.instance() or QApplication([])
        fam = next((f for f in ("Malgun Gothic", "Noto Sans CJK KR", "Apple SD Gothic Neo")
                    if f in QFontDatabase.families()), "")
        if not fam:
            self.skipTest("한글 글꼴 없음")
        path = str(self.dir / "가나상사_2026_2기확정_부가가치세 신고서_2027-01-20.pdf")
        w = QPdfWriter(path)
        w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        w.setPageMargins(QMarginsF(0, 0, 0, 0))
        w.setResolution(72)
        p = QPainter(w)
        f = QFont(fam)
        f.setPixelSize(9)
        p.setFont(f)
        cells = [(x, 50 + i * 20, t) for i, r in enumerate(form) for t, x in r]
        for x, y, t in sorted(cells):                 # 화면 순서와 다르게(칸 단위로) 그려도 읽혀야 함
            if len(t) == 3 and t[0] == "A":           # Qt PDF 쓰기는 'A01'의 숫자 글자 정보를 잘못 넣어 나눠 그림
                p.drawText(QPointF(x, y), "A")
                x, t = x + p.fontMetrics().horizontalAdvance("A"), t[1:]
            p.drawText(QPointF(x, y), t)
        p.end()
        return path

    def test_compare_and_save(self):
        r = vat.Review(self.period())
        r.add_home(H.parse_file(self.sales(), BIZ))
        r.set_return(T.parse_rows(self.form_rows(), "신고서.pdf"), BIZ)
        by = {ln.item.key: ln for ln in r.lines()}
        self.assertEqual((by["s_inv"].status, by["s_inv"].diff), (vat.DIFF, (-700_000, -70_000)))
        self.assertEqual(by["s_inv0"].status, vat.OK)
        self.assertEqual(by["p_inv"].status, vat.NO_HOME)
        texts = [f.text for f in r.findings("법인")]
        self.assertTrue(any("빠졌을 수 있음: 12/01 비 700,000원" in t for t in texts))
        self.assertTrue(any("발행공제" in t for t in texts))
        self.assertFalse(any("검산" in t for t in texts), texts)
        r.ret_values["s_sum"] = [4_500_000, 410_000]
        self.assertTrue(any("매출세액 합계" in t for t in r.arithmetic()))
        r.home_manual["p_inv"] = [2_000_000, 200_000]
        self.assertEqual({ln.item.key: ln for ln in r.lines()}["p_inv"].status, vat.OK)
        r.set_return(T.parse_rows(self.form_rows()), "9999999999")
        self.assertTrue(any("사업자번호" in f.text for f in r.findings()))

        db = Database(str(self.dir / "t.db"))
        db.set_password("test-pass-1")
        cid = db.add_client(Client(code="1", biz_no=BIZ, name="가나상사", client_type="개인", rep_name="홍"))
        c = db.get_client(cid)
        self.assertTrue(vat.load(db, c, 2026, "2기 확정").period.six)          # 개인은 처음에 6개월
        self.assertFalse(vat.load(db, c, 2026, "2기 예정").period.six)
        vat.save(db, cid, r)
        back = vat.load(db, c, 2026, "2기 확정")
        self.assertFalse(back.period.six)
        self.assertEqual([(x.status, x.diff) for x in back.lines()], [(x.status, x.diff) for x in r.lines()])

        out = str(self.dir / "o.xlsx")
        excel.export(out, c, r)
        wb = load_workbook(out)
        self.assertEqual(wb.sheetnames, ["대조표", "거래처별 합계"])
        db.delete_clients([cid])
        self.assertEqual(db.get_setting(f"review.vat.{cid}.2026.2기 확정"), "")
        db.close()

    def read_form(self, form):
        # 글자 줄로 읽은 값과 (한글 글꼴이 있으면) PDF에서 읽은 줄이 같은 결과인지 함께 점검
        out = [[" ".join(t for t, _x in r) for r in form]]
        if HAVE_QT:
            try:
                out.append(T.pdf_rows(self.pdf(form)))
            except unittest.SkipTest:
                pass
        return out

    def client(self, **kw):
        db = Database(str(self.dir / "f.db"))
        db.set_password("test-pass-1")
        cid = db.add_client(Client(code="1", biz_no=BIZ, name="가나상사", rep_name="홍", **kw))
        self.addCleanup(db.close)
        return db, db.get_client(cid)

    def test_wht(self):
        for rows in self.read_form(WHT):
            r = F.parse_wht(rows)
            self.assertEqual(r.values["A01"], (3, 9_000_000, 150_000))
            self.assertEqual(r.values["A02"], (1, 2_000_000, -30_000))
            self.assertEqual(r.values["A03"], (2, 1_000_000, 0))
            self.assertEqual(r.values["A99"], (8, 15_000_000, 210_000))
            self.assertEqual(r.values["X12"][2], 80_000)
            self.assertEqual(r.values["X20"][2], 30_000)
            self.assertEqual((r.year, r.half), (2026, 11))
        db, c = self.client(client_type="법인", wht_type="당월")
        from workdesk.core.models import FilingRecord, FilingTarget
        tid = db.save_filing_target(FilingTarget(tax="원천세", client_id=c.id))
        db.save_filing_record(FilingRecord(target_id=tid, month="2026-12", kinds=["근로", "사업", "기타"]))
        rv = F.load(db, c, "원천세", 2026, "11월")
        F.link(db, c, rv)
        head = ["성명", "주민등록번호", "지급연월", "지급액", "소득세", "지방소득세"]
        F.add_file(rv, write_xlsx(self.dir / "11월 사업소득.xlsx", head, [
            ["김", "900101-1000001", "2026-11", "2,000,000", "60,000", "6,000"],
            ["이", "900101-1000002", "2026-11", "500,000", "15,000", "1,500"],
            ["이", "900101-1000002", "2026-11", "300,000", "9,000", "900"],
            ["박", "900101-1000003", "2026-10", "900,000", "27,000", "2,700"],
            ["합계", "", "", "3,700,000", "111,000", "11,100"]]), BIZ)
        self.assertEqual(rv.home_kinds[F.BIZ], [2, 2_800_000, 84_000])
        with self.assertRaises(ReadError):
            F.add_file(rv, write_xlsx(self.dir / "자료.xlsx", head, [["김", "1", "2026-11", 1, 1, 0]]), BIZ)
        rv.set_return(F.parse_wht(self.read_form(WHT)[0], "신고서.pdf"), BIZ)
        by = {x.item.key: x for x in rv.lines()}
        self.assertEqual((by["A30"].status, by["A30"].diff), (vat.DIFF, (0, 200_000, 6_000)))
        self.assertEqual(by["A50"].status, vat.EMPTY)
        texts = [f.text for f in rv.findings("법인")]
        self.assertTrue(any("‘기타’" in t for t in texts), texts)
        self.assertTrue(any("일용 소득이 있는데" in t for t in texts))
        self.assertFalse(any("검산" in t for t in texts), texts)
        self.assertTrue(any("21,000원" in t for t in texts))
        vat.save(db, c.id, rv)
        self.assertNotIn("900101", db.get_setting(f"review.wht.{c.id}.2026.11월"))      # 주민번호는 남기지 않음
        nxt = F.load(db, c, "원천세", 2026, "12월")
        F.link(db, c, nxt)
        self.assertEqual(nxt.home_of(nxt.items[-1]), (0, 0, 30_000))
        excel.export(str(self.dir / "w.xlsx"), c, rv)
        rv.ret_values["A99"] = [8, 15_000_000, 999]
        self.assertTrue(any("총합계(A99) 소득세" in t for t in rv.arithmetic()))
        db.delete_clients([c.id])
        self.assertEqual(db.get_setting(f"review.wht.{c.id}.2026.11월"), "")

    def test_corp(self):
        for rows in self.read_form(CORP):
            v = F.parse_corp(rows).values
            want = dict(net=250_000_000, adj=260_000_000, income=260_000_000, loss=10_000_000, base=250_000_000,
                        calc=30_000_000, due=40_000_000, mid=8_000_000, wh=1_000_000, pre=9_000_000,
                        pay=31_000_000, rev=500_000_000, don=0)
            self.assertEqual({k: v[k][0] for k in want}, want)
        db, c = self.client(client_type="법인")
        from workdesk.core.models import FilingRecord, FilingTarget
        tid = db.save_filing_target(FilingTarget(tax="법인세", client_id=c.id))
        db.save_filing_record(FilingRecord(target_id=tid, month="2026-MID", pay_amount=7_000_000))
        for term in ("1기 예정", "1기 확정", "2기 예정", "2기 확정"):
            x = vat.load(db, c, 2026, term)
            x.ret_values = {"s_sum": [125_000_000, 12_500_000]}
            vat.save(db, c.id, x)
        rv = F.load(db, c, "법인세", 2026, F.REG)
        F.link(db, c, rv)
        rv.set_return(F.parse_corp(self.read_form(CORP)[0]), BIZ)
        by = {x.item.key: x for x in rv.lines()}
        self.assertEqual(by["rev"].status, vat.OK)
        self.assertEqual((by["mid"].status, by["mid"].diff), (vat.DIFF, (1_000_000,)))
        self.assertEqual(by["wh"].status, vat.NO_HOME)
        self.assertFalse([t.text for t in rv.findings("법인") if "검산" in t.text or "산출세액" in t.text])
        rv.ret_values["calc"] = [27_500_000]                              # 2025년까지의 세율로 계산한 경우
        self.assertTrue(any("30,000,000원과 다릅니다" in f.text for f in rv.findings("법인")))
        self.assertEqual(F.corp_tax(2025, 500_000_000), 75_000_000)
        excel.export(str(self.dir / "c.xlsx"), c, rv)
        x = vat.load(db, c, 2026, "1기 예정")
        x.ret_values = {}
        vat.save(db, c.id, x)
        self.assertIsNone(F.vat_year(db, c.id, 2026))                     # 빠진 기간이 있으면 채우지 않음

    def test_income(self):
        for rows in self.read_form(INC):
            r = F.parse_income(rows)
            self.assertEqual({k: v[0] for k, v in r.values.items()},
                             dict(income=60_000_000, ded=5_000_000, base=55_000_000, calc=7_440_000, pre=3_000_000,
                                  rev=300_000_000, mid=2_000_000, wh=1_000_000))
            self.assertEqual(r.year, 2026)
        self.assertEqual(F.income_tax(50_000_000), 6_240_000)
        db, c = self.client(client_type="개인")
        rv = F.load(db, c, "종합소득세", 2026, F.REG)
        F.link(db, c, rv)
        F.add_file(rv, write_xlsx(self.dir / "도움.xlsx", ["종합소득세 신고도움 서비스"],
                                  [["수입금액 총계", "310,000,000"], ["중간예납세액", "2,000,000"]]), BIZ)
        F.add_file(rv, write_xlsx(self.dir / "신고서.xlsx", ["신고서"], [[t for t, _ in r] for r in INC]), BIZ)
        by = {x.item.key: x for x in rv.lines()}
        self.assertEqual((by["rev"].status, by["rev"].diff), (vat.DIFF, (-10_000_000,)))
        self.assertEqual((by["mid"].status, by["wh"].status), (vat.OK, vat.NO_HOME))
        self.assertFalse([f.text for f in rv.findings("개인") if "검산" in f.text or "산출세액" in f.text])
        with self.assertRaises(ReadError):
            F.add_file(rv, write_xlsx(self.dir / "x.xlsx", ["가", "나"], [["1", "2"]]), BIZ)

    def test_term_and_autofetch(self):
        self.assertEqual(vat.current_term(date(2027, 1, 10)), (2026, "2기 확정"))
        self.assertEqual(vat.current_term(date(2026, 12, 23)), (2026, "2기 확정"))
        self.assertEqual(vat.current_term(date(2026, 4, 20)), (2026, "1기 예정"))
        for sub, day in (("부가가치세/a", "2027-01-10"), ("부가가치세/b", "2027-01-20")):
            d = self.dir / sub
            d.mkdir(parents=True)
            for doc in ("부가가치세 신고서", "부가가치세 납부서"):
                p = d / f"가나상사_2026_2기확정_{doc}_{day}.pdf"
                p.write_text("x")
                os.utime(p, (1, int(day[-2:])))
        got = vat.find_autofetch(self.dir, "가나상사", 2026, "2기 확정")
        self.assertEqual([p.name for p in got], ["가나상사_2026_2기확정_부가가치세 신고서_2027-01-20.pdf"])

    @unittest.skipUnless(HAVE_QT, "PySide6 not installed")
    def test_page(self):
        app = QApplication.instance() or QApplication([])
        from workdesk.ui.review import page as P
        from workdesk.ui.widgets import AppContext
        old = QMessageBox.warning
        QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
        db = Database(str(self.dir / "u.db"))
        db.set_password("test-pass-1")
        cid = db.add_client(Client(code="1", biz_no=BIZ, name="가나상사", client_type="법인", rep_name="홍"))
        try:
            pg = P.ReviewPage(AppContext(db))
            pg.year.setCurrentText("2026년") if pg.year.findText("2026년") >= 0 else self.skipTest("연도 목록에 2026년 없음")
            pg.term.set_value("2기 확정")
            pg.picker.set_selected(cid)
            pg._open()
            bad = self.dir / "bad.xlsx"
            bad.write_text("")
            ret = write_xlsx(self.dir / "ret.xlsx", ["신고서"], [[t for t, _ in r] for r in FORM])
            failed = pg.add_files([self.sales(), ret, str(bad)])
            self.assertEqual(len(failed), 1)
            self.assertEqual(pg.table.item(0, pg.c_status).text(), vat.DIFF)
            row = [i.key for i in vat.ITEMS].index("p_inv")
            pg.table.item(row, P.C_HOME).setText("2,000,000")
            app.processEvents()
            pg.table.item(row, P.C_HOME + 1).setText("200000")
            app.processEvents()
            self.assertEqual(pg.table.item(row, pg.c_status).text(), vat.OK)
            pg.table.item(row, pg.c_note).setText("종이 1장")
            app.processEvents()
            back = vat.load(db, db.get_client(cid), 2026, "2기 확정")
            self.assertEqual(back.notes["p_inv"], "종이 1장")
            self.assertEqual(back.home_manual["p_inv"], [2_000_000, 200_000])
            self.assertTrue(pg.export_excel(str(self.dir / "p.xlsx")))
            if os.environ.get("REVIEW_SHOT"):
                from workdesk.ui.theme import apply_theme
                apply_theme(app)
                pg.refresh()
                pg.resize(1240, 860)
                pg.show()
                app.processEvents()
                pg.grab().save(os.environ["REVIEW_SHOT"])
                pg.resize(890, 580)
                app.processEvents()
                pg.grab().save(os.environ["REVIEW_SHOT"] + ".small.png")
            pg.six.setChecked(True)
            self.assertEqual(pg.review.home_kinds[H.INV_SALE][0], 12_700_000)
            for tax in F.TAXES[1:] + F.TAXES[:1]:                       # 세목을 바꾸면 표의 칸도 바뀜
                pg.tax_seg.set_value(tax)
                pg._change_tax()
                self.assertEqual(pg.table.columnCount(), 5 + 3 * len(F.CLASSES[tax].names))
                self.assertEqual(pg.table.rowCount(), len(F.CLASSES[tax].items))
                pg.table.item(0, pg.c_ret).setText("5")
                app.processEvents()
                self.assertEqual(pg.review.ret_manual[pg.review.items[0].key][0], 5)
                if os.environ.get("REVIEW_SHOT"):
                    for w, h in ((1240, 860), (890, 580)):
                        pg.resize(w, h)
                        app.processEvents()
                        pg.grab().save(f"{os.environ['REVIEW_SHOT']}.{pg.review.code}{w}.png")
            pg.deleteLater()
        finally:
            QMessageBox.warning = old
            db.close()


if __name__ == "__main__":
    unittest.main()
