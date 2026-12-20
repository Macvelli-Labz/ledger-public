/* Personal Finance — app shell
 *
 * Owns: sidebar / mobile tabs, panel switching, the entry drawer,
 * the month picker's open/close, page titles, and the theme engine.
 *
 * Tabs stay `.tab[data-panel]` so ledger.js / entry.js can still click
 * them by name ("switch to the ledger after saving", "open the entry
 * form to replace a row").
 */

/* global loadDashboard, initEntry, loadLedger, setEntryAccounts, setLedgerAccounts, planLoad, repLoad, repRefresh, cssVar */

var VIEWS = {
  'dashboard-panel': { title: 'Overview' },
  'ledger-panel':    { title: 'Ledger', sub: 'Every posted entry, newest first' },
  'plan-panel':      { title: 'Plan', sub: 'Planned against actual, by category' },
  'reports-panel':   { title: 'Reports', sub: 'Sorted by the range above' },
  'settings-panel':  { title: 'Settings', sub: 'About, maintenance and the CLI' }
};

var appEntryInit = false;
var appLedgerInit = false;
var appPlanInit = false;
var appRepInit = false;
var appAccountsLoaded = false;
var appPanel = 'dashboard-panel';   /* the panel on screen, for theme re-renders */

/* ---------- drawer ---------- */
function openEntryDrawer() {
  document.getElementById('entry-drawer').classList.add('open');
  document.getElementById('scrim').classList.add('open');
  var desc = document.getElementById('entry-desc');
  if (desc) setTimeout(function () { desc.focus(); }, 220);
}

function closeEntryDrawer() {
  document.getElementById('entry-drawer').classList.remove('open');
  document.getElementById('scrim').classList.remove('open');
  if (typeof resetEntryForm === 'function') resetEntryForm();
}

function entryDrawerOpen() {
  return document.getElementById('entry-drawer').classList.contains('open');
}

/* ---------- panels ---------- */
function appShowPanel(target) {
  appPanel = target;
  var panels = document.querySelectorAll('.panel');
  panels.forEach(function (p) { p.style.display = 'none'; });
  var panel = document.getElementById(target);
  if (panel) panel.style.display = 'block';

  var view = VIEWS[target];
  if (view) {
    document.getElementById('view-title').textContent = view.title;
    document.getElementById('view-sub').textContent = view.sub || '';
  } else if (target === 'dashboard-panel') {
    document.getElementById('view-title').textContent = 'Overview';
  }

  /* the month picker belongs to the overview only */
  var mw = document.getElementById('month-wrap');
  if (mw) mw.style.display = (target === 'dashboard-panel') ? '' : 'none';
}

