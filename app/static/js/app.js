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
      if (target === 'ledger-panel' && !appLedgerInit) {
        appLedgerInit = true;
        appWithAccounts(loadLedger);
      }
      if (target === 'plan-panel' && !appPlanInit) {
        appPlanInit = true;
        planLoad();
      }
      if (target === 'reports-panel' && !appRepInit) {
        appRepInit = true;
        repLoad();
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

  /* theme: the inline <head> script already set data-theme; sync state + UI */
  var savedTheme = 'console';
  try { savedTheme = localStorage.getItem(THEME_KEY) || 'console'; } catch (e) { /* storage blocked */ }
  applyTheme(savedTheme, { persist: false, rerender: false });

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
    appAccountsLoaded = true;
    fn();
  }).catch(function (e) {
    console.error('Account load failed:', e);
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
    swatch: ['#F7F7F1', '#916540', '#4F7A45'] },
  { id: 'pulse', name: 'Pulse', note: 'Fintech light · purple accent',
    swatch: ['#EBEBEB', '#8C59BC', '#169A44'] },
  { id: 'ink', name: 'Ink', note: 'Dark graphite · steel-blue accent',
    swatch: ['#131519', '#5C9CE6', '#2EA45F'] }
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
