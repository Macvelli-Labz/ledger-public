/* Personal Finance — Overview (console layout)
 *
 * Owns: KPI row, net-worth chart, spending donut, accounts table,
 * attention list, plan pace, sidebar fig, page footer, month picker.
 *
 * Global helpers shared with the other scripts: htmlEsc (kept here, it is
 * loaded first). Everything else is prefixed dash* so it cannot collide
 * with entry.js / ledger.js / plan.js / reports.js.
 */

/* global get, post, fmtMinor, toast, cssVar */

var MONTH_NAMES = ['January','February','March','April','May','June',
                   'July','August','September','October','November','December'];

var dashAsOf = null;        /* 'YYYY-MM-DD' the view is closed at */
var dashRange = 12;         /* 6 or 12 months of chart */
var dashLast = null;        /* last dashboard payload, for re-renders */
var dashTrend = [];         /* [{key,label,full,v}] net worth in RM */

/* ---------- shared helper (other scripts use this) ---------- */
function htmlEsc(s) {
  if (s == null) return '';
  return String(s).replace(/&/g,'&amp;').replace(/"/g,'&quot;')
    .replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

/* ---------- small utilities ---------- */
function dashPad(n) { return n < 10 ? '0' + n : String(n); }

function dashTodayISO() {
  var d = new Date();
  return d.getFullYear() + '-' + dashPad(d.getMonth() + 1) + '-' + dashPad(d.getDate());
}

/* '2026-11-09' -> {y:2026, m:11, d:9} (m is 1-based) */
function dashParse(iso) {
  return { y: parseInt(iso.slice(0,4), 10),
           m: parseInt(iso.slice(5,7), 10),
           d: parseInt(iso.slice(8,10), 10) };
}

function dashLastDay(y, m) { return new Date(y, m, 0).getDate(); }

/* '2026-11-09' -> '9 Nov 2026' */
function dashPretty(iso) {
  var d = dashParse(iso);
  return d.d + ' ' + MONTH_NAMES[d.m - 1].slice(0, 3) + ' ' + d.y;
}

/* RM string from sen, split so the decimals can be set smaller */
function dashMoney(minor) {
  var s = fmtMinor(minor || 0);          /* 'RM 1,234.50' or '-RM ...' */
  var neg = s.indexOf('-') === 0;
  var body = neg ? s.slice(4) : s.slice(3);
  return { neg: neg, whole: body.split('.')[0], sen: body.split('.')[1] };
}

function dashMoneyHTML(minor, smallTag) {
  var p = dashMoney(minor);
  if (smallTag === false) return (p.neg ? '-RM ' : 'RM ') + p.whole + '.' + p.sen;
  return (p.neg ? '-RM ' : 'RM ') + p.whole + '<small>.' + p.sen + '</small>';
}

function dashSignedHTML(minor) {
  var p = dashMoney(Math.abs(minor));
  return (minor < 0 ? '\u2212' : '+') + p.whole + '<small>.' + p.sen + '</small>';
}

function dashRm(minor) {                 /* plain '1,234.50', no prefix */
  var p = dashMoney(minor);
  return (p.neg ? '-' : '') + p.whole + '.' + p.sen;
}

function dashShort(rm) {
  if (Math.abs(rm) >= 1000) return Math.round(rm / 1000) + 'k';
  return String(Math.round(rm));
}

/* the twelve months ending at `iso`, newest last */
function dashMonths(iso) {
  var t = dashParse(iso), out = [];
  for (var i = 11; i >= 0; i--) {
    var d = new Date(t.y, t.m - 1 - i, 1);
    var y = d.getFullYear(), m = d.getMonth() + 1;
    out.push({
      key: y + '-' + dashPad(m),
      label: MONTH_NAMES[m - 1].slice(0, 3),
      full: MONTH_NAMES[m - 1] + ' ' + y,
      asOf: (y === t.y && m === t.m) ? iso
          : y + '-' + dashPad(m) + '-' + dashPad(dashLastDay(y, m))
    });
  }
  return out;
}

/* ---------- loading ---------- */
function loadDashboard(asOf) {
  if (asOf) dashAsOf = asOf;
  if (!dashAsOf) dashAsOf = dashTodayISO();

  /* The picker is always anchored to today, so a past month can never
     scroll the list out from under you — you can always come back. */
  var months = dashMonths(dashTodayISO());
  var key = dashAsOf.slice(0, 7);
  var idx = months.length - 1;
  for (var i = 0; i < months.length; i++) if (months[i].key === key) idx = i;

  var from = months[Math.max(0, idx - 11)].key + '-01';

  Promise.all([
    get('/api/dashboard?as_of=' + encodeURIComponent(dashAsOf)),
    get('/api/reports/net-worth-trend?from=' + from + '&to=' + dashAsOf),
    get('/api/reports/spending?from=' + key + '-01&to=' + dashAsOf)
  ]).then(function (res) {
    dashLast = res[0];
    dashTrend = (res[1] || []).map(function (p) {
      var d = dashParse(p.as_of);
      var minor = p.net_minor || 0;
      return {
        key: p.as_of.slice(0, 7),
        label: MONTH_NAMES[d.m - 1].slice(0, 3),
        full: MONTH_NAMES[d.m - 1] + ' ' + d.y,
        minor: minor,
        v: minor / 100
      };
    });
    renderDashboard(res[0], res[2] || []);
    dashRenderMonths(months, key);
    dashRenderFoot(res[0]);
  }).catch(function (e) {
    console.error('Dashboard load failed:', e);
    document.getElementById('view-sub').textContent = 'Could not load the ledger — is the server running?';
  });
}

/* ---------- month picker ---------- */
function dashRenderMonths(months, key) {
  var cur = null, i;
  for (i = 0; i < months.length; i++) if (months[i].key === key) cur = months[i];
  if (!cur) cur = months[months.length - 1];

  document.getElementById('month-label').textContent =
    cur.label + ' ' + cur.key.slice(0, 4);

  var html = '';
  for (i = months.length - 1; i >= 0; i--) {
    var m = months[i];
    var pt = null;
    dashTrend.forEach(function (t) { if (t.key === m.key) pt = t; });
    html += '<button data-asof="' + m.asOf + '" class="' + (m.key === cur.key ? 'sel' : '') + '">' +
      '<span>' + m.full + '</span><span class="n">' + (pt ? dashShort(pt.v) : '') + '</span></button>';
  }
  document.getElementById('month-menu').innerHTML = html;
}

/* ---------- KPI row ---------- */
function renderDashboard(data, spending) {
  var nw = data.net_worth || {};
  var tm = data.this_month || {};
  var sts = data.safe_to_spend || {};
  var isCurrent = dashAsOf.slice(0, 7) === dashTodayISO().slice(0, 7);

  /* net worth + month-on-month */
  document.getElementById('nw-figure').innerHTML = dashMoneyHTML(nw.net_minor);
  var dEl = document.getElementById('nw-delta');
  var nEl = document.getElementById('nw-note');
  if (dashTrend.length >= 2) {
    var prevMinor = dashTrend[dashTrend.length - 2].minor;
    var nowMinor = nw.net_minor || 0;
    var pct = prevMinor ? ((nowMinor - prevMinor) / Math.abs(prevMinor) * 100) : 0;
    dEl.textContent = (pct >= 0 ? '\u25b2 ' : '\u25bc ') + Math.abs(pct).toFixed(2) + '%';
    dEl.className = 'pill' + (pct < 0 ? ' neg' : '');
    nEl.textContent = 'vs ' + dashTrend[dashTrend.length - 2].label;
  } else {
    dEl.textContent = '\u2014'; dEl.className = 'pill mut'; nEl.textContent = '';
  }

  /* month net */
  var d = dashParse(dashAsOf);
  document.getElementById('tm-label').textContent = MONTH_NAMES[d.m - 1] + ' net';
  var netEl = document.getElementById('tm-net');
  netEl.innerHTML = dashSignedHTML(tm.net_minor || 0);
  netEl.className = 'val ' + ((tm.net_minor || 0) >= 0 ? 'pos-txt' : 'neg-txt');
  document.getElementById('tm-note').textContent =
    dashRm(tm.income_minor) + ' in \u00b7 ' + dashRm(tm.expense_minor) + ' out';

  /* safe to spend */
  document.getElementById('sts-figure').innerHTML = dashMoneyHTML(sts.safe_minor);
  document.getElementById('sts-note').textContent = isCurrent
    ? 'as at ' + dashPretty(data.as_of || dashAsOf) + ' \u00b7 ' +
      (data.plan ? Math.max(data.plan.days_in_month - data.plan.days_elapsed, 0) + ' days left' : '')
    : 'month close \u00b7 ' + dashPretty(dashAsOf);

  /* savings rate */
  var inc = tm.income_minor || 0, exp = tm.expense_minor || 0;
  var rate = inc > 0 ? ((inc - exp) / inc * 100) : 0;
  document.getElementById('rate-figure').innerHTML = rate.toFixed(1) + '<small>%</small>';
  var rEl = document.getElementById('rate-delta');
  var onTarget = rate >= 30;
  rEl.textContent = onTarget
    ? (rate - 30).toFixed(1) + ' pts over target'
    : (30 - rate).toFixed(1) + ' pts under target';
  rEl.className = 'pill' + (onTarget ? '' : ' warn');

  var rc = dashReconCount(data);
  document.getElementById('view-sub').textContent = isCurrent
    ? 'As at ' + dashPretty(data.as_of || dashAsOf) + ' \u00b7 ' + rc.matched + ' of ' + rc.total + ' accounts reconciled'
    : 'Month close \u00b7 ' + dashPretty(dashAsOf) + ' \u00b7 ' + rc.matched + ' of ' + rc.total + ' accounts reconciled';

  document.getElementById('side-nw').textContent = dashMoneyHTML(nw.net_minor, false);

  renderAccounts(data);
  renderAttention(data);
  renderPlanPace(data);
  dashRenderChart();
  dashRenderDonut(spending, tm.expense_minor || 0);
  dashRenderSpark();
}

/* ---------- chart ---------- */
function dashRenderChart() {
  var el = document.getElementById('nw-chart');
  var pts = dashTrend.slice(Math.max(0, dashTrend.length - dashRange));
  if (!pts.length) { el.innerHTML = ''; return; }

  var W = el.clientWidth || 760;
  if (!W) return;
  var H = 258, padL = 42, padR = 16, padT = 10, padB = 24;
  var n = pts.length;

  var vals = pts.map(function (p) { return p.v; });
  var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals);
  var span = (max - min) || 1;
  var lo = min - span * 0.35, hi = max + span * 0.15;

  function x(i) { return padL + i * ((W - padL - padR) / Math.max(n - 1, 1)); }
  function y(v) { return padT + (hi - v) / (hi - lo) * (H - padT - padB); }

  var path = 'M' + x(0) + ',' + y(pts[0].v), coords = [[x(0), y(pts[0].v)]];
  for (var i = 1; i < n; i++) {
    var p0 = coords[i-1], p1 = [x(i), y(pts[i].v)];
    var cx = (p0[0] + p1[0]) / 2;
    path += ' C' + cx + ',' + p0[1] + ' ' + cx + ',' + p1[1] + ' ' + p1[0] + ',' + p1[1];
    coords.push(p1);
  }
  var area = path + ' L' + x(n-1) + ',' + (H - padB) + ' L' + x(0) + ',' + (H - padB) + ' Z';

  var accent = cssVar('--accent');
  var dotFill = cssVar('--card');
  var gridLine = cssVar('--chart-grid');

  var grid = '', labels = '';
  for (var t = 0; t <= 4; t++) {
    var yy = padT + t * (H - padT - padB) / 4;
    var val = hi - t * (hi - lo) / 4;
    grid += '<line x1="' + padL + '" y1="' + yy + '" x2="' + W + '" y2="' + yy + '" stroke="' + gridLine + '"/>';
    labels += '<text class="grid-label" x="0" y="' + (yy + 3) + '">' + dashShort(val) + '</text>';
  }
  pts.forEach(function (p, i) {
    if (n > 8 && i % 2 === 1 && i !== n - 1) return;
    labels += '<text class="axis-label" x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + p.label + '</text>';
  });

  var dots = '';
  coords.forEach(function (c, i) {
    var last = i === n - 1;
    dots += '<g><circle cx="' + c[0] + '" cy="' + c[1] + '" r="' + (last ? 3.4 : 2.6) + '" fill="' +
            (last ? accent : dotFill) + '" stroke="' + accent + '" stroke-width="1.4"/>' +
            '<title>' + pts[i].full + ' \u00b7 RM ' + dashRm(pts[i].minor) + '</title></g>';
  });

  el.innerHTML =
    '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '">' +
      '<defs><linearGradient id="nwfill" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0%" stop-color="' + accent + '" stop-opacity=".26"/>' +
        '<stop offset="100%" stop-color="' + accent + '" stop-opacity="0"/>' +
      '</linearGradient></defs>' +
      grid +
      '<path d="' + area + '" fill="url(#nwfill)"/>' +
      '<path d="' + path + '" fill="none" stroke="' + accent + '" stroke-width="1.6"/>' +
      dots + labels +
    '</svg>';

  /* strip + sub (integer sen only) */
  var first = pts[0], lastP = pts[pts.length - 1];
  var lo2 = pts[0], hi2 = pts[0];
  pts.forEach(function (p) { if (p.minor < lo2.minor) lo2 = p; if (p.minor > hi2.minor) hi2 = p; });

  var moves = [];
  for (var k = 1; k < pts.length; k++) {
    moves.push({ label: pts[k].label, full: pts[k].full, minor: pts[k].minor - pts[k-1].minor });
  }
  /* A one-month window has no moves; the strip shows zeros rather than
     letting `best.minor` throw and blank the whole dashboard. */
  var best = moves[0] || { minor: 0, full: lastP.full };
  var worst = moves[0] || { minor: 0, full: lastP.full };
  moves.forEach(function (m) { if (m.minor > best.minor) best = m; if (m.minor < worst.minor) worst = m; });

  var periodDelta = lastP.minor - first.minor;
  document.getElementById('chart-sub').textContent =
    'Monthly close \u00b7 ' + first.full + ' \u2014 ' + lastP.full;
  document.getElementById('chart-delta').textContent =
    (periodDelta >= 0 ? '+' : '\u2212') + 'RM ' + dashRm(Math.abs(periodDelta)) + ' over the period';
  document.getElementById('stat-low').innerHTML = dashRm(lo2.minor) + '<small>' + lo2.full + '</small>';
  document.getElementById('stat-high').innerHTML = dashRm(hi2.minor) + '<small>' + hi2.full + '</small>';
  document.getElementById('stat-best').innerHTML =
    (best.minor >= 0 ? '+' : '\u2212') + dashRm(Math.abs(best.minor)) + '<small>' + best.full + '</small>';
  document.getElementById('stat-worst').innerHTML =
    (worst.minor >= 0 ? '+' : '\u2212') + dashRm(Math.abs(worst.minor)) + '<small>' + worst.full + '</small>';
}

/* ---------- donut ---------- */
/* The series comes from the theme's --chart-1 … --chart-7 tokens. */
function dashColors() {
  var out = [], i, c;
  for (i = 1; i <= 7; i++) {
    c = cssVar('--chart-' + i);
    if (c) out.push(c);
  }
  if (!out.length) out.push(cssVar('--accent'));
  return out;
}

function dashRenderDonut(rows, totalMinor) {
  var box = document.getElementById('donut');
  var legend = document.getElementById('donut-legend');
  var note = document.getElementById('donut-note');
  var colors = dashColors();
  var d = dashParse(dashAsOf);
  document.getElementById('donut-sub').textContent =
    MONTH_NAMES[d.m - 1] + ' ' + d.y + ' \u00b7 ' + dashRm(totalMinor);

  rows = (rows || []).filter(function (r) { return r.spent_minor > 0; });
  if (!rows.length || !totalMinor) {
    box.innerHTML = '<div class="donut-center"><div class="v" style="font-size:11px;color:var(--dim)">No spending this month</div></div>';
    legend.innerHTML = '';
    note.textContent = '';
    return;
  }

  /* top five, then everything else rolled up */
  var top = rows.slice(0, 5).map(function (r) {
    return { name: r.name, v: r.spent_minor };
  });
  var rest = rows.slice(5).reduce(function (s, r) { return s + r.spent_minor; }, 0);
  if (rest > 0) top.push({ name: 'Other', v: rest });

  var sum = top.reduce(function (s, r) { return s + r.v; }, 0) || 1;
  var R = 68, C = 2 * Math.PI * R, off = 0, segs = '';
  top.forEach(function (r, i) {
    var len = r.v / sum * C;
    segs += '<circle cx="85" cy="85" r="' + R + '" fill="none" stroke="' + colors[i % colors.length] +
      '" stroke-width="13" stroke-dasharray="' + Math.max(len - 2.5, 0) + ' ' + (C - Math.max(len - 2.5, 0)) +
      '" stroke-dashoffset="' + (-off) + '" transform="rotate(-90 85 85)">' +
      '<title>' + htmlEsc(r.name) + ' \u00b7 ' + dashRm(r.v) + '</title></circle>';
    off += len;
  });

  box.innerHTML = '<svg viewBox="0 0 170 170">' + segs + '</svg>' +
    '<div class="donut-center"><div class="t">' + MONTH_NAMES[d.m - 1] + '</div>' +
    '<div class="v">RM ' + dashRm(totalMinor) + '</div></div>';

  var lg = '';
  top.forEach(function (r, i) {
    lg += '<div class="legend-row"><span class="sw" style="background:' + colors[i % colors.length] + '"></span>' +
      '<span class="nm">' + htmlEsc(r.name) + '</span>' +
      '<span class="am">' + (r.v / sum * 100).toFixed(0) + '%</span></div>';
  });
  legend.innerHTML = lg;

  var top3 = top.slice(0, 3).reduce(function (s, r) { return s + r.v; }, 0) / sum * 100;
  note.textContent = 'Top 3 categories are ' + Math.round(top3) + '% of the month \u00b7 largest is ' +
    top[0].name.toLowerCase() + ' at ' + dashRm(top[0].v) + '.';
}

/* ---------- sidebar sparkline ---------- */
function dashRenderSpark() {
  var svg = document.getElementById('side-spark');
  if (!svg || dashTrend.length < 2) return;
  var path = svg.querySelector('path');
  var vals = dashTrend.map(function (p) { return p.v; });
  var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals);
  var span = (max - min) || 1;
  var d = '';
  vals.forEach(function (v, i) {
    var x = (i / (vals.length - 1)) * 200;
    var y = 30 - ((v - min) / span) * 26;
    d += (i === 0 ? 'M' : 'L') + x.toFixed(1) + ',' + y.toFixed(1) + ' ';
  });
  path.setAttribute('d', d.trim());
}