/* ---------- tabs ---------- */
document.addEventListener('DOMContentLoaded', function () {
  /* identity: the owner name comes from /api/config, not from the code */
  var brand = document.querySelector('.brand');
  get('/api/config').then(function (cfg) {
    var owner = (cfg && cfg.owner) ? String(cfg.owner) : '';
    var nm = document.getElementById('owner-name');
    if (nm) nm.textContent = owner;
    if (brand && owner) brand.classList.add('has-owner');
  }).catch(function () { /* swallow: a default clone shows just "Ledger." */ });

  var tabs = document.querySelectorAll('.tab');

  tabs.forEach(function (tab) {
    tab.addEventListener('click', function () {
      var target = tab.getAttribute('data-panel');

      /* Entry is not a view — it opens the drawer over the current one. */
      if (target === 'entry-panel') {
        appInitEntry();
        openEntryDrawer();
        return;
      }

      tabs.forEach(function (t) { t.classList.remove('on', 'active'); });
      document.querySelectorAll('.tab[data-panel="' + target + '"]').forEach(function (t) {
        t.classList.add('on');
      });

      closeEntryDrawer();
      appShowPanel(target);
      window.scrollTo(0, 0);

      if (target === 'dashboard-panel') {
        if (typeof loadDashboard === 'function') loadDashboard();
      }
      if (target === 'ledger-panel') {
        if (!appLedgerInit) {
          appLedgerInit = true;
          appWithAccounts(loadLedger);
        } else if (typeof loadLedger === 'function') {
          loadLedger();
        }
      }
      if (target === 'plan-panel') {
        if (!appPlanInit) {
          appPlanInit = true;
          appWithAccounts(planLoad);
        } else if (typeof planRefresh === 'function') {
          planRefresh();
        }
      }
      if (target === 'reports-panel') {
        if (!appRepInit) {
          appRepInit = true;
          repLoad();
        } else if (typeof repRefresh === 'function') {
          repRefresh();
        }
      }
    });
  });

  /* + New entry button */
  var btnNew = document.getElementById('btn-new');
  if (btnNew) {
    btnNew.addEventListener('click', function () {
      appInitEntry();
      openEntryDrawer();
    });
  }

  document.getElementById('drawer-x').addEventListener('click', closeEntryDrawer);
  document.getElementById('drawer-cancel').addEventListener('click', closeEntryDrawer);
  document.getElementById('scrim').addEventListener('click', closeEntryDrawer);

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      closeEntryDrawer();
      var menu = document.getElementById('month-menu');
      if (menu) menu.classList.remove('open');
    }
  });

  /* Enter inside the drawer saves instead of reloading the page */
  var form = document.getElementById('entry-form');
  if (form) {
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var save = document.getElementById('save-btn');
      if (save && !save.disabled) save.click();
    });
  }

  /* month picker */
  var monthBtn = document.getElementById('month-btn');
  var monthMenu = document.getElementById('month-menu');
  if (monthBtn && monthMenu) {
    monthBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      monthMenu.classList.toggle('open');
    });
    monthMenu.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      monthMenu.classList.remove('open');
      loadDashboard(b.getAttribute('data-asof'));
    });
    document.addEventListener('click', function () { monthMenu.classList.remove('open'); });
  }

  /* theme & layout: inline <head> already set dataset; sync state + UI */
  var savedTheme = 'console';
  try { savedTheme = localStorage.getItem(THEME_KEY) || 'console'; } catch (e) { /* storage blocked */ }
  applyTheme(savedTheme, { persist: false, rerender: false });

  var savedLayout = 'classic';
  try { savedLayout = localStorage.getItem(LAYOUT_KEY) || 'classic'; } catch (e) { /* storage blocked */ }
  applyLayout(savedLayout, { persist: false, rerender: false });

  /* Settings integrity check button */
  var intBtn = document.getElementById('btn-run-integrity');
  if (intBtn) intBtn.addEventListener('click', appRunIntegrity);

  /* open on the overview */
  var dashTab = document.querySelector('.tab[data-panel="dashboard-panel"]');
  if (dashTab) dashTab.click();
});

/* ---------- lazy setup ---------- */
function appWithAccounts(fn) {
  if (appAccountsLoaded) { fn(); return; }
  get('/api/accounts').then(function (accounts) {
    setEntryAccounts(accounts);
    setLedgerAccounts(accounts);
    if (typeof setPlanAccounts === 'function') setPlanAccounts(accounts);
    qeSetAccounts(accounts);
    appAccountsLoaded = true;
    fn();
  }).catch(function (e) {
    console.error('Account load failed:', e);
  });
}

function appRunIntegrity() {
  var out = document.getElementById('integrity-out');
  var btn = document.getElementById('btn-run-integrity');
  if (!out) return;
  if (btn) btn.disabled = true;
  out.innerHTML = '<div class="muted">Running 7 checks\u2026</div>';
  get('/api/plan/integrity').then(function (data) {
    var checks = data.checks || [];
    var html = '<div class="int-summary ' + (data.ok ? 'var-pos' : 'var-neg') + '">' +
      (data.ok ? 'All ' + checks.length + ' checks passed.' : 'Integrity failure detected.') +
      '</div><ul class="list">';
    checks.forEach(function (c) {
      html += '<li><span class="tag ' + (c.ok ? 'ok' : '') + '" style="margin-right:8px">' +
        (c.ok ? 'PASS' : 'FAIL') + '</span><strong>' + htmlEsc(c.name) + '</strong> ' +
        '<span class="muted">' + htmlEsc(c.detail || '') + '</span></li>';
    });
    html += '</ul>';
    out.innerHTML = html;
  }).catch(function () {
    out.innerHTML = '<div class="var-neg">Could not run integrity check.</div>';
  }).finally(function () {
    if (btn) btn.disabled = false;
  });
}

