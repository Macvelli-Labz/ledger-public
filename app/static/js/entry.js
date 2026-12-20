/* htmlEsc lives in dashboard.js (loaded first). Do not redefine it here. */
/**
 * Entry form — live preview, amount parsing, save.
 *
 * Global: get, post, fmtMinor, toast (from api.js)
 */
/* global get, post, fmtMinor, toast */

var _accounts = null;
var _replaceEntryId = null; /* set by startReplace(); null = create */

var _previewTimer = null;
var _lastFrom = null;

/**
 * Parse a user-typed amount string to sen (integer minor units).
 *
 * "1,250.50" → 125050
 * "1250.5"   → 125050
 * "1250"     → 125000
 * Anything else → null.
 *
 * Never returns a float.
 */
function parseAmount(str) {
  var s = str.replace(/,/g, '');
  if (!/^\d+(\.\d{1,2})?$/.test(s)) {
    return null;
  }
  var parts = s.split('.');
  var minor = parseInt(parts[0], 10) * 100;
  if (parts.length > 1) {
    var frac = parts[1];
    if (frac.length === 1) {
      frac = frac + '0';
    }
    minor += parseInt(frac, 10);
  }
  return minor;
}

/**
 * Format a preview line: "Dr AccountName RM 124.50" or "Cr AccountName RM 124.50".
 */
function fmtPreviewLine(line) {
  var prefix = line.debit_minor > 0 ? 'Dr' : 'Cr';
  var acct = line.name || ('account ' + line.account_id);
  var amt = fmtMinor(line.debit_minor || line.credit_minor);
  return prefix + ' ' + htmlEsc(acct) + ' ' + htmlEsc(amt);
}

/* ---- Public API ---- */

function resetEntryForm() {
  _replaceEntryId = null;
  var btn = document.getElementById('save-btn');
  if (btn) {
    btn.innerText = 'Save';
    btn.disabled = false;
  }
  _clearForm();
  setToday();
  var kindBtns = document.querySelectorAll('#entry-kind .kind-btn');
  kindBtns.forEach(function (b, i) {
    b.classList.toggle('active', i === 0);
  });
  _showFields('expense');
}

function initEntry() {
  _lastFrom = localStorage.getItem('pf.lastFrom') || '';

  /* today */
  setToday();

  /* seed account dropdowns */
  if (_accounts) {
    _populateDropdowns();
    _showFields(_getKind());
  }

  /* kind buttons */
  var kindBtns = document.querySelectorAll('#entry-kind .kind-btn');
  kindBtns.forEach(function (btn) {
    btn.addEventListener('click', function () {
      kindBtns.forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      _showFields(btn.getAttribute('data-kind'));
    });
  });

  /* input listeners for live preview */
  var inputs = ['entry-date', 'entry-desc', 'entry-from', 'entry-to',
                'entry-category', 'entry-amount', 'entry-interest'];
  inputs.forEach(function (id) {
    var el = document.getElementById(id);
    if (el) el.addEventListener('input', _debouncePreview);
  });

  /* save button */
  document.getElementById('save-btn').addEventListener('click', _save);
}

function setEntryAccounts(accounts) {
  _accounts = accounts;
  _populateDropdowns();
  _showFields(_getKind());
}

function setToday() {
  var d = new Date();
  var yyyy = d.getFullYear();
  var mm = String(d.getMonth() + 1).padStart(2, '0');
  var dd = String(d.getDate()).padStart(2, '0');
  document.getElementById('entry-date').value = yyyy + '-' + mm + '-' + dd;
}