/* ---------- accounts ---------- */

/* The snapshot stores the gap as it was on the snapshot date. Reversals
   posted afterwards move the ledger, so the honest figure now is
   actual - current ledger. Positive = the bank holds more than we do. */
function dashGap(r) {
  if (r.actual_minor == null) return null;
  return (r.actual_minor || 0) - (r.balance_minor || 0);
}
function dashWatched(data) {
  return (data.balances || []).filter(function (r) {
    return !r.archived && ((r.type === 'asset' && r.is_liquid) || r.type === 'liability');
  });
}

function dashParseSignedAmount(str) {
  var s = String(str || '').trim().replace(/,/g, '');
  var neg = false;
  if (s.indexOf('-') === 0) { neg = true; s = s.slice(1).trim(); }
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return null;
  var parts = s.split('.');
  var minor = parseInt(parts[0], 10) * 100;
  if (parts.length > 1) {
    var frac = parts[1];
    if (frac.length === 1) frac += '0';
    minor += parseInt(frac, 10);
  }
  return neg ? -minor : minor;
}

function renderAccounts(data) {
  var rows = dashWatched(data);

  var html = '';
  if (!rows.length) {
    html = '<tr><td colspan="5" class="muted" style="padding:16px 0">No liquid or debt accounts yet.</td></tr>';
  }
  /* Recording or adjusting posts a snapshot as of the view's date. From a
     past-month view that is a backdated snapshot (server error / permanent
     drift), so these controls are offered only when closed at today. */
  var canAdjust = dashAsOf === dashTodayISO();

  rows.forEach(function (r) {
    var diff = dashGap(r);
    var matched = diff === 0;
    var status = r.actual_minor == null ? 'stale' : (matched ? 'matched' : 'review');
    var dot = status === 'matched' ? '' : (status === 'review' ? 'warn' : 'idle');

    var actionHtml = '';
    if (canAdjust) {
      if (diff) {
        actionHtml += '<button class="btn-adjust" data-account="' + r.account_id + '" data-actual="' + r.actual_minor + '">Adjust</button> ';
      }
      actionHtml += '<button class="btn-record" data-account="' + r.account_id + '" data-name="' + htmlEsc(r.name) + '" data-ledger="' + r.balance_minor + '">Record</button>';
    } else {
      actionHtml = '<span class="tag ' + (status === 'matched' ? 'ok' : '') + '">' + status + '</span>';
    }

    html += '<tr data-acct-row="' + r.account_id + '">' +
      '<td><div class="acct-name"><span class="st ' + dot + '"></span>' +
        '<div>' + htmlEsc(r.name) + '<small>' + htmlEsc(r.subtype || r.type) +
        (r.actual_minor == null ? ' \u00b7 never recorded' : '') + '</small></div></div></td>' +
      '<td class="num">' + (r.actual_minor == null ? '\u2014' : dashRm(r.actual_minor)) + '</td>' +
      '<td class="num" style="color:var(--muted)">' + dashRm(r.balance_minor) + '</td>' +
      '<td class="num ' + (diff ? 'diff-out' : '') + '">' +
        (diff == null ? '\u2014' : (diff > 0 ? '+' : '') + dashRm(diff)) + '</td>' +
      '<td class="right">' + actionHtml + '</td></tr>';
  });
  document.getElementById('accounts').innerHTML = html;

  document.querySelectorAll('#accounts .btn-adjust').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var aid = parseInt(btn.getAttribute('data-account'), 10);
      post('/api/snapshots', {
        account_id: aid,
        as_of_date: dashAsOf,
        actual_minor: parseInt(btn.getAttribute('data-actual'), 10),
        adjust: true,
        note: 'adjusted from dashboard'
      }).then(function () {
        toast('Adjusted to actual.', 'ok');
        loadDashboard(dashAsOf);
      }).catch(function () { /* toast shown in post() */ });
    });
  });

  document.querySelectorAll('#accounts .btn-record').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var aid = parseInt(btn.getAttribute('data-account'), 10);
      var name = btn.getAttribute('data-name');
      var ledger = parseInt(btn.getAttribute('data-ledger'), 10);
      var existing = document.querySelector('#accounts tr.snap-inline-row');
      if (existing) {
        var same = existing.getAttribute('data-for') === String(aid);
        existing.remove();
        if (same) return;
      }
      var tr = btn.closest('tr');
      var formRow = document.createElement('tr');
      formRow.className = 'snap-inline-row';
      formRow.setAttribute('data-for', String(aid));
      formRow.innerHTML =
        '<td colspan="5"><div class="snap-inline">' +
          '<span class="muted">Bank balance for <strong>' + htmlEsc(name) + '</strong>:</span>' +
          '<input type="text" class="snap-amt" placeholder="' + dashRm(ledger) + '" inputmode="decimal">' +
          '<label class="snap-chk"><input type="checkbox" class="snap-adj"> Adjust to actual</label>' +
          '<button type="button" class="btn-adjust snap-save">Save</button>' +
          '<button type="button" class="btn-record snap-cancel">Cancel</button>' +
        '</div></td>';
      tr.parentNode.insertBefore(formRow, tr.nextSibling);
      var inp = formRow.querySelector('.snap-amt');
      if (inp) inp.focus();
      formRow.querySelector('.snap-cancel').addEventListener('click', function () { formRow.remove(); });
      formRow.querySelector('.snap-save').addEventListener('click', function () {
        var minor = dashParseSignedAmount(inp.value);
        if (minor === null) {
          toast('Enter a valid amount, e.g. 1,250.50', 'error');
          return;
        }
        var doAdj = formRow.querySelector('.snap-adj').checked;
        post('/api/snapshots', {
          account_id: aid,
          as_of_date: dashAsOf,
          actual_minor: minor,
          adjust: doAdj,
          note: doAdj ? 'recorded & adjusted from dashboard' : 'recorded from dashboard'
        }).then(function () {
          toast(doAdj ? 'Balance recorded and adjusted.' : 'Balance recorded.', 'ok');
          loadDashboard(dashAsOf);
        }).catch(function () { /* toast shown in post() */ });
      });
    });
  });

  var snap = dashReconCount(data);
  document.getElementById('snap-note').textContent = snap.lastDate
    ? 'Snapshot ' + snap.days + 'd ago' : 'No snapshots yet';
}

