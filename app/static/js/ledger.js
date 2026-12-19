/**
 * Ledger tab — list, filter, expand, reverse, replace.
 *
 * Global: get, post, fmtMinor, toast (from api.js)
 */
/* global get, post, fmtMinor, toast */

var _ledgerOffset = 0;
var _ledgerTotal = 0;
var _ledgerLimit = 100;

function loadLedger() {
  _ledgerOffset = 0;
  _ledgerTotal = 0;
  _loadEntries(false);

  /* Filter listeners */
  document.getElementById('ledger-from').addEventListener('change', _resetAndLoad);
  document.getElementById('ledger-to').addEventListener('change', _resetAndLoad);
  document.getElementById('ledger-account').addEventListener('change', _resetAndLoad);
  document.getElementById('load-more-btn').addEventListener('click', _loadMore);
}

function setLedgerAccounts(accounts) {
  var sel = document.getElementById('ledger-account');
  var html = '<option value="">All accounts</option>';
  accounts.forEach(function (a) {
    html += '<option value="' + a.id + '">' + htmlEsc(a.name) + '</option>';
  });
  sel.innerHTML = html;
}

function _resetAndLoad() {
  _ledgerOffset = 0;
  _loadEntries(false);
}

function _loadEntries(append) {
  var url = '/api/transactions?limit=' + _ledgerLimit + '&offset=' + _ledgerOffset;
  var fromVal = document.getElementById('ledger-from').value;
  var toVal = document.getElementById('ledger-to').value;
  var acctVal = document.getElementById('ledger-account').value;

  if (fromVal) url += '&from=' + encodeURIComponent(fromVal);
  if (toVal) url += '&to=' + encodeURIComponent(toVal);
  if (acctVal) url += '&account_id=' + encodeURIComponent(acctVal);

  get(url)
    .then(function (data) {
      _renderTable(data.items, data.total, data.limit, data.offset, append);
      _ledgerTotal = data.total;
      _ledgerOffset = data.offset + data.limit;
    })
    .catch(function (e) {
      console.error('Ledger load failed:', e);
    });
}

function _loadMore() {
  _loadEntries(true);
}

/* One <tr> per entry — shared by the replace and append paths. */
function _entryRowHtml(item) {
  return '<tr class="ledger-row" data-entry-id="' + item.id + '">' +
    '<td>' + htmlEsc(item.entry_date) + '</td>' +
    '<td>' + htmlEsc(item.description) + '</td>' +
    '<td>' + htmlEsc(fmtMinor(item.amount_minor)) + '</td>' +
    '<td class="source-badge">' + htmlEsc(item.source_type) + '</td>' +
    '</tr>';
}

/* Row click → expand. Bound once per row. */
function _bindLedgerRow(row) {
  row.addEventListener('click', function () {
    _expandEntry(parseInt(this.getAttribute('data-entry-id'), 10));
  });
}

function _renderTable(items, total, limit, offset, append) {
  var wrap = document.getElementById('ledger-table-wrap');

  /* Guard: an append with no existing <tbody> means the table was replaced
     under us (e.g. a filter change landed) — fall back to a full replace. */
  var tbody = wrap.querySelector('tbody');
  if (append && !tbody) append = false;

  if (items.length === 0) {
    if (append) {
      /* Nothing new came back; keep the rows on screen, close the button. */
      document.getElementById('load-more-btn').style.display = 'none';
      return;
    }
    wrap.innerHTML = '<p class="no-entries">No entries found.</p>';
    document.getElementById('ledger-count').textContent = 'Showing 0 of 0';
    document.getElementById('load-more-btn').style.display = 'none';
    return;
  }

  if (append) {
    /* Page N+1: add the <tr>s into the existing <tbody>, no wrapper rewrite. */
    var existing = tbody.querySelectorAll('.ledger-row').length;
    var newRows = '';
    items.forEach(function (item) { newRows += _entryRowHtml(item); });
    tbody.insertAdjacentHTML('beforeend', newRows);
    var allRows = tbody.querySelectorAll('.ledger-row');
    for (var i = existing; i < allRows.length; i++) {
      _bindLedgerRow(allRows[i]);
    }
    document.getElementById('ledger-count').textContent =
      'Showing ' + (offset + items.length) + ' of ' + total;
  } else {
    /* First load / filter change: replace the whole table. */
    var rows = '<table class="ledger-table"><thead><tr>' +
      '<th>Date</th><th>Description</th><th>Amount</th><th>Source</th></tr></thead><tbody>';
    items.forEach(function (item) { rows += _entryRowHtml(item); });
    rows += '</tbody></table>';
    wrap.innerHTML = rows;

    document.getElementById('ledger-count').textContent =
      'Showing ' + items.length + ' of ' + total;

    wrap.querySelectorAll('.ledger-row').forEach(function (row) {
      _bindLedgerRow(row);
    });
  }

  /* Load more button */
  var remaining = total - (offset + items.length);
  document.getElementById('load-more-btn').style.display =
    remaining > 0 ? '' : 'none';
}

function _expandEntry(entryId) {
  var detailEl = document.getElementById('ledger-detail');
  get('/api/transactions/' + entryId)
    .then(function (data) {
      _renderDetail(data);
      detailEl.style.display = 'block';
    })
    .catch(function (e) {
      console.error('Entry detail failed:', e);
    });
}

