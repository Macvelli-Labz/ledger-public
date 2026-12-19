/**
 * Reports tab — net-worth trend, spending, cash flow, income vs expense.
 *
 * Global: get, fmtMinor, toast, htmlEsc (from api.js)
 */
/* global get, fmtMinor, toast, htmlEsc */

var _repFrom = null;
var _repTo = null;

/* ---- Public API ---- */

function repLoad() {
  var elFrom = document.getElementById('rep-from');
  var elTo = document.getElementById('rep-to');

  /* default: 12 months back, so the trend draws 12 bars instead of one */
  var d = new Date();
  var yyyy = d.getFullYear();
  var mm = String(d.getMonth() + 1).padStart(2, '0');
  var dd = String(d.getDate()).padStart(2, '0');
  var start = new Date(yyyy, d.getMonth() - 11, 1);
  var fromY = start.getFullYear();
  var fromM = String(start.getMonth() + 1).padStart(2, '0');

  elFrom.value = fromY + '-' + fromM + '-01';
  elTo.value = yyyy + '-' + mm + '-' + dd;
  _repFrom = elFrom.value;
  _repTo = elTo.value;

  elFrom.addEventListener('change', _repOnChange);
  elTo.addEventListener('change', _repOnChange);
  document.getElementById('btn-rep-load').addEventListener('click', _repDoLoad);

  _repDoLoad();
}

function _repOnChange() {
  _repFrom = document.getElementById('rep-from').value;
  _repTo = document.getElementById('rep-to').value;
  _repDoLoad();
}

function _repDoLoad() {
  _repNetWorthTrend();
  _repSpending();
  _repCashflow();
  _repIncomeVsExpense();
}

/* Re-fetch and redraw with the current range — used after a theme change so
   the charts pick up the new tokens without touching the user's dates. */
function repRefresh() {
  if (_repFrom && _repTo) _repDoLoad();
}

/* ---- Net-worth trend ---- */

function _repNetWorthTrend() {
  get('/api/reports/net-worth-trend?from=' + encodeURIComponent(_repFrom) + '&to=' + encodeURIComponent(_repTo))
    .then(function (points) {
      _repRenderNWChart(points);
    })
    .catch(function (e) {
      console.error('NW trend load failed:', e);
    });
}

function _repRenderNWChart(points) {
  var el = document.getElementById('rep-nw-chart');
  if (!points || points.length === 0) {
    el.innerHTML = '<p class="muted">No net-worth data.</p>';
    return;
  }

  /* Find max for scaling */
  var maxNet = 0;
  points.forEach(function (p) {
    var v = Math.abs(p.net_minor) || 0;
    if (v > maxNet) maxNet = v;
  });

  if (maxNet === 0) {
    el.innerHTML = '<div class="bar-grid" style="height:80px"></div><p class="muted">No net-worth movement in the selected period.</p>';
    return;
  }

  var html = '<div class="bar-grid" style="height:160px">';
  var maxH = 140;  /* px for the tallest bar */
  points.forEach(function (p) {
    var ratio = Math.abs(p.net_minor) / maxNet;
    var h = Math.max(Math.round(ratio * maxH), 2);  /* minimum 2px */
    var color = p.net_minor >= 0 ? 'var(--accent)' : 'var(--neg)';
    var month = p.as_of.substring(0, 7);  /* YYYY-MM */
    /* One column per month: the bar, with its label directly beneath it. */
    html += '<div class="bar-col">' +
      '<div class="bar-cell" style="height:' + h + 'px;background:' + color + ';" title="' +
        month + ': ' + fmtMinor(p.net_minor) + '"></div>' +
      '<span class="bar-month">' + month.substring(2) + '</span>' +
      '</div>';
  });

  html += '</div>';
  html += '<div class="nw-figure">' + fmtMinor(points[points.length - 1].net_minor) + '</div>';
  el.innerHTML = html;
}

