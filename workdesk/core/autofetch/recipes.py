"""서류별 '단계' 저장과 변수 치환.

단계는 한 거래처로 한 번 기록해 두면, 거래처마다 달라지는 값(사업자번호·주민번호·상호·기간 등)을
{변수}로 바꿔 저장해 두고 모든 거래처에 반복한다.

단계 한 줄(dict)의 종류 (do):
  goto      {"url"}                              주소로 이동 (첫 화면)
  click     {"sel", "text", "download"?}         누르기 (download=True 이면 받은 파일을 저장)
  fill      {"sel", "value"}                     입력칸에 값 넣기
  select    {"sel", "value", "text"?}            목록에서 고르기
  press     {"sel", "key"}                       키 누르기 (Enter 등)
  wait      {"ms"}                               기다리기
  pause     {"text"}                             사람이 직접 처리하고 [계속]을 누를 때까지 멈춤
  save_pdf  {"name"?}                            지금 보이는 (가장 최근에 열린) 창을 PDF로 저장
  close_popups                                   첫 창만 남기고 나머지 창 닫기

파일은 데이터 파일과 같은 폴더(동기화 폴더)에 두어 여러 컴퓨터에서 같이 쓴다. GitHub에는 올리지 않는다.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import catalog

RECIPE_FILE_NAME = "OFFICE_자동발급_단계.json"
VARIANTS = ("공통", "법인", "개인")
CORP_TYPES = ("법인", "공익법인")

CLIENT_VARS = ["사업자번호", "사업자번호-", "주민번호", "주민번호-", "주민앞", "주민뒤",
               "법인번호", "법인번호-", "법인앞", "법인뒤", "상호", "대표자", "거래처코드"]
NUMERIC_VARS = {"사업자번호", "주민번호", "주민앞", "주민뒤", "법인번호", "법인앞", "법인뒤"}
# 홈택스처럼 사업자번호를 3칸(3·2·5자리)에 나눠 넣는 화면용. 짧은 값이라 세 칸이 차례로 맞을 때만 변수로 바꾼다.
BIZ_PARTS = ["사업자번호1", "사업자번호2", "사업자번호3"]
# 기간 종류별로 기록할 때 {변수}로 바꿀 기간 값
PERIOD_VARS = {
    "none": [],
    "year": ["연도", "전년도"],
    "vat": ["부가세기간", "연도", "예정확정", "부가세시작월", "부가세종료월"],
    "month": ["연월", "연도", "월"],
    "vat_range": ["시작기명", "끝기명", "시작연도", "끝연도", "시작기", "끝기"],
    "year_range": ["시작연도", "끝연도"],
    "fs": ["시작연도", "끝연도", "결산월", "결산월1"],
    "month_range": ["시작일-", "종료일-", "시작일", "종료일", "시작연월", "끝연월", "시작연도", "끝연도", "시작월", "끝월"],
}
# 시작 · 끝 값이 같을 수 있는 짝: 기록할 때 먼저 나온 칸을 시작, 다음 칸을 끝으로 본다
RANGE_PAIRS = [("시작연도", "끝연도"), ("시작기", "끝기"), ("시작기명", "끝기명"), ("시작월", "끝월"),
               ("시작연월", "끝연월")]
SHORT_OK = {"시작기", "끝기", "결산월1"}         # 한 글자여도 (선택 · 입력 단계에서만) 변수로 바꿈
ALL_VARS = set(CLIENT_VARS) | set(BIZ_PARTS) | {v for vs in PERIOD_VARS.values() for v in vs} | {"월1", "기수", "반기시작월"}

_VAR_RE = re.compile(r"\{([^{}]+)\}")

# 로그인(아이디·비밀번호·인증서 창)은 단계에 넣지 않는다: 반복할 때는 이미 로그인된 상태라 그 칸이 없고,
# 아이디 같은 값이 파일에 남지 않게 하려는 것.
SECRET_TEXT = "비밀번호 입력칸 — 직접 입력한 뒤 [계속]을 눌러 주세요."
LOGIN_MARKERS = ("login", "xwup", "dscert", "anysign", "magicline")
LOGIN_TEXTS = {"로그인", "로그아웃", "인증서 로그인", "아이디 로그인", "공동·금융인증서", "공동인증서", "금융인증서"}


def is_login_step(s: dict) -> bool:
    sel = (s.get("sel") or "").lower()
    if any(m in sel for m in LOGIN_MARKERS):
        return True
    if s.get("do") == "click" and (s.get("text") or "").strip() in LOGIN_TEXTS:
        return True
    return s.get("do") == "pause" and s.get("text") == SECRET_TEXT


def clean_steps(steps: list[dict]) -> list[dict]:
    return [s for s in steps if not is_login_step(s)]


class MissingValue(Exception):
    """거래처에 필요한 값(예: 주민번호)이 없음."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


