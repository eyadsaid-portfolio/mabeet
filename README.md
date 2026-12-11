# Mabeet (مبيت)

A booking calendar for one chalet, or a small guesthouse.

The guest sees which nights are really free, holds the nights they want, and pays by
Vodafone Cash. The owner confirms each payment from a dashboard. The same night cannot be
booked twice: the rule is a primary key in the database, not a check in the page.

Arabic, right to left, built for a phone. Python 3 standard library and one SQLite file,
no frameworks and nothing to install.

## Run it

    python3 seed.py          # demo chalet and a month of bookings (deletes the old file)
    python3 app.py           # http://127.0.0.1:8080

Owner dashboard: `http://127.0.0.1:8080/owner` — user `owner`, password `mabeet-demo`
(set `MABEET_OWNER_USER` / `MABEET_OWNER_PASS` before starting for anything real).

## Tests

    python3 -m unittest discover -s tests -v

16 checks against the real server: ten guests asking for the same two nights at the same
moment (one booking, nine refusals), a price typed into the browser being ignored, a hold
that runs out freeing its nights by itself, one transfer reference confirming one booking,
an expired booking that cannot be confirmed, script and SQL injection, and the owner pages
requiring a login.

## How the nights are kept

    CREATE TABLE booking_night (
        chalet_id  INTEGER NOT NULL,
        night      TEXT    NOT NULL,
        booking_id INTEGER NOT NULL,
        PRIMARY KEY (chalet_id, night)
    );

Every write runs inside `BEGIN IMMEDIATE`, so two guests queue instead of racing, and the
primary key refuses the second row for a night that is already gone.

## What it does not do

No card payments, no automatic WhatsApp, no deposit option, one chalet and one owner login,
no guest cancellation, no sync with Airbnb or Booking.com, and no way to add a phone
booking from the dashboard yet.

## Files

    app.py            HTTP server, routes, owner session, rate limits
    db.py             schema, the booking rule, holds, confirm and cancel
    views.py          the HTML, Arabic and right to left
    static/style.css  the design
    static/app.js     night selection and the hold countdown
    seed.py           demo data
    tests/            unittest suite
