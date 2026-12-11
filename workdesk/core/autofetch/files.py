"""저장 폴더(날짜별 한 폴더)와 파일 이름."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_part(text: str) -> str:
    """Windows 파일 이름에 못 쓰는 글자를 빼고 앞뒤 공백·마침표를 정리."""
    s = _BAD.sub(" ", str(text or "")).strip().strip(".")
    s = re.sub(r"\s+", " ", s)
    return s[:60]


def day_folder(root: str | Path, day: date) -> Path:
    """저장 위치/2026-12-11"""
    return Path(root) / day.isoformat()


def doc_folder(root: str | Path, kind_folder: str, day: date) -> Path:
    """저장 위치/민원증명(또는 세목·신고자료)/2026-12-11"""
    return Path(root) / safe_part(kind_folder) / day.isoformat()


def file_stem(client_name: str, doc_label: str, period_label: str = "", part: str = "", day: str = "") -> str:
    """회사명_기간_서류명_저장날짜 (기간이 없는 서류는 회사명_서류명_저장날짜)."""
    doc = safe_part(doc_label) + (" " + safe_part(part) if part else "")
    parts = [safe_part(client_name) or "거래처", safe_part(period_label), doc, safe_part(day)]
    return "_".join(p for p in parts if p)


def unique_path(folder: Path, stem: str, ext: str) -> Path:
    """같은 이름이 있으면 (2), (3)… 을 붙인다."""
    ext = ext if ext.startswith(".") else "." + ext
    p = folder / f"{stem}{ext}"
    n = 2
    while p.exists():
        p = folder / f"{stem} ({n}){ext}"
        n += 1
    return p
