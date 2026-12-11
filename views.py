"""HTML for Mabeet. Arabic, right to left, one action per screen."""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from db import AR_MONTHS, HOLD_MINUTES, fmt_date

E = html.escape
WEEK_HEAD = ["س", "ح", "ن", "ث", "ر", "خ", "ج"]
EGP = "جنيه"
UTC = timezone.utc


def money(n: int) -> str:
    return f"{n:,}"


def parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#F6F1E7">
<title>{E(title)}</title>
<link rel="stylesheet" href="/static/style.css">
</head>
<body>
{body}
</body>
</html>"""


def brand(ch, link: str = "/") -> str:
    return f"""
<header class="topbar">
  <a class="brand" href="{link}">
    <span class="mark">م</span>
    <span class="brand-text"><strong>{E(ch['name'])}</strong><small>{E(ch['area'])}</small></span>
  </a>
</header>"""


def month_grid(month, today, state, prices, horizon_end) -> str:
    first = month.replace(day=1)
    lead = (first.weekday() - 5) % 7
    last = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    cells = ['<div class="cal-cell is-blank" aria-hidden="true"></div>'] * lead
    d = first
    while d <= last:
        key = d.isoformat()
        cls, price = "is-free", prices.get(key)
        if d < today or d > horizon_end:
            cls, price = "is-past", None
        else:
            st = state.get(key, "free")
            if st == "booked":
                cls, price = "is-booked", None
            elif st == "held":
                cls, price = "is-held", None
        p = f'<span class="p">{money(price)}</span>' if price else '<span class="p">&nbsp;</span>'
        cells.append(
            f'<button type="button" class="cal-cell day {cls}" data-night="{key}" '
            f'data-price="{price or 0}" data-state="{state.get(key, "free")}">'
            f'<span class="d">{d.day}</span>{p}</button>'
        )
        d += timedelta(days=1)
    head = "".join(f'<span class="wd">{w}</span>' for w in WEEK_HEAD)
    return f'<div class="cal-head">{head}</div><div class="cal-grid">{"".join(cells)}</div>'


def guest_calendar(ch, *, month, today, state, prices, horizon_end, error=None, name="", phone="") -> str:
    prev_m = (month.replace(day=1) - timedelta(days=1)).replace(day=1)
    next_m = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    off_next = "" if next_m <= horizon_end else " is-off"
    off_prev = "" if prev_m >= today.replace(day=1) else " is-off"
    err = f'<p class="alert">{E(error)}</p>' if error else ""
    body = f"""
{brand(ch)}
<main class="wrap">
  <section class="card">
    <div class="cal-title">
      <a class="nav-btn{off_next}" href="?m={next_m:%Y-%m}" aria-label="الشهر الجاي">‹</a>
      <h2>{AR_MONTHS[month.month - 1]} {month.year}</h2>
      <a class="nav-btn{off_prev}" href="?m={prev_m:%Y-%m}" aria-label="الشهر اللي فات">›</a>
    </div>
    <p class="hint">دوس على ليلة الدخول، وبعدها ليلة الخروج.</p>
    {err}
    {month_grid(month, today, state, prices, horizon_end)}
    <ul class="legend">
      <li><span class="sw is-free"></span>متاح</li>
      <li><span class="sw is-held"></span>محجوز مؤقتاً</li>
      <li><span class="sw is-booked"></span>محجوز</li>
      <li><span class="sw is-picked"></span>اختيارك</li>
    </ul>
  </section>

  <form class="card booking" method="post" action="/hold" id="book-form">
    <h3>حساب الحجز</h3>
    <div class="lines" id="lines"><p class="empty">مفيش ليالي مختارة. اختار من التقويم فوق.</p></div>
    <div class="fields">
      <label>الاسم<input type="text" name="name" value="{E(name)}" autocomplete="name" maxlength="60" required></label>
      <label>الموبايل<input type="tel" name="phone" value="{E(phone)}" inputmode="tel" autocomplete="tel" maxlength="14" required></label>
    </div>
    <input type="hidden" name="checkin" id="f-checkin">
    <input type="hidden" name="checkout" id="f-checkout">
    <div class="total-row"><span>الإجمالي</span><strong id="total">0 {EGP}</strong></div>
    <button class="btn btn-primary" type="submit" id="submit" disabled>احجز الليالي</button>
    <p class="fine">الليالي بتتحجز باسمك {HOLD_MINUTES} دقيقة لحد ما تحوّل، وبعد كده بترجع متاحة لوحدها.</p>
  </form>
