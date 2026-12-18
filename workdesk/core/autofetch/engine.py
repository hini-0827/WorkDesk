"""브라우저를 움직여 단계를 실행하는 작업자.

- Playwright(동기 API)로 이 컴퓨터의 Microsoft Edge(없으면 Chrome)를 '자동 발급 전용 프로필'로 띄운다.
  로그인(공동인증서·세무대리인 인증서)은 사람이 그 창에서 직접 하고, 로그인 상태는 이 프로필에 남는다.
- 모든 브라우저 조작은 작업자 스레드 하나에서만 한다. 화면(Qt)과는 명령 대기열과 on_event 콜백으로만 주고받는다.
- 단계가 막히면(화면에서 버튼을 못 찾는 등) 멈추고 사람에게 묻는다: 다시 시도 / 이 단계 건너뛰기 / 이 건 건너뛰기 / 중지.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
from datetime import date
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import files, recipes

RECORDER_JS = r"""
(() => {
  if (window.__wdRecInstalled) return;
  window.__wdRecInstalled = true;
  // 스크립트로 만든 팝업 틀(빈 iframe)에는 기록 통로가 없을 수 있어 바깥 창의 것을 쓴다
  const post = (o) => {
    for (const w of [window, window.parent, window.top]) {
      try { if (w && w.__wdRecord) { w.__wdRecord(o); return; } } catch (e) {}
    }
  };
  // 사이트의 [인쇄] 단추: 인쇄 창 대신 'PDF 저장' 단계로 (인쇄 창이 뜨면 자동 진행이 멈춤)
  try { window.print = function () { post({type: 'print'}); }; } catch (e) {}
  // 자동으로 만들어지는 번호 id(wq_uuid_123 등)는 다음에 열 때 바뀌므로 쓰지 않는다
  const stableId = (id) => !!id && !/uuid|^\d|\d{5,}|^_|^ext-|^gen/i.test(id);
  const esc = (s) => (window.CSS && CSS.escape) ? CSS.escape(s) : s.replace(/([^\w-])/g, '\\$1');
  const path = (el) => {
    const parts = [];
    let e = el;
    for (let depth = 0; e && e.nodeType === 1 && depth < 14; depth++) {
      if (stableId(e.id)) { parts.unshift('#' + esc(e.id)); return parts.join(' > '); }
      const n = e.getAttribute('name');
      if (n && depth === 0 && /^(INPUT|SELECT|TEXTAREA|BUTTON)$/.test(e.tagName)) {
        parts.unshift(e.tagName.toLowerCase() + '[name="' + n.replace(/"/g, '\\"') + '"]');
        return parts.join(' > ');
      }
      if (e === document.body) { parts.unshift('body'); return parts.join(' > '); }
      const tag = e.tagName.toLowerCase();
      let k = 1, sib = e;
      while ((sib = sib.previousElementSibling)) if (sib.tagName === e.tagName) k++;
      parts.unshift(tag + ':nth-of-type(' + k + ')');
      e = e.parentElement;
    }
    return '';
  };
  const CLICKABLE = /^(A|BUTTON|INPUT|SELECT|LABEL|IMG)$/;
  // 누른 곳에서 가장 가까운 '누를 수 있는 것' (최대 3단계 위까지). 큰 틀(표·메뉴 전체)로 올라가지 않는다.
  const pick = (el) => {
    let e = el;
    for (let i = 0; i < 4 && e && e !== document.body; i++) {
      if (CLICKABLE.test(e.tagName) || e.getAttribute('role') === 'button' || e.onclick
          || e.getAttribute('onclick')) return e;
      e = e.parentElement;
    }
    return el;
  };
  const txt = (el) => {
    const t = ((el.innerText || '') + '').trim().replace(/\s+/g, ' ');
    const v = t || el.value || el.getAttribute('title') || el.getAttribute('alt') || '';
    return v.length > 40 ? '' : v;          // 긴 글자(여러 항목이 묶인 틀)는 찾는 데 쓰지 않음
  };
  const TEXTLIKE = /^(text|password|search|tel|number|email|date)$/i;
  document.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
    const el = pick(t);
    if ((el.tagName === 'INPUT' && TEXTLIKE.test(el.type || 'text')) || el.tagName === 'SELECT'
        || el.tagName === 'TEXTAREA') return;
    post({type: 'click', sel: path(el), text: txt(el)});
  }, true);
  document.addEventListener('change', (ev) => {
    const el = ev.target;
    if (!(el instanceof Element)) return;
    if (el.tagName === 'SELECT') {
      const o = el.options[el.selectedIndex];
      post({type: 'select', sel: path(el), value: el.value, text: o ? o.text.trim() : ''});
    } else if ((el.tagName === 'INPUT' && TEXTLIKE.test(el.type || 'text')) || el.tagName === 'TEXTAREA') {
      if ((el.type || '').toLowerCase() === 'password') post({type: 'secret', sel: path(el)});
      else post({type: 'fill', sel: path(el), value: el.value});
    }
  }, true);
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter') return;
    const el = ev.target;
    if (el instanceof Element && el.tagName === 'INPUT' && TEXTLIKE.test(el.type || 'text')
        && (el.type || '').toLowerCase() !== 'password')
      post({type: 'press', sel: path(el), key: 'Enter', value: el.value});
  }, true);
})();
"""

# Edge/Chrome이 '지원되지 않는 명령 줄 플래그' 안내를 띄우지 않는 것만 쓴다
# (--no-sandbox 는 chromium_sandbox=True 로 빼고, AutomationControlled 같은 실험용 플래그는 쓰지 않음)
OK_TEXTS = ("확인", "닫기", "OK")

# 목록 줄 번호가 들어간 id (예: mf_txppWframe_gen_cvaInf_0_btn_cvaPrnt, grdList_cell_3_5)
ROW_INDEX_RE = re.compile(r"(_)(\d{1,3})(_|$)")
BIZ_LIKE_RE = re.compile(r"\d{3}-\d{2}-[\d*]{5}")      # 사업자번호 (뒤 5자리가 * 로 가려진 것 포함)
# 그 단추가 들어 있는 줄의 글자: 표의 줄(tr), 또는 id가 '…_{n}'로 끝나는 줄 묶음
ROW_TEXT_JS = r"""
(el, n) => {
  let e = el;
  for (let i = 0; i < 12 && e && e !== document.body; i++) {
    if (e.tagName === 'TR' || (e.id && new RegExp('_' + n + '$').test(e.id))) return (e.innerText || '');
    e = e.parentElement;
  }
  return (el.parentElement && el.parentElement.parentElement && el.parentElement.parentElement.innerText) || '';
}
"""


def _client_keys(values: dict) -> list[str]:
    keys = []
    for k in ("사업자번호", "주민번호", "법인번호"):
        v = values.get(k) or ""
        if len(v) >= 10:
            keys.append("#" + v)                       # 숫자만 비교
    b = values.get("사업자번호") or ""
    if len(b) == 10:
        keys.append(f"-{b[:3]}-{b[3:5]}-")             # 뒤 5자리가 가려진 사업자번호
    name = "".join((values.get("상호") or "").split())
    for junk in ("(주)", "㈜", "주식회사", "(유)", "유한회사"):
        name = name.replace(junk, "")
    if len(name) >= 2:
        keys.append("@" + name)
    return keys


def _row_has_client(text: str, keys: list[str]) -> bool:
    digits = re.sub(r"\D", "", text)
    flat = "".join(text.split())
    for k in keys:
        if k.startswith("#") and k[1:] in digits:
            return True
        if k.startswith("@") and k[1:] in flat:
            return True
        if k.startswith("-") and k[1:] in flat:
            return True
    return False

# 화면 맨 위에 떠 있는 '알림' 창의 [확인] (같은 창에 취소 · 아니오가 있으면 묻는 창이므로 제외)
ALERT_OK_JS = r"""
() => {
  document.querySelectorAll('[data-wd-ok]').forEach(e => e.removeAttribute('data-wd-ok'));
  const isOk = (e) => { const t = ((e.innerText || e.value || '') + '').trim(); return t === '확인' || t === 'OK'; };
  const els = [...document.querySelectorAll('button,input[type=button],input[type=submit],a,span')]
    .filter(e => isOk(e) && e.offsetWidth > 0 && e.offsetHeight > 0);
  for (const e of els.reverse()) {
    const r = e.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
    const hit = document.elementFromPoint(x, y);
    if (!hit || !(hit === e || e.contains(hit) || hit.contains(e))) continue;
    let box = null;
    for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (a.getAttribute('role') === 'dialog' || a.getAttribute('role') === 'alertdialog'
          || /popup|alert|modal|dialog|layer|msg|message/i.test((a.className || '') + ' ' + (a.id || ''))
          || ((cs.position === 'fixed' || cs.position === 'absolute') && parseInt(cs.zIndex || '0') > 0)) { box = a; break; }
    }
    if (!box) continue;
    const txt = (box.innerText || '').trim();
    if (/취소|아니오|아니요/.test(txt) || txt.length > 400) continue;
    e.setAttribute('data-wd-ok', '1');
    return txt.replace(/\s+/g, ' ').slice(0, 60) || '확인';
  }
  return '';
}
"""

# 보고서 보기 화면에서 A4 모양(세로 1.41:1 또는 가로)의 큰 서류 쪽을 찾아 번호를 붙인다 (가장 바깥 것만).
FIND_PAGES_JS = r"""
() => {
  document.querySelectorAll('[data-wd-page]').forEach(e => e.removeAttribute('data-wd-page'));
  const cand = [];
  for (const e of document.querySelectorAll('div,section,article,canvas,img,svg,table')) {
    const w = e.offsetWidth || e.getBoundingClientRect().width, h = e.offsetHeight || e.getBoundingClientRect().height;
    if (w < 450 || h < 450) continue;
    // 숨겨 둔 인쇄용 사본(안 보이게 · 화면 밖 멀리)은 빼기
    try { if (e.checkVisibility && !e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue; } catch (x) {}
    const rr = e.getBoundingClientRect();
    if (rr.right < -50 || rr.bottom < -50 || rr.left > innerWidth + 3000) continue;
    const q = h / w;
    if ((q > 1.33 && q < 1.5) || (q > 0.66 && q < 0.75)) cand.push(e);
  }
  let pages = cand.filter(e => !cand.some(o => o !== e && o.contains(e)));
  // 같은 자리에 겹쳐 그린 층(배경 무늬 · 글자 층 등)은 한 쪽으로 (자리째 찍으므로 둘 다 담김)
  const seen = [];
  pages = pages.filter(e => {
    const r = e.getBoundingClientRect();
    // 대부분(80% 이상) 겹치면 같은 쪽 (테두리 · 그림자 틀과 안쪽 서류 등)
    const dup = seen.some(s => {
      const ix = Math.max(0, Math.min(s.right, r.right) - Math.max(s.left, r.left));
      const iy = Math.max(0, Math.min(s.bottom, r.bottom) - Math.max(s.top, r.top));
      return ix * iy >= 0.8 * Math.min(s.width * s.height, r.width * r.height);
    });
    if (!dup) seen.push(r);
    return !dup;
  });
  // 화면 전체(body 바로 아래 큰 틀)만 하나 걸리면 서류 쪽이 아님
  if (pages.length === 1 && (pages[0] === document.body || pages[0].parentElement === document.documentElement)) return 0;
  pages.forEach((e, i) => e.setAttribute('data-wd-page', String(i)));
  return pages.length;
}
"""
# 서류 쪽을 감싼 틀들의 스크롤 · 잘림을 잠시 풀기 (RESTORE_JS 로 되돌림)
UNCLIP_JS = r"""
(i) => {
  const el = document.querySelector('[data-wd-page="' + i + '"]');
  window.__wdSaved = [];
  for (let e = el.parentElement; e && e !== document.documentElement; e = e.parentElement) {
    window.__wdSaved.push([e, e.getAttribute('style')]);
    e.style.setProperty('overflow', 'visible', 'important');
    e.style.setProperty('max-height', 'none', 'important');
    e.style.setProperty('max-width', 'none', 'important');
    const cs = getComputedStyle(e);
    if (e.scrollHeight > e.clientHeight + 2) e.style.setProperty('height', 'auto', 'important');
    if (e.scrollWidth > e.clientWidth + 2) e.style.setProperty('width', 'auto', 'important');
    if (cs.transform && cs.transform !== 'none' && e !== el) e.style.setProperty('transform', 'none', 'important');
  }
  window.__wdSaved.push([el, el.getAttribute('style')]);
  const t = getComputedStyle(el).transform;
  if (t && t !== 'none') el.style.setProperty('transform', 'none', 'important');   // 확대 · 축소 풀기
  el.scrollIntoView();
}
"""
RESTORE_JS = r"""
() => {
  for (const [e, s] of (window.__wdSaved || [])) {
    if (s === null) e.removeAttribute('style'); else e.setAttribute('style', s);
  }
  window.__wdSaved = [];
}
"""

LAUNCH_ARGS = ["--no-first-run", "--no-default-browser-check"]


class StepError(Exception):
    """이 단계를 할 수 없음 → 사람에게 묻는다."""


class WrongClient(StepError):
    """열린 서류가 다른 업체의 것 (같은 계정으로 다른 사람이 그 사이에 발급한 경우 등)."""


class _SkipJob(Exception):
    pass


class _StopAll(Exception):
    pass


@dataclass
class Job:
    id: int
    client_name: str
    doc_label: str
    steps: list[dict]
    values: dict[str, str]
    period_label: str = ""
    files: list[str] = field(default_factory=list)
    folder: str = ""             # 이 서류를 저장할 폴더 (비어 있으면 run 에 준 폴더)
    save_date: str = ""          # 파일 이름 끝의 저장날짜 (비어 있으면 오늘)
    site_name: str = ""          # 로그인 확인에 쓰는 사이트 이름·주소 (비어 있으면 확인 안 함)
    login_url: str = ""
    client_id: int = 0           # 같은 거래처·서류를 다시 추가하지 않도록 구분


SAVE_PDF_LIMIT = 75          # PDF 저장 한 번에 이 시간(초)이 넘으면 멈춘 것으로 보고 풀어 준다


class _Watchdog:
    """PDF 저장 중 브라우저 화면이 멈추면(인쇄 창·무한 로딩 등) 자동화 명령이 끝나지 않아 발급 전체가 멈췄다.
    다른 스레드에서 시간을 재다가 너무 오래 걸리면, 저장 중에 새로 열린 창(보고서·인쇄 화면)을 원격 조정
    주소로 닫아 멈춘 명령이 오류로 끝나게 한다 (→ 이 건은 '실패'로 남고 다음 건으로 넘어감)."""

    def __init__(self, engine: "Engine", limit: float):
        self.engine, self.limit = engine, limit
        self._done = threading.Event()
        self._base: set[str] = set()

    def _targets(self) -> list[dict]:
        url = self.engine._devtools_url() if self.engine._port else None
        if not url:
            return []
        try:
            with urllib.request.urlopen(url + "/json/list", timeout=3) as r:
                return [t for t in json.loads(r.read().decode("utf-8")) if t.get("type") == "page"]
        except Exception:  # noqa: BLE001
            return []

    def _close(self, t: dict) -> None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.engine._port}/json/close/{t['id']}", timeout=3) as r:
                r.read()
        except Exception:  # noqa: BLE001
            pass

    def _watch(self) -> None:
        if self._done.wait(self.limit):
            return
        self.engine._log(f"PDF 저장이 {int(self.limit)}초 넘게 끝나지 않아 저장 중에 열린 창을 닫습니다.")
        new = [t for t in self._targets() if t.get("id") not in self._base]
        for t in new:
            self._close(t)
        if self._done.wait(30):
            return
        pages = self._targets()                       # 그래도 멈춰 있으면 가장 최근 창을 닫는다 (창이 둘 이상일 때)
        if len(pages) > 1:
            self.engine._log("PDF 저장이 계속 멈춰 있어 가장 최근 창을 닫습니다.")
            self._close(pages[0])

    def __enter__(self):
        self._base = {t.get("id") for t in self._targets()}
        threading.Thread(target=self._watch, name="autofetch-watchdog", daemon=True).start()
        return self

    def __exit__(self, *_exc):
        self._done.set()
        return False


LOGIN_STATE_JS = r"""
() => {
  const t = (document.body && document.body.innerText) || '';
  return {out: t.includes('로그아웃'), inn: /로그인/.test(t)};
}
"""


class Engine:
    """작업자 스레드 하나로 브라우저를 다룬다. 공개 메서드는 모두 다른 스레드에서 불러도 된다."""

    def __init__(self, on_event: Callable[[str, dict], None], profile_dir: str | Path,
                 headless: bool = False, channels: tuple[str, ...] = ("msedge", "chrome"),
                 step_timeout_ms: int = 20000, settle_ms: int = 300, download_timeout_ms: int = 60000):
        self.on_event = on_event
        self.profile_dir = Path(profile_dir)
        self.headless = headless
        self.channels = channels
        self.step_timeout_ms = step_timeout_ms
        self.settle_ms = settle_ms
        self.download_timeout_ms = download_timeout_ms
        self.driver_base: Optional[Path] = None   # 내려받은 드라이버를 둘 곳 (없으면 프로필 폴더 옆)
        self._q: "queue.Queue[tuple]" = queue.Queue()
        self._answers: "queue.Queue[str]" = queue.Queue()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pw = None
        self._ctx = None
        self._browser = None          # 평범하게 띄운 브라우저에 연결한 경우
        self._proc: Optional[subprocess.Popen] = None
        self._port = 0
        self._detaching = False
        self._browser_name = ""
        self._downloads: list = []
        self._pdf_responses: list = []      # 사이트가 보내 준 PDF (보고서 화면이 PDF로 뜨는 경우)
        self._print_frame = None
        self._print_page = None
        self._print_at = 0.0
        self._recording = False
        self._rec: list[dict] = []
        self._rec_values: dict[str, str] = {}
        self._rec_kind = "none"
        self.busy = False
        self._run_lock = threading.Lock()
        self._run_queue: Optional[list[Job]] = None    # 실행 중인 작업 목록 (실행 중에 뒤에 더 붙일 수 있음)

    # ================= 공개 (어느 스레드에서나) =================
    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="autofetch", daemon=True)
            self._thread.start()

    def open(self, urls: list[str]) -> None:
        self._send("open", list(urls))

    def run(self, jobs: list[Job], folder: str | Path) -> None:
        self._stop.clear()
        _drain(self._answers)
        self._send("run", jobs, Path(folder))

    def add_jobs(self, jobs: list[Job]) -> bool:
        """실행 중이면 지금 작업들 뒤에 이어 붙인다 (지금 발급하던 건을 끝낸 뒤 차례로). 실행 중이 아니면 False."""
        with self._run_lock:
            if self._run_queue is None or self._stop.is_set():
                return False
            self._run_queue.extend(jobs)
            return True

    def answer(self, decision: str) -> None:
        """도움 요청에 대한 답: retry · next · skip · stop"""
        self._answers.put(decision)

    def stop(self) -> None:
        self._stop.set()
        self._answers.put("stop")

    def record_start(self, url: str, values: dict[str, str], period_kind: str = "none") -> None:
        self._send("rec_start", url, dict(values), period_kind)

    def record_add(self, step: dict) -> None:
        """기록 중에 화면에서 넣는 단계 (PDF 저장 지점·직접 처리 등)."""
        self._send("rec_add", dict(step))

    def record_undo(self) -> None:
        self._send("rec_undo")

    def record_stop(self, keep: bool = True) -> None:
        self._send("rec_stop", keep)

    def shutdown(self, wait: float = 5.0) -> None:
        self._stop.set()
        self._answers.put("stop")
        self._send("quit")
        if self._thread is not None:
            self._thread.join(wait)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ================= 작업자 스레드 =================
    def _send(self, *cmd) -> None:
        self.start()
        self._q.put(cmd)

    def _emit(self, kind: str, **data) -> None:
        try:
            self.on_event(kind, data)
        except Exception:  # noqa: BLE001 - 화면 쪽 오류로 작업자가 멈추지 않게
            pass

    def _log(self, text: str) -> None:
        self._emit("log", text=text)

    def _state(self) -> None:
        self._emit("state", browser=self._ctx is not None or self._proc_alive(), busy=self.busy,
                   recording=self._recording)

    def _proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _loop(self) -> None:
        while True:
            try:
                cmd = self._q.get(timeout=0.05)
            except queue.Empty:
                self._pump(50)
                continue
            name, args = cmd[0], cmd[1:]
            if name == "quit":
                break
            try:
                getattr(self, "_cmd_" + name)(*args)
            except Exception as e:  # noqa: BLE001
                self.busy = False
                self._emit("error", text=_friendly(e), detail=traceback.format_exc())
                self._state()
        self._close_all()

    def _pump(self, ms: int) -> None:
        """브라우저 쪽 알림(기록·다운로드·창 닫힘)을 받으면서 잠깐 기다린다."""
        page = self._any_page()
        if page is None:
            if self._ctx is not None:                 # 창이 모두 닫혔으면 브라우저가 끝났는지 확인
                try:
                    self._ctx.cookies()
                except Exception:  # noqa: BLE001
                    self._ctx = None
                    self._on_ctx_closed()
            time.sleep(ms / 1000)
            return
        try:
            page.wait_for_timeout(ms)
        except Exception:  # noqa: BLE001 - 창이 닫히는 중
            time.sleep(ms / 1000)

    # ---------------- 브라우저 ----------------
    def _ensure_browser(self) -> None:
        """작업(실행 · 기록)을 위해 브라우저에 연결."""
        if self._ctx is not None:
            try:
                if not self._any_page():
                    self._ctx.new_page()
                return
            except Exception:  # noqa: BLE001 - 사용자가 창을 모두 닫아 브라우저가 끝남 → 새로 띄움
                self._drop_browser()
        self._start_pw()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        if self.headless:
            self._launch_playwright()              # 점검(테스트)용
        else:
            self._connect_plain()
        self._setup_ctx()
        self._state()

    def _start_pw(self) -> None:
        if self._pw is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as e:
                raise RuntimeError("브라우저 자동화 구성요소(playwright)가 없습니다. 새 버전으로 업데이트해 주세요.") from e
            from .driver import ensure_driver          # 실행 파일에 넣지 않은 드라이버는 처음 한 번 내려받음
            ensure_driver(self.driver_base or self.profile_dir.parent, self._log)
            self._pw = sync_playwright().start()

    def _setup_ctx(self) -> None:
        ctx = self._ctx
        ctx.expose_binding("__wdRecord", self._on_record)
        ctx.add_init_script(RECORDER_JS)
        ctx.on("page", self._watch_page)
        ctx.on("close", lambda *_: self._on_ctx_closed())
        for p in ctx.pages:
            self._watch_page(p)
            for f in p.frames:
                try:
                    f.evaluate(RECORDER_JS)
                except Exception:  # noqa: BLE001
                    pass

    # ---- 평소 Edge: 띄우기 / 연결 / 연결 끊기 ----
    # 로그인(공동인증서 선택 창 등)은 OFFICE가 연결하지 않은 평범한 상태에서 하도록, 작업할 때만 연결하고
    # 끝나면 연결을 끊는다 (브라우저 창은 그대로). 연결된 동안에는 사이트의 확인 창 등을 프로그램이 처리하므로
    # 사람이 쓰는 로그인 창이 제대로 뜨지 않을 수 있다.
    def _devtools_url(self) -> Optional[str]:
        """이 프로필로 이미 떠 있는 브라우저의 원격 조정 주소 (없으면 None)."""
        ports = []
        if self._port:
            ports.append(self._port)
        try:
            first = (self.profile_dir / "DevToolsActivePort").read_text(encoding="utf-8").split()[0]
            ports.append(int(first))
        except (OSError, ValueError, IndexError):
            pass
        for port in ports:
            url = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(url + "/json/version", timeout=1) as r:
                    r.read()
                self._port = port
                return url
            except Exception:  # noqa: BLE001
                continue
        return None

    def _spawn_plain(self, urls: list[str]) -> str:
        """평소와 같은 Edge(없으면 Chrome)를 자동 발급 전용 프로필로 띄운다. 원격 조정 주소를 돌려준다.

        Playwright가 직접 띄우면 '자동화 모드'(확장 프로그램 끄기 · 자동화 표시 등)로 열려, 홈택스 로그인에 필요한
        보안 프로그램 · 확장이 동작하지 않아 로그인이 안 되는 경우가 있다. 그래서 브라우저는 평범하게 띄운다.

        같은 전용 프로필의 Edge가 이미 떠 있으면(창을 닫아도 뒤에서 계속 도는 경우, OFFICE가 비정상 종료된 경우 등)
        새로 띄운 Edge는 그쪽에 넘기고 바로 끝나 버린다. 그 Edge에 연결할 수 있으면 연결하고, 없으면 그 Edge를 닫고
        다시 띄운다 (자동 발급 전용 창만 닫음, 평소 쓰는 Edge는 그대로).
        """
        exe, name = find_browser(self.channels)
        if not exe:
            raise RuntimeError("이 컴퓨터에서 Microsoft Edge 또는 Chrome을 찾지 못했습니다.")
        for attempt in range(2):
            url = self._try_spawn(exe, name, urls)
            if url:
                return url
            # 바로 끝남 → 이미 떠 있는 전용 Edge 쪽으로 넘어간 것
            time.sleep(1.5)
            found = self._devtools_url()
            if found:
                return found
            if attempt == 0:
                self._log("이미 떠 있는 '자동 발급' 창을 닫고 다시 엽니다…")
                self._kill_profile_browsers()
                time.sleep(1.5)
        raise RuntimeError(f"{name}을(를) 열지 못했습니다. 작업 관리자에서 Microsoft Edge를 모두 끝낸 뒤 다시 시도해 주세요.")

    def _try_spawn(self, exe: str, name: str, urls: list[str]) -> Optional[str]:
        port = _free_port()
        args = [exe, f"--remote-debugging-port={port}", f"--user-data-dir={self.profile_dir}",
                "--no-first-run", "--no-default-browser-check", "--start-maximized", "--hide-crash-restore-bubble",
                "--disable-background-mode"]       # 창을 닫으면 뒤에 남지 않게
        if not sys.platform.startswith("win") and hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")            # 리눅스 관리자 계정 점검용 (Windows에서는 쓰지 않음)
        args += list(urls) or ["about:blank"]       # 처음 열 주소를 바로 넘겨 빈 창이 따로 생기지 않게
        flags = 0x08000000 if sys.platform.startswith("win") else 0     # CREATE_NO_WINDOW (검은 창 안 뜨게)
        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=flags)
        self._port = port
        self._browser_name = name
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 30
        last: Optional[Exception] = None
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                return None
            try:
                with urllib.request.urlopen(url + "/json/version", timeout=1) as r:
                    r.read()
                return url
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(0.3)
        raise RuntimeError(f"{name}에 연결하지 못했습니다. ({last})")

    def _kill_profile_browsers(self) -> None:
        """자동 발급 전용 프로필로 떠 있는 Edge/Chrome만 끝낸다 (명령줄에 그 프로필 폴더가 있는 것)."""
        mark = str(self.profile_dir)
        try:
            if sys.platform.startswith("win"):
                q = mark.replace("'", "''")
                ps = ("Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'msedge.exe' -or "
                      "$_.Name -eq 'chrome.exe') -and $_.CommandLine -like '*" + q + "*' } | "
                      "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
                subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
                               creationflags=0x08000000)
            else:
                subprocess.run(["pkill", "-f", mark], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10)
        except Exception:  # noqa: BLE001
            pass
        try:                                         # 끝난 Edge가 남긴 주소 파일 정리
            (self.profile_dir / "DevToolsActivePort").unlink()
        except OSError:
            pass

    def _connect_plain(self) -> None:
        url = self._devtools_url() or self._spawn_plain([])
        self._browser = self._pw.chromium.connect_over_cdp(url)
        self._browser.on("disconnected", lambda *_: self._on_ctx_closed())
        self._ctx = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()
        self._closed_noted = False
        self._browser_name = self._browser_name or find_browser(self.channels)[1]
        # 처음 뜰 때 생긴 빈 창이 여러 개면 하나만 남김
        pages = [p for p in self._ctx.pages if not p.is_closed()]
        blanks = [p for p in pages if p.url in ("about:blank", "")]
        extra = blanks if len(blanks) < len(pages) else blanks[1:]
        for p in extra:
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass

    def _disconnect(self) -> None:
        """작업이 끝나면 연결만 끊는다 (창은 그대로, 사람이 평소처럼 쓸 수 있게)."""
        if self.headless or self._browser is None:
            return
        self._detaching = True
        try:
            self._browser.close()                  # 원격 연결로 붙은 브라우저는 창을 닫지 않고 연결만 끊음
        except Exception:  # noqa: BLE001
            pass
        self._browser = None
        self._ctx = None
        self._detaching = False
        self._state()

    def _browser_alive(self) -> bool:
        return self._ctx is not None or (not self.headless and self._devtools_url() is not None)

    def _launch_playwright(self) -> None:
        last: Optional[Exception] = None
        for ch in self.channels:
            for sandbox in (True, False):
                try:
                    kw = dict(channel=ch, headless=self.headless, accept_downloads=True, args=list(LAUNCH_ARGS),
                              chromium_sandbox=sandbox,
                              ignore_default_args=["--enable-automation"] + (["--no-sandbox"] if sandbox else []))
                    self._ctx = self._pw.chromium.launch_persistent_context(str(self.profile_dir), **kw)
                    self._closed_noted = False
                    self._browser_name = "Edge" if ch == "msedge" else "Chrome"
                    return
                except Exception as e:  # noqa: BLE001
                    last = e
        raise RuntimeError("Microsoft Edge 또는 Chrome을 실행하지 못했습니다. 이미 열려 있는 '자동 발급' 창이 있으면 "
                           f"닫고 다시 시도해 주세요.\n({last})")

    def _drop_browser(self) -> None:
        """연결이 끊긴 브라우저 정리 (Playwright 자체는 유지)."""
        for obj in (self._browser, self._ctx):
            try:
                if obj is not None:
                    obj.close()
            except Exception:  # noqa: BLE001
                pass
        self._ctx = None
        self._browser = None
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:  # noqa: BLE001
                pass
        self._proc = None

    def _watch_page(self, page) -> None:
        page.on("dialog", _accept_dialog)
        page.on("download", self._on_download)
        page.on("response", self._on_response)

    def _on_response(self, response) -> None:
        try:
            ct = (response.headers.get("content-type") or "").lower()
        except Exception:  # noqa: BLE001
            return
        if "application/pdf" in ct:
            self._pdf_responses.append(response)

    def _on_ctx_closed(self) -> None:
        if self._detaching:
            return
        if self._recording:
            self._log("기록 중에 브라우저 연결이 끊겼습니다. 지금까지 기록한 단계는 [기록 저장]으로 저장할 수 있습니다.")
        if self._ctx is None and not self._recording and getattr(self, "_closed_noted", False):
            return
        self._closed_noted = True
        self._ctx = None
        self._recording = False
        self._log("브라우저 창이 닫혔습니다.")
        self._state()

    def _any_page(self):
        if self._ctx is None:
            return None
        try:
            for p in self._ctx.pages:
                if not p.is_closed():
                    return p
        except Exception:  # noqa: BLE001
            return None
        return None

    def _main_page(self):
        p = self._any_page()
        if p is None:
            self._ensure_browser()
            p = self._any_page() or self._ctx.new_page()
        return p

    def _pages_newest_first(self) -> list:
        try:
            return [p for p in reversed(self._ctx.pages) if not p.is_closed()]
        except Exception:  # noqa: BLE001
            return []

    def _close_popups(self) -> None:
        main = self._any_page()
        for p in self._pages_newest_first():
            if p is not main:
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass

    def _close_all(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
            elif self._ctx is not None:
                self._ctx.close()
        except Exception:  # noqa: BLE001
            pass
        self._ctx = None
        self._browser = None
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(5)
            except Exception:  # noqa: BLE001
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        self._proc = None
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self._pw = None

    # ---------------- 명령: 열기 ----------------
    def _cmd_open(self, urls: list[str]) -> None:
        if not self.headless and self._ctx is None:
            self._start_pw()
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            if self._devtools_url() is None:
                # 아직 안 떠 있으면 사이트 주소로 바로 띄우고, 연결은 하지 않는다 (로그인 · 인증서 창이 평소처럼 뜨게)
                self._spawn_plain(urls)
                self._log(f"브라우저를 열었습니다 ({self._browser_name}). 열린 창에서 직접 로그인해 주세요. "
                          "로그인 상태는 다음에도 유지됩니다.")
                self._state()
                return
            self._ensure_browser()
            try:
                self._open_urls(urls)
            finally:
                self._disconnect()
            return
        self._ensure_browser()
        self._open_urls(urls)

    def _open_urls(self, urls: list[str]) -> None:
        main = self._main_page()
        for i, url in enumerate(urls):
            page = main if i == 0 else self._ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception as e:  # noqa: BLE001
                self._log(f"{url} 을(를) 여는 중 문제: {_friendly(e)}")
        try:
            main.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        self._log("로그인이 필요하면 열린 창에서 직접 로그인해 주세요. 로그인 상태는 다음에도 유지됩니다.")

    # ---------------- 명령: 실행 ----------------
    def _cmd_run(self, jobs: list[Job], folder: Path) -> None:
        # 브라우저 준비 중에 '작업 안 함' 상태를 보내면 화면이 발급이 끝난 것으로 보고 소요 시간 표시를 멈췄음
        self.busy = True
        self._state()
        try:
            self._ensure_browser()
        except Exception:
            self.busy = False
            raise
        folder.mkdir(parents=True, exist_ok=True)
        stopped = False
        checked_sites: set[str] = set()
        with self._run_lock:
            self._run_queue = list(jobs)
        idx = 0
        while True:
            with self._run_lock:
                if idx >= len(self._run_queue) or self._stop.is_set():
                    break
                job = self._run_queue[idx]
            idx += 1
            if self._stop.is_set():
                stopped = True
                break
            if job.login_url and job.login_url not in checked_sites:
                checked_sites.add(job.login_url)
                if not self._ensure_login(job):
                    self._emit("item", id=job.id, status="중지됨", detail="", files=[])
                    stopped = True
                    break
            job.files = []
            self._emit("item", id=job.id, status="진행 중", detail="", files=[])
            try:
                self._run_job(job, folder)
                if job.files:
                    self._emit("item", id=job.id, status="완료", detail="", files=list(job.files))
                else:
                    self._emit("item", id=job.id, status="완료", detail="저장한 파일 없음", files=[])
            except _SkipJob:
                self._emit("item", id=job.id, status="건너뜀", detail="", files=list(job.files))
            except _StopAll:
                self._emit("item", id=job.id, status="중지됨", detail="", files=list(job.files))
                stopped = True
                break
            except recipes.MissingValue as e:
                self._emit("item", id=job.id, status="실패", detail=f"거래처에 {e.name} 값이 없습니다", files=[])
            except Exception as e:  # noqa: BLE001
                self._emit("item", id=job.id, status="실패", detail=_friendly(e), files=list(job.files))
                if self._ctx is None:
                    stopped = True
                    break
            finally:
                if self._ctx is not None:
                    self._close_popups()
        with self._run_lock:
            self._run_queue = None
        self.busy = False
        self._disconnect()                          # 끝나면 연결만 끊음 (창은 그대로)
        self._emit("done", stopped=stopped or self._stop.is_set())
        self._state()

    def _run_job(self, job: Job, folder: Path) -> None:
        self._pdf_responses.clear()
        self._print_frame = None
        overrides: dict[int, str] = {}      # 목록 줄 단추의 위치를 다음 줄로 바꿔 다시 시도할 때
        row_ctx: Optional[tuple[int, str, int]] = None    # (단계 번호, 위치, 줄 번호) — 마지막으로 누른 목록 줄
        tries = 0
        i = 0
        while i < len(job.steps):
            if self._stop.is_set():
                raise _StopAll()
            # 화면에 '지금 하는 일' 표시 (변수 그대로 보여 주민번호 등은 화면에 나오지 않음)
            self._emit("step", id=job.id, index=i, total=len(job.steps), text=recipes.describe(job.steps[i]))
            step = recipes.resolve_step(job.steps[i], job.values)   # 값이 없으면 MissingValue (이 건 실패)
            if i in overrides:
                step["sel"] = overrides[i]
            try:
                if step.get("do") == "pause":
                    raise StepError(step.get("text") or "브라우저에서 직접 처리한 뒤 [계속]을 눌러 주세요.")
                self._do(step, job, folder)
                sel = step.get("sel") or ""
                m = list(ROW_INDEX_RE.finditer(sel)) if step.get("do") == "click" and sel.startswith("#") else []
                if m:
                    row_ctx = (i, sel, int(m[-1].group(2)))
                i += 1
            except WrongClient as e:
                # 발급 내역 목록의 그 줄이 다른 업체 서류였음 → 목록의 다음 줄로 다시 (최대 15줄)
                if row_ctx is not None and tries < 15:
                    ri, rsel, rn = row_ctx
                    last = list(ROW_INDEX_RE.finditer(rsel))[-1]
                    nsel = rsel[:last.start(2)] + str(rn + 1) + rsel[last.end(2):]
                    self._close_popups()
                    if self._exists(nsel):
                        tries += 1
                        overrides[ri] = nsel
                        self._log(f"{e} → 발급 내역 목록의 {rn + 2}번째 줄로 다시 시도합니다.")
                        i = ri
                        continue
                d = self._ask(job, i, f"{e} 목록에서 {job.client_name}의 서류를 찾지 못했습니다.")
                if d == "retry":
                    tries = 0
                    overrides.clear()
                    continue
                if d == "next":
                    i += 1
                    continue
                if d == "skip":
                    raise _SkipJob() from e
                raise _StopAll() from e
            except StepError as e:
                if self._ctx is None:
                    raise RuntimeError("브라우저 창이 닫혔습니다.") from e
                d = self._ask(job, i, str(e), pause=step.get("do") == "pause")
                if d == "retry":
                    continue
                if d == "next":
                    i += 1
                    continue
                if d == "skip":
                    raise _SkipJob() from e
                raise _StopAll() from e

    # ---------------- 로그인 확인 ----------------
    def _login_state(self) -> str:
        """'in'(로그인됨) · 'out'(로그인 필요) · '?'(알 수 없음). 열린 모든 창·프레임의 보이는 글자로 판단."""
        seen_login = False
        for page in self._pages_newest_first():
            for frame in _frames(page):
                try:
                    r = frame.evaluate(LOGIN_STATE_JS)
                except Exception:  # noqa: BLE001
                    continue
                if r.get("out"):
                    return "in"
                seen_login = seen_login or bool(r.get("inn"))
        return "out" if seen_login else "?"

    def _ensure_login(self, job: Job) -> bool:
        """그 사이트에 로그인되어 있는지 보고, 안 되어 있으면 로그인할 때까지 기다린다. False = 중지."""
        main = self._main_page()
        try:
            main.goto(job.login_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:  # noqa: BLE001
            self._log(f"{job.site_name} 을(를) 여는 중 문제: {_friendly(e)}")
        self._pump(max(self.settle_ms, 1000))          # 첫 화면(머리글)이 그려질 때까지
        if self._login_state() != "out":
            return True
        _drain(self._answers)
        name = job.site_name or "사이트"
        try:
            main.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        if not self.headless:
            return self._wait_manual_login(job, name)
        self._emit("login", site=name)
        self._log(f"{name} 로그인을 기다리는 중…")
        while True:
            if self._stop.is_set() or self._ctx is None:
                return False
            try:
                d = self._answers.get_nowait()
            except queue.Empty:
                d = ""
            if d == "stop":
                return False
            if d in ("next", "skip", "retry"):
                break
            self._pump(1500)
            if self._login_state() == "in":
                self._log(f"{name} 로그인을 확인했습니다. 시작합니다.")
                break
        self._emit("login_ok", site=name)
        return True

    def _wait_manual_login(self, job: Job, name: str) -> bool:
        """연결을 끊고(인증서 선택 창이 평소처럼 뜨게) 사람이 로그인한 뒤 [로그인 완료]를 누르면 다시 연결해 확인."""
        again = False
        while True:
            self._emit("login", site=name, manual=True, again=again)
            self._log(f"{name} 로그인을 기다리는 중… 로그인한 뒤 [로그인 완료]를 눌러 주세요.")
            self._disconnect()
            while True:
                if self._stop.is_set():
                    return False
                try:
                    d = self._answers.get(timeout=0.3)
                except queue.Empty:
                    continue
                if d == "stop":
                    return False
                if d in ("retry", "next", "skip"):
                    break
            self._ensure_browser()
            if d in ("next", "skip"):
                break                               # 확인 없이 진행
            main = self._main_page()
            if self._login_state() == "out":
                try:                                # 로그인 뒤 다른 화면이면 첫 화면에서 다시 확인
                    main.goto(job.login_url, wait_until="domcontentloaded", timeout=60000)
                    self._pump(1000)
                except Exception:  # noqa: BLE001
                    pass
            if self._login_state() != "out":
                self._log(f"{name} 로그인을 확인했습니다. 시작합니다.")
                break
            again = True
        self._emit("login_ok", site=name)
        return True

    def _ask(self, job: Job, index: int, text: str, pause: bool = False) -> str:
        _drain(self._answers)
        self._emit("help", id=job.id, step=index, text=text, pause=pause,
                   step_text=recipes.describe(job.steps[index]))
        while True:
            if self._stop.is_set():
                return "stop"
            try:
                d = self._answers.get_nowait()
            except queue.Empty:
                self._pump(100)
                if self._ctx is None:
                    return "stop"
                continue
            if d in ("retry", "next", "skip", "stop"):
                return d

    # ---------------- 단계 하나 ----------------
    def _do(self, step: dict, job: Job, folder: Path) -> None:
        do = step.get("do")
        try:
            if do == "goto":
                self._main_page().goto(step["url"], wait_until="domcontentloaded", timeout=60000)
            elif do == "click":
                if (step.get("text") or "").strip() in OK_TEXTS and not step.get("download"):
                    # '확인' · '닫기' 알림은 이미 자동으로 닫혔을 수 있으므로, 잠깐 찾아보고 없으면 넘어감
                    try:
                        el, visible = self._find(step, timeout_ms=4000, auto_ok=False)
                    except StepError:
                        self._log(f"'{step.get('text')}' 단추가 없어 넘어갑니다 (이미 닫힌 알림).")
                        return
                    self._click(el, visible)
                    self._settle("click")
                    return
                found = self._find_client_row(step, job)   # 목록의 n번째 줄이면 이 거래처 줄로 바꿔 찾음
                el, visible = found if found else self._find(step)
                if step.get("download"):
                    n = len(self._downloads)
                    self._click(el, visible)
                    self._save_download(n, job, folder, step.get("name", ""))
                else:
                    self._click(el, visible)
            elif do == "fill":
                el, _v = self._find(step)
                el.fill(step.get("value", ""), timeout=10000)
                try:
                    el.dispatch_event("change")
                except Exception:  # noqa: BLE001
                    pass
            elif do == "select":
                el, _v = self._find(step)
                try:
                    el.select_option(value=step.get("value", ""), timeout=10000)
                except Exception:  # noqa: BLE001
                    el.select_option(label=step.get("text", ""), timeout=10000)
            elif do == "press":
                el, _v = self._find(step)
                el.press(step.get("key", "Enter"), timeout=10000)
            elif do == "wait":
                self._pump(int(step.get("ms", 1000)))
                return
            elif do == "save_pdf":
                with _Watchdog(self, SAVE_PDF_LIMIT):     # 저장이 멈춰 버리면 끝나지 않던 문제 → 일정 시간 뒤 풀어 줌
                    self._save_pdf(job, folder, step.get("name", ""))
                return
            elif do == "close_popups":
                self._close_popups()
                return
            else:
                return
        except StepError:
            raise
        except recipes.MissingValue:
            raise
        except Exception as e:  # noqa: BLE001 - 시간 초과 등 → 사람에게 묻기
            if self._ctx is None:
                raise RuntimeError("브라우저 창이 닫혔습니다.") from e
            raise StepError(f"'{recipes.describe(step)}' 단계를 하지 못했습니다: {_friendly(e)}") from e
        self._settle(do)

    def _settle(self, do: str = "") -> None:
        """단계 뒤 잠깐 기다리기. 다음 단계는 대상이 나타날 때까지 알아서 기다리므로 짧게만.
        입력 · 선택은 화면이 바뀌지 않으므로 아주 짧게."""
        if do in ("fill", "select"):
            self._pump(80)
            return
        for p in self._pages_newest_first()[:1]:
            try:
                p.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:  # noqa: BLE001
                pass
        self._pump(self.settle_ms)

    def _find(self, step: dict, timeout_ms: Optional[int] = None, auto_ok: bool = True):
        """모든 창·프레임에서 (최근 창부터) 찾는다. (요소, 보이는지)

        찾는 동안 '정상적으로 접수되었습니다 [확인]' 같은 알림 창이 가리고 있으면 [확인]을 눌러 닫는다
        (확인 · 취소를 묻는 창은 건드리지 않음)."""
        sel, text = step.get("sel") or "", step.get("text") or ""
        if not sel and not text:
            raise StepError("이 단계에는 찾을 대상(위치·글자)이 기록되지 않았습니다. 직접 처리해 주세요.")
        start = time.monotonic()
        deadline = start + (timeout_ms or self.step_timeout_ms) / 1000
        next_ok = start + 1.2
        hidden = None
        covered = None
        while True:
            for page in self._pages_newest_first():
                for frame in _frames(page):
                    for loc in _candidates(frame, sel, text):
                        try:
                            n = loc.count()
                        except Exception:  # noqa: BLE001
                            continue
                        # 같은 글자(예: '확인')가 여러 개면, 맨 위에 떠 있는 팝업 것이 보통 뒤쪽에 있으므로 뒤에서부터,
                        # 그리고 실제로 눌리는 자리(다른 창에 가려지지 않은 것)를 고른다
                        visible = []
                        for k in reversed(range(min(n, 12))):
                            e = loc.nth(k)
                            try:
                                if e.is_visible():
                                    visible.append(e)
                                    if _on_top(e):
                                        return e, True
                                    continue
                            except Exception:  # noqa: BLE001
                                continue
                            if hidden is None:
                                hidden = e
                        if visible and covered is None:
                            covered = visible[0]       # 보이지만 다른 창(알림 등)에 가려짐 → 잠시 더 기다려 봄
            if time.monotonic() > deadline:
                break
            if covered is not None and time.monotonic() > start + 3:
                return covered, True                  # 가림이 안 풀리면 그대로 눌러 봄
            if auto_ok and time.monotonic() > next_ok:
                next_ok = time.monotonic() + 1.0
                if self._dismiss_alerts():
                    continue
            self._pump(100)
            if self._ctx is None:
                raise RuntimeError("브라우저 창이 닫혔습니다.")
        if covered is not None:
            return covered, True
        if hidden is not None:
            return hidden, False
        raise StepError(f"화면에서 '{text or sel}'을(를) 찾지 못했습니다.")

    def _exists(self, sel: str) -> bool:
        for page in self._pages_newest_first():
            for frame in _frames(page):
                try:
                    if frame.locator(sel).count():
                        return True
                except Exception:  # noqa: BLE001
                    continue
        return False

    def _verify_client(self, page, job: Job) -> None:
        """저장하려는 서류 화면에 이 거래처 정보(사업자번호 · 주민번호 · 상호)가 있는지 확인.
        다른 사업자번호만 보이면 WrongClient. 서류 글자를 읽을 수 없으면 그냥 통과."""
        keys = _client_keys(job.values)
        if not keys:
            return
        texts = []
        for frame in _frames(page):
            try:
                texts.append(frame.evaluate("() => (document.body && document.body.innerText) || ''") or "")
            except Exception:  # noqa: BLE001
                continue
        text = "\n".join(texts)
        if not text.strip() or _row_has_client(text, keys):
            return
        others = [b for b in BIZ_LIKE_RE.findall(text) if "*" not in b]
        if others:
            raise WrongClient(f"열린 서류가 다른 업체({others[0]})의 것입니다.")

    def _find_client_row(self, step: dict, job: Job):
        """발급 내역 목록처럼 줄 번호가 들어간 단추(예: …_gen_cvaInf_0_btn_출력)를 누를 때, 기록할 때의 줄 번호를
        그대로 누르지 않고 '이 거래처'(사업자번호 · 주민번호 · 상호)가 적힌 줄을 찾아 그 줄의 단추를 누른다.
        같은 세무대리인 계정으로 다른 사람이 그 사이에 발급해 목록 맨 위에 다른 업체 내역이 생겨도 잘못 저장하지 않게.

        목록 줄에 업체를 알아볼 정보가 전혀 없으면 None (기록한 그대로 누름)."""
        sel = step.get("sel") or ""
        m = list(ROW_INDEX_RE.finditer(sel))
        if not m or not sel.startswith("#"):
            return None
        last = m[-1]
        keys = _client_keys(job.values)
        if not keys:
            return None
        deadline = time.monotonic() + min(self.step_timeout_ms / 1000, 12)
        while True:
            rows = []                              # (줄 번호, 요소, 줄 글자)
            for page in self._pages_newest_first():
                for frame in _frames(page):
                    misses = 0
                    for n in range(0, 60):
                        cand = sel[:last.start(2)] + str(n) + sel[last.end(2):]
                        try:
                            loc = frame.locator(cand)
                            if loc.count() == 0:
                                misses += 1
                                if misses >= 3:
                                    break
                                continue
                            misses = 0
                            el = loc.first
                            text = el.evaluate(ROW_TEXT_JS, n)
                        except Exception:  # noqa: BLE001
                            continue
                        rows.append((n, el, text or ""))
                    if rows:
                        break
                if rows:
                    break
            if rows:
                for n, el, text in rows:
                    if _row_has_client(text, keys):
                        if n != int(last.group(2)):
                            self._log(f"발급 내역 목록에서 {job.client_name} 줄({n + 1}번째)을 골랐습니다.")
                        try:
                            return el, el.is_visible()
                        except Exception:  # noqa: BLE001
                            return el, True
                if not any(BIZ_LIKE_RE.search(t) for _n, _e, t in rows):
                    return None                    # 줄에 업체 정보가 없으면 예전처럼
            if time.monotonic() > deadline:
                break
            self._pump(500)
        raise StepError(f"목록에서 {job.client_name}의 내역을 찾지 못했습니다. 다른 업체 내역만 보입니다. "
                        "목록이 새로 고쳐지지 않았다면 브라우저에서 조회한 뒤 [다시 시도]를 눌러 주세요.")

    def _dismiss_alerts(self) -> bool:
        """화면을 가리는 알림 창(단추가 [확인] 하나뿐)의 [확인]을 누른다. 눌렀으면 True."""
        for page in self._pages_newest_first():
            for frame in _frames(page):
                try:
                    msg = frame.evaluate(ALERT_OK_JS)
                except Exception:  # noqa: BLE001
                    continue
                if not msg:
                    continue
                try:
                    frame.locator('[data-wd-ok="1"]').first.click(timeout=5000)
                    self._log(f"알림 창을 닫았습니다: {msg}")
                    self._pump(max(self.settle_ms, 300))
                    return True
                except Exception:  # noqa: BLE001
                    try:
                        frame.evaluate("() => document.querySelectorAll('[data-wd-ok]')"
                                       ".forEach(e => e.removeAttribute('data-wd-ok'))")
                    except Exception:  # noqa: BLE001
                        pass
        return False

    def _click(self, el, visible: bool) -> None:
        if not visible:
            el.dispatch_event("click")
            return
        try:
            el.click(timeout=10000)
        except Exception:  # noqa: BLE001 - 다른 요소가 가리는 경우 등
            el.click(timeout=10000, force=True)

    @staticmethod
    def _target_dir(job: Job, folder: Path) -> Path:
        d = Path(job.folder) if job.folder else folder
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _stem(job: Job, part: str) -> str:
        return files.file_stem(job.client_name, job.doc_label, job.period_label, part,
                               job.save_date or date.today().isoformat())

    def _save_download(self, n: int, job: Job, folder: Path, part: str) -> None:
        deadline = time.monotonic() + self.download_timeout_ms / 1000
        while len(self._downloads) <= n:
            if time.monotonic() > deadline:
                raise StepError("파일 받기가 시작되지 않았습니다.")
            self._pump(200)
        d = self._downloads[n]
        ext = Path(d.suggested_filename or "").suffix or ".pdf"
        target = files.unique_path(self._target_dir(job, folder), self._stem(job, part), ext)
        d.save_as(str(target))
        job.files.append(str(target))
        self._log(f"저장: {target.name}")

    def _save_pdf(self, job: Job, folder: Path, part: str) -> None:
        """서류 저장. 좋은 것부터:
        1) 사이트가 보고서를 PDF 파일로 보내 줬으면 그 파일 그대로
        2) 사이트의 [인쇄]가 인쇄하려던 화면(보고서 프레임)만 따로 열어 PDF로
        3) 가장 최근 창을 인쇄 모양(인쇄용 꾸밈 적용)으로 PDF
        """
        stem = self._stem(job, part)
        folder = self._target_dir(job, folder)
        self._pump(max(self.settle_ms, 700))           # 보고서가 다 그려지고 PDF가 다 받아질 때까지
        cands = self._pages_newest_first()
        if cands:                                      # 다른 업체 서류면 저장하지 않음
            self._verify_client(self._print_page if self._print_page in cands else cands[0], job)
        data = self._take_site_pdf()
        if data is None:
            data = self._print_frame_pdf()
        if data is not None:
            target = files.unique_path(folder, stem, ".pdf")
            target.write_bytes(data)
            job.files.append(str(target))
            self._log(f"저장: {target.name}")
            return
        pages = self._pages_newest_first()
        if not pages:
            raise StepError("저장할 창이 없습니다.")
        page = pages[0]
        pp, self._print_page = self._print_page, None
        if pp is not None and pp in pages:
            page = pp                            # 사이트가 인쇄하려던 창
        try:
            page.wait_for_load_state("load", timeout=20000)
        except Exception:  # noqa: BLE001
            pass
        data = self._report_pages_pdf(page)          # 보고서 보기 화면이면 서류 쪽만
        if data is not None:
            target = files.unique_path(folder, stem, ".pdf")
            target.write_bytes(data)
            job.files.append(str(target))
            self._log(f"저장: {target.name}")
            return
        try:
            cdp = page.context.new_cdp_session(page)
            res = cdp.send("Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True})
            try:
                cdp.detach()
            except Exception:  # noqa: BLE001
                pass
            data = base64.b64decode(res["data"])
            target = files.unique_path(folder, stem, ".pdf")
            target.write_bytes(data)
        except Exception as e:  # noqa: BLE001 - PDF 저장이 안 되는 화면이면 그림으로
            self._log(f"PDF로 저장하지 못해 화면 그림으로 저장합니다 ({_friendly(e)})")
            target = files.unique_path(folder, stem, ".png")
            page.screenshot(path=str(target), full_page=True)
        job.files.append(str(target))
        self._log(f"저장: {target.name}")

    def _report_pages_pdf(self, page) -> Optional[bytes]:
        """홈택스 증명서 보기 화면처럼 도구모음 + 스크롤 틀 안에 A4 서류 쪽이 들어 있는 화면이면,
        도구모음 없이 서류 쪽만(잘리지 않게 틀을 잠시 풀고) 선명하게 찍어 A4 PDF로 만든다."""
        found = None
        for frame in _frames(page):
            try:
                n = frame.evaluate(FIND_PAGES_JS)
            except Exception:  # noqa: BLE001
                continue
            if n:
                found = (frame, n)
                break
        if found is None:
            return None
        frame, n = found
        shots: list[tuple[bytes, bool]] = []
        cdp = None
        try:
            cdp = page.context.new_cdp_session(page)
            for i in range(min(n, 50)):
                el = frame.locator(f'[data-wd-page="{i}"]')
                try:
                    frame.evaluate(UNCLIP_JS, i)
                    self._pump(200)
                    box = el.bounding_box()
                    if not box:
                        continue
                    sx, sy = page.evaluate("() => [window.scrollX, window.scrollY]")
                    # 2배로 선명하게, 화면 밖까지 (틀을 풀었으므로 잘리지 않음)
                    res = cdp.send("Page.captureScreenshot", {
                        "format": "png", "captureBeyondViewport": True, "fromSurface": True,
                        "clip": {"x": box["x"] + sx, "y": box["y"] + sy, "width": box["width"],
                                 "height": box["height"], "scale": 2}})
                    shots.append((base64.b64decode(res["data"]), box["width"] > box["height"]))
                finally:
                    try:
                        frame.evaluate(RESTORE_JS)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception as e:  # noqa: BLE001
            self._log(f"서류 쪽만 저장하지 못했습니다 ({_friendly(e)})")
            shots = []
        finally:
            if cdp is not None:
                try:
                    cdp.detach()
                except Exception:  # noqa: BLE001
                    pass
        uniq: list[tuple[bytes, bool]] = []
        for p in shots:                            # 똑같이 찍힌 쪽은 한 번만
            if all(p[0] != q[0] for q in uniq):
                uniq.append(p)
        if not uniq:
            return None
        return self._images_to_pdf(uniq)

    def _images_to_pdf(self, shots: list[tuple[bytes, bool]]) -> Optional[bytes]:
        landscape = any(land for _p, land in shots)
        w, h = ("297mm", "210mm") if landscape else ("210mm", "297mm")
        imgs = "".join(f'<div class="pg"><img src="data:image/png;base64,{base64.b64encode(p).decode()}"></div>'
                       for p, _l in shots)
        html = (f"<html><head><style>@page {{ size: {w} {h}; margin: 0; }} html, body {{ margin: 0; }}"
                f".pg {{ width: {w}; height: {h}; display: flex; align-items: center; justify-content: center;"
                f" page-break-after: always; overflow: hidden; }} .pg:last-child {{ page-break-after: auto; }}"
                f"img {{ max-width: 100%; max-height: 100%; }}</style></head><body>{imgs}</body></html>")
        tmp = None
        try:
            tmp = self._ctx.new_page()
            tmp.set_content(html, wait_until="load", timeout=30000)
            cdp = tmp.context.new_cdp_session(tmp)
            res = cdp.send("Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True})
            return base64.b64decode(res["data"])
        except Exception as e:  # noqa: BLE001
            self._log(f"서류 쪽을 PDF로 만들지 못했습니다 ({_friendly(e)})")
            return None
        finally:
            if tmp is not None:
                try:
                    tmp.close()
                except Exception:  # noqa: BLE001
                    pass

    def _take_site_pdf(self) -> Optional[bytes]:
        cands = [r for r in reversed(self._pdf_responses) if str(getattr(r, "url", "")).startswith("http")]
        self._pdf_responses.clear()
        for resp in cands[:3]:                   # 가장 최근에 받은 PDF부터
            try:
                body = resp.body()
                if body[:5] == b"%PDF-":
                    return body
            except Exception:  # noqa: BLE001
                pass
            try:                                 # 브라우저 PDF 보기 화면으로 열린 경우: 같은 로그인으로 다시 받기
                r = self._ctx.request.get(resp.url, timeout=30000)
                body = r.body()
                if body[:5] == b"%PDF-":
                    return body
            except Exception as e:  # noqa: BLE001
                self._log(f"사이트 PDF를 받지 못했습니다 ({_friendly(e)})")
        return None

    def _print_frame_pdf(self) -> Optional[bytes]:
        """사이트가 인쇄하려던 프레임이 창 전체가 아니면, 그 내용만 새 창에 열어 PDF로."""
        frame = self._print_frame
        self._print_frame = None
        if frame is None or time.monotonic() - self._print_at > 120:
            return None
        try:
            if frame.is_detached():
                return None
            if frame.parent_frame is None:       # 창 전체 인쇄 → 그 창을 3)번 방식으로
                self._print_page = frame.page
                return None
            url, html = frame.url, frame.content()
        except Exception:  # noqa: BLE001
            return None
        tmp = None
        try:
            tmp = self._ctx.new_page()
            if url.startswith("http"):
                tmp.goto(url, wait_until="load", timeout=30000)
            else:
                base = frame.page.url
                tmp.goto(base, wait_until="domcontentloaded", timeout=30000) if base.startswith("http") else None
                tmp.set_content(html, wait_until="load", timeout=30000)
            self._pump(800)
            data = self._report_pages_pdf(tmp)      # 인쇄용 화면에 A4 서류 쪽이 있으면 쪽 그대로 (여백 때문에 넘치지 않게)
            if data is not None:
                return data
            cdp = tmp.context.new_cdp_session(tmp)
            res = cdp.send("Page.printToPDF", {"printBackground": True, "preferCSSPageSize": True,
                                               "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0})
            return base64.b64decode(res["data"])
        except Exception as e:  # noqa: BLE001
            self._log(f"인쇄 화면만 따로 저장하지 못했습니다 ({_friendly(e)})")
            return None
        finally:
            if tmp is not None:
                try:
                    tmp.close()
                except Exception:  # noqa: BLE001
                    pass

    def _cmd_script(self, js: str) -> None:
        """점검(테스트)용: 가장 최근 창에서 스크립트 실행."""
        pages = self._pages_newest_first()
        if pages:
            pages[0].evaluate(js)

    # ---------------- 기록 ----------------
    def _cmd_rec_start(self, url: str, values: dict[str, str], kind: str) -> None:
        self._ensure_browser()
        self._close_popups()
        self._rec = [{"do": "goto", "url": url}]
        self._rec_values = values
        self._rec_kind = kind
        self._recording = True
        main = self._main_page()
        try:
            main.goto(url, wait_until="domcontentloaded", timeout=60000)
            main.bring_to_front()
        except Exception as e:  # noqa: BLE001
            self._log(f"첫 화면을 여는 중 문제: {_friendly(e)}")
        self._emit("rec_step", steps=list(self._rec))
        self._state()

    def _cmd_rec_add(self, step: dict) -> None:
        if self._recording:
            if step.get("do") == "save_pdf" and self._rec and self._rec[-1].get("do") == "save_pdf":
                # 사이트 [인쇄]로 이미 'PDF 저장'이 들어간 바로 뒤에 [지금 화면 PDF로 저장]을 또 누른 경우: 한 번만
                if step.get("name") and not self._rec[-1].get("name"):
                    self._rec[-1]["name"] = step["name"]
                self._emit("rec_step", steps=list(self._rec))
                return
            self._rec.append(step)
            if step.get("do") == "close_popups":
                self._close_popups()
            self._emit("rec_step", steps=list(self._rec))

    def _cmd_rec_undo(self) -> None:
        if self._recording and len(self._rec) > 1:
            self._rec.pop()
            self._emit("rec_step", steps=list(self._rec))

    def _cmd_rec_stop(self, keep: bool) -> None:
        # 기록 도중 브라우저 연결이 끊겼어도(창이 닫힘 등) 그때까지 기록한 단계는 저장할 수 있게
        has = bool(self._recording or len(self._rec) > 1)
        self._recording = False
        steps = recipes.templatize(self._rec, self._rec_values, self._rec_kind) if (keep and has) else []
        self._rec = []
        # 저장 알림을 먼저 보내고 나서 연결을 끊는다 (연결 끊김 알림이 먼저 가면 화면이 기록을 취소한 것으로 처리했음)
        self._emit("rec_done", steps=steps, keep=keep and has)
        self._disconnect()
        self._state()

    def _on_record(self, source, payload) -> None:
        if isinstance(payload, dict) and payload.get("type") == "print":
            # 사이트가 인쇄하려던 바로 그 화면(프레임)을 기억 → PDF 저장 때 그 내용만 저장
            try:
                self._print_frame = source.get("frame") if isinstance(source, dict) else getattr(source, "frame", None)
            except Exception:  # noqa: BLE001
                self._print_frame = None
            self._print_at = time.monotonic()
        if not self._recording or not isinstance(payload, dict):
            return
        add_recorded(self._rec, payload)
        self._emit("rec_step", steps=list(self._rec))

    def _on_download(self, download) -> None:
        self._downloads.append(download)
        if self._recording:
            for s in reversed(self._rec):
                if s.get("do") == "click":
                    s["download"] = True
                    break
            self._emit("rec_step", steps=list(self._rec))


# ---------------- 기록 → 단계 ----------------
def add_recorded(steps: list[dict], p: dict) -> None:
    """브라우저에서 받은 기록 한 건을 단계 목록에 붙인다 (Enter·변경이 겹치면 하나로)."""
    t = p.get("type")
    sel = p.get("sel") or ""
    if any(m in sel.lower() for m in recipes.LOGIN_MARKERS):
        return                                  # 로그인 창에서 한 것은 기록하지 않음
    if t == "click":
        steps.append({"do": "click", "sel": sel, "text": p.get("text") or ""})
    elif t == "fill":
        val = p.get("value") or ""
        recent = steps[-2:]
        if any(s.get("do") == "fill" and s.get("sel") == sel and s.get("value") == val for s in recent):
            return
        steps.append({"do": "fill", "sel": sel, "value": val})
    elif t == "press":
        val = p.get("value") or ""
        last = steps[-1] if steps else {}
        if not (last.get("do") == "fill" and last.get("sel") == sel and last.get("value") == val):
            steps.append({"do": "fill", "sel": sel, "value": val})
        steps.append({"do": "press", "sel": sel, "key": p.get("key") or "Enter"})
    elif t == "select":
        last = steps[-1] if steps else {}
        if last.get("do") == "select" and last.get("sel") == sel:
            steps.pop()
        steps.append({"do": "select", "sel": sel, "value": p.get("value") or "", "text": p.get("text") or ""})
    elif t == "print":                        # 사이트의 [인쇄] 단추 → 그 화면을 PDF로 저장
        if not (steps and steps[-1].get("do") == "save_pdf"):
            steps.append({"do": "save_pdf", "name": ""})
    elif t == "secret":
        steps.append({"do": "pause", "text": recipes.SECRET_TEXT})


# ---------------- 도우미 ----------------
def _free_port() -> int:
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        return sk.getsockname()[1]


def _registry_app_path(exe: str) -> Optional[str]:
    try:
        import winreg
    except ImportError:
        return None
    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key_path) as k:
                val, _ = winreg.QueryValueEx(k, "")
                if val and os.path.isfile(val):
                    return val
        except OSError:
            continue
    return None


def find_browser(channels=("msedge", "chrome")) -> tuple[str, str]:
    """(실행 파일 경로, 이름). 못 찾으면 ("", "")."""
    for ch in channels:
        name = "Edge" if ch == "msedge" else "Chrome"
        if sys.platform.startswith("win"):
            exe = "msedge.exe" if ch == "msedge" else "chrome.exe"
            sub = r"Microsoft\Edge\Application" if ch == "msedge" else r"Google\Chrome\Application"
            cands = [_registry_app_path(exe)]
            cands += [os.path.join(os.environ.get(k, ""), sub, exe)
                      for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if os.environ.get(k)]
        else:
            names = ["microsoft-edge", "microsoft-edge-stable"] if ch == "msedge" else ["google-chrome", "chromium"]
            cands = [shutil.which(n) for n in names]
        for c in cands:
            if c and os.path.isfile(c):
                return c, name
    return "", ""
def _frames(page) -> list:
    try:
        return list(page.frames)
    except Exception:  # noqa: BLE001
        return []


def _candidates(frame, sel: str, text: str) -> list:
    """위치(sel)로 먼저, 없으면 글자가 똑같은 것만. (비슷한 글자로 엉뚱한 메뉴를 누르지 않게)"""
    out = []
    try:
        q = text.replace("\\", "\\\\").replace('"', '\\"')
        if sel:
            # 위치와 글자가 둘 다 기록됐으면 글자도 맞는 것만 (화면 구성이 바뀌어 다른 단추가 그 자리에 온 경우)
            if text and not sel.startswith("#"):
                if sel.split(">")[-1].strip().startswith("input"):
                    loc = frame.locator(f'{sel}[value="{q}"]')
                else:
                    loc = frame.locator(sel).filter(has_text=text)
            else:
                loc = frame.locator(sel)
            out.append(loc)
        if text:
            out.append(frame.get_by_text(text, exact=True))
            # '확인' 같은 단추가 <input type=button value="확인"> 이거나 단추 역할만 하는 경우
            out.append(frame.locator(f'input[type=button][value="{q}"], input[type=submit][value="{q}"], '
                                     f'input[type=image][alt="{q}"], img[alt="{q}"]'))
            out.append(frame.get_by_role("button", name=text, exact=True))
            out.append(frame.get_by_role("link", name=text, exact=True))
    except Exception:  # noqa: BLE001
        pass
    return out


_ON_TOP_JS = """(el) => {
  const r = el.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return false;
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return true;   // 화면 밖이면 눌러 볼 때 스크롤됨
  const hit = document.elementFromPoint(x, y);
  return !!hit && (hit === el || el.contains(hit) || hit.contains(el));
}"""


def _on_top(e) -> bool:
    """다른 팝업 · 가림막에 가려지지 않고 실제로 눌리는 자리인지."""
    try:
        return bool(e.evaluate(_ON_TOP_JS))
    except Exception:  # noqa: BLE001
        return True


def _accept_dialog(dialog) -> None:
    try:
        dialog.accept()
    except Exception:  # noqa: BLE001
        pass


def _drain(q: "queue.Queue") -> None:
    try:
        while True:
            q.get_nowait()
    except queue.Empty:
        pass


def _friendly(e: Exception) -> str:
    s = str(e).strip().splitlines()[0] if str(e).strip() else e.__class__.__name__
    if "Timeout" in s or "timeout" in s:
        return "시간 초과 (화면이 늦게 뜨거나 대상을 찾지 못함)"
    return s[:200]
