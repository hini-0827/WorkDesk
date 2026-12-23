"""SQLite 저장소.

데이터 파일 1개(.db)에 거래처, 일정, 할 일과 암호화 설정(salt, 검증값)을 모두 담는다.
동기화 폴더(OneDrive 등)에 두고 여러 PC에서 같은 파일을 열 수 있도록
WAL 대신 기본 저널 모드(DELETE)를 사용하고, 변경은 즉시 커밋한다.
"""
from __future__ import annotations

import base64
import json
import sqlite3
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from . import crypto, recurrence
from .models import (AgencyFee, Client, ClientMemo, Event, FilingRecord, FilingTarget, Receivable, Task,
                     WhtRecord)

SCHEMA_VERSION = 11

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL UNIQUE,
    biz_no        TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    client_type   TEXT NOT NULL,
    address       TEXT NOT NULL DEFAULT '',
    zip_code      TEXT NOT NULL DEFAULT '',
    rep_name      TEXT NOT NULL,
    vat_type      TEXT NOT NULL,
    status        TEXT NOT NULL,
    rrn_enc       TEXT,
    corp_reg_no   TEXT NOT NULL DEFAULT '',
    fiscal_month  INTEGER,
    bookkeeping_fee INTEGER,
    wht_type      TEXT NOT NULL,
    income_types  TEXT NOT NULL DEFAULT '[]',
    memo          TEXT NOT NULL DEFAULT '',
    joint         INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clients_name ON clients(name);
CREATE INDEX IF NOT EXISTS idx_clients_rep  ON clients(rep_name);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    time       TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL,
    client_id  INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    memo       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    end_date   TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL DEFAULT 'event',
    repeat     TEXT NOT NULL DEFAULT '',
    repeat_until TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(date);

CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    due_date   TEXT NOT NULL DEFAULT '',
    done       INTEGER NOT NULL DEFAULT 0,
    client_id  INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    memo       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    done_at    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date);

CREATE TABLE IF NOT EXISTS receivables (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id      INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    month          TEXT NOT NULL,
    supply         INTEGER NOT NULL DEFAULT 0,
    vat            INTEGER NOT NULL DEFAULT 0,
    invoice_issued INTEGER NOT NULL DEFAULT 0,
    invoice_date   TEXT NOT NULL DEFAULT '',
    paid_amount    INTEGER NOT NULL DEFAULT 0,
    paid_date      TEXT NOT NULL DEFAULT '',
    memo           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    adjust_amount  INTEGER NOT NULL DEFAULT 0,
    adjust_invoice_issued INTEGER NOT NULL DEFAULT 0,
    adjust_invoice_date   TEXT NOT NULL DEFAULT '',
    adjust_paid_amount    INTEGER NOT NULL DEFAULT 0,
    adjust_paid_date      TEXT NOT NULL DEFAULT '',
    UNIQUE(client_id, month)
);
CREATE INDEX IF NOT EXISTS idx_recv_month ON receivables(month);