/* ---- Spending ---- */

function _repSpending() {
  get('/api/reports/spending?from=' + encodeURIComponent(_repFrom) + '&to=' + encodeURIComponent(_repTo))
    .then(function (rows) {
      _repRenderSpending(rows);
    })
    .catch(function (e) {
      console.error('Spending load failed:', e);
    });
}

function _repRenderSpending(rows) {
  var el = document.getElementById('rep-spending');
  if (!rows || rows.length === 0) {
    el.innerHTML = '<p class="muted">No spending in the selected period.</p>';
    return;
  }
  var html = '';
  rows.forEach(function (r) {
    var pct = (r.share_bp / 100).toFixed(1);
    var w = Math.min(r.share_bp, 10000) / 100;
    html += '<div class="spending-row">' +
      '<div class="spending-bar-wrap"><div class="spending-bar" style="width:' + w + '%"></div></div>' +
      '<div class="spending-label">' + htmlEsc(r.name) + ' · RM ' + _fmtRm(r.spent_minor) + ' · ' + pct + '%</div>' +
      '</div>';
  });
  el.innerHTML = html;
}

/* ---- Cash flow ---- */

function _repCashflow() {
  get('/api/reports/cashflow?from=' + encodeURIComponent(_repFrom) + '&to=' + encodeURIComponent(_repTo))
    .then(function (rows) {
      _repRenderCashflow(rows);
    })
    .catch(function (e) {
      console.error('Cashflow load failed:', e);
    });
}

function _repRenderCashflow(rows) {
  var el = document.getElementById('rep-cashflow');
  if (!rows || rows.length === 0) {
    el.innerHTML = '<p class="muted">No cash flow data.</p>';
    return;
  }
  var html = '<table class="cf-table"><thead><tr>' +
    '<th>Account</th><th>Opening</th><th>In</th><th>Out</th><th>Closing</th>' +
    '</tr></thead><tbody>';
  rows.forEach(function (r) {
    html += '<tr>' +
      '<td>' + htmlEsc(r.name) + '</td>' +
      '<td>' + fmtMinor(r.opening_minor || 0) + '</td>' +
      '<td>' + fmtMinor(r.in_minor || 0) + '</td>' +
      '<td>' + fmtMinor(r.out_minor || 0) + '</td>' +
      '<td>' + fmtMinor(r.closing_minor || 0) + '</td>' +
      '</tr>';
  });
  html += '</tbody></table>';
  el.innerHTML = html;
}

/* ---- Income vs expense ---- */

function _repIncomeVsExpense() {
  get('/api/reports/income-vs-expense?from=' + encodeURIComponent(_repFrom) + '&to=' + encodeURIComponent(_repTo))
    .then(function (data) {
      _repRenderIve(data);
    })
    .catch(function (e) {
      console.error('IvE load failed:', e);
    });
}

function _repRenderIve(data) {
  var el = document.getElementById('rep-ive');
  if (!data) {
    el.innerHTML = '<p class="muted">No data.</p>';
    return;
  }
  var html = '<table class="summary-table">' +
    '<tr><td>Income</td><td>' + fmtMinor(data.income_minor || 0) + '</td></tr>' +
    '<tr><td>Expense</td><td>' + fmtMinor(data.expense_minor || 0) + '</td></tr>' +
    '<tr><td>Net</td><td class="' + ((data.net_minor || 0) >= 0 ? 'var-pos' : 'var-neg') + '">' +
    (data.net_minor >= 0 ? '' : '-') + fmtMinor(Math.abs(data.net_minor || 0)) + '</td></tr>' +
    '</table>';
  el.innerHTML = html;
}

/* ---- Helpers ---- */

function _fmtRm(minor) {
  var n = Math.abs(minor);
  var whole = String(Math.trunc(n / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  var sen = ('0' + (n % 100)).slice(-2);
  return whole + '.' + sen;
}