</main>
<script src="/static/app.js" defer></script>"""
    return page(f"{ch['name']} · احجز لياليك", body)


def payment_block(ch, row) -> str:
    if row["status"] == "awaiting":
        return f"""
  <section class="card pay">
    <h3>وصلنا رقم العملية</h3>
    <p class="fine">رقم العملية: <span class="mono">{E(row['reference'] or '')}</span></p>
    <p>صاحب الشاليه بيراجع التحويل، وأول ما يتأكد الحجز هيبقى نهائي.</p>
  </section>"""
    return f"""
  <section class="card pay">
    <h3>الدفع بفودافون كاش</h3>
    <p class="pay-amount">{money(row['amount'])} {EGP}</p>
    <div class="wallet"><span>حوّل على الرقم</span><strong class="mono">{E(ch['wallet_number'])}</strong></div>
    <ol class="steps">
      <li>حوّل المبلغ من محفظتك على الرقم اللي فوق.</li>
      <li>خد رقم العملية من رسالة فودافون كاش.</li>
      <li>اكتبه تحت واضغط «بعت التحويل».</li>
    </ol>
    <form method="post" action="/b/{E(row['code'])}/reference" class="ref-form">
      <label>رقم عملية التحويل<input type="text" name="reference" inputmode="numeric" maxlength="40" required placeholder="مثال 1234567890"></label>
      <button class="btn btn-primary" type="submit">بعت التحويل</button>
    </form>
  </section>"""


def confirmed_block(ch, row) -> str:
    return f"""
  <section class="card pay">
    <h3>الحجز متأكد</h3>
    <p>الليالي بقت باسمك، وصاحب الشاليه أكد استلام التحويل.</p>
    <p class="fine">احتفظ برقم الحجز <span class="mono">{E(row['code'])}</span>، بيه بتفتح صفحة الحجز.</p>
  </section>"""


def booking_page(ch, row, *, msg=None, error=None) -> str:
    status = row["status"]
    chip_text, chip_cls = {
        "held": ("محجوز مؤقتاً", "is-held"),
        "awaiting": ("مستني تأكيد صاحب الشاليه", "is-wait"),
        "confirmed": ("متأكد", "is-ok"),
    }.get(status, (status, "is-held"))
    err = f'<p class="alert">{E(error)}</p>' if error else ""
    ok = f'<p class="ok">{E(msg)}</p>' if msg else ""
    expires = ""
    if status in ("held", "awaiting") and row["hold_expires_at"]:
        expires = f' data-expires="{int(parse_ts(row["hold_expires_at"]).timestamp())}"'
    tail = payment_block(ch, row) if status in ("held", "awaiting") else confirmed_block(ch, row)
    body = f"""
{brand(ch)}
<main class="wrap">
  <section class="card">
    <div class="row-between">
      <h2 class="screen-title">حجزك</h2>
      <span class="chip {chip_cls}">{chip_text}</span>
    </div>
    <dl class="facts">
      <div><dt>التواريخ</dt><dd>{fmt_date(row['checkin'])} – {fmt_date(row['checkout'])}</dd></div>
      <div><dt>عدد الليالي</dt><dd>{row['nights']}</dd></div>
      <div><dt>الاسم</dt><dd>{E(row['guest_name'])}</dd></div>
      <div><dt>الموبايل</dt><dd class="mono">{E(row['guest_phone'])}</dd></div>
      <div><dt>رقم الحجز</dt><dd class="mono">{E(row['code'])}</dd></div>
      <div><dt>الإجمالي</dt><dd><strong>{money(row['amount'])} {EGP}</strong></dd></div>
    </dl>
  </section>
  {err}{ok}
  <section class="card hold" id="hold-card" data-hold="{HOLD_MINUTES * 60}"{expires}>
    <div class="hold-head"><p>الليالي محجوزة باسمك لمدة</p><strong id="countdown">--:--</strong></div>
    <div class="bar"><span id="bar-fill"></span></div>
    <p class="fine" id="hold-note">بعد كده بترجع متاحة لأي حد تاني، فحوّل في الوقت ده.</p>
  </section>
  {tail}
</main>
<script src="/static/app.js" defer></script>"""
    return page(f"حجزك · {row['code']}", body)


def conflict_page(ch, taken) -> str:
    items = "".join(f"<li>{fmt_date(t)}</li>" for t in taken)
    body = f"""
{brand(ch)}
<main class="wrap">
  <section class="card">
    <div class="row-between">
      <h2 class="screen-title">الليالي دي اتحجزت</h2>
      <span class="chip is-bad">مش متاحة</span>
    </div>
    <p class="lead">حد تاني حجز الليالي دي قبل ما الحجز بتاعك يكمل:</p>
    <ul class="taken-list">{items}</ul>
    <p class="fine">مفيش حاجة اتخصمت منك. اختار ليالي تانية من التقويم.</p>
    <a class="btn btn-primary" href="/">اختار ليالي تانية</a>
  </section>
</main>"""
    return page("الليالي دي اتحجزت", body)


def owner_login(error=None, username="") -> str:
    err = f'<p class="alert">{E(error)}</p>' if error else ""
    body = f"""
