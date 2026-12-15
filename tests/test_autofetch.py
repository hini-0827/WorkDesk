"""자동 발급: 서류 목록·파일 이름·단계 저장·변수 치환, (선택) 실제 브라우저로 기록·반복 점검.

실제 브라우저 점검은 WORKDESK_TEST_BROWSER=1 일 때만 (Chrome·playwright 필요).
"""
import os
import queue
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from workdesk.core.autofetch import catalog, files, recipes  # noqa: E402
from workdesk.core.autofetch.engine import Engine, Job, add_recorded  # noqa: E402


class CatalogTest(unittest.TestCase):
    def test_docs(self):
        keys = [d.key for d in catalog.DOCS]
        self.assertEqual(len(keys), len(set(keys)))
        for d in catalog.DOCS:
            self.assertIn(d.site, catalog.SITES)
            self.assertIn(d.period, catalog.PERIOD_KINDS)
        self.assertEqual(catalog.groups("hometax"), ["민원증명", "신고서", "납부서", "신고자료"])
        self.assertEqual(catalog.get("ht_bizreg").label, "사업자등록증명")

    def test_period(self):
        p = catalog.Period(2026, 3, "2기 확정")
        self.assertEqual(p.label("vat"), "2026_2기확정")
        self.assertEqual(p.label("month"), "2026-03")
        self.assertEqual(p.label("year"), "2026")
        self.assertEqual(p.label("none"), "")
        v = p.values()
        self.assertEqual((v["기수"], v["예정확정"], v["부가세시작월"], v["부가세종료월"]), ("2", "확정", "10", "12"))
        self.assertEqual(v["연월"], "202603")
        # 기간 (시작 ~ 끝): 부가세 과세표준증명 · 소득금액증명 · 표준재무제표증명
        r = catalog.Period(2023, year2=2025, half1=2, half2=1, fiscal=6)
        self.assertEqual(r.label("vat_range"), "2023_2기-2025_1기")
        self.assertEqual(r.label("year_range"), "2023-2025")
        self.assertEqual(r.label("fs"), "6월결산_2023-2025")
        self.assertEqual(catalog.Period(2025).label("year_range"), "2025")
        rv = r.values()
        self.assertEqual((rv["시작연도"], rv["끝연도"], rv["시작기"], rv["끝기"], rv["결산월"]), ("2023", "2025", "2", "1", "06"))
        self.assertEqual(catalog.get("ht_vat_base").period, "vat_range")
        self.assertEqual(catalog.get("ht_income_cert").period, "year_range")
        self.assertEqual(catalog.get("ht_fin_stmt").period, "fs")
        # 납부내역증명: 조회기간 0000년 00월 ~ 0000년 00월
        pm = catalog.Period(2025, 1, year2=2026, month2=2)
        self.assertEqual(catalog.get("ht_paid_hist").period, "month_range")
        self.assertEqual(pm.label("month_range"), "202501-202602")
        pv = pm.values()
        self.assertEqual((pv["시작일"], pv["종료일"], pv["시작일-"], pv["종료일-"]),
                         ("20250101", "20260228", "2025-01-01", "2026-02-28"))
        t = recipes.templatize([{"do": "fill", "sel": "#f", "value": "2025-01-01"},
                                {"do": "fill", "sel": "#t", "value": "20260228"}],
                               recipes.job_values({}, pm), "month_range")
        self.assertEqual([s["value"] for s in t], ["{시작일-}", "{종료일}"])


class FilesTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(files.safe_part('(주)가나:다/라 '), "(주)가나 다 라")
        self.assertEqual(files.file_stem("(주)가나", "납세증명서(국세완납)", "", "", "2026-12-11"),
                         "(주)가나_납세증명서(국세완납)_2026-12-11")
        self.assertEqual(files.file_stem("가나", "부가가치세 신고서", "2026_1기예정", "접수증", "2026-12-11"),
                         "가나_2026_1기예정_부가가치세 신고서 접수증_2026-12-11")
        self.assertEqual(files.doc_folder("/r", "부가가치세", date(2026, 12, 11)), Path("/r/부가가치세/2026-12-11"))
        fn = catalog.folder_name
        self.assertEqual(fn(catalog.get("ht_bizreg")), "민원증명")
        self.assertEqual(fn(catalog.get("wt_taxpaid")), "민원증명")
        self.assertEqual(fn(catalog.get("ht_ret_vat")), "부가가치세")
        self.assertEqual(fn(catalog.get("ht_pay_wht")), "원천세")
        self.assertEqual(fn(catalog.get("ht_data_card")), "신고자료")
        for d in catalog.DOCS:
            if d.group in ("신고서", "납부서"):
                self.assertTrue(d.tax, d.key)
        tmp = Path(tempfile.mkdtemp())
        folder = files.day_folder(tmp, date(2026, 12, 11))
        self.assertEqual(folder.name, "2026-12-11")
        folder.mkdir()
        a = files.unique_path(folder, "가나_증명", ".pdf")
        a.write_bytes(b"x")
        b = files.unique_path(folder, "가나_증명", "pdf")
        self.assertEqual(b.name, "가나_증명 (2).pdf")


