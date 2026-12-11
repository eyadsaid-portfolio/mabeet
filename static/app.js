// Mabeet: night selection on the calendar, and the hold countdown.
(function () {
  "use strict";

  var CLEANING = 500;

  /* ---------- calendar selection ---------- */
  var form = document.getElementById("book-form");
  if (form) {
    var days = Array.prototype.slice.call(document.querySelectorAll(".day"));
    var lines = document.getElementById("lines");
    var totalEl = document.getElementById("total");
    var submit = document.getElementById("submit");
    var fIn = document.getElementById("f-checkin");
    var fOut = document.getElementById("f-checkout");
    var start = null;
    var end = null;

    var priceOf = {};
    days.forEach(function (cell) { priceOf[cell.dataset.night] = parseInt(cell.dataset.price, 10) || 0; });
    var ordered = days.map(function (c) { return c.dataset.night; }).sort();

    function nightsIn(a, b) {
      return ordered.filter(function (n) { return n >= a && n < b; });
    }
    function freeAll(a, b) {
      return nightsIn(a, b).every(function (n) {
        var cell = days.find(function (c) { return c.dataset.night === n; });
        return cell && cell.dataset.state === "free";
      });
    }
    function fmt(n) { return n.toLocaleString("en-US"); }

    function paint() {
      days.forEach(function (cell) {
        cell.classList.remove("is-picked", "is-checkout");
        var n = cell.dataset.night;
        if (start && end && n >= start && n < end) cell.classList.add("is-picked");
        if (end && n === end) cell.classList.add("is-checkout");
        if (start && !end && n === start) cell.classList.add("is-picked");
      });

      if (!start) {
        lines.innerHTML = '<p class="empty">مفيش ليالي مختارة. اختار من التقويم فوق.</p>';
        totalEl.textContent = "0 جنيه";
        submit.disabled = true;
        fIn.value = ""; fOut.value = "";
        return;
      }
      var nights = end ? nightsIn(start, end) : [];
      if (!nights.length) {
        lines.innerHTML = '<p class="empty">دوس على ليلة الخروج بعد ' + start.slice(8) + '.</p>';
        totalEl.textContent = "0 جنيه";
        submit.disabled = true;
        fIn.value = ""; fOut.value = "";
        return;
      }
      var stay = nights.reduce(function (s, n) { return s + priceOf[n]; }, 0);
      var rows = nights.map(function (n) {
        return '<div class="line"><span>' + Number(n.slice(8)) + '</span><strong>' + fmt(priceOf[n]) + "</strong></div>";
      }).join("");
      lines.innerHTML = rows +
        '<div class="line"><span>تنظيف مرة واحدة</span><strong>' + fmt(CLEANING) + "</strong></div>";
      totalEl.textContent = fmt(stay + CLEANING) + " جنيه";
      submit.disabled = false;
      fIn.value = start;
      fOut.value = end;
    }

    // Any night can be the check-out morning, even one already booked:
    // a guest leaves that morning and someone else arrives in the afternoon.
    days.forEach(function (cell) {
      if (cell.classList.contains("is-past")) return;
      cell.addEventListener("click", function () {
        var n = cell.dataset.night;
        if (!start || end) {
          start = n; end = null;
        } else if (n > start && freeAll(start, n)) {
          end = n;
        } else {
          start = n; end = null;
        }
        paint();
      });
    });
    paint();
  }

  /* ---------- hold countdown ---------- */
  var card = document.getElementById("hold-card");
  if (card && card.dataset.expires) {
    var out = document.getElementById("countdown");
    var fill = document.getElementById("bar-fill");
    var note = document.getElementById("hold-note");
    var expires = parseInt(card.dataset.expires, 10) * 1000;
    var span = parseInt(card.dataset.hold, 10) || 900;
    var done = false;

    function tick() {
      var left = Math.max(0, Math.round((expires - Date.now()) / 1000));
      var m = Math.floor(left / 60);
      var s = left % 60;
      out.textContent = m + ":" + (s < 10 ? "0" : "") + s;
      fill.style.width = Math.min(100, (left / span) * 100) + "%";
      if (left <= 0 && !done) {
        done = true;
        out.textContent = "0:00";
        if (note) note.textContent = "انتهى الوقت، الليالي رجعت متاحة.";
        setTimeout(function () { window.location.reload(); }, 1500);
        return;
      }
      if (!done) setTimeout(tick, 250);
    }
    tick();
  }
})();