function _populateDropdowns() {
  if (!_accounts) return;

  var fromSel = document.getElementById('entry-from');
  var toSel = document.getElementById('entry-to');
  var catSel = document.getElementById('entry-category');

  /* Cash accounts (asset / liability) */
  var cash = _accounts.filter(function (a) {
    return a.type === 'asset' || a.type === 'liability';
  });

  /* Expense category accounts */
  var expenses = _accounts.filter(function (a) { return a.type === 'expense'; });

  /* Income category accounts */
  var incomes = _accounts.filter(function (a) { return a.type === 'income'; });

  _fillSelect(fromSel, cash);
  _fillSelect(toSel, cash);
  _fillSelect(catSel, _accounts.filter(function (a) { return true; }));

  /* Apply the remembered From account (pf.lastFrom) if it is still valid.
     _fillSelect restores a saved value only when the dropdown already had
     one; on first open it is empty, so the remembered account never landed.
     This is the one place that actually applies it. */
  if (_lastFrom && fromSel) {
    var valid = cash.some(function (a) { return String(a.id) === _lastFrom; });
    if (valid) fromSel.value = _lastFrom;
  }
}

function _fillSelect(sel, accounts) {
  var saved = sel.value;
  var html = '<option value="">— select —</option>';
  accounts.forEach(function (a) {
    html += '<option value="' + a.id + '">' + htmlEsc(a.name) + '</option>';
  });
  sel.innerHTML = html;
  /* Restore saved value if still valid */
  if (saved && accounts.some(function (a) { return a.id == saved; })) {
    sel.value = saved;
  }
}

function _getKind() {
  return document.getElementById('entry-kind-hidden').value || 'expense';
}

/**
 * Show / hide form fields based on kind.
 *
 * expense: from, category, amount
 * income:  to, category, amount
 * transfer: from, to, amount
 * loan_payment: from, to, category, amount, interest
 * opening: to, amount
 */
function _showFields(kind) {
  document.getElementById('entry-kind-hidden').value = kind || 'expense';

  /* Show all rows first */
  document.getElementById('from-row').style.display = '';
  document.getElementById('to-row').style.display = '';
  document.getElementById('category-row').style.display = '';
  document.getElementById('interest-row').style.display = 'none';

  /* Then hide as needed */
  if (kind === 'expense') {
    document.getElementById('to-row').style.display = 'none';
    document.getElementById('interest-row').style.display = 'none';
  } else if (kind === 'income') {
    document.getElementById('from-row').style.display = 'none';
    document.getElementById('interest-row').style.display = 'none';
  } else if (kind === 'transfer') {
    document.getElementById('category-row').style.display = 'none';
    document.getElementById('interest-row').style.display = 'none';
  } else if (kind === 'loan_payment') {
    /* all shown, including interest */
    document.getElementById('interest-row').style.display = '';
  } else if (kind === 'opening') {
    document.getElementById('from-row').style.display = 'none';
    document.getElementById('category-row').style.display = 'none';
    document.getElementById('interest-row').style.display = 'none';
  }

  /* The dropdowns only offer the account types this kind accepts, so a
     wrong type cannot be picked (the server rejects it as
     'wrong_account_type'). _fillSelect keeps a still-valid saved value and
     clears a stale one when the kind changes. */
  if (_accounts) {
    var cashAccts = _accounts.filter(function (a) {
      return a.type === 'asset' || a.type === 'liability';
    });
    var fromSel = document.getElementById('entry-from');
    var toSel = document.getElementById('entry-to');
    var catSel = document.getElementById('entry-category');

    if (fromSel) _fillSelect(fromSel, cashAccts);
    if (toSel) {
      /* A loan payment's `to` is the loan or card being paid down — a
         liability. Showing bank accounts there only invites the error. */
      _fillSelect(toSel, kind === 'loan_payment'
        ? cashAccts.filter(function (a) { return a.type === 'liability'; })
        : cashAccts);
    }

    var catType = (kind === 'income') ? 'income'
                : (kind === 'expense' || kind === 'loan_payment') ? 'expense'
                : null;
    if (catSel && catType) {
      _fillSelect(catSel, _accounts.filter(function (a) {
        return a.type === catType;
      }));
    }
  }
}

function _debouncePreview() {
  clearTimeout(_previewTimer);
  _previewTimer = setTimeout(_doPreview, 250);
}