function appInitEntry() {
  if (appEntryInit) return;
  appEntryInit = true;
  appWithAccounts(function () { initEntry(); });
}

/* ---------- theme engine ----------
 * Colours live in app.css: `:root` is Console and `html[data-theme="<id>"]`
 * overrides tokens only. Adding a theme = one CSS block + one THEMES entry.
 */
var THEME_KEY = 'ledger.theme';
var THEMES = [
  { id: 'console', name: 'Console', note: 'Dark · violet accent',
    swatch: ['#0b0d10', '#8b7cf6', '#5ddba5'] },
  { id: 'clay', name: 'Clay', note: 'Warm paper · bronze accent',
    swatch: ['#F7F7F1', '#916540', '#47703E'] },
  { id: 'pulse', name: 'Pulse', note: 'Fintech light · purple accent',
    swatch: ['#EBEBEB', '#8C59BC', '#0F7A36'] },
  { id: 'ink', name: 'Ink', note: 'Dark graphite · steel-blue accent',
    swatch: ['#131519', '#5C9CE6', '#3CB56D'] }
];
var appTheme = 'console';

function themeById(id) {
  for (var i = 0; i < THEMES.length; i++) if (THEMES[i].id === id) return THEMES[i];
  return THEMES[0];
}

/* <meta name="theme-color"> follows the theme's page background. */
function appSyncThemeColor() {
  var meta = document.getElementById('theme-color');
  var bg = cssVar('--bg');
  if (meta && bg) meta.setAttribute('content', bg);
}

/* One button per THEMES entry: name + three swatches (bg / accent / pos). */
function appRenderThemePicker() {
  var box = document.getElementById('theme-picker');
  if (!box) return;
  var html = '';
  THEMES.forEach(function (t) {
    var on = t.id === appTheme;
    html += '<button type="button" class="theme-opt' + (on ? ' on' : '') +
      '" data-theme-id="' + t.id + '" aria-pressed="' + (on ? 'true' : 'false') + '">' +
      '<span class="theme-sw">' +
        t.swatch.map(function (c) { return '<i style="background:' + c + '"></i>'; }).join('') +
      '</span>' +
      '<span class="theme-meta"><span class="theme-name">' + t.name + '</span>' +
      '<span class="theme-note">' + t.note + '</span></span>' +
      '<span class="theme-check">' + (on ? '\u2713' : '') + '</span></button>';
  });
  box.innerHTML = html;
  box.querySelectorAll('.theme-opt').forEach(function (btn) {
    btn.addEventListener('click', function () {
      applyTheme(btn.getAttribute('data-theme-id'));
    });
  });
}

/* Redraw the charts of the panel on screen so they pick up the new tokens. */
function appRerenderCharts() {
  if (appPanel === 'dashboard-panel' && typeof loadDashboard === 'function') loadDashboard();
  if (appPanel === 'reports-panel' && appRepInit && typeof repRefresh === 'function') repRefresh();
}

function applyTheme(id, opts) {
  opts = opts || {};
  var t = themeById(id);
  appTheme = t.id;
  document.documentElement.dataset.theme = t.id;
  if (opts.persist !== false) {
    try { localStorage.setItem(THEME_KEY, t.id); } catch (e) { /* storage blocked */ }
  }
  appSyncThemeColor();
  appRenderThemePicker();
  if (opts.rerender !== false) appRerenderCharts();
}

/* ---------- layout engine (classic vs Daily Cockpit) ---------- */
var LAYOUT_KEY = 'ledger.layout';
var LAYOUTS = [
  { id: 'classic', name: 'Classic', note: 'Left sidebar · 4-KPI console' },
  { id: 'cockpit', name: 'Daily Cockpit', note: 'Top nav · Safe-to-Spend hero · Quick-entry rail' }
];
var appLayout = 'classic';

