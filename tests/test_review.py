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
from workdesk.core.review import excel, hometax as H, taxreturn as T, vat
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
        self.dir = Path(self._t.name)

    def tearDown(self):
        self._t.cleanup()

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

    def pdf(self):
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
        cells = [(x, 50 + i * 20, t) for i, r in enumerate(FORM) for t, x in r]
        for x, y, t in sorted(cells):                 # 화면 순서와 다르게(칸 단위로) 그려도 읽혀야 함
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
            self.assertEqual(pg.table.item(0, P.C_ST).text(), vat.DIFF)
            row = [i.key for i in vat.ITEMS].index("p_inv")
            pg.table.item(row, P.C_HS).setText("2,000,000")
            app.processEvents()
            pg.table.item(row, P.C_HT).setText("200000")
            app.processEvents()
            self.assertEqual(pg.table.item(row, P.C_ST).text(), vat.OK)
            pg.table.item(row, P.C_NOTE).setText("종이 1장")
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
            pg.deleteLater()
        finally:
            QMessageBox.warning = old
            db.close()


if __name__ == "__main__":
    unittest.main()