/* how many accounts have a recorded, matching balance */
function dashReconCount(data) {
  var watched = dashWatched(data);
  var matched = 0, lastDate = null, days = null;
  watched.forEach(function (r) {
    if (dashGap(r) === 0) matched++;
    if (r.snapshot_date && (!lastDate || r.snapshot_date > lastDate)) {
      lastDate = r.snapshot_date;
      days = r.days_since;
    }
  });
  return { matched: matched, total: watched.length, lastDate: lastDate, days: days };
}

/* ---------- attention ---------- */
function renderAttention(data) {
  var el = document.getElementById('attention');
  var items = [];

  var watched = dashWatched(data);

  /* A real gap between ledger and bank — worth one row each. */
  watched.forEach(function (r) {
    var gap = dashGap(r);
    if (gap) {
      items.push({ warn: true, text: r.name + ' does not match its snapshot',
                   meta: dashRm(gap) + ' unmatched \u00b7 adjust it or post the missing entry',
                   when: 'now' });
    }
  });

  /* Never recorded / gone stale — one row, not ten. Distinguish the two:
     an account with no snapshot at all is "never recorded"; one whose
     snapshot is older than the stale threshold is "stale". */
  var never = watched.filter(function (r) { return r.actual_minor == null; });
  var stale = watched.filter(function (r) {
    return r.actual_minor != null && r.stale;
  });
  if (never.length || stale.length) {
    var parts = [];
    if (never.length) {
      var neverNames = never.slice(0, 3).map(function (r) { return r.name; }).join(', ');
      var neverMore = never.length > 3 ? ' +' + (never.length - 3) + ' more' : '';
      parts.push(never.length + (never.length === 1 ? ' account has' : ' accounts have') +
                 ' no balance recorded' + (neverNames ? ': ' + neverNames + neverMore : ''));
    }
    if (stale.length) {
      var staleNames = stale.slice(0, 3).map(function (r) { return r.name; }).join(', ');
      var staleMore = stale.length > 3 ? ' +' + (stale.length - 3) + ' more' : '';
      var oldest = 0;
      stale.forEach(function (r) { if (r.days_since != null && r.days_since > oldest) oldest = r.days_since; });
      parts.push(stale.length + (stale.length === 1 ? ' account is' : ' accounts are') +
                 ' stale' + (staleNames ? ': ' + staleNames + staleMore : '') +
                 (oldest ? ' \u00b7 oldest ' + oldest + ' days' : ''));
    }
    items.push({
      warn: true,
      text: parts.join(' \u00b7 '),
      meta: '',
      when: 'reconcile'
    });
  }

  if (data.plan && data.plan.unbudgeted_minor > 0) {
    items.push({ warn: true, text: dashRm(data.plan.unbudgeted_minor) + ' spent outside the plan',
                 meta: 'not budgeted in ' + (data.plan.period || ''), when: 'plan' });
  }
  /* Match the unreconciled account by its resolve_key, never by a hardcoded
     code (AGENTS §5); the label text comes from the row itself. */
  var unrecon = (data.balances || []).filter(function (r) {
    return r.resolve_key === 'unreconciled';
  })[0];
  if (unrecon && unrecon.balance_minor) {
    items.push({ warn: true, text: 'Unreconciled difference',
                 meta: dashRm(unrecon.balance_minor) + ' sitting in ' + unrecon.name,
                 when: unrecon.code });
  }
  if (!items.length) {
    items.push({ warn: false, text: 'Every posted entry balances',
                 meta: (unrecon ? unrecon.code + ' ' + unrecon.name : 'Unreconciled') +
                       ' at 0.00 \u00b7 nothing stale', when: 'ok' });
  }

  el.innerHTML = items.map(function (it) {
    return '<div class="att' + (it.warn ? '' : ' ok') + '">' +
      '<div class="bar"></div>' +
      '<div><div class="txt">' + htmlEsc(it.text) + '</div>' +
      '<div class="meta">' + htmlEsc(it.meta) + '</div></div>' +
      '<div class="when">' + htmlEsc(it.when) + '</div></div>';
  }).join('');

  var open = items.filter(function (i) { return i.warn; }).length;
  document.getElementById('att-sub').textContent = open
    ? open + ' item' + (open === 1 ? '' : 's') + ' to look at'
    : 'nothing needs your attention';
}