function _renderDetail(data) {
  var entry = data.entry;
  var lines = data.lines || [];

  var html = '<div class="detail-header">' +
    '<strong>' + htmlEsc(entry.description) + '</strong>' +
    '  <span class="detail-date">' + htmlEsc(entry.entry_date) + '</span>' +
    '  <span class="source-badge">' + htmlEsc(entry.source_type) + '</span>' +
    '</div>';

  html += '<div class="detail-lines">';
  lines.forEach(function (line) {
    if (line.debit_minor > 0) {
      html += '<div class="detail-line dr">Dr ' +
        htmlEsc(line.name) + '  ' + htmlEsc(fmtMinor(line.debit_minor)) +
        (line.memo ? ' <span class="muted">' + htmlEsc(line.memo) + '</span>' : '') + '</div>';
    } else if (line.credit_minor > 0) {
      html += '<div class="detail-line cr">Cr ' +
        htmlEsc(line.name) + '  ' + htmlEsc(fmtMinor(line.credit_minor)) +
        (line.memo ? ' <span class="muted">' + htmlEsc(line.memo) + '</span>' : '') + '</div>';
    }
  });
  html += '</div>';

  /* Action buttons — reverse and replace only. A reversal is final: it cannot be
     reversed (409 cannot_reverse_reversal) nor replaced, so offering the buttons
     would be a dead end. */
  html += '<div class="detail-actions">';
  if (entry.reverses_entry_id != null) {
    html += '<span class="muted">This is a reversal. Nothing further to do.</span>';
  } else {
    html += '<button type="button" class="btn-reverse" data-entry-id="' + entry.id + '">Reverse</button>';
    html += '<input type="text" id="reverse-reason" class="reason-input" placeholder="Reason (optional)" maxlength="120">';
    html += '<button type="button" class="btn-replace" data-entry-id="' + entry.id + '">Edit</button>';
  }
  html += '</div>';

  document.getElementById('ledger-detail').innerHTML = html;

  /* Reverse button */
  var reverseBtn = document.querySelector('.btn-reverse');
  if (reverseBtn) {
    reverseBtn.addEventListener('click', function () {
      _doReverse(parseInt(this.getAttribute('data-entry-id'), 10));
    });
  }

  /* Edit/Replace button */
  var replaceBtn = document.querySelector('.btn-replace');
  if (replaceBtn) {
    replaceBtn.addEventListener('click', function () {
      _doReplace(parseInt(this.getAttribute('data-entry-id'), 10), data);
    });
  }
}

function _doReverse(entryId) {
  var box = document.getElementById('reverse-reason');
  var reason = (box && box.value ? box.value.trim() : '') || 'reversed';
  post('/api/transactions/' + entryId + '/reverse', { reason: reason })
    .then(function () {
      toast('Reversed. The history keeps both entries \u2014 nothing is deleted.', 'ok');
      /* Close detail and reload */
      document.getElementById('ledger-detail').style.display = 'none';
      _resetAndLoad();
    })
    .catch(function (e) {
      toast('Reverse failed: ' + (e.message || e), 'error');
    });
}

function _doReplace(entryId, data) {
  /* Replace is reverse + repost in ONE transaction, so the form must post to
     /replace, never /create. startReplace() owns that mode. */
  if (typeof startReplace !== 'function') {
    toast('Entry form is not loaded.', 'error');
    return;
  }
  startReplace(entryId, data.entry, data.lines || []);
}

function _openEntryForm(entry, lines) {
  /* Switch to entry tab */
  var entryTab = document.querySelector('.tab[data-panel="entry-panel"]');
  if (entryTab) {
    entryTab.click();
  }

  /* Set the kind from the first line analysis */
  /* We need to reconstruct the kind from the line data.
     For now, we set the kind from source_type: 'manual' entries can be replaced.
     We'll use a simple heuristic: count debits and credits to infer kind. */
  var drCount = 0, crCount = 0;
  var kind = 'expense'; /* default */

  lines.forEach(function (line) {
    if (line.debit_minor > 0) drCount++;
    if (line.credit_minor > 0) crCount++;
  });

  /* Set the description and date */
  document.getElementById('entry-date').value = entry.entry_date;
  document.getElementById('entry-desc').value = entry.description;

  /* Set the amount from the entry */
  document.getElementById('entry-amount').value = _fmtDisplayMinor(entry.amount_minor);

  /* Try to infer and set the kind */
  /* If we can determine the kind from source_key pattern, use that */
  if (entry.source_key && entry.source_key.indexOf('replace_') === 0) {
    /* This was a replacement, infer from original */
  }

  /* For now, default to expense and let the user adjust */
  var kindBtns = document.querySelectorAll('#entry-kind .kind-btn');
  kindBtns.forEach(function (b) {
    b.classList.remove('active');
    if (b.getAttribute('data-kind') === kind) {
      b.classList.add('active');
    }
  });
  document.getElementById('entry-kind-hidden').value = kind;
  _showFields(kind);

  /* Set account IDs from line data */
  lines.forEach(function (line) {
    /* Mark which account is debit and which is credit */
    /* Simple: set from/to based on first debit/credit line */
  });

  /* Trigger a preview */
  _debouncePreview();
}

function _fmtDisplayMinor(minor) {
  var rm = Math.trunc(minor / 100);
  var sen = Math.abs(minor) % 100;
  var s = String(sen);
  if (s.length < 2) s = '0' + s;
  return rm + '.' + s;
}

/* htmlEsc lives in dashboard.js (loaded first). Do not redefine it here. */
