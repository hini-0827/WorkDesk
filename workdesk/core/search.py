"""전체 검색: 왼쪽 탭 바 맨 위 검색창에서 모든 탭의 내용을 한 번에 찾는다.

찾는 곳: 거래처(상호명·대표자·사업자번호·코드·메모) · 일정(제목·메모) · 할 일(제목·메모)
       · 메모 탭(내용) · 미수 관리 신고대리 내역(상호명·대표자·메모) · 원천세 메모
띄어쓰기·대소문자를 무시하고, 여러 단어는 모두 들어 있어야 한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .validators import format_biz_no

KINDS = ["거래처", "일정", "할 일", "메모", "신고대리 미수", "원천세"]


@dataclass
class Hit:
    kind: str                   # KINDS 중 하나
    title: str
    sub: str = ""
    date: str = ""              # 정렬·이동용 (YYYY-MM-DD 또는 YYYY-MM)
    target: dict = field(default_factory=dict)   # 이동할 곳 (client_id, event_id, task_id, memo_id, month …)


def _norm(s: str) -> str:
    return "".join((s or "").split()).casefold()


def _match(words: list[str], *texts: str) -> bool:
    hay = " ".join(_norm(t) for t in texts if t)
    return all(w in hay for w in words)


def _preview(s: str, n: int = 50) -> str:
    one = " ".join((s or "").split())
    return one if len(one) <= n else one[: n - 1] + "…"


def search(db, query: str, limit_per_kind: int = 30) -> list[Hit]:
    words = [_norm(w) for w in query.split() if _norm(w)]
    if not words:
        return []
    clients = {c.id: c for c in db.list_clients()}
    cname = lambda cid: clients[cid].name if cid in clients else ""  # noqa: E731
    out: dict[str, list[Hit]] = {k: [] for k in KINDS}

    for c in clients.values():
        if _match(words, c.name, c.rep_name, c.biz_no, format_biz_no(c.biz_no) if c.biz_no else "", c.code, c.memo):
            out["거래처"].append(Hit("거래처", c.name, f"{c.rep_name} · {format_biz_no(c.biz_no)} · {c.status}",
                                     target={"client_id": c.id}))
    for e in db.list_events("1900-01-08", "9999-12-31"):
        if _match(words, e.title, e.memo, cname(e.client_id)):
            when = e.date + (f" {e.time}" if e.time else "")
            out["일정"].append(Hit("일정", e.title, " · ".join(x for x in (when, cname(e.client_id)) if x), e.date,
                                   {"event_id": e.id, "date": e.date}))
    for t in db.list_tasks():
        if _match(words, t.title, t.memo, cname(t.client_id)):
            sub = " · ".join(x for x in (t.due_date or "날짜 없음", "완료" if t.done else "", cname(t.client_id)) if x)
            out["할 일"].append(Hit("할 일", t.title, sub, t.due_date, {"task_id": t.id, "date": t.due_date}))
    for m in db.list_memos():
        if _match(words, m.content, cname(m.client_id)):
            out["메모"].append(Hit("메모", _preview(m.content), f"{m.memo_date} · {cname(m.client_id)}", m.memo_date,
                                   {"client_id": m.client_id, "memo_id": m.id}))
    for a in db.list_agency_fees():
        if _match(words, a.name, a.rep_name, a.memo):
            out["신고대리 미수"].append(Hit("신고대리 미수", a.name,
                                         f"{a.month[:4]}년 {int(a.month[5:7])}월 · 수수료 {a.fee:,}원"
                                         + (f" · {_preview(a.memo, 30)}" if a.memo else ""), a.month,
                                         {"month": a.month, "agency_id": a.id}))
    for cid, month, memo in db.conn.execute(
            "SELECT client_id, month, memo FROM wht_records WHERE memo != '' ORDER BY month DESC").fetchall():
        if _match(words, memo, cname(cid)):
            out["원천세"].append(Hit("원천세", cname(cid) or "(거래처 없음)", f"{month[:4]}년 {int(month[5:7])}월 · "
                                     + _preview(memo, 40), month, {"month": month, "client_id": cid}))

    hits: list[Hit] = []
    for k in KINDS:
        lst = out[k]
        if k != "거래처":
            lst.sort(key=lambda h: h.date or "", reverse=True)    # 최근 것부터
        hits.extend(lst[:limit_per_kind])
    return hits


def count_by_kind(hits: list[Hit]) -> dict[str, int]:
    d = {k: 0 for k in KINDS}
    for h in hits:
        d[h.kind] += 1
    return d


def first(hits: list[Hit], kind: str) -> Optional[Hit]:
    return next((h for h in hits if h.kind == kind), None)