function _doPreview() {
  var body = _buildPreviewBody();
  if (!body) {
    document.getElementById('preview-area').innerHTML =
      '<div class="preview-line muted">Fill in date, description and amount to see what will post.</div>';
    return;
  }
  post('/api/transactions/preview', body)
    .then(function (data) {
      _clearError();
      var lines = data.lines || [];
      if (lines.length > 0) {
        var parts = lines.map(function (l) { return fmtPreviewLine(l); });
        var previewHtml = '<div class="preview-line">This will post: ' +
          parts.join(' \u2014 ') + '</div>';
        document.getElementById('preview-area').innerHTML = previewHtml;
        document.getElementById('save-btn').disabled = false;
      }
    })
    .catch(function (e) {
      _showError(e);
    });
}

function _buildPreviewBody() {
  var kind = _getKind();
  var dateVal = document.getElementById('entry-date').value;
  var descVal = document.getElementById('entry-desc').value;
  var amountStr = document.getElementById('entry-amount').value.trim();

  if (!dateVal || !descVal || !amountStr) return null;

  var minor = parseAmount(amountStr);
  if (minor === null) return null;

  var body = {
    kind: kind,
    entry_date: dateVal,
    description: descVal,
    amount_minor: minor,
  };

  if (kind === 'expense') {
    body.from_account_id = parseInt(document.getElementById('entry-from').value, 10);
    body.category_account_id = parseInt(document.getElementById('entry-category').value, 10);
  } else if (kind === 'income') {
    body.to_account_id = parseInt(document.getElementById('entry-to').value, 10);
    body.category_account_id = parseInt(document.getElementById('entry-category').value, 10);
  } else if (kind === 'transfer') {
    body.from_account_id = parseInt(document.getElementById('entry-from').value, 10);
    body.to_account_id = parseInt(document.getElementById('entry-to').value, 10);
  } else if (kind === 'loan_payment') {
    body.from_account_id = parseInt(document.getElementById('entry-from').value, 10);
    body.to_account_id = parseInt(document.getElementById('entry-to').value, 10);
    body.category_account_id = parseInt(document.getElementById('entry-category').value, 10);
    var intStr = document.getElementById('entry-interest').value.trim();
    if (intStr) {
      /* parseAmount, not parseInt: '12.50' is 1250 sen, never 12. */
      var intMinor = parseAmount(intStr);
      if (intMinor === null) return null;
      body.interest_minor = intMinor;
    }
  } else if (kind === 'opening') {
    body.to_account_id = parseInt(document.getElementById('entry-to').value, 10);
  }

  return body;
}