function layoutById(id) {
  for (var i = 0; i < LAYOUTS.length; i++) if (LAYOUTS[i].id === id) return LAYOUTS[i];
  return LAYOUTS[0];
}

function appRenderLayoutPicker() {
  var box = document.getElementById('layout-picker');
  if (!box) return;
  var html = '';
  LAYOUTS.forEach(function (l) {
    var on = l.id === appLayout;
    html += '<button type="button" class="theme-opt' + (on ? ' on' : '') +
      '" data-layout-id="' + l.id + '" aria-pressed="' + (on ? 'true' : 'false') + '">' +
      '<span class="theme-meta"><span class="theme-name">' + l.name + '</span>' +
      '<span class="theme-note">' + l.note + '</span></span>' +
      '<span class="theme-check">' + (on ? '\u2713' : '') + '</span></button>';
  });
  box.innerHTML = html;
  box.querySelectorAll('.theme-opt').forEach(function (btn) {
    btn.addEventListener('click', function () {
      applyLayout(btn.getAttribute('data-layout-id'));
    });
  });
}

function applyLayout(id, opts) {
  opts = opts || {};
  var l = layoutById(id);
  appLayout = l.id;
  document.documentElement.dataset.layout = l.id;
  if (opts.persist !== false) {
    try { localStorage.setItem(LAYOUT_KEY, l.id); } catch (e) { /* storage blocked */ }
  }
  appRenderLayoutPicker();
  if (l.id === 'cockpit') qeEnsureInit();
  if (opts.rerender !== false) {
    setTimeout(function () {
      if (typeof dashRenderChart === 'function') dashRenderChart();
    }, 30);
  }
}

/* ---------- Daily Cockpit Quick Entry rail ---------- */
var qeInitDone = false;
var qeAccounts = [];
var qeKind = 'expense';
var qeTimer = null;

function qeEnsureInit() {
  if (!qeInitDone) {
    qeInitDone = true;
    var dateEl = document.getElementById('qe-date');
    if (dateEl && typeof dashTodayISO === 'function') dateEl.value = dashTodayISO();

    var kinds = document.getElementById('qe-kinds');
    if (kinds) {
      kinds.addEventListener('click', function (e) {
        var b = e.target.closest('button');
        if (!b) return;
        kinds.querySelectorAll('button').forEach(function (x) { x.classList.remove('on'); });
        b.classList.add('on');
        qeKind = b.getAttribute('data-kind') || 'expense';
        qeSyncFields();
        qeSchedulePreview();
      });
    }

    ['qe-amount', 'qe-date', 'qe-desc', 'qe-from', 'qe-to', 'qe-cat'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) {
        el.addEventListener('input', qeSchedulePreview);
        el.addEventListener('change', qeSchedulePreview);
      }
    });

    var form = document.getElementById('qe-form');
    if (form) form.addEventListener('submit', qeSubmit);
  }
  appWithAccounts(function () { qeSyncFields(); });
}

function qeSetAccounts(accounts) {
  qeAccounts = accounts || [];
  if (qeInitDone) qeSyncFields();
}

function qeFillSelect(sel, list, preferred) {
  if (!sel) return;
  var prev = sel.value || preferred || '';
  var html = '<option value="">\u2014 select \u2014</option>';
  list.forEach(function (a) {
    html += '<option value="' + a.id + '">' + htmlEsc(a.name) + '</option>';
  });
  sel.innerHTML = html;
  if (prev && list.some(function (a) { return String(a.id) === String(prev); })) {
    sel.value = String(prev);
  }
}