/* ---------- plan pace ---------- */
function renderPlanPace(data) {
  var plan = data.plan || {};
  var totals = plan.totals || {};
  var planned = totals.planned_minor || 0;
  var actual = totals.actual_minor || 0;
  var d = dashParse(dashAsOf);
  document.getElementById('plan-head').textContent = 'Plan pace \u00b7 ' + MONTH_NAMES[d.m - 1];

  if (!planned) {
    document.getElementById('plan-line').textContent = 'No plan for this month';
    document.getElementById('plan-pct').textContent = '\u2014';
    document.getElementById('plan-bar').style.width = '0%';
    document.getElementById('plan-note').textContent = 'Set one on the Plan tab, or copy last month.';
    return;
  }

  var pct = actual / planned * 100;
  document.getElementById('plan-line').textContent = dashRm(actual) + ' of ' + dashRm(planned);
  document.getElementById('plan-pct').textContent = Math.round(pct) + '%';

  var bar = document.getElementById('plan-bar');
  bar.style.width = Math.min(pct, 100) + '%';
  bar.style.background = pct > 100 ? 'var(--warn)' : 'var(--accent)';

  var left = planned - actual;
  var note;
  if (left >= 0) {
    note = dashRm(left) + ' left';
    if (plan.days_in_month && plan.days_elapsed != null) {
      var daysLeft = Math.max(plan.days_in_month - plan.days_elapsed, 0);
      if (daysLeft > 0) note += ' \u00b7 ' + daysLeft + ' days remaining \u00b7 ' + dashRm(Math.round(left / daysLeft)) + '/day';
    }
  } else {
    note = dashRm(Math.abs(left)) + ' over plan';
  }
  document.getElementById('plan-note').textContent = note;
}