class DriverTest(unittest.TestCase):
    def test_download_once(self):
        """실행 파일에 드라이버가 없으면 처음 한 번 내려받아 풀고, Playwright가 그 위치를 쓰게 함."""
        import zipfile
        from unittest import mock
        from workdesk.core.autofetch import driver as D
        try:
            import playwright._impl._transport as T     # 이 점검 환경의 playwright 버전 기준
        except ImportError:
            self.skipTest("playwright 없음")
        tmp = Path(tempfile.mkdtemp())
        zp = tmp / D.ASSET
        node = "node.exe" if sys.platform.startswith("win") else "node"
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr(node, b"x")
            z.writestr("package/cli.js", b"//")
        saved = {n: m.compute_driver_executable for n, m in list(sys.modules.items())
                 if m is not None and n.startswith("playwright") and hasattr(m, "compute_driver_executable")}
        saved_env = os.environ.get("PLAYWRIGHT_NODEJS_PATH")
        logs = []
        try:
            with mock.patch.object(D, "_bundled", return_value=False):
                D.ensure_driver(tmp / "base", logs.append, urls=["file:///없는주소.zip", zp.as_uri()])
                n, c = T.compute_driver_executable()
                self.assertTrue(Path(n).exists() and Path(c).exists())
                self.assertIn("pw_driver", n)
                self.assertTrue(any("내려받는" in t for t in logs))
                logs.clear()
                D.ensure_driver(tmp / "base", logs.append, urls=["file:///없는주소.zip"])   # 두 번째는 안 받음
                self.assertEqual(logs, [])
        finally:                                    # 다른 점검에 영향 없게 되돌림
            for n, f in saved.items():
                sys.modules[n].compute_driver_executable = f
            if saved_env is None:
                os.environ.pop("PLAYWRIGHT_NODEJS_PATH", None)
            else:
                os.environ["PLAYWRIGHT_NODEJS_PATH"] = saved_env