function qeSyncFields() {
  var fromWrap = document.getElementById('qe-from-wrap');
  var toWrap = document.getElementById('qe-to-wrap');
  var catWrap = document.getElementById('qe-cat-wrap');
  if (!fromWrap) return;

  fromWrap.style.display = (qeKind === 'income') ? 'none' : '';
  toWrap.style.display = (qeKind === 'expense') ? 'none' : '';
  catWrap.style.display = (qeKind === 'transfer') ? 'none' : '';

  var cash = qeAccounts.filter(function (a) { return a.type === 'asset' || a.type === 'liability'; });
  var lastFrom = '';
  try { lastFrom = localStorage.getItem('pf.lastFrom') || ''; } catch (e) { /* ignore */ }
  qeFillSelect(document.getElementById('qe-from'), cash, lastFrom);
  qeFillSelect(document.getElementById('qe-to'), cash, '');
  if (qeKind === 'expense') {
    qeFillSelect(document.getElementById('qe-cat'), qeAccounts.filter(function (a) { return a.type === 'expense'; }), '');
  } else if (qeKind === 'income') {
    qeFillSelect(document.getElementById('qe-cat'), qeAccounts.filter(function (a) { return a.type === 'income'; }), '');
  }
}

function qeBuildBody() {
  var amtEl = document.getElementById('qe-amount');
  var dateEl = document.getElementById('qe-date');
  var descEl = document.getElementById('qe-desc');
  if (!amtEl || !dateEl || !descEl) return null;
  var amtStr = amtEl.value.trim();
  var desc = descEl.value.trim();
  var dt = dateEl.value;
  if (!amtStr || !desc || !dt || typeof parseAmount !== 'function') return null;
  var minor = parseAmount(amtStr);
  if (minor === null || minor <= 0) return null;

  var body = { kind: qeKind, entry_date: dt, description: desc, amount_minor: minor };
  if (qeKind === 'expense') {
    body.from_account_id = parseInt(document.getElementById('qe-from').value, 10);
    body.category_account_id = parseInt(document.getElementById('qe-cat').value, 10);
    if (!body.from_account_id || !body.category_account_id) return null;
  } else if (qeKind === 'income') {
    body.to_account_id = parseInt(document.getElementById('qe-to').value, 10);
    body.category_account_id = parseInt(document.getElementById('qe-cat').value, 10);
    if (!body.to_account_id || !body.category_account_id) return null;
  } else if (qeKind === 'transfer') {
    body.from_account_id = parseInt(document.getElementById('qe-from').value, 10);
    body.to_account_id = parseInt(document.getElementById('qe-to').value, 10);
    if (!body.from_account_id || !body.to_account_id) return null;
  }
  return body;
}

function qeSchedulePreview() {
  clearTimeout(qeTimer);
  qeTimer = setTimeout(qeRunPreview, 220);
}

function qeRunPreview() {
  var box = document.getElementById('qe-preview');
  if (!box) return;
  var body = qeBuildBody();
  if (!body) {
    box.textContent = 'Fill in amount, description and accounts for live Dr/Cr preview.';
    return;
  }
  post('/api/transactions/preview', body).then(function (data) {
    var lines = data.lines || [];
    var parts = lines.map(function (l) {
      var side = l.debit_minor > 0 ? 'Dr' : 'Cr';
      return side + ' ' + (l.name || l.account_id) + ' ' + fmtMinor(l.debit_minor || l.credit_minor);
    });
    box.textContent = parts.join(' \u2014 ');
  }).catch(function (e) {
    box.textContent = e && e.message ? e.message : 'Invalid entry';
  });
}

function qeSubmit(e) {
  e.preventDefault();
  var body = qeBuildBody();
  if (!body) {
    toast('Fill in amount, description, and accounts.', 'error');
    return;
  }
  var btn = document.getElementById('qe-save');
  if (btn) btn.disabled = true;
  post('/api/transactions', body).then(function () {
    if (body.from_account_id) {
      try { localStorage.setItem('pf.lastFrom', String(body.from_account_id)); } catch (err) { /* ignore */ }
    }
    toast('Posted.', 'ok');
    document.getElementById('qe-amount').value = '';
    document.getElementById('qe-desc').value = '';
    qeRunPreview();
    if (typeof loadDashboard === 'function') loadDashboard(dashAsOf);
  }).catch(function () {
    /* toast shown in post() */
  }).finally(function () {
    if (btn) btn.disabled = false;
  });
}
