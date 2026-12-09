"""거래처 메모: 정렬(고정 1건 → 중요 → 일반, 각각 날짜 내림차순)과 검색."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import Client, ClientMemo


MAX_PINNED = 3          # 거래처마다 고정 메모는 3개까지


class PinLimitError(ValueError):
    """고정 메모가 이미 MAX_PINNED 개인 거래처에 또 고정하려 할 때."""


def sort_memos(memos: list[ClientMemo]) -> list[ClientMemo]:
    """고정 메모(최대 3개)가 맨 위, 그다음 중요(별표), 그다음 일반. 같은 묶음 안에서는 날짜 최신순."""
    def key(m: ClientMemo):
        rank = 0 if m.pinned else (1 if m.important else 2)
        return (rank, _desc(m.memo_date), -(m.id or 0))
    return sorted(memos, key=key)


def _desc(s: str) -> tuple:
    """날짜 문자열을 내림차순 정렬용 키로."""
    return tuple(-ord(ch) for ch in s)


def section(m: ClientMemo) -> str:
    return "고정" if m.pinned else ("중요" if m.important else "메모")


def _norm(s: str) -> str:
    return "".join(s.split()).casefold()


def matches(m: ClientMemo, keyword: str) -> bool:
    """띄어쓰기·대소문자 무시, 여러 단어는 모두 들어 있어야 함."""
    words = [w for w in keyword.split() if w]
    text = _norm(m.content) + " " + m.memo_date
    return all(_norm(w) in text for w in words)


@dataclass
class SearchQuery:
    keyword: str = ""
    client_id: Optional[int] = None     # None = 모든 거래처
    client_name: str = ""               # 거래처 이름 일부 (client_id 가 없을 때)
    date_from: str = ""                 # YYYY-MM-DD (포함)
    date_to: str = ""
    important_only: bool = False

    @property
    def empty(self) -> bool:
        return not (self.keyword.strip() or self.client_id or self.client_name.strip() or self.date_from
                    or self.date_to or self.important_only)


@dataclass
class SearchHit:
    memo: ClientMemo
    client: Client


def search(db, q: SearchQuery) -> list[SearchHit]:
    """상세 검색: 거래처(또는 거래처 이름 일부) · 내용 · 기간 · 중요만. 날짜 최신순."""
    clients = {c.id: c for c in db.list_clients()}
    name_key = _norm(q.client_name)
    hits = []
    for m in db.list_memos(q.client_id):
        c = clients.get(m.client_id)
        if c is None:
            continue
        if name_key and name_key not in _norm(c.name) and name_key not in _norm(c.rep_name):
            continue
        if q.date_from and m.memo_date < q.date_from:
            continue
        if q.date_to and m.memo_date > q.date_to:
            continue
        if q.important_only and not (m.important or m.pinned):
            continue
        if q.keyword.strip() and not matches(m, q.keyword):
            continue
        hits.append(SearchHit(m, c))
    hits.sort(key=lambda h: (_desc(h.memo.memo_date), -(h.memo.id or 0)))
    return hits


def preview(content: str, n: int = 60) -> str:
    one = " ".join(content.split())
    return one if len(one) <= n else one[: n - 1] + "…"