# ---------------- 거래처·기간 → 변수 ----------------
def _dash_biz(b: str) -> str:
    return f"{b[:3]}-{b[3:5]}-{b[5:]}" if len(b) == 10 else b


def client_values(name: str, rep_name: str, biz_no: str, rrn: str = "", corp_no: str = "",
                  code: str = "") -> dict[str, str]:
    biz = re.sub(r"\D", "", biz_no or "")
    rrn = re.sub(r"\D", "", rrn or "")
    corp = re.sub(r"\D", "", corp_no or "")
    v = {"상호": name or "", "대표자": rep_name or "", "거래처코드": code or "",
         "사업자번호": biz, "사업자번호-": _dash_biz(biz)}
    if len(biz) == 10:
        v.update({"사업자번호1": biz[:3], "사업자번호2": biz[3:5], "사업자번호3": biz[5:]})
    if rrn:
        v.update({"주민번호": rrn, "주민번호-": f"{rrn[:6]}-{rrn[6:]}", "주민앞": rrn[:6], "주민뒤": rrn[6:]})
    if corp:
        v.update({"법인번호": corp, "법인번호-": f"{corp[:6]}-{corp[6:]}" if len(corp) == 13 else corp})
        if len(corp) == 13:
            v.update({"법인앞": corp[:6], "법인뒤": corp[6:]})
    return {k: s for k, s in v.items() if s}


def job_values(client: dict[str, str], period: catalog.Period) -> dict[str, str]:
    out = dict(period.values())
    out.update(client)
    return out


# ---------------- 치환 ----------------
def fill_in(text, values: dict[str, str]):
    """'{사업자번호}' 같은 변수를 실제 값으로. 값이 없으면 MissingValue."""
    if not isinstance(text, str) or "{" not in text:
        return text

    def rep(m):
        name = m.group(1)
        if name not in ALL_VARS:
            return m.group(0)
        if not values.get(name):
            raise MissingValue(name)
        return values[name]

    return _VAR_RE.sub(rep, text)


def resolve_step(step: dict, values: dict[str, str]) -> dict:
    return {k: fill_in(v, values) for k, v in step.items()}


def needed_vars(steps: list[dict]) -> set[str]:
    out: set[str] = set()
    for s in steps:
        for v in s.values():
            if isinstance(v, str):
                out |= {m for m in _VAR_RE.findall(v) if m in ALL_VARS}
    return out


