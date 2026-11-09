/* Personal Finance — app shell
 *
 * Owns: sidebar / mobile tabs, panel switching, the entry drawer,
 * the month picker's open/close, page titles.
 *
 * Tabs stay `.tab[data-panel]` so ledger.js / entry.js can still click
 * them by name ("switch to the ledger after saving", "open the entry
 * form to replace a row").
 */

/* global loadDashboard, initEntry, loadLedger, setEntryAccounts, setLedgerAccounts, planLoad, repLoad */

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
