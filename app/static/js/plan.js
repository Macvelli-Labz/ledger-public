/**
 * Plan tab — budget plan, copy last month, goals, forecast.
 *
 * Global: get, post, put, fmtMinor, toast, htmlEsc, parseAmount (from api.js)
 */
/* global get, post, put, fmtMinor, toast, htmlEsc, parseAmount */

var _planPeriod = null;   /* current period string, e.g. '2026-10' */
var _planRows   = null;   /* last-loaded rows, so we can restore on error */

/* ---- Public API ---- */

function planLoad() {
  var el = document.getElementById('plan-month');
  if (!el) return;

  /* default to current month */
  var d = new Date();
  var yyyy = d.getFullYear();
  var mm = String(d.getMonth() + 1).padStart(2, '0');
  el.value = yyyy + '-' + mm;
  _planPeriod = el.value;
  _planRenderPeriod(_planPeriod);

  el.addEventListener('change', function () {
    _planPeriod = el.value;
    _planRenderPeriod(_planPeriod);
  });

  document.getElementById('btn-copy-last').addEventListener('click', _copyLastMonth);

  planLoadGoals();
  planLoadForecast();
}

/* ---- Period: GET ---- */

function _planRenderPeriod(period) {
  get('/api/plan/' + period)
    .then(function (data) {
      _planRows = data.rows || [];
      planRender(data);
    })
    .catch(function (e) {
      console.error('Plan load failed:', e);
    });
}

function planRender(data) {
  var rows = data.rows || [];
  var totals = data.totals || {};
  var unbudgeted = data.unbudgeted_minor || 0;

  /* ---- Table ---- */
  var tbl = '<table class="plan-table"><thead><tr>' +
    '<th>Category</th>' +
    '<th>Planned</th>' +
    '<th>Actual</th>' +
    '<th>Variance</th>' +
    '<th class="bar-col">Used</th>' +
    '</tr></thead><tbody>';

  rows.forEach(function (row, idx) {
    var name = htmlEsc(row.name || 'Account ' + row.account_id);
    var plannedStr = _fmtDisplay(row.planned_minor);
    var actualStr = _fmtDisplay(row.actual_minor);
    var varMinor = row.variance_minor || 0;
    var varClass = varMinor >= 0 ? 'var-pos' : 'var-neg';
    var varStr = (varMinor >= 0 ? '+' : '') + _fmtDisplay(Math.abs(varMinor));
    var pct = Math.min(row.pct_used_bp || 0, 10000) / 100;

    tbl += '<tr>' +
      '<td>' + name + (row.essential ? '' : ' <span class="muted">(non-essential)</span>') + '</td>' +
      '<td><input class="plan-planned" type="text" inputmode="decimal" value="' + plannedStr + '" data-idx="' + idx + '" data-account="' + row.account_id + '"></td>' +
      '<td>' + actualStr + '</td>' +
      '<td class="' + varClass + '">' + varStr + '</td>' +
      '<td class="bar-col"><div class="bar-wrap"><div class="bar-fill" style="width:' + pct + '%;background:' + _barColor(pct) + '"></div></div><span class="bar-label">' + pct.toFixed(1) + '%</span></td>' +
      '</tr>';
  });

  tbl += '</tbody>' +
    '<tfoot><tr class="totals-row">' +
    '<td>Total</td>' +
    '<td>' + _fmtDisplay(totals.planned_minor || 0) + '</td>' +
    '<td>' + _fmtDisplay(totals.actual_minor || 0) + '</td>' +
    '<td class="' + ((totals.variance_minor || 0) >= 0 ? 'var-pos' : 'var-neg') + '">' +
    _fmtDisplay(Math.abs(totals.variance_minor || 0)) + '</td>' +
    '<td></td></tr></tfoot></table>';

  document.getElementById('plan-table-wrap').innerHTML = tbl;

  /* ---- Run-rate + Unbudgeted ---- */
  var sumProjected = 0;
  rows.forEach(function (r) { sumProjected += r.projected_minor || 0; });
  var rateLine = document.getElementById('plan-runrate');
  if (rateLine) rateLine.innerHTML = '<strong>At this pace: ' + fmtMinor(sumProjected) +
    ' by month end</strong> (planned categories only)';

  var unbLine = document.getElementById('plan-unbudgeted');
  if (unbLine) unbLine.innerHTML = '<strong>Unbudgeted spending: ' + fmtMinor(unbudgeted) + '</strong>';

  /* ---- Edit listeners on planned cells ---- */
  var inputs = document.querySelectorAll('.plan-planned');
  inputs.forEach(function (inp) {
    inp.addEventListener('blur', _planBlur);
    inp.addEventListener('keydown', _planKey);
  });
}

function _planBlur(e) {
  _planCommit(e.target);
}

function _planKey(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    _planCommit(e.target);
  }
}

