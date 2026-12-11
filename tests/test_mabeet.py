"""The checks that matter to an owner, run against the real server.

    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import http.client
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="mabeet-test-")
os.environ["MABEET_DB"] = os.path.join(TMP, "test.sqlite3")
os.environ["MABEET_HOLD_MINUTES"] = "15"
os.environ["MABEET_OWNER_USER"] = "owner"
os.environ["MABEET_OWNER_PASS"] = "test-pass"

import app  # noqa: E402
import db  # noqa: E402

UTC = timezone.utc


def day(offset):
    return (datetime.now(db.CAIRO).date() + timedelta(days=offset)).isoformat()


class ServerCase(unittest.TestCase):
    server = None
    port = None

    @classmethod
    def setUpClass(cls):
        db.init_db()
        cls.server = app.make_server(port=0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        app.RATE.clear()
        conn = db.connect()
        conn.execute("DELETE FROM booking_night")
        conn.execute("DELETE FROM booking_event")
        conn.execute("DELETE FROM booking")
        conn.execute("DELETE FROM chalet")
        conn.execute(
            "INSERT INTO chalet(id,name,area,base_price,weekend_price,cleaning_fee,wallet_number)"
            " VALUES (1,'شاليه مارينا ٢','العلمين',2500,3200,500,'01012345678')"
        )
        conn.close()

    # ---- helpers ----
    def request(self, method, path, form=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        body = urllib.parse.urlencode(form or {})
        hdrs = {"Content-Type": "application/x-www-form-urlencoded"} if form is not None else {}
        hdrs.update(headers or {})
        conn.request(method, path, body=body if form is not None else None, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8")
        out = (resp.status, data, dict((k.lower(), v) for k, v in resp.getheaders()))
        conn.close()
        return out

    def hold(self, name="ياسمين عبد الله", phone="01098765432", checkin=None, checkout=None, **extra):
        form = {"name": name, "phone": phone,
                "checkin": checkin or day(20), "checkout": checkout or day(22)}
        form.update(extra)
        return self.request("POST", "/hold", form)

    def hold_code(self, **kw):
        status, _, headers = self.hold(**kw)
        self.assertEqual(status, 303, headers)
        return headers["location"].rsplit("/", 1)[-1]

    def owner_cookie(self):
        status, _, headers = self.request("POST", "/owner/login",
                                          {"username": "owner", "password": "test-pass"})
        self.assertEqual(status, 303)
        return headers["set-cookie"].split(";")[0]

    def row(self, code):
        conn = db.connect()
        r = conn.execute("SELECT * FROM booking WHERE code=?", (code,)).fetchone()
        conn.close()
        return r


class TestCalendar(ServerCase):
    def test_calendar_lists_prices_and_free_nights(self):
        status, body, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('class="cal-cell day is-free"', body)
        self.assertIn("متاح", body)

    def test_a_taken_night_shows_as_booked(self):
        code = self.hold_code(checkin=day(40), checkout=day(41))
        conn = db.connect()
        conn.execute("UPDATE booking SET status='confirmed' WHERE code=?", (code,))
        conn.close()
        self.assertIn("is-booked", self.request("GET", "/")[1])


class TestMoney(ServerCase):
    def test_price_sent_from_the_browser_is_ignored(self):
        code = self.hold_code(amount="1", total="1", price="1")
        row = self.row(code)
        conn = db.connect()
        ch = db.chalet(conn)
        nights = db.nights_between(datetime.fromisoformat(row["checkin"]).date(),
                                   datetime.fromisoformat(row["checkout"]).date())
        expected = sum(db.night_price(ch, n) for n in nights) + ch["cleaning_fee"]
        conn.close()
        self.assertEqual(row["amount"], expected)

    def test_bad_phone_is_refused(self):
        status, body, _ = self.hold(phone="12345")
        self.assertEqual(status, 200)
        self.assertIn("رقم الموبايل مش مظبوط", body)

    def test_checkout_must_be_after_checkin(self):
        status, body, _ = self.hold(checkin=day(30), checkout=day(30))
        self.assertIn("بعد ليلة الدخول", body)


class TestTheRule(ServerCase):
    def test_ten_guests_same_two_nights_only_one_wins(self):
        results = []
        lock = threading.Lock()
        a, b = day(60), day(62)

        def attempt(i):
            status, _, _ = self.hold(name=f"ضيف {i}", checkin=a, checkout=b)
            with lock:
                results.append(status)

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(303), 1, results)
        self.assertEqual(results.count(409), 9, results)

    def test_second_guest_is_told_the_nights_are_taken(self):
        a, b = day(70), day(72)
        self.assertEqual(self.hold(name="الأول", checkin=a, checkout=b)[0], 303)
        status, body, _ = self.hold(name="التاني", checkin=a, checkout=b)
        self.assertEqual(status, 409)
        self.assertIn("اتحجزت", body)


class TestHoldExpiry(ServerCase):
    def test_expired_hold_frees_its_nights(self):
        a, b = day(80), day(82)
        code = self.hold_code(name="نور", checkin=a, checkout=b)
        conn = db.connect()
        conn.execute("UPDATE booking SET hold_expires_at=? WHERE code=?",
                     ((datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), code))
        conn.close()
        self.request("GET", "/")
        self.assertEqual(self.row(code)["status"], "expired")
        conn = db.connect()
        left = conn.execute("SELECT COUNT(*) c FROM booking_night WHERE booking_id=?",
                            (self.row(code)["id"],)).fetchone()["c"]
        conn.close()
        self.assertEqual(left, 0)
        self.assertEqual(self.hold(name="حد تاني", checkin=a, checkout=b)[0], 303)

    def test_expired_booking_cannot_be_confirmed(self):
        cookie = self.owner_cookie()
        a, b = day(90), day(92)
        code = self.hold_code(name="سارة", checkin=a, checkout=b)
        conn = db.connect()
        conn.execute("UPDATE booking SET status='awaiting', reference='123456', hold_expires_at=? WHERE code=?",
                     ((datetime.now(UTC) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"), code))
        conn.close()
        status, body, _ = self.request("POST", f"/owner/{code}/confirm", {}, {"Cookie": cookie})
        self.assertEqual(status, 400)
        self.assertIn("انتهى", body)
        self.assertEqual(self.row(code)["status"], "expired")


class TestPayment(ServerCase):
    def test_same_reference_cannot_confirm_two_bookings(self):
        a = self.hold_code(name="سلمى أحمد", checkin=day(100), checkout=day(101))
        b = self.hold_code(name="هاني سمير", checkin=day(102), checkout=day(103))
        self.assertEqual(self.request("POST", f"/b/{a}/reference", {"reference": "555777999"})[0], 200)
        status, body, _ = self.request("POST", f"/b/{b}/reference", {"reference": "555777999"})
        self.assertEqual(status, 400)
        self.assertIn("مسجل على حجز تاني", body)

    def test_guest_cannot_mark_a_booking_paid(self):
        code = self.hold_code(name="دينا ماهر", checkin=day(104), checkout=day(105))
        self.request("POST", f"/b/{code}/reference", {"reference": "123123", "status": "confirmed"})
        self.assertEqual(self.row(code)["status"], "awaiting")


class TestOwner(ServerCase):
    def test_dashboard_needs_a_login(self):
        status, _, headers = self.request("GET", "/owner")
        self.assertEqual(status, 303)
        self.assertEqual(headers["location"], "/owner/login")

    def test_script_in_a_name_is_escaped(self):
        cookie = self.owner_cookie()
        code = self.hold_code(name="<script>alert(1)</script>", checkin=day(110), checkout=day(111))
        self.request("POST", f"/b/{code}/reference", {"reference": "987654321"})
        status, body, _ = self.request("GET", "/owner", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;", body)

    def test_confirm_moves_the_booking_and_gives_the_message(self):
        cookie = self.owner_cookie()
        code = self.hold_code(name="منى رأفت", checkin=day(120), checkout=day(121))
        self.request("POST", f"/b/{code}/reference", {"reference": "444555666"})
        status, body, _ = self.request("POST", f"/owner/{code}/confirm", {}, {"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn("رسالة واتساب جاهزة", body)
        row = self.row(code)
        self.assertEqual(row["status"], "confirmed")
        self.assertIsNone(row["hold_expires_at"])

    def test_wrong_password_is_refused(self):
        status, _, _ = self.request("POST", "/owner/login", {"username": "owner", "password": "nope"})
        self.assertEqual(status, 401)


class TestInjection(ServerCase):
    def test_sql_in_the_reference_does_not_break_anything(self):
        code = self.hold_code(name="عمرو زكي", checkin=day(130), checkout=day(131))
        status, _, _ = self.request("POST", f"/b/{code}/reference",
                                    {"reference": "1'; DROP TABLE booking; --"})
        self.assertEqual(status, 200)
        conn = db.connect()
        self.assertIsNotNone(conn.execute("SELECT COUNT(*) c FROM booking").fetchone())
        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