CREATE TABLE IF NOT EXISTS agency_fees (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    month          TEXT NOT NULL,
    client_id      INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    name           TEXT NOT NULL DEFAULT '',
    rep_name       TEXT NOT NULL DEFAULT '',
    fee            INTEGER NOT NULL DEFAULT 0,
    invoice_issued INTEGER NOT NULL DEFAULT 0,
    invoice_date   TEXT NOT NULL DEFAULT '',
    paid_date      TEXT NOT NULL DEFAULT '',
    paid_amount    INTEGER NOT NULL DEFAULT 0,
    memo           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agency_month ON agency_fees(month);

CREATE TABLE IF NOT EXISTS client_memos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    memo_date  TEXT NOT NULL,
    content    TEXT NOT NULL DEFAULT '',
    pinned     INTEGER NOT NULL DEFAULT 0,
    important  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memo_client ON client_memos(client_id);

CREATE TABLE IF NOT EXISTS wht_paydays (
    client_id  INTEGER PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
    pay_day    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS wht_records (
    client_id  INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    month      TEXT NOT NULL,
    kinds      TEXT NOT NULL DEFAULT '',
    filed      INTEGER NOT NULL DEFAULT 0,
    delivered  INTEGER NOT NULL DEFAULT 0,
    paid       INTEGER NOT NULL DEFAULT 0,
    memo       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (client_id, month)
);

CREATE TABLE IF NOT EXISTS filing_targets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tax        TEXT NOT NULL,
    client_id  INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    name       TEXT NOT NULL DEFAULT '',
    rep_name   TEXT NOT NULL DEFAULT '',
    pay_day    TEXT NOT NULL DEFAULT '',
    memo       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ft_tax ON filing_targets(tax);

CREATE TABLE IF NOT EXISTS filing_records (
    target_id  INTEGER NOT NULL REFERENCES filing_targets(id) ON DELETE CASCADE,
    month      TEXT NOT NULL,
    kinds      TEXT NOT NULL DEFAULT '',
    filed      INTEGER NOT NULL DEFAULT 0,
    delivered  INTEGER NOT NULL DEFAULT 0,
    paid       INTEGER NOT NULL DEFAULT 0,
    skipped    INTEGER NOT NULL DEFAULT 0,
    memo       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    pay_amount     INTEGER NOT NULL DEFAULT 0,
    prepaid_amount INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (target_id, month)
);

CREATE TABLE IF NOT EXISTS filing_checks (
    client_id   INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    filing_key  TEXT NOT NULL,
    done_date   TEXT NOT NULL,
    PRIMARY KEY (client_id, filing_key)
);
"""

_CLIENT_COLS = ("id, code, biz_no, name, client_type, address, zip_code, rep_name, vat_type, status, "
                "rrn_enc IS NOT NULL AND rrn_enc != '' AS has_rrn, corp_reg_no, fiscal_month, bookkeeping_fee, "
                "wht_type, income_types, memo, joint, created_at, updated_at")


class DuplicateError(Exception):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


class LockedError(Exception):
    """비밀번호 입력 전에 개인정보에 접근하려 할 때."""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = DELETE")
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.commit()
        self._cipher: Optional[crypto.FieldCipher] = None

    def _migrate(self) -> None:
        """이전 버전에서 만든 데이터 파일에 새 열을 추가한다(기존 데이터는 그대로)."""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(clients)")}
        if "bookkeeping_fee" not in cols:
            self.conn.execute("ALTER TABLE clients ADD COLUMN bookkeeping_fee INTEGER")
        if "zip_code" not in cols:
            self.conn.execute("ALTER TABLE clients ADD COLUMN zip_code TEXT NOT NULL DEFAULT ''")
        if "joint" not in cols:                        # 공동사업자 여부 (개인)
            self.conn.execute("ALTER TABLE clients ADD COLUMN joint INTEGER NOT NULL DEFAULT 0")
        ecols = {r["name"] for r in self.conn.execute("PRAGMA table_info(events)")}
        for col, ddl in (("end_date", "TEXT NOT NULL DEFAULT ''"), ("kind", "TEXT NOT NULL DEFAULT 'event'"),
                         ("repeat", "TEXT NOT NULL DEFAULT ''"), ("repeat_until", "TEXT NOT NULL DEFAULT ''")):
            if col not in ecols:
                self.conn.execute(f"ALTER TABLE events ADD COLUMN {col} {ddl}")
        rcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(receivables)")}
        for col, ddl in (("adjust_amount", "INTEGER NOT NULL DEFAULT 0"),
                         ("adjust_invoice_issued", "INTEGER NOT NULL DEFAULT 0"),
                         ("adjust_invoice_date", "TEXT NOT NULL DEFAULT ''"),
                         ("adjust_paid_amount", "INTEGER NOT NULL DEFAULT 0"),
                         ("adjust_paid_date", "TEXT NOT NULL DEFAULT ''")):
            if col not in rcols:
                self.conn.execute(f"ALTER TABLE receivables ADD COLUMN {col} {ddl}")
        fcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(filing_records)")}
        for col in ("pay_amount", "prepaid_amount"):           # 부가세 · 법인세 · 종소세 납부 금액 · 기납부 금액
            if col not in fcols:
                self.conn.execute(f"ALTER TABLE filing_records ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
        old_ver = int(self._get_meta("schema_version") or 0)
        if 0 < old_ver < 11:
            self._migrate_wht_to_targets()
        if old_ver < 4:
            # v1.4.0 은 기장료에 부가세 10%를 자동으로 더했으나, 기장료가 곧 총 청구액이므로 자동 부가세를 없앤다
            self.conn.execute("UPDATE receivables SET vat = 0 WHERE vat > 0 AND vat = supply / 10")
        if old_ver < 5:
            # 입금을 기장료·조정료로 나눠 기록: 예전 입금액 중 기장료를 넘는 부분은 조정료 입금으로 옮긴다
            self.conn.execute(
                "UPDATE receivables SET"
                " adjust_paid_amount = MIN(paid_amount - (supply + vat), adjust_amount),"
                " adjust_paid_date = paid_date,"
                " paid_amount = (supply + vat)"
                " WHERE adjust_amount > 0 AND paid_amount > (supply + vat)")
        self._set_meta("schema_version", str(SCHEMA_VERSION))

    # ---------------- meta / 비밀번호 ----------------
    def _get_meta(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def _set_meta_default(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)", (key, value))

    def get_setting(self, key: str, default: str = "") -> str:
        v = self._get_meta("setting." + key)
        return default if v is None else v

    def set_setting(self, key: str, value: str) -> None:
        self._set_meta("setting." + key, value)
        self.conn.commit()

    @property
    def has_password(self) -> bool:
        return self._get_meta("kdf_salt") is not None

    @property
    def unlocked(self) -> bool:
        return self._cipher is not None

    def set_password(self, password: str) -> None:
        if self.has_password:
            raise RuntimeError("이미 비밀번호가 설정된 데이터 파일입니다.")
        salt = crypto.new_salt()
        params = {"n": crypto.KDF_N, "r": crypto.KDF_R, "p": crypto.KDF_P}
        key = crypto.derive_key(password, salt, **params)
        cipher = crypto.FieldCipher(key)
        self._set_meta("kdf_salt", base64.b64encode(salt).decode())
        self._set_meta("kdf_params", json.dumps(params))
        self._set_meta("verifier", cipher.make_verifier())
        self.conn.commit()
        self._cipher = cipher

    def unlock(self, password: str) -> bool:
        salt = base64.b64decode(self._get_meta("kdf_salt") or "")
        params = json.loads(self._get_meta("kdf_params") or "{}")
        key = crypto.derive_key(password, salt, **params)
        cipher = crypto.FieldCipher(key)
        if cipher.check_verifier(self._get_meta("verifier") or ""):
            self._cipher = cipher
            return True
        return False

    def _require_cipher(self) -> crypto.FieldCipher:
        if self._cipher is None:
            raise LockedError("잠금 해제되지 않았습니다.")
        return self._cipher

    def close(self) -> None:
        try:
            self.conn.close()
        finally:
            self._cipher = None

    # ---------------- 거래처 ----------------
    @staticmethod
    def _row_to_client(r: sqlite3.Row) -> Client:
        return Client(
            id=r["id"], code=r["code"], biz_no=r["biz_no"], name=r["name"],
            client_type=r["client_type"], address=r["address"], zip_code=r["zip_code"], rep_name=r["rep_name"],
            vat_type=r["vat_type"], status=r["status"], rrn=None, has_rrn=bool(r["has_rrn"]),
            corp_reg_no=r["corp_reg_no"], fiscal_month=r["fiscal_month"],
            bookkeeping_fee=r["bookkeeping_fee"], wht_type=r["wht_type"],
            income_types=json.loads(r["income_types"] or "[]"), memo=r["memo"], joint=bool(r["joint"]),
            created_at=r["created_at"], updated_at=r["updated_at"],
        )

    def list_clients(self) -> list[Client]:
        rows = self.conn.execute(f"SELECT {_CLIENT_COLS} FROM clients").fetchall()
        return [self._row_to_client(r) for r in rows]

    def get_client(self, client_id: int) -> Optional[Client]:
        r = self.conn.execute(f"SELECT {_CLIENT_COLS} FROM clients WHERE id=?", (client_id,)).fetchone()
        return self._row_to_client(r) if r else None

    def get_rrn(self, client_id: int) -> str:
        """복호화된 주민번호(숫자 13자리). 없으면 ""."""
        r = self.conn.execute("SELECT rrn_enc FROM clients WHERE id=?", (client_id,)).fetchone()
        if not r or not r["rrn_enc"]:
            return ""
        return self._require_cipher().decrypt(r["rrn_enc"], aad=b"rrn")

    def biz_no_exists(self, biz_no: str, exclude_id: Optional[int] = None) -> bool:
        r = self.conn.execute("SELECT id FROM clients WHERE biz_no=? AND id IS NOT ?",
                              (biz_no, exclude_id)).fetchone()
        return r is not None

    def code_exists(self, code: str, exclude_id: Optional[int] = None) -> bool:
        r = self.conn.execute("SELECT id FROM clients WHERE code=? AND id IS NOT ?",
                              (code, exclude_id)).fetchone()
        return r is not None

    def all_biz_nos(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT biz_no FROM clients")}

    def all_codes(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT code FROM clients")}

    def _encrypt_rrn(self, rrn: str) -> Optional[str]:
        if not rrn:
            return None
        return self._require_cipher().encrypt(rrn, aad=b"rrn")

    @staticmethod
    def _translate_integrity(e: sqlite3.IntegrityError) -> DuplicateError:
        msg = str(e)
        if "biz_no" in msg:
            return DuplicateError("biz_no", "이미 등록된 사업자번호입니다.")
        if "code" in msg:
            return DuplicateError("code", "이미 사용 중인 거래처코드입니다.")
        return DuplicateError("", f"저장할 수 없습니다: {msg}")

    def _insert_client(self, c: Client) -> int:
        now = _now()
        cur = self.conn.execute(
            "INSERT INTO clients(code, biz_no, name, client_type, address, zip_code, rep_name, vat_type, status,"
            " rrn_enc, corp_reg_no, fiscal_month, bookkeeping_fee, wht_type, income_types, memo, joint,"
            " created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c.code, c.biz_no, c.name, c.client_type, c.address, c.zip_code, c.rep_name, c.vat_type, c.status,
             self._encrypt_rrn(c.rrn or ""), c.corp_reg_no, c.fiscal_month, c.bookkeeping_fee, c.wht_type,
             json.dumps(c.income_types, ensure_ascii=False), c.memo, int(bool(c.joint)), now, now))
        return int(cur.lastrowid)

    def add_client(self, c: Client) -> int:
        """검증을 마친 Client를 등록한다. 중복이면 DuplicateError."""
        try:
            with self.conn:
                return self._insert_client(c)
        except sqlite3.IntegrityError as e:
            raise self._translate_integrity(e) from e

    def update_client(self, c: Client) -> None:
        if c.id is None:
            raise ValueError("id가 없는 거래처는 수정할 수 없습니다.")
        sets = ("code=?, biz_no=?, name=?, client_type=?, address=?, zip_code=?, rep_name=?, vat_type=?, status=?,"
                " corp_reg_no=?, fiscal_month=?, bookkeeping_fee=?, wht_type=?, income_types=?, memo=?, joint=?, updated_at=?")
        params: list = [c.code, c.biz_no, c.name, c.client_type, c.address, c.zip_code, c.rep_name, c.vat_type,
                        c.status, c.corp_reg_no, c.fiscal_month, c.bookkeeping_fee, c.wht_type,
                        json.dumps(c.income_types, ensure_ascii=False), c.memo, int(bool(c.joint)), _now()]
        if c.rrn is not None:  # None 이면 기존 주민번호 유지
            sets += ", rrn_enc=?"
            params.append(self._encrypt_rrn(c.rrn))
        params.append(c.id)
        try:
            with self.conn:
                self.conn.execute(f"UPDATE clients SET {sets} WHERE id=?", params)
        except sqlite3.IntegrityError as e:
            raise self._translate_integrity(e) from e

    def delete_clients(self, client_ids: Iterable[int]) -> int:
        """거래처를 지운다. 그 거래처의 미수·메모·신고 기록도 함께 지워지고, 일정·할 일은 거래처 연결만 풀린다."""
        ids = [int(i) for i in client_ids]
        if not ids:
            return 0
        with self.conn:
            cur = self.conn.executemany("DELETE FROM clients WHERE id=?", [(i,) for i in ids])
            self.conn.executemany("DELETE FROM meta WHERE key LIKE ?",        # 신고 검토 기록
                                  [(f"setting.review.{t}.{i}.%",) for i in ids for t in ("vat", "wht", "corp", "inc")])
        return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else len(ids)

    def add_clients_bulk(self, items: Iterable[tuple[int, Client]]) -> tuple[int, list[tuple[int, str]]]:
        """[(엑셀행번호, Client)] 를 한 건씩 등록. (성공건수, [(행번호, 실패사유)])"""
        ok = 0
        failed: list[tuple[int, str]] = []
        for row_no, c in items:
            try:
                with self.conn:
                    self._insert_client(c)
                ok += 1
            except sqlite3.IntegrityError as e:
                failed.append((row_no, str(self._translate_integrity(e))))
        return ok, failed

    # ---------------- 일정 ----------------
    @staticmethod
    def _row_to_event(r) -> Event:
        return Event(id=r["id"], date=r["date"], time=r["time"], title=r["title"],
                     client_id=r["client_id"], memo=r["memo"], end_date=r["end_date"], kind=r["kind"],
                     repeat=r["repeat"], repeat_until=r["repeat_until"])

    def list_events(self, start: str, end: str) -> list[Event]:
        """기간(start~end, YYYY-MM-DD)과 겹칠 수 있는 일정 원본 목록 (반복 일정 포함, 펼치지 않음)."""
        margin = (date.fromisoformat(start) - timedelta(days=7)).isoformat()  # 주말 이월 여유
        rows = self.conn.execute(
            "SELECT * FROM events WHERE date <= ? AND ("
            " (repeat = '' AND (CASE WHEN end_date = '' THEN date ELSE end_date END) >= ?)"
            " OR (repeat != '' AND (repeat_until = '' OR repeat_until >= ?)))"
            " ORDER BY date, time = '' DESC, time, id", (end, margin, margin)).fetchall()
        return [self._row_to_event(r) for r in rows]

    def event_occurrences(self, start: date, end: date) -> list:
        """기간 안의 일정 발생(반복 펼침, 신고기한 주말 이월 적용) 목록."""
        return recurrence.expand(self.list_events(start.isoformat(), end.isoformat()), start, end)

    def get_event(self, event_id: int) -> Optional[Event]:
        r = self.conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return self._row_to_event(r) if r else None

    def save_event(self, e: Event) -> int:
        now = _now()
        with self.conn:
            if e.id is None:
                cur = self.conn.execute(
                    "INSERT INTO events(date, time, title, client_id, memo, created_at, updated_at,"
                    " end_date, kind, repeat, repeat_until) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (e.date, e.time, e.title, e.client_id, e.memo, now, now,
                     e.end_date, e.kind, e.repeat, e.repeat_until))
                e.id = int(cur.lastrowid)
            else:
                self.conn.execute(
                    "UPDATE events SET date=?, time=?, title=?, client_id=?, memo=?, updated_at=?,"
                    " end_date=?, kind=?, repeat=?, repeat_until=? WHERE id=?",
                    (e.date, e.time, e.title, e.client_id, e.memo, now,
                     e.end_date, e.kind, e.repeat, e.repeat_until, e.id))
        return e.id

    def delete_event(self, event_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE id=?", (event_id,))

    # ---------------- 할 일 ----------------
    @staticmethod
    def _row_to_task(r) -> Task:
        return Task(id=r["id"], title=r["title"], due_date=r["due_date"], done=bool(r["done"]),
                    client_id=r["client_id"], memo=r["memo"], created_at=r["created_at"],
                    done_at=r["done_at"])

    def list_tasks(self) -> list[Task]:
        rows = self.conn.execute(
            "SELECT * FROM tasks ORDER BY done, due_date = '', due_date, id").fetchall()
        return [self._row_to_task(r) for r in rows]

    def save_task(self, t: Task) -> int:
        now = _now()
        with self.conn:
            if t.id is None:
                cur = self.conn.execute(
                    "INSERT INTO tasks(title, due_date, done, client_id, memo, created_at, updated_at, done_at)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (t.title, t.due_date, int(t.done), t.client_id, t.memo, now, now, now if t.done else ""))
                t.id = int(cur.lastrowid)
            else:
                self.conn.execute(
                    "UPDATE tasks SET title=?, due_date=?, done=?, client_id=?, memo=?, updated_at=? WHERE id=?",
                    (t.title, t.due_date, int(t.done), t.client_id, t.memo, now, t.id))
        return t.id

    def set_task_done(self, task_id: int, done: bool) -> None:
        now = _now()
        with self.conn:
            self.conn.execute("UPDATE tasks SET done=?, done_at=?, updated_at=? WHERE id=?",
                              (int(done), now if done else "", now, task_id))

    def delete_task(self, task_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))

    # ---------------- 미수관리 ----------------
    @staticmethod
    def _row_to_recv(r) -> Receivable:
        return Receivable(id=r["id"], client_id=r["client_id"], month=r["month"], supply=r["supply"], vat=r["vat"],
                          invoice_issued=bool(r["invoice_issued"]), invoice_date=r["invoice_date"],
                          paid_amount=r["paid_amount"], paid_date=r["paid_date"], memo=r["memo"],
                          adjust_amount=r["adjust_amount"], adjust_invoice_issued=bool(r["adjust_invoice_issued"]),
                          adjust_invoice_date=r["adjust_invoice_date"],
                          adjust_paid_amount=r["adjust_paid_amount"], adjust_paid_date=r["adjust_paid_date"])

    def list_receivables(self, month: str = "", until_month: str = "") -> list[Receivable]:
        """month 를 주면 그 달만, until_month 를 주면 그 달까지(포함) 전부."""
        if month:
            rows = self.conn.execute("SELECT * FROM receivables WHERE month=? ORDER BY id", (month,))
        elif until_month:
            rows = self.conn.execute("SELECT * FROM receivables WHERE month<=? ORDER BY month, id", (until_month,))
        else:
            rows = self.conn.execute("SELECT * FROM receivables ORDER BY month, id")
        return [self._row_to_recv(r) for r in rows.fetchall()]

    def save_receivable(self, r: Receivable) -> int:
        now = _now()
        with self.conn:
            self.conn.execute(
                "INSERT INTO receivables(client_id, month, supply, vat, invoice_issued, invoice_date, paid_amount,"
                " paid_date, memo, created_at, updated_at, adjust_amount, adjust_invoice_issued,"
                " adjust_invoice_date, adjust_paid_amount, adjust_paid_date)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(client_id, month) DO UPDATE SET supply=excluded.supply, vat=excluded.vat,"
                " invoice_issued=excluded.invoice_issued, invoice_date=excluded.invoice_date,"
                " paid_amount=excluded.paid_amount, paid_date=excluded.paid_date, memo=excluded.memo,"
                " updated_at=excluded.updated_at, adjust_amount=excluded.adjust_amount,"
                " adjust_invoice_issued=excluded.adjust_invoice_issued,"
                " adjust_invoice_date=excluded.adjust_invoice_date,"
                " adjust_paid_amount=excluded.adjust_paid_amount, adjust_paid_date=excluded.adjust_paid_date",
                (r.client_id, r.month, r.supply, r.vat, int(r.invoice_issued), r.invoice_date, r.paid_amount,
                 r.paid_date, r.memo, now, now, r.adjust_amount, int(r.adjust_invoice_issued),
                 r.adjust_invoice_date, r.adjust_paid_amount, r.adjust_paid_date))
            row = self.conn.execute("SELECT id FROM receivables WHERE client_id=? AND month=?",
                                    (r.client_id, r.month)).fetchone()
        r.id = int(row["id"])
        return r.id

    def delete_receivable(self, client_id: int, month: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM receivables WHERE client_id=? AND month=?", (client_id, month))

    # ---------------- 신고대리 미수 내역 ----------------
    @staticmethod
    def _row_to_agency(r) -> AgencyFee:
        return AgencyFee(id=r["id"], month=r["month"], client_id=r["client_id"], name=r["name"],
                         rep_name=r["rep_name"], fee=r["fee"], invoice_issued=bool(r["invoice_issued"]),
                         invoice_date=r["invoice_date"], paid_date=r["paid_date"], paid_amount=r["paid_amount"],
                         memo=r["memo"])

    def list_agency_fees(self, month: str = "", until_month: str = "") -> list[AgencyFee]:
        """month 를 주면 그 달만, until_month 를 주면 그 달까지(포함) 전부."""
        if month:
            rows = self.conn.execute("SELECT * FROM agency_fees WHERE month=? ORDER BY id", (month,))
        elif until_month:
            rows = self.conn.execute("SELECT * FROM agency_fees WHERE month<=? ORDER BY month, id", (until_month,))
        else:
            rows = self.conn.execute("SELECT * FROM agency_fees ORDER BY month, id")
        return [self._row_to_agency(r) for r in rows.fetchall()]

    def save_agency_fee(self, a: AgencyFee) -> int:
        now = _now()
        vals = (a.month, a.client_id, a.name.strip(), a.rep_name.strip(), a.fee, int(a.invoice_issued),
                a.invoice_date, a.paid_date, a.paid_amount, a.memo)
        with self.conn:
            if a.id is None:
                cur = self.conn.execute(
                    "INSERT INTO agency_fees(month, client_id, name, rep_name, fee, invoice_issued, invoice_date,"
                    " paid_date, paid_amount, memo, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    vals + (now, now))
                a.id = int(cur.lastrowid)
            else:
                self.conn.execute(
                    "UPDATE agency_fees SET month=?, client_id=?, name=?, rep_name=?, fee=?, invoice_issued=?,"
                    " invoice_date=?, paid_date=?, paid_amount=?, memo=?, updated_at=? WHERE id=?",
                    vals + (now, a.id))
        return a.id

    def delete_agency_fee(self, fee_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM agency_fees WHERE id=?", (fee_id,))

    # ---------------- 거래처 메모 ----------------
    @staticmethod
    def _row_to_memo(r) -> ClientMemo:
        return ClientMemo(id=r["id"], client_id=r["client_id"], memo_date=r["memo_date"], content=r["content"],
                          pinned=bool(r["pinned"]), important=bool(r["important"]),
                          created_at=r["created_at"], updated_at=r["updated_at"])

    def list_memos(self, client_id: Optional[int] = None) -> list[ClientMemo]:
        """client_id 를 주면 그 거래처 메모만, 없으면 전체. (화면 순서는 core.memos.sort_memos)"""
        if client_id is None:
            rows = self.conn.execute("SELECT * FROM client_memos ORDER BY memo_date DESC, id DESC")
        else:
            rows = self.conn.execute("SELECT * FROM client_memos WHERE client_id=? ORDER BY memo_date DESC, id DESC",
                                     (client_id,))
        return [self._row_to_memo(r) for r in rows.fetchall()]

    def memo_counts(self) -> dict[int, int]:
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT client_id, COUNT(*) FROM client_memos GROUP BY client_id").fetchall()}

    def save_memo(self, m: ClientMemo) -> int:
        """저장. 고정 메모는 거래처마다 3개까지 (넘으면 PinLimitError, 저장하지 않음)."""
        from .memos import MAX_PINNED, PinLimitError
        now = _now()
        if m.pinned:
            n = self.conn.execute("SELECT COUNT(*) FROM client_memos WHERE client_id=? AND pinned=1 AND id IS NOT ?",
                                  (m.client_id, m.id)).fetchone()[0]
            if n >= MAX_PINNED:
                raise PinLimitError(f"고정 메모는 거래처마다 {MAX_PINNED}개까지 둘 수 있습니다.")
        with self.conn:
            if m.id is None:
                cur = self.conn.execute(
                    "INSERT INTO client_memos(client_id, memo_date, content, pinned, important, created_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (m.client_id, m.memo_date, m.content, int(m.pinned), int(m.important), now, now))
                m.id = int(cur.lastrowid)
                m.created_at = now
            else:
                self.conn.execute(
                    "UPDATE client_memos SET client_id=?, memo_date=?, content=?, pinned=?, important=?, updated_at=?"
                    " WHERE id=?", (m.client_id, m.memo_date, m.content, int(m.pinned), int(m.important), now, m.id))
            m.updated_at = now
        return m.id

    def delete_memo(self, memo_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM client_memos WHERE id=?", (memo_id,))

    # ---------------- 신고관리 완료 체크 ----------------
    def done_filings(self) -> dict[tuple[int, str], str]:
        """(거래처 id, 신고 키) → 완료한 날."""
        return {(r[0], r[1]): r[2] for r in self.conn.execute(
            "SELECT client_id, filing_key, done_date FROM filing_checks").fetchall()}

    def set_filing_done(self, client_id: int, key: str, done: bool, when: str = "") -> None:
        with self.conn:
            if done:
                self.conn.execute("INSERT INTO filing_checks(client_id, filing_key, done_date) VALUES(?,?,?)"
                                  " ON CONFLICT(client_id, filing_key) DO UPDATE SET done_date=excluded.done_date",
                                  (client_id, key, when or date.today().isoformat()))
            else:
                self.conn.execute("DELETE FROM filing_checks WHERE client_id=? AND filing_key=?", (client_id, key))

    # ---------------- 원천세 (급여일 · 월별 체크) ----------------
    def wht_paydays(self) -> dict[int, str]:
        return {r[0]: r[1] for r in self.conn.execute("SELECT client_id, pay_day FROM wht_paydays").fetchall()}

    def set_wht_payday(self, client_id: int, pay_day: str) -> None:
        with self.conn:
            if pay_day:
                self.conn.execute("INSERT INTO wht_paydays(client_id, pay_day) VALUES(?,?)"
                                  " ON CONFLICT(client_id) DO UPDATE SET pay_day=excluded.pay_day", (client_id, pay_day))
            else:
                self.conn.execute("DELETE FROM wht_paydays WHERE client_id=?", (client_id,))

    def wht_records(self, month: str) -> dict[int, WhtRecord]:
        out = {}
        for r in self.conn.execute("SELECT * FROM wht_records WHERE month=?", (month,)).fetchall():
            out[r["client_id"]] = WhtRecord(client_id=r["client_id"], month=r["month"],
                                            kinds=[k for k in r["kinds"].split(",") if k],
                                            filed=bool(r["filed"]), delivered=bool(r["delivered"]),
                                            paid=bool(r["paid"]), memo=r["memo"])
        return out

    def save_wht_record(self, w: WhtRecord) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO wht_records(client_id, month, kinds, filed, delivered, paid, memo, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(client_id, month) DO UPDATE SET kinds=excluded.kinds,"
                " filed=excluded.filed, delivered=excluded.delivered, paid=excluded.paid, memo=excluded.memo,"
                " updated_at=excluded.updated_at",
                (w.client_id, w.month, ",".join(w.kinds), int(w.filed), int(w.delivered), int(w.paid), w.memo,
                 _now()))

    # ---------------- 신고 리스트 (세목별 대상 업체 · 월별 기록) ----------------
    def _migrate_wht_to_targets(self) -> None:
        """v1.17 원천세 화면(원천세 신고유형으로 대상 추산)에서 쓰던 대상·급여일·체크를 신고 리스트로 옮긴다 (한 번만)."""
        now = _now()
        pays = {r[0]: r[1] for r in self.conn.execute("SELECT client_id, pay_day FROM wht_paydays").fetchall()}
        ids = {r[0] for r in self.conn.execute(
            "SELECT id FROM clients WHERE status IN ('기장', '신고대리') AND wht_type != '신고안함'").fetchall()}
        ids |= {r[0] for r in self.conn.execute("SELECT DISTINCT client_id FROM wht_records").fetchall()}
        ids |= set(pays)
        for cid in sorted(ids):
            have = self.conn.execute("SELECT id FROM filing_targets WHERE tax='원천세' AND client_id=?",
                                     (cid,)).fetchone()
            if have is None:
                cur = self.conn.execute("INSERT INTO filing_targets(tax, client_id, pay_day, created_at)"
                                        " VALUES('원천세', ?, ?, ?)", (cid, pays.get(cid, ""), now))
                tid = cur.lastrowid
            else:
                tid = have[0]
            for r in self.conn.execute("SELECT * FROM wht_records WHERE client_id=?", (cid,)).fetchall():
                self.conn.execute(
                    "INSERT OR IGNORE INTO filing_records(target_id, month, kinds, filed, delivered, paid, memo,"
                    " updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (tid, r["month"], r["kinds"], r["filed"], r["delivered"], r["paid"], r["memo"], now))

    @staticmethod
    def _row_to_target(r) -> FilingTarget:
        return FilingTarget(id=r["id"], tax=r["tax"], client_id=r["client_id"], name=r["name"],
                            rep_name=r["rep_name"], pay_day=r["pay_day"], memo=r["memo"])

    def list_filing_targets(self, tax: Optional[str] = None) -> list[FilingTarget]:
        if tax:
            rows = self.conn.execute("SELECT * FROM filing_targets WHERE tax=? ORDER BY id", (tax,))
        else:
            rows = self.conn.execute("SELECT * FROM filing_targets ORDER BY tax, id")
        return [self._row_to_target(r) for r in rows.fetchall()]

    def save_filing_target(self, t: FilingTarget) -> int:
        with self.conn:
            if t.id is None:
                cur = self.conn.execute(
                    "INSERT INTO filing_targets(tax, client_id, name, rep_name, pay_day, memo, created_at)"
                    " VALUES(?,?,?,?,?,?,?)", (t.tax, t.client_id, t.name.strip(), t.rep_name.strip(), t.pay_day,
                                               t.memo, _now()))
                t.id = int(cur.lastrowid)
            else:
                self.conn.execute("UPDATE filing_targets SET tax=?, client_id=?, name=?, rep_name=?, pay_day=?, memo=?"
                                  " WHERE id=?", (t.tax, t.client_id, t.name.strip(), t.rep_name.strip(), t.pay_day,
                                                  t.memo, t.id))
        return t.id

    def delete_filing_target(self, target_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM filing_targets WHERE id=?", (target_id,))

    def client_filing_taxes(self, client_id: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT tax FROM filing_targets WHERE client_id=?", (client_id,)).fetchall()]

    def set_client_filing_taxes(self, client_id: int, taxes: list[str]) -> None:
        """거래처 화면의 '신고 대상' 체크: 체크한 세목 리스트에 넣고, 체크를 푼 세목에서는 뺀다."""
        have = set(self.client_filing_taxes(client_id))
        want = set(taxes)
        with self.conn:
            for tax in want - have:
                self.conn.execute("INSERT INTO filing_targets(tax, client_id, created_at) VALUES(?,?,?)",
                                  (tax, client_id, _now()))
            for tax in have - want:
                self.conn.execute("DELETE FROM filing_targets WHERE tax=? AND client_id=?", (tax, client_id))

    def filing_records(self, month: str) -> dict[int, FilingRecord]:
        out = {}
        for r in self.conn.execute("SELECT * FROM filing_records WHERE month=?", (month,)).fetchall():
            out[r["target_id"]] = FilingRecord(target_id=r["target_id"], month=r["month"],
                                               kinds=[k for k in r["kinds"].split(",") if k],
                                               filed=bool(r["filed"]), delivered=bool(r["delivered"]),
                                               paid=bool(r["paid"]), excluded=bool(r["skipped"]), memo=r["memo"],
                                               pay_amount=int(r["pay_amount"] or 0),
                                               prepaid_amount=int(r["prepaid_amount"] or 0))
        return out

    def save_filing_record(self, f: FilingRecord) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO filing_records(target_id, month, kinds, filed, delivered, paid, skipped, memo,"
                " updated_at, pay_amount, prepaid_amount) VALUES(?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(target_id, month) DO UPDATE SET"
                " kinds=excluded.kinds, filed=excluded.filed, delivered=excluded.delivered, paid=excluded.paid,"
                " skipped=excluded.skipped, memo=excluded.memo, updated_at=excluded.updated_at,"
                " pay_amount=excluded.pay_amount, prepaid_amount=excluded.prepaid_amount",
                (f.target_id, f.month, ",".join(f.kinds), int(f.filed), int(f.delivered), int(f.paid),
                 int(f.excluded), f.memo, _now(), int(f.pay_amount or 0), int(f.prepaid_amount or 0)))