def templatize(steps: list[dict], values: dict[str, str], period_kind: str = "none") -> list[dict]:
    """기록한 단계에서 그 거래처·기간의 값을 {변수}로 바꾼다 (값 전체가 같을 때만).

    누르기 단계의 글자가 거래처 값(상호 등)이면, 그 줄의 위치(sel)는 거래처마다 달라지므로 지우고 글자로 찾는다.
    """
    order = CLIENT_VARS + PERIOD_VARS.get(period_kind, [])
    pairs = [(n, values[n]) for n in order if len(values.get(n, "")) >= 2 or (n in SHORT_OK and values.get(n))]
    used: set[str] = set()
    out = []
    for s in steps:
        s = dict(s)
        for field in ("value", "text"):
            val = s.get(field)
            if not isinstance(val, str) or not val:
                continue
            if field == "text" and s.get("do") == "select":
                continue                        # 선택 단계는 값(value)만 바꿈 (보이는 글자는 그대로)
            numeric = bool(re.fullmatch(r"[\d\s\-]+", val))
            cands = [(n, r) for n, r in pairs if val.strip() == r
                     and (n not in SHORT_OK or s.get("do") in ("select", "fill"))]
            # 시작 · 끝이 같은 값이면 처음 나온 칸 = 시작, 그다음 = 끝
            for a, b in RANGE_PAIRS:
                names = [n for n, _r in cands]
                if a in names and b in names:
                    drop = b if a not in used else a
                    cands = [c for c in cands if c[0] != drop]
            # 똑같은 값을 먼저, 없으면 (공백·빼기표를 뺀) 숫자만 같은 번호
            hit = cands[0] if cands else None
            if hit:
                used.add(hit[0])
            if hit is None and numeric:
                hit = next(((n, r) for n, r in pairs if n in NUMERIC_VARS and _digits(val) == _digits(r)), None)
            if hit:
                name = hit[0]
                s[field] = "{" + name + "}"
                if field == "text" and name in CLIENT_VARS and s.get("do") == "click":
                    s["sel"] = ""
        out.append(s)
    # 사업자번호 3칸: 앞3 → 가운데2 → 끝5자리를 차례로 입력한 단계 (사이에 다른 단계가 끼어 있어도,
    # 같은 칸을 고쳐 입력했어도 됨)
    parts = [values.get(n, "") for n in BIZ_PARTS]
    if all(parts):
        fills = [i for i, s in enumerate(out) if s.get("do") == "fill" and "{" not in (s.get("value") or "")]
        for k, a in enumerate(fills):
            if _digits(out[a].get("value")) != parts[0]:
                continue
            ahead = fills[k + 1:k + 7]
            b = next((x for x in ahead if _digits(out[x].get("value")) == parts[1]), None)
            c = next((x for x in ahead if b is not None and x > b and _digits(out[x].get("value")) == parts[2]), None)
            if b is None or c is None:
                continue
            for i, n in zip((a, b, c), BIZ_PARTS):
                out[i]["value"] = "{" + n + "}"
    return clean_steps(out)


def _digits(v) -> str:
    return re.sub(r"\D", "", v or "")


def fixed_inputs(steps: list[dict]) -> list[str]:
    """변수로 바뀌지 않아 모든 거래처에 똑같이 들어가는 입력값 (기록 확인용)."""
    out = []
    for s in steps:
        if s.get("do") in ("fill", "select"):
            v = s.get("value") or ""
            if v and "{" not in v:
                out.append(s.get("text") or v if s.get("do") == "select" else v)
    return out


# ---------------- 저장 ----------------
def recipe_key(doc_key: str, variant: str = "공통") -> str:
    return doc_key if variant in ("", "공통") else f"{doc_key}@{variant}"


def variant_for(client_type: str) -> str:
    return "법인" if client_type in CORP_TYPES else "개인"


class RecipeStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data: dict = {"version": 1, "recipes": {}}
        self.load()

    def load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("recipes"), dict):
                self.data = d
        except (OSError, ValueError):
            return
        changed = False                       # 예전에 기록된 로그인 단계는 지운다
        for r in self.recipes.values():
            steps = r.get("steps") or []
            kept = clean_steps(steps)
            if len(kept) != len(steps):
                r["steps"] = kept
                changed = True
        if changed:
            try:
                self.save()
            except OSError:
                pass

    def save(self) -> None:
        """동기화 폴더의 파일은 동기화 프로그램이 잠깐 잡고 있을 수 있어 몇 번 다시 시도한다."""
        import time
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.data, ensure_ascii=False, indent=1)
        tmp = self.path.with_suffix(".tmp")
        last: Optional[OSError] = None
        for _i in range(8):
            try:
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(self.path)
                return
            except OSError as e:
                last = e
                time.sleep(0.25)
        try:                                     # 바꿔치기가 계속 막히면 직접 덮어쓰기
            self.path.write_text(text, encoding="utf-8")
            return
        except OSError:
            raise last

    @property
    def recipes(self) -> dict:
        return self.data["recipes"]

    def get(self, doc_key: str, variant: str = "공통") -> Optional[list[dict]]:
        r = self.recipes.get(recipe_key(doc_key, variant))
        return list(r["steps"]) if r and r.get("steps") else None

    def for_client(self, doc_key: str, client_type: str) -> Optional[list[dict]]:
        """거래처 구분(법인·개인)에 맞는 단계, 없으면 공통 단계."""
        return self.get(doc_key, variant_for(client_type)) or self.get(doc_key)

    def variants(self, doc_key: str) -> list[str]:
        return [v for v in VARIANTS if self.get(doc_key, v)]

    def missing_variants(self, doc_key: str) -> list[str]:
        """아직 쓸 단계가 없는 거래처 구분 (법인 · 개인). 공통 단계가 있으면 없음."""
        vs = self.variants(doc_key)
        if "공통" in vs:
            return []
        return [v for v in ("법인", "개인") if v not in vs]

    def status_text(self, doc_key: str) -> str:
        """서류 목록 '단계' 칸: 기록됨 · 마감 · 개인 기록 필요 · 법인 기록 필요 · 기록 필요."""
        miss = self.missing_variants(doc_key)
        if len(miss) == 2:
            return "기록 필요"
        head = "마감" if self.is_locked(doc_key) else "기록됨"
        return f"{head} · {miss[0]} 기록 필요" if miss else head

    def put(self, doc_key: str, steps: list[dict], variant: str = "공통") -> None:
        self.load()                       # 다른 컴퓨터에서 바꾼 내용 위에 덮어쓰지 않게
        self.recipes[recipe_key(doc_key, variant)] = {
            "steps": steps, "updated": datetime.now().strftime("%Y-%m-%d %H:%M")}
        self.save()

    def remove(self, doc_key: str, variant: str = "공통") -> None:
        self.load()
        self.recipes.pop(recipe_key(doc_key, variant), None)
        self.save()

    # ---- 마감: 최종으로 정한 단계는 잠가서 실수로 바뀌지 않게 (풀어야 기록 · 편집 · 삭제 · 덮어쓰기) ----
    def is_locked(self, doc_key: str) -> bool:
        return any((self.recipes.get(recipe_key(doc_key, v)) or {}).get("locked") for v in VARIANTS)

    def is_variant_locked(self, doc_key: str, variant: str) -> bool:
        return bool((self.recipes.get(recipe_key(doc_key, variant)) or {}).get("locked"))

    def default_record_variant(self, doc_key: str, client_type: str) -> str:
        """단계 기록 때 처음 골라 둘 구분: 처음이면 공통, 아니면 비어 있는 쪽(이 거래처 구분 우선)."""
        if not self.variants(doc_key):
            return "공통"
        cv = variant_for(client_type)
        miss = self.missing_variants(doc_key)
        if cv in miss:
            return cv
        return miss[0] if miss else cv

    def set_locked(self, doc_key: str, on: bool) -> None:
        self.load()
        for v in VARIANTS:
            r = self.recipes.get(recipe_key(doc_key, v))
            if r:
                if on:
                    r["locked"] = True
                else:
                    r.pop("locked", None)
        self.save()

    def copy(self, src_key: str, dst_key: str) -> int:
        """한 서류의 단계(공통 · 법인 · 개인 모두)를 다른 서류로 복사. 복사한 개수."""
        self.load()
        n = 0
        for v in VARIANTS:
            r = self.recipes.get(recipe_key(src_key, v))
            if r and r.get("steps"):
                self.recipes[recipe_key(dst_key, v)] = {
                    "steps": [dict(s) for s in r["steps"]],
                    "updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "copied_from": src_key}
                n += 1
        self.save()
        return n


def describe(step: dict) -> str:
    """단계 한 줄을 사람이 읽을 수 있게."""
    do = step.get("do", "")
    what = step.get("text") or step.get("sel") or ""
    if do == "goto":
        return f"이동  {step.get('url', '')}"
    if do == "click":
        return f"누르기  {what}" + ("  → 파일 저장" if step.get("download") else "")
    if do == "fill":
        return f"입력  {step.get('value', '')}  ({step.get('sel', '')})"
    if do == "select":
        return f"선택  {step.get('text') or step.get('value', '')}"
    if do == "press":
        return f"키  {step.get('key', '')}"
    if do == "wait":
        return f"기다리기  {step.get('ms', 0)}ms"
    if do == "pause":
        return f"직접 처리  {step.get('text', '')}"
    if do == "save_pdf":
        return "PDF 저장" + (f"  ({step['name']})" if step.get("name") else "")
    if do == "close_popups":
        return "다른 창 닫기"
    return do
