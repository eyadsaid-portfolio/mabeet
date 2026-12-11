"""Database layer for Mabeet: one chalet, one SQLite file.

The one rule this app exists for lives in the schema, not in the page:
booking_night has PRIMARY KEY (chalet_id, night), so the database itself
refuses to sell the same night twice.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

DB_PATH = os.environ.get("MABEET_DB", os.path.join(os.path.dirname(__file__), "data", "mabeet.sqlite3"))
HOLD_MINUTES = int(os.environ.get("MABEET_HOLD_MINUTES", "15"))
CAIRO = timezone(timedelta(hours=2))

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS chalet (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    area          TEXT NOT NULL,
    base_price    INTEGER NOT NULL,
    weekend_price INTEGER NOT NULL,
    cleaning_fee  INTEGER NOT NULL,
    wallet_number TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS booking (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT NOT NULL UNIQUE,
    chalet_id       INTEGER NOT NULL REFERENCES chalet(id),
    guest_name      TEXT NOT NULL,
    guest_phone     TEXT NOT NULL,
    checkin         TEXT NOT NULL,
    checkout        TEXT NOT NULL,
    nights          INTEGER NOT NULL,
    amount          INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('held','awaiting','confirmed','cancelled','expired')),
    reference       TEXT,
    hold_expires_at TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS booking_night (
    chalet_id  INTEGER NOT NULL,
    night      TEXT NOT NULL,
    booking_id INTEGER NOT NULL,
    PRIMARY KEY (chalet_id, night)
);

CREATE TABLE IF NOT EXISTS booking_event (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL,
    action     TEXT NOT NULL,
    actor      TEXT NOT NULL,
    note       TEXT,
    at         TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS booking_reference_active
    ON booking(chalet_id, reference)
    WHERE reference IS NOT NULL AND status IN ('awaiting','confirmed');

CREATE INDEX IF NOT EXISTS booking_status ON booking(chalet_id, status);
"""


class BookingError(Exception):
    """A refusal the guest or the owner can read."""