<main class="wrap narrow">
  <section class="card">
    <h2 class="screen-title">لوحة صاحب الشاليه</h2>
    <p class="fine">دخول لصاحب الشاليه بس.</p>
    {err}
    <form method="post" action="/owner/login" class="stack">
      <label>اسم المستخدم<input type="text" name="username" value="{E(username)}" autocomplete="username" required></label>
      <label>كلمة السر<input type="password" name="password" autocomplete="current-password" required></label>
      <button class="btn btn-primary" type="submit">دخول</button>
    </form>
  </section>
</main>"""
    return page("دخول صاحب الشاليه", body)


def whatsapp_for(ch, row) -> str:
    return (
        f"أهلاً {row['guest_name']}،\n"
        f"حجزك في {ch['name']} اتأكد.\n"
        f"من {fmt_date(row['checkin'])} إلى {fmt_date(row['checkout'])}، {row['nights']} ليالي.\n"
        f"المبلغ {money(row['amount'])} جنيه، وصل التحويل.\n"
        f"رقم الحجز: {row['code']}"
    )


def owner_card(ch, row, *, kind) -> str:
    ref = ""
    if row["reference"]:
        ref = f'<div><dt>رقم العملية</dt><dd class="mono">{E(row["reference"])}</dd></div>'
    actions = ""
    if kind == "awaiting":
        actions = f"""
      <div class="actions">
        <form method="post" action="/owner/{E(row['code'])}/confirm"><button class="btn btn-primary" type="submit">تأكيد</button></form>
        <form method="post" action="/owner/{E(row['code'])}/cancel"><button class="btn btn-ghost" type="submit">إلغاء</button></form>
      </div>"""
    elif kind == "held":
        left = "لسه محوّلش."
        if row["hold_expires_at"]:
            mins = max(0, int((parse_ts(row["hold_expires_at"]) - datetime.now(UTC)).total_seconds() // 60))
            left = f"باقي {mins} دقيقة، لسه محوّلش."
        actions = f'<p class="fine">{left}</p>'
    elif kind == "confirmed":
        actions = f"""
      <details class="wa">
        <summary>رسالة واتساب جاهزة</summary>
        <pre>{E(whatsapp_for(ch, row))}</pre>
      </details>"""
    return f"""
  <article class="owner-card">
    <div class="owner-top"><strong>{E(row['guest_name'])}</strong><span class="amount">{money(row['amount'])} {EGP}</span></div>
    <dl class="facts compact">
      <div><dt>الليالي</dt><dd>{fmt_date(row['checkin'])} – {fmt_date(row['checkout'])} ({row['nights']})</dd></div>
      <div><dt>الموبايل</dt><dd class="mono">{E(row['guest_phone'])}</dd></div>
      <div><dt>الحجز</dt><dd class="mono">{E(row['code'])}</dd></div>
      {ref}
    </dl>
    {actions}
  </article>"""


def owner_dashboard(ch, data, *, msg=None, error=None) -> str:
    ok = f'<p class="ok">{E(msg)}</p>' if msg else ""
    err = f'<p class="alert">{E(error)}</p>' if error else ""
    awaiting = "".join(owner_card(ch, r, kind="awaiting") for r in data["awaiting"]) or '<p class="empty">مفيش حاجة مستنية تأكيد.</p>'
    held = "".join(owner_card(ch, r, kind="held") for r in data["held"]) or '<p class="empty">مفيش حجوزات مؤقتة.</p>'
    confirmed = "".join(owner_card(ch, r, kind="confirmed") for r in data["confirmed"]) or '<p class="empty">مفيش حجوزات متأكدة.</p>'
    body = f"""
<header class="topbar owner">
  <div class="brand">
    <span class="mark">م</span>
    <span class="brand-text"><strong>لوحة صاحب الشاليه</strong><small>{E(ch['name'])} · {E(ch['area'])}</small></span>
  </div>
  <a class="link-out" href="/owner/logout">خروج</a>
</header>
<main class="wrap">
  <section class="stats">
    <div class="stat"><span>متأكد الشهر ده</span><strong>{money(data['month_total'])} {EGP}</strong></div>
    <div class="stat"><span>حجوزات متأكدة</span><strong>{len(data['confirmed'])}</strong></div>
    <div class="stat"><span>مستنية تأكيد</span><strong>{len(data['awaiting'])}</strong></div>
  </section>
  {ok}{err}
  <section class="group"><h3>محتاج تأكيد <span class="count">{len(data['awaiting'])}</span></h3>{awaiting}</section>
  <section class="group"><h3>حجوزات مؤقتة <span class="count">{len(data['held'])}</span></h3>{held}</section>
  <section class="group"><h3>متأكد <span class="count">{len(data['confirmed'])}</span></h3>{confirmed}</section>
</main>"""
    return page("لوحة صاحب الشاليه", body)
