"""Mabeet: one chalet, one calendar, one rule.

Run:  python3 app.py            (listens on 127.0.0.1:8080)
Env:  MABEET_DB, MABEET_HOLD_MINUTES, MABEET_OWNER_USER, MABEET_OWNER_PASS
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
from datetime import date, datetime, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import db
import views

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MIME = {".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}
HORIZON_DAYS = 120
OWNER_USER = os.environ.get("MABEET_OWNER_USER", "owner")
OWNER_PASS = os.environ.get("MABEET_OWNER_PASS", "mabeet-demo")
SECRET = os.environ.get("MABEET_SECRET", "demo-secret-change-me").encode()
PHONE_RE = re.compile(r"^01[0125][0-9]{8}$")

RATE: dict[str, list[float]] = {}


def rate_ok(bucket: str, limit: int, window: int) -> bool:
    now = time.time()
    hits = [t for t in RATE.get(bucket, []) if now - t < window]
    if len(hits) >= limit:
        RATE[bucket] = hits
        return False
    hits.append(now)
    RATE[bucket] = hits
    return True


def sign(value: str) -> str:
    mac = hmac.new(SECRET, value.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{value}.{mac}"


def unsign(token: str) -> str | None:
    if "." not in token:
        return None
    value, mac = token.rsplit(".", 1)
    if hmac.compare_digest(sign(value).rsplit(".", 1)[1], mac):
        return value
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "Mabeet/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- plumbing ----------
    def log_message(self, fmt, *args):  # keep the console quiet during the demo
        if os.environ.get("MABEET_VERBOSE"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_html(self, html: str, status: int = 200, headers: dict | None = None):
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, to: str, status: int = 303):
        self.send_response(status)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def body(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 100_000:
            return {}
        raw = self.rfile.read(length).decode("utf-8", "replace")
        return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def is_owner(self) -> bool:
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        token = jar.get("mabeet_owner")
        return bool(token) and unsign(token.value) == OWNER_USER

    # ---------- routing ----------
    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        conn = db.connect()
        try:
            if path == "/":
                return self.get_calendar(conn, parse_qs(url.query))
            if path.startswith("/static/"):
                return self.get_static(path)
            m = re.fullmatch(r"/b/([A-Za-z0-9\-]+)", path)
            if m:
                return self.get_booking(conn, m.group(1))
            if path == "/owner":
                if not self.is_owner():
                    return self.redirect("/owner/login")
                return self.send_html(views.owner_dashboard(db.chalet(conn), db.dashboard(conn)))
            if path == "/owner/login":
                return self.send_html(views.owner_login())
            if path == "/owner/logout":
                return self.redirect("/owner/login")
            if path == "/health":
                return self.send_html("ok")
            return self.send_html("<h1>404</h1>", 404)
        finally:
            conn.close()

    def do_POST(self):
        url = urlparse(self.path)
        path = url.path
        conn = db.connect()
        try:
            if path == "/hold":
                return self.post_hold(conn)
            m = re.fullmatch(r"/b/([A-Za-z0-9\-]+)/reference", path)
            if m:
                return self.post_reference(conn, m.group(1))
            if path == "/owner/login":
                return self.post_login(conn)
            m = re.fullmatch(r"/owner/([A-Za-z0-9\-]+)/(confirm|cancel)", path)
            if m:
                return self.post_owner_action(conn, m.group(1), m.group(2))
            return self.send_html("<h1>404</h1>", 404)
        finally:
            conn.close()

    # ---------- guest ----------
    def get_calendar(self, conn, query, error=None, name="", phone=""):
        ch = db.chalet(conn)
        with db.transaction(conn):
            db.expire_stale(conn)
        today = datetime.now(db.CAIRO).date()
        month_raw = (query.get("m") or [None])[0]
        try:
            month = datetime.strptime(month_raw, "%Y-%m").date().replace(day=1)
        except (TypeError, ValueError):
            month = today.replace(day=1)
        horizon = today + timedelta(days=HORIZON_DAYS)
        month = max(month, today.replace(day=1))
        end = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        state = db.availability(conn, ch["id"], month, end)
        prices = {}
        d = max(month, today)
        while d < min(end, horizon + timedelta(days=1)):
            if state.get(d.isoformat()) not in ("booked", "held"):
                prices[d.isoformat()] = db.night_price(ch, d)
            d += timedelta(days=1)
        return self.send_html(views.guest_calendar(
            ch, month=month, today=today, state=state, prices=prices,
            horizon_end=horizon, error=error, name=name, phone=phone))

    def post_hold(self, conn):
        form = self.body()
        if not rate_ok("hold:" + self.address_string(), 12, 600):
            return self.send_html(views.conflict_page(db.chalet(conn), []), 429)
        name = (form.get("name") or "").strip()
        phone = (form.get("phone") or "").strip().replace(" ", "")
        try:
            checkin = date.fromisoformat(form.get("checkin") or "")
            checkout = date.fromisoformat(form.get("checkout") or "")
        except ValueError:
            return self.get_calendar(conn, {}, error="اختار ليالي من التقويم الأول", name=name, phone=phone)
        if len(name) < 3:
            return self.get_calendar(conn, {}, error="اكتب الاسم بالكامل", name=name, phone=phone)
        if not PHONE_RE.match(phone):
            return self.get_calendar(conn, {}, error="رقم الموبايل مش مظبوط، اكتبه زي 01012345678", name=name, phone=phone)
        if checkout <= checkin:
            return self.get_calendar(conn, {}, error="ليلة الخروج لازم تكون بعد ليلة الدخول", name=name, phone=phone)
        ch = db.chalet(conn)
        try:
            code = db.create_hold(conn, ch["id"], name, phone, checkin, checkout)
        except db.NightsTaken as exc:
            return self.send_html(views.conflict_page(ch, exc.taken), 409)
        except db.BookingError as exc:
            return self.get_calendar(conn, {}, error=str(exc), name=name, phone=phone)
        return self.redirect(f"/b/{code}")

    def get_booking(self, conn, code, msg=None, error=None, status=200):
        ch = db.chalet(conn)
        with db.transaction(conn):
            db.expire_stale(conn)
        row = db.by_code(conn, code)
        if row is None:
            return self.send_html("<h1>الحجز مش موجود</h1>", 404)
        return self.send_html(views.booking_page(ch, row, msg=msg, error=error), status)

    def post_reference(self, conn, code):
        form = self.body()
        if not rate_ok("ref:" + self.address_string(), 20, 600):
            return self.get_booking(conn, code, error="جرّب تاني بعد شوية", status=429)
        try:
            db.submit_reference(conn, code, form.get("reference") or "")
        except db.BookingError as exc:
            return self.get_booking(conn, code, error=str(exc), status=400)
        return self.get_booking(conn, code, msg="وصلنا رقم العملية، مستنيين تأكيد صاحب الشاليه.")

    # ---------- owner ----------
    def post_login(self, conn):
        form = self.body()
        if not rate_ok("login:" + self.address_string(), 8, 600):
            return self.send_html(views.owner_login("محاولات كتير، استنى شوية وجرب تاني", form.get("username", "")), 429)
        user = (form.get("username") or "").strip()
        pw = form.get("password") or ""
        if hmac.compare_digest(user, OWNER_USER) and hmac.compare_digest(pw, OWNER_PASS):
            token = sign(OWNER_USER)
            self.send_response(303)
            self.send_header("Location", "/owner")
            self.send_header("Set-Cookie",
                             f"mabeet_owner={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        return self.send_html(views.owner_login("اسم المستخدم أو كلمة السر غلط", user), 401)

    def post_owner_action(self, conn, code, action):
        if not self.is_owner():
            return self.redirect("/owner/login")
        ch = db.chalet(conn)
        try:
            if action == "confirm":
                row = db.confirm(conn, code)
                msg = f"الحجز {row['code']} اتأكد، والرسالة جاهزة تحت."
            else:
                db.cancel(conn, code)
                msg = f"الحجز {code} اتلغى، والليالي رجعت متاحة."
        except db.BookingError as exc:
            return self.send_html(views.owner_dashboard(ch, db.dashboard(conn), error=str(exc)), 400)
        return self.send_html(views.owner_dashboard(ch, db.dashboard(conn), msg=msg))

    # ---------- static ----------
    def get_static(self, path):
        name = os.path.basename(path)
        full = os.path.join(STATIC_DIR, name)
        if not os.path.isfile(full):
            return self.send_html("<h1>404</h1>", 404)
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def make_server(host="127.0.0.1", port=8080) -> ThreadingHTTPServer:
    db.init_db()
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    srv = make_server(port=port)
    print(f"Mabeet on http://127.0.0.1:{port}  (db: {db.DB_PATH})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
