"""거래처 검색, 필터, 사이드바 정렬."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import constants as C
from .models import Client
from .validators import digits


@dataclass
class ClientFilter:
    types: set = field(default_factory=set)
    statuses: set = field(default_factory=set)
    vats: set = field(default_factory=set)
    whts: set = field(default_factory=set)

    def active_count(self) -> int:
        return len(self.types) + len(self.statuses) + len(self.vats) + len(self.whts)

    def is_empty(self) -> bool:
        return self.active_count() == 0


def _norm(s: str) -> str:
    return "".join((s or "").split()).casefold()


def matches_search(c: Client, query: str) -> bool:
    """상호명 / 사업자번호 / 대표자명 / 거래처코드 부분 일치."""
    q = _norm(query)
    if not q:
        return True
    if q in _norm(c.name) or q in _norm(c.rep_name) or q in _norm(c.code):
        return True
    qd = digits(query)
    # 사업자번호는 하이픈 유무와 관계없이 숫자로 비교
    if qd and len(qd) == len(q.replace("-", "")) and qd in c.biz_no:
        return True
    return False


def matches_filter(c: Client, f: ClientFilter) -> bool:
    """같은 항목 안에서는 OR, 항목끼리는 AND."""
    if f.types and c.client_type not in f.types:
        return False
    if f.statuses and c.status not in f.statuses:
        return False
    if f.vats and c.vat_type not in f.vats:
        return False
    if f.whts and c.wht_type not in f.whts:
        return False
    return True


def apply(clients: list[Client], query: str, f: ClientFilter) -> list[Client]:
    return [c for c in clients if matches_search(c, query) and matches_filter(c, f)]


def _name_key(s: str):
    return (_norm(s), s)


def sidebar_order(clients: list[Client]) -> dict[str, list[list[Client]]]:
    """사이드바 분류(법인[공익법인 포함]/개인)로 묶고, 그 안에서 '대표자 묶음' 목록을 돌려준다.

    - 묶음 안: 상호명 가나다순
    - 묶음끼리: 각 묶음의 가장 앞선 상호명 기준 가나다순
    → 업체명 가나다순을 유지하면서 동일 대표자의 거래처가 흩어지지 않는다.
    """
    result: dict[str, list[list[Client]]] = {}
    for group, types in C.SIDEBAR_GROUPS:
        same_type = [c for c in clients if c.client_type in types]
        groups: dict[str, list[Client]] = {}
        for c in same_type:
            groups.setdefault(_norm(c.rep_name), []).append(c)
        clusters = [sorted(g, key=lambda c: (_name_key(c.name), c.biz_no)) for g in groups.values()]
        clusters.sort(key=lambda g: (_name_key(g[0].name), _norm(g[0].rep_name)))
        result[group] = clusters
    return result


def flat_sidebar_order(clients: list[Client]) -> list[Client]:
    out: list[Client] = []
    ordered = sidebar_order(clients)
    for group, _types in C.SIDEBAR_GROUPS:
        for cluster in ordered[group]:
            out.extend(cluster)
    return out