/* ---------- footer ---------- */
function dashRenderFoot(data) {
  var snap = dashReconCount(data);
  var el = document.getElementById('foot-recon');
  if (!snap.lastDate) {
    el.textContent = 'Last reconciliation \u2014';
  } else {
    var d = dashParse(snap.lastDate);
    var when = d.d + ' ' + MONTH_NAMES[d.m - 1].slice(0, 3) + ' ' + d.y;
    el.innerHTML = 'Last reconciliation <b>' + when + '</b> \u00b7 ' +
      (snap.days === 0 ? 'today' : snap.days + (snap.days === 1 ? ' day ago' : ' days ago'));
  }
  document.getElementById('foot-accounts').textContent =
    snap.matched + ' of ' + snap.total + ' accounts matched';
}

/* ---------- range toggle ---------- */
document.addEventListener('DOMContentLoaded', function () {
  var seg = document.getElementById('chart-range');
  if (seg) {
    seg.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      seg.querySelectorAll('button').forEach(function (x) { x.classList.remove('on'); });
      b.classList.add('on');
      dashRange = parseInt(b.getAttribute('data-months'), 10);
      dashRenderChart();
    });
  }
});

window.addEventListener('resize', function () {
  clearTimeout(window.__dashRz);
  window.__dashRz = setTimeout(dashRenderChart, 100);
});