class RecipeTest(unittest.TestCase):
    def setUp(self):
        self.cv = recipes.client_values("(주)가나", "홍길동", "123-45-67890", "8001011234567", "1101111234567", "A01")

    def test_values(self):
        cv = self.cv
        self.assertEqual(cv["사업자번호"], "1234567890")
        self.assertEqual(cv["사업자번호-"], "123-45-67890")
        self.assertEqual(cv["주민앞"], "800101")
        self.assertEqual(cv["법인번호-"], "110111-1234567")
        no_rrn = recipes.client_values("가", "나", "1234567890")
        self.assertNotIn("주민번호", no_rrn)

    def test_fill_and_templatize(self):
        vals = recipes.job_values(self.cv, catalog.Period(2025, 1, "1기 확정"))
        steps = [
            {"do": "goto", "url": "https://hometax.go.kr"},
            {"do": "fill", "sel": "#biz", "value": "1234567890"},
            {"do": "fill", "sel": "#rrn", "value": "800101-1234567"},
            {"do": "select", "sel": "#yr", "value": "2025", "text": "2025년"},
            {"do": "select", "sel": "#term", "value": "1기 확정", "text": "1기 확정"},
            {"do": "click", "sel": "#grid_row_3", "text": "(주)가나"},
            {"do": "click", "sel": "#btn", "text": "조회"},
        ]
        t = recipes.templatize(steps, vals, "vat")
        self.assertEqual(t[1]["value"], "{사업자번호}")
        self.assertEqual(t[2]["value"], "{주민번호-}")
        self.assertEqual(t[3]["value"], "{연도}")
        self.assertEqual(t[4]["value"], "{부가세기간}")
        self.assertEqual((t[5]["text"], t[5]["sel"]), ("{상호}", ""))        # 줄 위치 대신 상호로 찾기
        self.assertEqual(t[6], steps[6])
        self.assertEqual(recipes.needed_vars(t), {"사업자번호", "주민번호-", "연도", "부가세기간", "상호"})
        other = recipes.job_values(recipes.client_values("다라", "김", "2222222222"), catalog.Period(2026, 1, "2기 예정"))
        self.assertEqual(recipes.resolve_step(t[1], other)["value"], "2222222222")
        self.assertEqual(recipes.resolve_step(t[4], other)["value"], "2기 예정")
        with self.assertRaises(recipes.MissingValue) as cm:
            recipes.resolve_step(t[2], other)                                 # 주민번호 없는 거래처
        self.assertEqual(cm.exception.name, "주민번호-")
        self.assertEqual(recipes.fill_in("{모르는말}", other), "{모르는말}")

    def test_biz_parts(self):
        vals = recipes.job_values(self.cv, catalog.Period(2025))
        steps = [{"do": "fill", "sel": "#b1", "value": "123"}, {"do": "fill", "sel": "#b2", "value": "45"},
                 {"do": "fill", "sel": "#b3", "value": "67890"}, {"do": "fill", "sel": "#c", "value": "110111"},
                 {"do": "select", "sel": "#m", "value": "45"}, {"do": "fill", "sel": "#n", "value": "메모"}]
        t = recipes.templatize(steps, vals, "year")
        self.assertEqual([s["value"] for s in t], ["{사업자번호1}", "{사업자번호2}", "{사업자번호3}", "{법인앞}", "45", "메모"])
        self.assertEqual(recipes.fixed_inputs(t), ["45", "메모"])
        # 사이에 누르기가 끼거나, 같은 칸을 두 번 입력하거나, 공백이 붙어도
        steps2 = [{"do": "click", "sel": "#b1", "text": ""}, {"do": "fill", "sel": "#b1", "value": "12"},
                  {"do": "fill", "sel": "#b1", "value": "123 "}, {"do": "click", "sel": "#b2", "text": ""},
                  {"do": "fill", "sel": "#b2", "value": "45"}, {"do": "press", "sel": "#b2", "key": "Tab"},
                  {"do": "fill", "sel": "#b3", "value": "67890"}, {"do": "fill", "sel": "#r", "value": "800101 1234567"}]
        t2 = recipes.templatize(steps2, vals, "none")
        self.assertEqual([s.get("value") for s in t2 if s["do"] == "fill"],
                         ["12", "{사업자번호1}", "{사업자번호2}", "{사업자번호3}", "{주민번호}"])
        other = recipes.job_values(recipes.client_values("다라", "김", "2223344444"), catalog.Period(2025))
        self.assertEqual([recipes.resolve_step(s, other)["value"] for s in t[:3]], ["222", "33", "44444"])

    def test_range_templatize(self):
        # 시작 · 끝이 같은 해로 기록해도 먼저 나온 칸 = 시작, 다음 칸 = 끝
        vals = recipes.job_values(self.cv, catalog.Period(2025, year2=2025, half1=1, half2=2))
        steps = [{"do": "select", "sel": "#y1", "value": "2025", "text": "2025년"},
                 {"do": "select", "sel": "#h1", "value": "1", "text": "1기"},
                 {"do": "select", "sel": "#y2", "value": "2025", "text": "2025년"},
                 {"do": "select", "sel": "#h2", "value": "2", "text": "2기"},
                 {"do": "click", "sel": "#q", "text": "1"}]                       # 누르기 글자 '1'은 그대로
        t = recipes.templatize(steps, vals, "vat_range")
        self.assertEqual([s.get("value") for s in t[:4]], ["{시작연도}", "{시작기}", "{끝연도}", "{끝기}"])
        self.assertEqual(t[4]["text"], "1")
        other = recipes.job_values(self.cv, catalog.Period(2022, year2=2024, half1=2, half2=1))
        self.assertEqual([recipes.resolve_step(s, other)["value"] for s in t[:4]], ["2022", "2", "2024", "1"])
        fs = recipes.templatize([{"do": "select", "sel": "#m", "value": "12"},
                                 {"do": "fill", "sel": "#a", "value": "2024"}, {"do": "fill", "sel": "#b", "value": "2024"}],
                                recipes.job_values(self.cv, catalog.Period(2024, fiscal=12)), "fs")
        self.assertEqual([s["value"] for s in fs], ["{결산월}", "{시작연도}", "{끝연도}"])

    def test_store(self):
        path = Path(tempfile.mkdtemp()) / recipes.RECIPE_FILE_NAME
        st = recipes.RecipeStore(path)
        self.assertIsNone(st.get("ht_bizreg"))
        st.put("ht_bizreg", [{"do": "goto", "url": "u"}])
        st.put("ht_bizreg", [{"do": "goto", "url": "corp"}], "법인")
        st2 = recipes.RecipeStore(path)
        self.assertEqual(st2.for_client("ht_bizreg", "법인")[0]["url"], "corp")
        self.assertEqual(st2.for_client("ht_bizreg", "공익법인")[0]["url"], "corp")
        self.assertEqual(st2.for_client("ht_bizreg", "개인")[0]["url"], "u")
        self.assertEqual(st2.variants("ht_bizreg"), ["공통", "법인"])
        # 다른 서류로 복사 (공통 · 법인 모두), 마감 · 마감 풀기
        self.assertEqual(st2.copy("ht_bizreg", "ht_taxpaid"), 2)
        self.assertEqual(st2.variants("ht_taxpaid"), ["공통", "법인"])
        self.assertEqual(st2.get("ht_taxpaid", "법인")[0]["url"], "corp")
        self.assertFalse(st2.is_locked("ht_bizreg"))
        st2.set_locked("ht_bizreg", True)
        self.assertTrue(recipes.RecipeStore(path).is_locked("ht_bizreg"))
        self.assertFalse(st2.is_locked("ht_taxpaid"))
        st2.set_locked("ht_bizreg", False)
        self.assertFalse(recipes.RecipeStore(path).is_locked("ht_bizreg"))
        # 단계 칸: 없는 구분 표시
        self.assertEqual(st2.status_text("ht_ret_vat"), "기록 필요")
        st2.put("ht_ret_vat", [{"do": "goto", "url": "u"}], "법인")
        self.assertEqual((st2.missing_variants("ht_ret_vat"), st2.status_text("ht_ret_vat")), (["개인"], "기록됨 · 개인 기록 필요"))
        st2.put("ht_ret_vat", [{"do": "goto", "url": "u"}], "개인")
        self.assertEqual(st2.status_text("ht_ret_vat"), "기록됨")
        st2.remove("ht_ret_vat", "법인")
        st2.set_locked("ht_ret_vat", True)
        self.assertEqual(st2.status_text("ht_ret_vat"), "마감 · 법인 기록 필요")
        self.assertEqual(st2.status_text("ht_bizreg"), "기록됨")                     # 공통이 있으면 다 됨
        # 한쪽이 기록 · 마감돼 있어도 나머지 구분은 따로 기록할 수 있게 (마감은 구분별)
        self.assertTrue(st2.is_variant_locked("ht_ret_vat", "개인"))
        self.assertFalse(st2.is_variant_locked("ht_ret_vat", "법인"))
        self.assertEqual(st2.default_record_variant("ht_ret_vat", "법인"), "법인")
        self.assertEqual(st2.default_record_variant("ht_ret_vat", "개인"), "법인")    # 비어 있는 쪽
        self.assertEqual(st2.default_record_variant("ht_data_corp", "개인"), "공통")   # 처음이면 공통
        self.assertEqual(st2.default_record_variant("ht_bizreg", "개인"), "개인")
        st2.remove("ht_bizreg", "법인")
        self.assertEqual(recipes.RecipeStore(path).variants("ht_bizreg"), ["공통"])
        for s in [{"do": d} for d in ("goto", "click", "fill", "select", "press", "wait", "pause", "save_pdf",
                                       "close_popups", "x")]:
            self.assertIsInstance(recipes.describe(s), str)

    def test_add_recorded(self):
        st = []
        add_recorded(st, {"type": "press", "sel": "#q", "value": "123", "key": "Enter"})
        add_recorded(st, {"type": "fill", "sel": "#q", "value": "123"})          # Enter 뒤에 온 변경은 겹침
        add_recorded(st, {"type": "select", "sel": "#s", "value": "1", "text": "가"})
        add_recorded(st, {"type": "select", "sel": "#s", "value": "2", "text": "나"})  # 같은 목록은 마지막만
        add_recorded(st, {"type": "click", "sel": "", "text": "조회"})
        add_recorded(st, {"type": "secret", "sel": "#pw"})
        self.assertEqual([s["do"] for s in st], ["fill", "press", "select", "click", "pause"])
        self.assertEqual(st[2]["value"], "2")
        n = len(st)
        add_recorded(st, {"type": "fill", "sel": "#mf_txppWframe_loginboxFrame_iptUserId", "value": "myid"})
        self.assertEqual(len(st), n)                                             # 로그인 칸은 기록 안 함

    def test_login_steps_removed(self):
        old = [{"do": "goto", "url": "https://hometax.go.kr"},
               {"do": "click", "sel": "#mf_wfHeader_group1503", "text": "로그인"},
               {"do": "fill", "sel": "#mf_txppWframe_loginboxFrame_iptUserId", "value": "sk24071cta069"},
               {"do": "pause", "text": recipes.SECRET_TEXT},
               {"do": "click", "sel": "#mf_txppWframe_loginboxFrame_anchor25", "text": "로그인"},
               {"do": "click", "sel": "#menu", "text": "증명·등록·신청"}]
        path = Path(tempfile.mkdtemp()) / recipes.RECIPE_FILE_NAME
        st = recipes.RecipeStore(path)
        st.data["recipes"]["ht_bizreg"] = {"steps": old}
        st.save()
        again = recipes.RecipeStore(path)
        self.assertEqual([s.get("sel") for s in again.get("ht_bizreg")], [None, "#menu"])
        self.assertNotIn("sk24071cta069", path.read_text(encoding="utf-8"))   # 아이디도 파일에서 지워짐


