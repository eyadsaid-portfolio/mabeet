"""Demo data for the Mabeet film: one chalet, a month of real-looking bookings."""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone

import db

UTC = timezone.utc


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def reset(path: str | None = None) -> None:
    if path and os.path.exists(path):
        os.remove(path)
    for suffix in ("-wal", "-shm"):
        if path and os.path.exists(path + suffix):
            os.remove(path + suffix)


def seed(path: str | None = None, *, short_hold_nights=("2026-12-12", "2026-12-13"),
         short_hold_seconds=18) -> None:
    reset(path or db.DB_PATH)
    db.init_db(path)
    conn = db.connect(path)
    now = datetime.now(UTC)
    conn.execute(
        "INSERT INTO chalet(id, name, area, base_price, weekend_price, cleaning_fee, wallet_number)"
        " VALUES (1, 'شاليه مارينا ٢', 'العلمين · الساحل الشمالي', 2500, 3200, 500, '01012345678')"
    )

    def booking(code, name, phone, checkin, checkout, status, ref=None, expires=None, created=None):
        d1, d2 = date.fromisoformat(checkin), date.fromisoformat(checkout)
        nights = db.nights_between(d1, d2)
        amount = sum(db.night_price(conn.execute("SELECT * FROM chalet WHERE id=1").fetchone(), n) for n in nights) + 500
        cur = conn.execute(
            """INSERT INTO booking(code, chalet_id, guest_name, guest_phone, checkin, checkout, nights,
                                   amount, status, reference, hold_expires_at, created_at, updated_at)
               VALUES (?,1,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, name, phone, checkin, checkout, len(nights), amount, status, ref,
             expires, created or iso(now - timedelta(days=2)), iso(now - timedelta(days=2))),
        )
        bid = cur.lastrowid
        for n in nights:
            conn.execute("INSERT INTO booking_night(chalet_id, night, booking_id) VALUES (1,?,?)",
                         (n.isoformat(), bid))
        return bid

    booking("MB-8AD49FC7", "ياسمين عبد الله", "01098765432", "2026-12-16", "2026-12-18", "confirmed", "8812440")
    booking("MB-2C71B0E4", "محمود شعبان", "01223344556", "2026-12-21", "2026-12-23", "confirmed", "8812011")
    booking("MB-5E93AA17", "سارة فتحي", "01115566778", "2026-12-29", "2026-12-31", "confirmed", "8812765")
    booking("MB-71B4C0D9", "أحمد الجندي", "01004455667", "2026-12-04", "2026-12-06", "confirmed", "8811990")
    booking("MB-9F2E6D31", "منى رأفت", "01066554433", "2026-12-24", "2026-12-26", "held",
            expires=iso(now + timedelta(minutes=11)))
    booking("MB-3D80F5A2", "كريم الصياد", "01277889900", "2026-12-26", "2026-12-28", "awaiting", "8813042")
    # a hold that started 15 minutes ago: its last seconds are what the film shows
    booking("MB-6A10C7F8", "نور حسن", "01011223344", "2026-12-12", "2026-12-14", "held",
            expires=iso(now + timedelta(seconds=short_hold_seconds)),
            created=iso(now - timedelta(minutes=15)))
    conn.close()


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else None
    seed(path)
    print("seeded", path or db.DB_PATH)
