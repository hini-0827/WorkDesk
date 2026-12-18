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


def code_key(c: Client):
    """거래처코드 오름차순 (숫자 부분은 숫자로 비교: 2 < 10, 'A2' < 'A10')."""
    import re
    parts = re.split(r"(\d+)", (c.code or "").strip().casefold())
    return ([(0, int(p), "") if p.isdigit() else (1, 0, p) for p in parts if p != ""], _name_key(c.name))


def sidebar_order(clients: list[Client]) -> dict[str, list[list[Client]]]:
    """사이드바 분류(법인[공익법인 포함]/개인)로 묶고, 그 안에서 거래처코드 오름차순.

    바로 이어지는 거래처의 대표자가 같으면 한 묶음(목록에서 묶음 표시)으로 돌려준다.
    """
    result: dict[str, list[list[Client]]] = {}
    groups = [(g, [c for c in clients if c.client_type in types and c.status != C.TRANSFER_STATUS])
              for g, types in C.SIDEBAR_GROUPS]
    groups.append((C.TRANSFER_GROUP, [c for c in clients if c.status == C.TRANSFER_STATUS]))
    for group, members in groups:
        same_type = sorted(members, key=code_key)
        clusters: list[list[Client]] = []
        for c in same_type:
            if clusters and _norm(clusters[-1][-1].rep_name) == _norm(c.rep_name) and _norm(c.rep_name):
                clusters[-1].append(c)
            else:
                clusters.append([c])
        result[group] = clusters
    return result


def flat_sidebar_order(clients: list[Client]) -> list[Client]:
    out: list[Client] = []
    ordered = sidebar_order(clients)
    for group in ordered:
        for cluster in ordered[group]:
            out.extend(cluster)
    return out