SITE = {
    "main.html": """<html><body><h1>메인</h1><a id="menu1" href="form.html">증명 발급</a></body></html>""",
    "form.html": """<html><body>
<input id="biz" type="text"><select id="yr"><option>2024</option><option>2025</option></select>
<span id="btnSearch" onclick="show()" style="cursor:pointer">조회</span>
<div id="out"></div>
<script>
function show(){
  const v=document.getElementById('biz').value, y=document.getElementById('yr').value;
  document.getElementById('out').innerHTML =
    '<div class="row" onclick="pick(this)">'+(v==='1234567890'?'(주)가나':'다라상회')+'</div>'+
    '<button id="issue" onclick="issue()">발급</button>'+
    '<a id="dl" download="증명.pdf" href="data:application/pdf;base64,JVBERi0xLjQK">내려받기</a>';
  window._y = y;
}
function pick(el){ el.style.background='pink'; window._picked = el.textContent; }
function issue(){ const w = window.open('report.html?y='+window._y+'&n='+encodeURIComponent(window._picked||''), '_blank'); }
</script></body></html>""",
    "report.html": """<html><body><h2>증명서</h2><p id="who"></p>
<div class="tools"><span><button onclick="window.print()">인쇄</button></span></div>
<script>document.getElementById('who').textContent = location.search;</script></body></html>""",
}