function _planCommit(el) {
  var oldVal = el.value;
  var minor = parseAmount(oldVal);
  if (minor === null || minor < 0) {
    toast('Enter a valid amount (e.g. 125.50)', 'error');
    el.value = oldVal;
    return;
  }
  var accountId = parseInt(el.getAttribute('data-account'), 10);
  var idx = parseInt(el.getAttribute('data-idx'), 10);
  var period = _planPeriod;

  /* Optimistic update */
  el.value = _fmtDisplay(minor);

  put('/api/plan/' + period, {
    rows: [{ account_id: accountId, planned_minor: minor }]
  })
    .then(function () {
      toast('Planned updated', 'ok');
      /* Re-fetch to confirm everything is consistent */
      _planRenderPeriod(period);
    })
    .catch(function (e) {
      /* Restore old value */
      el.value = oldVal;
      toast('Failed to save plan: ' + (e.message || e), 'error');
    });
}

/* ---- Copy last month ---- */

function _copyLastMonth() {
  var val = document.getElementById('plan-month').value;
  if (!val) { toast('Select a month first.', 'error'); return; }
  var parts = val.split('-');
  var y = parseInt(parts[0], 10);
  var m = parseInt(parts[1], 10) - 1;
  var d = new Date(y, m, 0);  /* last day of previous month */
  var prevPeriod = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');

  post('/api/plan/' + _planPeriod + '/copy', { from_period: prevPeriod })
    .then(function (data) {
      var n = data.copied || 0;
      if (n > 0) {
        toast('Copied ' + n + ' lines from ' + prevPeriod, 'ok');
      } else {
        toast('Nothing copied — this month already has a plan', 'ok');
      }
      _planRenderPeriod(_planPeriod);
    })
    .catch(function (e) {
      toast('Copy failed: ' + (e.message || e), 'error');
    });
}

/* ---- Goal cards ---- */

function planLoadGoals() {
  get('/api/plan/goals')
    .then(function (data) {
      var items = data.items || [];
      if (items.length === 0) {
        document.getElementById('plan-goals').innerHTML = '';
        return;
      }
      var html = '';
      items.forEach(function (g) {
        var saved = g.saved_minor || 0;
        var target = g.target_minor || 0;
        var pct = 0;
        if (target > 0) {
          pct = Math.min(100, Math.round(saved * 10000 / target)) / 100;
        }
        var monthsRem = g.months_remaining;
        var monthsStr = monthsRem !== null ? monthsRem + ' months remaining' : 'no target date';

        html += '<div class="goal-card">' +
          '<div class="goal-name"><strong>' + htmlEsc(g.name) + '</strong></div>' +
          '<div class="goal-detail">Target: ' + fmtMinor(target) + ' · Saved: ' + fmtMinor(saved) + '</div>' +
          '<div class="goal-bar-wrap"><div class="goal-bar" style="width:' + pct + '%;background:' + _barColor(pct) + '"></div></div>' +
          '<div class="goal-remaining">' + monthsStr + '</div>' +
          '</div>';
      });
      document.getElementById('plan-goals').innerHTML = html;
    })
    .catch(function (e) {
      console.error('Goals load failed:', e);
    });
}

/* ---- Forecast ---- */

function planLoadForecast() {
  get('/api/plan/forecast?months=3')
    .then(function (rows) {
      if (rows.length === 0) {
        document.getElementById('plan-forecast').innerHTML = '';
        return;
      }
      var html = '<table class="forecast-table"><thead><tr>' +
        '<th>Period</th>' +
        '<th>Income</th>' +
        '<th>Expense</th>' +
        '<th>Closing</th>' +
        '</tr></thead><tbody>';
      rows.forEach(function (r) {
        html += '<tr>' +
          '<td>' + htmlEsc(r.period) + '</td>' +
          '<td>' + fmtMinor(r.income_minor || 0) + ' <span class="muted">(' + htmlEsc(r.income_basis) + ')</span></td>' +
          '<td>' + fmtMinor(r.expense_minor || 0) + ' <span class="muted">(' + htmlEsc(r.expense_basis) + ')</span></td>' +
          '<td>' + fmtMinor(r.closing_minor || 0) + '</td>' +
          '</tr>';
      });
      html += '</tbody></table>';
      document.getElementById('plan-forecast').innerHTML = html;
    })
    .catch(function (e) {
      console.error('Forecast load failed:', e);
    });
}

/* ---- Helpers ---- */

function _fmtDisplay(minor) {
  /* Integer maths: whole ringgit and zero-padded sen */
  var n = Math.abs(minor);
  var whole = String(Math.trunc(n / 100));
  var sen = ('0' + (n % 100)).slice(-2);
  return whole + '.' + sen;
}

function _barColor(pct) {
  if (pct >= 100) return 'var(--bar-over)';
  if (pct >= 70) return 'var(--bar-warn)';
  return 'var(--bar-ok)';
}