function _amountInput(minor) {
  /* 125050 -> '1,250.50' ; integer maths only, the inverse of parseAmount */
  var neg = minor < 0;
  var n = Math.abs(minor);
  var whole = String(Math.trunc(n / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  var sen = ('0' + (n % 100)).slice(-2);
  return (neg ? '-' : '') + whole + '.' + sen;
}

function _inferKind(lines, byId) {
  /* Mirror build_lines: the shape of the lines tells us which kind made them. */
  function typeOf(id) { var a = byId[id]; return a ? a.type : null; }
  var drs = lines.filter(function (l) { return l.debit_minor > 0; });
  var crs = lines.filter(function (l) { return l.credit_minor > 0; });
  if (lines.length === 3) return 'loan_payment';
  if (drs.length === 1 && crs.length === 1) {
    var d = typeOf(drs[0].account_id), c = typeOf(crs[0].account_id);
    if (d === 'expense') return 'expense';
    if (c === 'income') return 'income';
    if (d === 'equity' || c === 'equity') return 'opening';
    if (d === 'liability' && byId[drs[0].account_id] && byId[drs[0].account_id].subtype === 'loan') {
      return 'loan_payment';
    }
    if (d && c) return 'transfer';
  }
  return 'expense';
}

function startReplace(entryId, entry, lines) {
  if (entry.reverses_entry_id != null) {
    toast('A reversal cannot be edited. Post a new entry instead.', 'error');
    return;
  }
  var byId = {};
  (_accounts || []).forEach(function (a) { byId[a.id] = a; });
  var kind = _inferKind(lines, byId);

  var kindBtns = document.querySelectorAll('#entry-kind .kind-btn');
  kindBtns.forEach(function (b) {
    b.classList.remove('active');
    if (b.getAttribute('data-kind') === kind) b.classList.add('active');
  });
  document.getElementById('entry-kind-hidden').value = kind;
  _showFields(kind);

  document.getElementById('entry-date').value = entry.entry_date;
  document.getElementById('entry-desc').value = entry.description;
  document.getElementById('entry-amount').value = _amountInput(entry.amount_minor);

  var drs = lines.filter(function (l) { return l.debit_minor > 0; });
  var crs = lines.filter(function (l) { return l.credit_minor > 0; });
  function pick(sel, accountId) {
    var el = document.getElementById(sel);
    if (el) el.value = String(accountId);
  }
  if (kind === 'expense') {
    pick('entry-from', crs[0].account_id);
    pick('entry-category', drs[0].account_id);
  } else if (kind === 'income') {
    pick('entry-to', drs[0].account_id);
    pick('entry-category', crs[0].account_id);
  } else if (kind === 'transfer') {
    pick('entry-from', crs[0].account_id);
    pick('entry-to', drs[0].account_id);
  } else if (kind === 'loan_payment') {
    pick('entry-from', crs[0].account_id);
    pick('entry-to', drs[0].account_id);
    if (drs[1]) {
      pick('entry-category', drs[1].account_id);
      document.getElementById('entry-interest').value = _amountInput(drs[1].debit_minor);
    } else {
      document.getElementById('entry-interest').value = '0.00';
    }
  } else if (kind === 'opening') {
    var nonEquity = drs.concat(crs).filter(function (l) {
      return byId[l.account_id] && byId[l.account_id].type !== 'equity';
    })[0];
    if (nonEquity) pick('entry-to', nonEquity.account_id);
  }

  _replaceEntryId = entryId;
  document.getElementById('save-btn').innerText = 'Save replacement';
  document.querySelector('.tab[data-panel="entry-panel"]').click();
  _debouncePreview();
}

function _save() {
  var body = _buildPreviewBody();
  if (!body) {
    toast('Please fill in all fields.', 'error');
    return;
  }

  /* Validate amount display */
  var amountStr = document.getElementById('entry-amount').value.trim();
  var minor = parseAmount(amountStr);
  if (minor === null) {
    _showError(new Error('Enter a valid amount, e.g. 1,250.50'));
    return;
  }

  var replacing = _replaceEntryId;
  var url = replacing ? ('/api/transactions/' + replacing + '/replace')
                      : '/api/transactions';
  post(url, body)
    .then(function (data) {
      /* Remember the from account for next time */
      if (body.from_account_id) {
        localStorage.setItem('pf.lastFrom', body.from_account_id);
      }
      toast(replacing
        ? 'Original reversed and replaced. The history keeps all three \u2014 nothing is deleted.'
        : 'Posted.', 'ok');
      _replaceEntryId = null;
      document.getElementById('save-btn').innerText = 'Save';
      _clearForm();
      _switchToLedger();
      /* The ledger may already be rendered; reload so the new rows show. */
      if (typeof loadLedger === 'function') loadLedger();
    })
    .catch(function (e) {
      _showError(e);
    });
}

function _clearForm() {
  document.getElementById('entry-desc').value = '';
  document.getElementById('entry-amount').value = '';
  document.getElementById('entry-interest').value = '';
  document.getElementById('preview-area').innerHTML = '';
  _clearError();
}

function _switchToLedger() {
  /* Find the ledger tab and click it */
  var ledgerTab = document.querySelector('.tab[data-panel="ledger-panel"]');
  if (ledgerTab) {
    ledgerTab.click();
  }
}

function _clearError() {
  document.getElementById('preview-error').innerHTML = '';
}

function _showError(e) {
  var code = '';
  if (e && e.message) {
    code = e.message;
  }
  if (typeof e === 'string') {
    code = e;
  }
  document.getElementById('preview-error').innerHTML =
    '<span class="error-msg">' + htmlEsc(code) + '</span>';
  document.getElementById('save-btn').disabled = true;
}