@unittest.skipUnless(os.environ.get("WORKDESK_TEST_BROWSER") == "1", "실제 브라우저 점검은 WORKDESK_TEST_BROWSER=1 일 때만")
class EngineBrowserTest(unittest.TestCase):
    def test_record_and_replay(self):
        tmp = Path(tempfile.mkdtemp())
        site = tmp / "site"
        site.mkdir()
        for name, html in SITE.items():
            (site / name).write_text(html, encoding="utf-8")
        events: "queue.Queue" = queue.Queue()
        eng = Engine(lambda k, d: events.put((k, d)), tmp / "profile", headless=os.environ.get("WORKDESK_TEST_HEADED") != "1", channels=("chrome",),
                     step_timeout_ms=4000, settle_ms=150, download_timeout_ms=8000)

        def wait_for(kind, timeout=30):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    k, d = events.get(timeout=0.2)
                except queue.Empty:
                    continue
                if k == "error":
                    raise AssertionError(d)
                if k == kind:
                    return d
            raise AssertionError(f"{kind} 없음")

        main = (site / "main.html").as_uri()
        cv = recipes.client_values("(주)가나", "홍길동", "1234567890")
        per = catalog.Period(2025)
        vals = recipes.job_values(cv, per)
        try:
            eng.record_start(main, vals, "year")
            wait_for("rec_step")
            # 사람이 하는 것처럼: 메뉴 → 사업자번호 입력 → 연도 선택 → 조회 → 줄 선택 → 발급(새 창) → PDF 저장 → 내려받기
            eng._send("script", "document.getElementById('menu1').click()")
            time.sleep(1.0)
            eng._send("script", "const b=document.getElementById('biz'); b.value='1234567890';"
                                "b.dispatchEvent(new Event('change',{bubbles:true}));"
                                "const s=document.getElementById('yr'); s.value='2025';"
                                "s.dispatchEvent(new Event('change',{bubbles:true}));"
                                "document.getElementById('btnSearch').click();"
                                "document.querySelector('.row').click();"
                                "document.getElementById('issue').click();")
            time.sleep(1.0)
            # 새 창의 [인쇄] 단추(id 없음) → 누르기 + PDF 저장으로 기록 (인쇄 창은 뜨지 않음)
            eng._send("script", "document.querySelector('.tools button').click()")
            time.sleep(0.8)
            eng.record_add({"do": "close_popups"})
            eng._send("script", "document.getElementById('dl').click()")
            time.sleep(1.0)
            eng.record_stop(True)
            done = wait_for("rec_done")
            steps = done["steps"]
            kinds = [s["do"] for s in steps]
            self.assertEqual(kinds, ["goto", "click", "fill", "select", "click", "click", "click", "click",
                                     "save_pdf", "close_popups", "click"], steps)
            self.assertEqual((steps[7]["sel"], steps[7]["text"]),
                             ("body > div:nth-of-type(1) > span:nth-of-type(1) > button:nth-of-type(1)", "인쇄"))
            self.assertEqual(steps[2]["value"], "{사업자번호}")
            self.assertEqual(steps[3]["value"], "{연도}")
            self.assertEqual(steps[5]["text"], "{상호}")
            self.assertTrue(steps[10].get("download"))

            # 다른 거래처·연도로 반복
            other = recipes.job_values(recipes.client_values("다라상회", "김", "2222222222"), catalog.Period(2024))
            out = tmp / "out"
            jobs = [Job(1, "다라상회", "사업자등록증명", steps, other, "2024", save_date="2026-12-11",
                        folder=str(out / "민원증명" / "2026-12-11")),
                    Job(2, "주민없음", "소득금액증명", [{"do": "fill", "sel": "#x", "value": "{주민번호}"}], other)]
            eng.run(jobs, out)
            items = {}
            while True:
                k, d = events.get(timeout=60)
                if k == "item" and d["status"] not in ("진행 중",):
                    items[d["id"]] = d
                if k == "help":
                    raise AssertionError(d)
                if k == "done":
                    break
            self.assertEqual(items[1]["status"], "완료", items[1])
            names = sorted(Path(f).name for f in items[1]["files"])
            self.assertEqual(names, ["다라상회_2024_사업자등록증명_2026-12-11 (2).pdf",
                                     "다라상회_2024_사업자등록증명_2026-12-11.pdf"])
            pdf = (out / "민원증명" / "2026-12-11" / "다라상회_2024_사업자등록증명_2026-12-11.pdf").read_bytes()
            self.assertTrue(pdf.startswith(b"%PDF"))
            self.assertEqual(items[2]["status"], "실패")
            self.assertIn("주민번호", items[2]["detail"])

            # 로그인 확인: 로그인 안 됨 → 안내 → 로그인되면 자동으로 시작
            (site / "login.html").write_text(
                "<html><body><a id='lg'>로그인</a><script>setTimeout(()=>{document.getElementById('lg')"
                ".textContent='로그아웃'}, 2500)</script></body></html>", encoding="utf-8")
            lj = Job(4, "가", "서류", [{"do": "wait", "ms": 10}], other,
                     site_name="홈택스", login_url=(site / "login.html").as_uri())
            eng.run([lj], out)
            lg = wait_for("login")
            self.assertEqual(lg["site"], "홈택스")
            if lg.get("manual"):                 # 평소 Edge 방식: 연결을 끊고 기다림 → [로그인 완료]
                time.sleep(3)
                eng.answer("retry")
            wait_for("login_ok")
            self.assertFalse(wait_for("done")["stopped"])

            # 보고서가 프레임 안에 있고 그 프레임의 [인쇄]를 누르면 → 프레임 내용만 PDF로 (도구모음 없이)
            (site / "viewer.html").write_text(
                "<html><body><div>도구모음 확대 축소</div><iframe id='rp' style='width:600px;height:300px' srcdoc=\""
                "<html><body><h1>증명서본문</h1><button onclick='window.print()'>인쇄하기</button></body></html>"
                "\"></iframe></body></html>", encoding="utf-8")
            vsteps = [{"do": "goto", "url": (site / "viewer.html").as_uri()},
                      {"do": "click", "sel": "", "text": "인쇄하기"}, {"do": "save_pdf"}]
            eng.run([Job(5, "뷰어", "증명", vsteps, other, folder=str(out / "v"), save_date="d")], out)
            while True:
                k, d = events.get(timeout=60)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    vfile = d["files"][0]
                if k == "done":
                    break
            self.assertTrue(vfile.endswith(".pdf"))
            try:
                from pypdf import PdfReader
            except ImportError:
                PdfReader = None
            if PdfReader is not None:
                text = "".join(pg.extract_text() or "" for pg in PdfReader(vfile).pages)
                self.assertIn("증명서본문", text)
                self.assertNotIn("도구모음", text)

            # 증명서 보기 화면(도구모음 + 작은 스크롤 틀 안의 A4 서류): 도구모음 없이, 잘리지 않게 서류 쪽만
            (site / "clip.html").write_text(
                "<html><body style='margin:0'><div id='tb' style='height:60px'>도구모음 1/1 100%</div>"
                "<div style='width:500px;height:400px;overflow:auto;border:1px solid #999'>"
                "<div class='pg' style='width:794px;height:1123px;position:relative;background:#fff'>"
                "<h1>사업자등록증명</h1><span style='position:absolute;right:0;bottom:0'>아래끝</span></div>"
                "<div style='width:794px;height:1123px;position:relative;margin-top:-1123px;pointer-events:none'></div>"
                "<div style='width:780px;height:1110px;position:relative;margin-top:-1116px;margin-left:7px'></div>"
                "<div style='width:794px;height:1123px;position:absolute;left:-20000px;top:0'>인쇄용 사본</div>"
                "<div style='width:794px;height:1123px;visibility:hidden'>숨김 사본</div>"
                "</div></body></html>", encoding="utf-8")
            csteps = [{"do": "goto", "url": (site / "clip.html").as_uri()}, {"do": "save_pdf"}]
            eng.run([Job(6, "뷰", "증명", csteps, other, folder=str(out / "c"), save_date="d")], out)
            cfile = None
            while True:
                k, d = events.get(timeout=60)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    cfile = d["files"][0]
                if k == "done":
                    break
            if PdfReader is not None:
                rd = PdfReader(cfile)
                self.assertEqual(len(rd.pages), 1)
                imgs = list(rd.pages[0].images)
                self.assertEqual(len(imgs), 1)                          # 서류 쪽 그림 하나 (화면 전체가 아님)
                from io import BytesIO
                try:
                    from PIL import Image
                    w, h = Image.open(BytesIO(imgs[0].data)).size
                    self.assertGreaterEqual(w, 794 * 2 - 4)              # 잘리지 않고, 2배로 선명하게
                    self.assertGreaterEqual(h, 1123 * 2 - 4)
                except ImportError:
                    pass

            # 발급 확인 팝업(가림막 위 <input type=button value="확인">, 뒤에도 '확인'이 있음) → 팝업 것을 누름
            (site / "modal.html").write_text(
                "<html><body><input type=button value='확인' onclick=\"document.title='뒤'\">"
                "<span id='iss' onclick='openM()'>발급</span><span id='done' style='display:none'>완료됨</span>"
                "<script>function openM(){setTimeout(()=>{const d=document.createElement('div');"
                "d.style='position:fixed;inset:0;background:rgba(0,0,0,.3);z-index:9';"
                "d.innerHTML=\"<div style='margin:100px auto;width:300px;background:#fff'>발급하시겠습니까?"
                "<input type=button id='wq_uuid_\"+Date.now()+\"' value='확인'></div>\";"
                "d.querySelector('input').onclick=()=>{d.remove();document.getElementById('done').style.display='inline'};"
                "document.body.appendChild(d)},300)}</script></body></html>", encoding="utf-8")
            msteps = [{"do": "goto", "url": (site / "modal.html").as_uri()}, {"do": "click", "sel": "#iss", "text": "발급"},
                      {"do": "click", "sel": "", "text": "확인"}, {"do": "click", "sel": "#done", "text": "완료됨"}]
            eng.run([Job(7, "팝", "증명", msteps, other)], out)
            while True:
                k, d = events.get(timeout=60)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    self.assertEqual(d["status"], "완료")
                if k == "done":
                    break

            # '알림 — 정상적으로 접수되었습니다 [확인]' 창: 기록에 없어도 자동으로 닫고 다음 단계로,
            # 기록에 있는데 이미 닫혔으면 넘어감
            (site / "alert.html").write_text(
                "<html><body><span id='go' onclick='alertM()'>신청</span>"
                "<span id='nx' onclick=\"document.getElementById('ok2').style.display='inline'\">다음</span>"
                "<span id='ok2' style='display:none'>끝</span>"
                "<script>function alertM(){const d=document.createElement('div');d.className='w2popup_window';"
                "d.style='position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.2)';"
                "d.innerHTML=\"<div><b>알림</b><p>정상적으로 접수되었습니다.</p><button>확인</button></div>\";"
                "d.querySelector('button').onclick=()=>d.remove();document.body.appendChild(d)}</script></body></html>",
                encoding="utf-8")
            au = (site / "alert.html").as_uri()
            a1 = [{"do": "goto", "url": au}, {"do": "click", "sel": "#go", "text": "신청"},
                  {"do": "click", "sel": "#nx", "text": "다음"}, {"do": "click", "sel": "#ok2", "text": "끝"}]
            a2 = [{"do": "goto", "url": au}, {"do": "click", "sel": "#go", "text": "신청"},
                  {"do": "click", "sel": "body > div:nth-of-type(9) > button", "text": "확인"},
                  {"do": "click", "sel": "", "text": "확인"},                       # 이미 닫힘 → 넘어감
                  {"do": "click", "sel": "#nx", "text": "다음"}, {"do": "click", "sel": "#ok2", "text": "끝"}]
            eng.run([Job(8, "알", "증명", a1, other), Job(9, "알2", "증명", a2, other)], out)
            st = {}
            while True:
                k, d = events.get(timeout=90)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    st[d["id"]] = d["status"]
                if k == "done":
                    break
            self.assertEqual(st, {8: "완료", 9: "완료"})

            # 발급 내역 목록: 그 사이 다른 사람이 발급해 맨 위(0번째)에 다른 업체 내역이 생겨도 이 거래처 줄을 누름
            def row(n, name, biz):
                return (f"<tr id='gen_cva_{n}'><td>사업자등록증명</td><td>{name}</td><td>{biz}</td>"
                        f"<td><span id='gen_cva_{n}_btn_prt' onclick=\"document.getElementById('got_{n}')"
                        f".style.display='inline'\">출력</span></td></tr>")
            (site / "list.html").write_text(
                "<html><body><table>" + row(0, "남의상사", "111-11-11111") + row(1, "다라상회", "222-22-22222")
                + "</table><span id='got_0' style='display:none'>영</span><span id='got_1' style='display:none'>일</span>"
                "</body></html>", encoding="utf-8")
            lsteps = [{"do": "goto", "url": (site / "list.html").as_uri()},
                      {"do": "click", "sel": "#gen_cva_0_btn_prt", "text": "출력"},       # 기록 땐 맨 위 줄이었음
                      {"do": "click", "sel": "#got_1", "text": "일"}]
            eng.run([Job(10, "다라상회", "사업자등록증명", lsteps, other)], out)
            while True:
                k, d = events.get(timeout=60)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    self.assertEqual(d["status"], "완료")
                if k == "done":
                    break
            # 홈택스처럼 목록에 발급번호 · 접수일시 · IP만 보이는 경우: 연 서류에 다른 사업자번호가 있으면 저장하지 않고
            # 목록의 다음 줄로 다시 시도
            for nm, bz in (("ra", "111-11-11111"), ("rb", "222-22-22222")):
                (site / f"{nm}.html").write_text(f"<html><body><h1>사업자등록증명</h1><p>사업자등록번호 {bz}</p>"
                                                 "</body></html>", encoding="utf-8")

            def row2(n, target):
                return (f"<tr id='gen_cvaInf_{n}'><td>8113-002-{n}</td><td>2026-12-15 15:0{n}</td><td>1.2.3.4</td>"
                        f"<td><span id='gen_cvaInf_{n}_btn_prt' onclick=\"window.open('{target}.html')\">출력</span>"
                        "</td></tr>")
            (site / "list2.html").write_text("<html><body><table>" + row2(0, "ra") + row2(1, "rb")
                                             + "</table></body></html>", encoding="utf-8")
            vsteps2 = [{"do": "goto", "url": (site / "list2.html").as_uri()},
                       {"do": "click", "sel": "#gen_cvaInf_0_btn_prt", "text": "출력"}, {"do": "save_pdf"}]
            eng.run([Job(12, "다라상회", "사업자등록증명", vsteps2, other, folder=str(out / "w"), save_date="d")], out)
            got = None
            while True:
                k, d = events.get(timeout=90)
                if k == "help":
                    raise AssertionError(d)
                if k == "item" and d["status"] != "진행 중":
                    got = d
                if k == "done":
                    break
            self.assertEqual((got["status"], len(got["files"])), ("완료", 1))

            # 목록에 이 거래처가 없으면 엉뚱한 줄을 누르지 않고 멈춰서 물어봄
            nobody = recipes.job_values(recipes.client_values("없는상회", "김", "3333333333"), catalog.Period(2024))
            eng.run([Job(11, "없는상회", "사업자등록증명", lsteps[:2], nobody)], out)
            h = wait_for("help", timeout=60)
            self.assertIn("없는상회", h["text"])
            eng.answer("skip")
            wait_for("done")

            # 못 찾는 단계 → 도움 요청 → 이 건 건너뛰기
            bad = [{"do": "goto", "url": main}, {"do": "click", "sel": "#없음", "text": "없는 버튼"}]
            eng.run([Job(3, "가", "서류", bad, other)], out)
            h = wait_for("help")
            self.assertEqual(h["step"], 1)
            eng.answer("skip")
            while True:
                k, d = events.get(timeout=30)
                if k == "item" and d["status"] != "진행 중":
                    self.assertEqual(d["status"], "건너뜀")
                if k == "done":
                    break
        finally:
            eng.shutdown()


if __name__ == "__main__":
    unittest.main()
