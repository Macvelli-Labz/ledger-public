/**
 * Plan tab — budget plan, copy last month, goals, forecast.
 *
 * Global: get, post, put, fmtMinor, toast, htmlEsc, parseAmount (from api.js)
 */
/* global get, post, put, fmtMinor, toast, htmlEsc, parseAmount */

var _planPeriod = null;   /* current period string, e.g. '2026-10' */
var _planRows   = null;   /* last-loaded rows, so we can restore on error */
var _planAccounts = [];   /* accounts list for goal & recurring forms */

/* ---- Public API ---- */

function setPlanAccounts(accounts) {
  _planAccounts = accounts || [];
}

function planRefresh() {
  if (_planPeriod) _planRenderPeriod(_planPeriod);
  planLoadGoals();
  planLoadForecast();
  planLoadRecurring();
}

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
  var btnAddGoal = document.getElementById('btn-add-goal');
  if (btnAddGoal) btnAddGoal.addEventListener('click', _planToggleGoalForm);
  var btnPostDue = document.getElementById('btn-post-due');
  if (btnPostDue) btnPostDue.addEventListener('click', _planPostDue);

  planLoadGoals();
  planLoadForecast();
  planLoadRecurring();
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
    var varStr = (varMinor >= 0 ? '+' : '\u2212') + _fmtDisplay(Math.abs(varMinor));
    var pct = Math.min(row.pct_used_bp || 0, 10000) / 100;

    tbl += '<tr>' +
      '<td>' + name + (row.essential ? '' : ' <span class="muted">(non-essential)</span>') + '</td>' +
      '<td><input class="plan-planned" type="text" inputmode="decimal" value="' + plannedStr + '" data-idx="' + idx + '" data-account="' + row.account_id + '" data-original="' + row.planned_minor + '"></td>' +
      '<td>' + actualStr + '</td>' +
      '<td class="' + varClass + '">' + varStr + '</td>' +
      '<td class="bar-col"><div class="bar-wrap"><div class="bar-fill" style="width:' + pct + '%;background:' + _barColor(pct) + '"></div></div><span class="bar-label">' + pct.toFixed(1) + '%</span></td>' +
      '</tr>';
  });

  var totVar = totals.variance_minor || 0;
  tbl += '</tbody>' +
    '<tfoot><tr class="totals-row">' +
    '<td>Total</td>' +
    '<td>' + _fmtDisplay(totals.planned_minor || 0) + '</td>' +
    '<td>' + _fmtDisplay(totals.actual_minor || 0) + '</td>' +
    '<td class="' + (totVar >= 0 ? 'var-pos' : 'var-neg') + '">' +
    (totVar >= 0 ? '+' : '\u2212') + _fmtDisplay(Math.abs(totVar)) + '</td>' +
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
  var origMinor = parseInt(el.getAttribute('data-original'), 10);
  if (isNaN(origMinor)) origMinor = 0;
  var minor = parseAmount(oldVal);
  if (minor === null || minor < 0) {
    toast('Enter a valid amount (e.g. 125.50)', 'error');
    el.value = _fmtDisplay(origMinor);
    return;
  }
  /* No-op: value unchanged — skip the round-trip and the toast. */
  if (minor === origMinor) {
    el.value = _fmtDisplay(minor);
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
      el.value = _fmtDisplay(origMinor);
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
      var box = document.getElementById('plan-goals');
      if (!box) return;
      if (items.length === 0) {
        box.innerHTML = '<p class="muted">No savings goals yet. Click <em>+ Add goal</em> to set a target.</p>';
        return;
      }
      var html = '';
      items.forEach(function (g) {
        var saved = g.saved_minor || 0;
        var target = g.target_minor || 0;
        var pct = 0;
        if (target > 0) {
          pct = Math.min(100, Math.round((saved * 100) / target));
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
      box.innerHTML = html;
    })
    .catch(function (e) {
      console.error('Goals load failed:', e);
    });
}

function _planToggleGoalForm() {
  var box = document.getElementById('plan-goal-form');
  if (!box) return;
  if (box.style.display !== 'none') {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  var assets = _planAccounts.filter(function (a) { return a.type === 'asset'; });
  var opts = assets.map(function (a) {
    return '<option value="' + a.id + '">' + htmlEsc(a.name) + '</option>';
  }).join('');
  box.innerHTML =
    '<div class="inline-form">' +
      '<input type="text" id="gf-name" placeholder="Goal name (e.g. Emergency fund)">' +
      '<select id="gf-account">' + opts + '</select>' +
      '<input type="text" id="gf-target" placeholder="Target RM (e.g. 10,000.00)" inputmode="decimal">' +
      '<input type="text" id="gf-monthly" placeholder="Monthly RM (optional)" inputmode="decimal">' +
      '<input type="date" id="gf-date" title="Target date (optional)">' +
      '<div class="inline-form-actions">' +
        '<button type="button" class="btn" id="gf-save">Save goal</button>' +
        '<button type="button" class="btn ghost" id="gf-cancel">Cancel</button>' +
      '</div>' +
    '</div>';
  box.style.display = 'block';
  document.getElementById('gf-cancel').addEventListener('click', _planToggleGoalForm);
  document.getElementById('gf-save').addEventListener('click', function () {
    var name = document.getElementById('gf-name').value.trim();
    var aid = parseInt(document.getElementById('gf-account').value, 10);
    var targetMinor = parseAmount(document.getElementById('gf-target').value.trim());
    var monthlyStr = document.getElementById('gf-monthly').value.trim();
    var monthlyMinor = monthlyStr ? parseAmount(monthlyStr) : 0;
    var targetDate = document.getElementById('gf-date').value || null;
    if (!name || !aid || targetMinor === null || targetMinor <= 0) {
      toast('Enter a goal name, account, and positive target amount.', 'error');
      return;
    }
    if (monthlyMinor === null) {
      toast('Enter a valid monthly amount.', 'error');
      return;
    }
    post('/api/plan/goals', {
      name: name,
      account_id: aid,
      target_minor: targetMinor,
      monthly_planned_minor: monthlyMinor,
      target_date: targetDate
    }).then(function () {
      toast('Goal added.', 'ok');
      _planToggleGoalForm();
      planLoadGoals();
    }).catch(function () { /* toast shown in post() */ });
  });
}

/* ---- Recurring ---- */

function planLoadRecurring() {
  var box = document.getElementById('plan-recurring');
  if (!box) return;
  get('/api/plan/recurring')
    .then(function (data) {
      var items = data.items || [];
      if (items.length === 0) {
        box.innerHTML = '<p class="muted">No recurring items configured yet.</p>';
        return;
      }
      var html = '<table class="forecast-table"><thead><tr>' +
        '<th>Day</th><th>Name</th><th>Kind</th><th>Amount</th><th>Status</th>' +
        '</tr></thead><tbody>';
      items.forEach(function (r) {
        html += '<tr>' +
          '<td>Day ' + r.day_of_month + '</td>' +
          '<td>' + htmlEsc(r.name) + '</td>' +
          '<td class="muted">' + htmlEsc(r.kind) + '</td>' +
          '<td>' + fmtMinor(r.amount_minor || 0) + '</td>' +
          '<td><span class="tag ' + (r.active ? 'ok' : '') + '">' + (r.active ? 'active' : 'paused') + '</span></td>' +
          '</tr>';
      });
      html += '</tbody></table>';
      box.innerHTML = html;
    })
    .catch(function (e) {
      console.error('Recurring load failed:', e);
    });
}

function _planPostDue() {
  if (!_planPeriod) return;
  post('/api/plan/recurring/post-due', { period: _planPeriod })
    .then(function (data) {
      var posted = (data.posted || []).filter(function (r) { return !r.already_posted; }).length;
      var already = data.already || 0;
      if (posted > 0) {
        toast('Posted ' + posted + ' due recurring item' + (posted === 1 ? '' : 's') + '.', 'ok');
        planRefresh();
      } else if (already > 0) {
        toast('All ' + already + ' due items were already posted for ' + _planPeriod + '.', 'ok');
      } else {
        toast('No recurring items due yet for ' + _planPeriod + '.', 'ok');
      }
    })
    .catch(function () { /* toast shown in post() */ });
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