class NightsTaken(BookingError):
    def __init__(self, taken):
        self.taken = sorted(taken)
        super().__init__("الليالي دي محجوزة: " + "، ".join(self.taken))


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def init_db(path: str | None = None) -> None:
    os.makedirs(os.path.dirname(path or DB_PATH), exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    """One write transaction, taken with BEGIN IMMEDIATE so two guests queue."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def chalet(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM chalet WHERE id=1").fetchone()
    if row is None:
        raise BookingError("الشاليه مش متسجل في قاعدة البيانات")
    return row


def night_price(ch: sqlite3.Row, night: date) -> int:
    """Thursday and Friday nights are the weekend rate."""
    return ch["weekend_price"] if night.weekday() in (3, 4) else ch["base_price"]


def nights_between(checkin: date, checkout: date) -> list[date]:
    out, d = [], checkin
    while d < checkout:
        out.append(d)
        d += timedelta(days=1)
    return out


def price_for(ch: sqlite3.Row, nights: list[date]) -> tuple[int, list[tuple[str, int]]]:
    rows = [(n.isoformat(), night_price(ch, n)) for n in nights]
    return sum(p for _, p in rows) + ch["cleaning_fee"], rows


def expire_stale(conn: sqlite3.Connection) -> int:
    """Free the nights of every hold whose time ran out. Called inside a write txn."""
    stamp = iso(now_utc())
    rows = conn.execute(
        "SELECT id FROM booking WHERE status IN ('held','awaiting') AND hold_expires_at IS NOT NULL AND hold_expires_at <= ?",
        (stamp,),
    ).fetchall()
    for r in rows:
        conn.execute("DELETE FROM booking_night WHERE booking_id=?", (r["id"],))
        conn.execute("UPDATE booking SET status='expired', updated_at=? WHERE id=?", (stamp, r["id"]))
        conn.execute(
            "INSERT INTO booking_event(booking_id, action, actor, note, at) VALUES (?,?,?,?,?)",
            (r["id"], "expired", "system", "انتهى وقت الحجز المؤقت", stamp),
        )
    return len(rows)


def taken_nights(conn: sqlite3.Connection, chalet_id: int, nights: list[str]) -> list[str]:
    if not nights:
        return []
    marks = ",".join("?" * len(nights))
    rows = conn.execute(
        f"SELECT night FROM booking_night WHERE chalet_id=? AND night IN ({marks})",
        [chalet_id, *nights],
    ).fetchall()
    return [r["night"] for r in rows]


def availability(conn: sqlite3.Connection, chalet_id: int, start: date, end: date) -> dict[str, str]:
    """night -> 'booked' | 'held' | 'free' for the window."""
    rows = conn.execute(
        """SELECT n.night AS night, b.status AS status
             FROM booking_night n JOIN booking b ON b.id = n.booking_id
            WHERE n.chalet_id=? AND n.night >= ? AND n.night < ?""",
        (chalet_id, start.isoformat(), end.isoformat()),
    ).fetchall()
    out = {}
    for r in rows:
        out[r["night"]] = "held" if r["status"] in ("held", "awaiting") else "booked"
    return out


def new_code() -> str:
    return "MB-" + uuid.uuid4().hex[:8].upper()


def create_hold(conn: sqlite3.Connection, chalet_id: int, name: str, phone: str,
                checkin: date, checkout: date) -> str:
    """Create the hold and take the nights. All or nothing."""
    nights = nights_between(checkin, checkout)
    if not nights:
        raise BookingError("اختار ليلة دخول وليلة خروج بعدها")
    if checkin < date.today():
        raise BookingError("الليالي دي عدت")
    ch = chalet(conn)
    amount, _ = price_for(ch, nights)
    stamp = now_utc()
    with transaction(conn):
        expire_stale(conn)
        clash = taken_nights(conn, chalet_id, [n.isoformat() for n in nights])
        if clash:
            raise NightsTaken(clash)
        code = new_code()
        cur = conn.execute(
            """INSERT INTO booking(code, chalet_id, guest_name, guest_phone, checkin, checkout,
                                   nights, amount, status, hold_expires_at, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?, 'held', ?, ?, ?)""",
            (code, chalet_id, name, phone, checkin.isoformat(), checkout.isoformat(),
             len(nights), amount, iso(stamp + timedelta(minutes=HOLD_MINUTES)), iso(stamp), iso(stamp)),
        )
        booking_id = cur.lastrowid
        try:
            conn.executemany(
                "INSERT INTO booking_night(chalet_id, night, booking_id) VALUES (?,?,?)",
                [(chalet_id, n.isoformat(), booking_id) for n in nights],
            )
        except sqlite3.IntegrityError:
            raise NightsTaken([n.isoformat() for n in nights])
        conn.execute(
            "INSERT INTO booking_event(booking_id, action, actor, note, at) VALUES (?,?,?,?,?)",
            (booking_id, "held", "guest", f"{len(nights)} ليالي", iso(stamp)),
        )
    return code


def by_code(conn: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM booking WHERE code=?", (code,)).fetchone()


def submit_reference(conn: sqlite3.Connection, code: str, reference: str) -> None:
    ref = reference.strip()
    if not (6 <= len(ref) <= 40):
        raise BookingError("رقم العملية لازم يكون من 6 لـ 40 حرف أو رقم")
    stamp = now_utc()
    with transaction(conn):
        expire_stale(conn)
        row = by_code(conn, code)
        if row is None:
            raise BookingError("الحجز مش موجود")
        if row["status"] == "expired":
            raise BookingError("وقت الحجز ده انتهى ورجعت الليالي متاحة تاني")
        if row["status"] not in ("held", "awaiting"):
            raise BookingError("الحجز ده مش في مرحلة الدفع")
        dup = conn.execute(
            "SELECT code FROM booking WHERE chalet_id=? AND reference=? AND status IN ('awaiting','confirmed') AND code<>?",
            (row["chalet_id"], ref, code),
        ).fetchone()
        if dup is not None:
            raise BookingError("رقم العملية ده مسجل على حجز تاني")
        conn.execute(
            "UPDATE booking SET reference=?, status='awaiting', updated_at=? WHERE id=?",
            (ref, iso(stamp), row["id"]),
        )
        conn.execute(
            "INSERT INTO booking_event(booking_id, action, actor, note, at) VALUES (?,?,?,?,?)",
            (row["id"], "reference", "guest", ref, iso(stamp)),
        )


def confirm(conn: sqlite3.Connection, code: str, actor: str = "owner") -> sqlite3.Row:
    stamp = now_utc()
    with transaction(conn):
        expire_stale(conn)
        row = by_code(conn, code)
        if row is None:
            raise BookingError("الحجز مش موجود")
        if row["status"] == "expired":
            raise BookingError("وقت الحجز انتهى، مش ممكن يتأكد")
        if row["status"] == "confirmed":
            raise BookingError("الحجز ده متأكد أصلاً")
        if row["status"] != "awaiting":
            raise BookingError("الحجز لسه مستني رقم عملية التحويل")
        conn.execute(
            "UPDATE booking SET status='confirmed', hold_expires_at=NULL, updated_at=? WHERE id=?",
            (iso(stamp), row["id"]),
        )
        conn.execute(
            "INSERT INTO booking_event(booking_id, action, actor, note, at) VALUES (?,?,?,?,?)",
            (row["id"], "confirmed", actor, None, iso(stamp)),
        )
    return by_code(conn, code)


def cancel(conn: sqlite3.Connection, code: str, actor: str = "owner") -> None:
    stamp = now_utc()
    with transaction(conn):
        row = by_code(conn, code)
        if row is None:
            raise BookingError("الحجز مش موجود")
        if row["status"] == "cancelled":
            raise BookingError("الحجز ده ملغي أصلاً")
        conn.execute("DELETE FROM booking_night WHERE booking_id=?", (row["id"],))
        conn.execute("UPDATE booking SET status='cancelled', updated_at=? WHERE id=?", (iso(stamp), row["id"]))
        conn.execute(
            "INSERT INTO booking_event(booking_id, action, actor, note, at) VALUES (?,?,?,?,?)",
            (row["id"], "cancelled", actor, None, iso(stamp)),
        )


def dashboard(conn: sqlite3.Connection) -> dict:
    with transaction(conn):
        expire_stale(conn)
    rows = conn.execute(
        "SELECT * FROM booking WHERE status IN ('held','awaiting','confirmed') ORDER BY created_at DESC"
    ).fetchall()
    awaiting = [r for r in rows if r["status"] == "awaiting"]
    held = [r for r in rows if r["status"] == "held"]
    confirmed = [r for r in rows if r["status"] == "confirmed"]
    month = now_utc().astimezone(CAIRO).strftime("%Y-%m")
    total = sum(r["amount"] for r in confirmed if r["created_at"][:7] == month) if month else 0
    # confirmed money counted by check-in month, which is what the owner means
    total = sum(r["amount"] for r in confirmed if r["checkin"][:7] == month)
    return {"awaiting": awaiting, "held": held, "confirmed": confirmed, "month_total": total}


def whatsapp_message(row: sqlite3.Row, ch: sqlite3.Row) -> str:
    return (
        f"أهلاً {row['guest_name']}،\n"
        f"حجزك في {ch['name']} اتأكد.\n"
        f"من {fmt_date(row['checkin'])} إلى {fmt_date(row['checkout'])} — {row['nights']} ليالي.\n"
        f"المبلغ {row['amount']:,} جنيه، واصل التحويل.\n"
        f"رقم الحجز: {row['code']}\n"
        f"لو حصل أي تغيير كلمنا على الرقم ده."
    )


AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def fmt_date(value: str) -> str:
    d = date.fromisoformat(value)
    return f"{d.day} {AR_MONTHS[d.month - 1]}"
