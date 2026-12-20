function get(path) {
  return fetch(path).then(function (res) {
    if (!res.ok) {
      return res.json().then(function (body) {
        toast(body.error && body.error.message, 'error');
        throw new Error(body.error && body.error.message);
      });
    }
    return res.json().then(function (body) {
      if (body && body.error) {
        toast(body.error.message, 'error');
        throw new Error(body.error.message);
      }
      return body.data != null ? body.data : body;
    });
  });
}

function post(path, body) {
  return fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  }).then(function (res) {
    if (!res.ok) {
      return res.json().then(function (b) {
        toast(b.error && b.error.message, 'error');
        throw new Error(b.error && b.error.message);
      });
    }
    return res.json().then(function (body) {
      if (body && body.error) {
        toast(body.error.message, 'error');
        throw new Error(body.error.message);
      }
      return body.data != null ? body.data : body;
    });
  });
}

function put(path, body) {
  return fetch(path, {
    method: 'PUT',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  }).then(function (res) {
    if (!res.ok) {
      return res.json().then(function (b) {
        toast(b.error && b.error.message, 'error');
        throw new Error(b.error && b.error.message);
      });
    }
    return res.json().then(function (body) {
      if (body && body.error) {
        toast(body.error.message, 'error');
        throw new Error(body.error.message);
      }
      return body.data != null ? body.data : body;
    });
  });
}

function fmtMinor(minor) {
  if (minor === 0) return 'RM 0.00';
  var neg = minor < 0;
  var abs = Math.abs(minor);
  var rm = Math.trunc(abs / 100);
  var sen = abs % 100;
  var s = String(sen);
  if (s.length < 2) s = '0' + s;
  var thousands = String(rm).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  var prefix = neg ? '-RM ' : 'RM ';
  return prefix + thousands + '.' + s;
}

/* Read a theme token off the document root, e.g. cssVar('--accent').
   JS-drawn SVG colours use this so they follow the active theme. */
function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

var _toastTimer = null;

function toast(message, kind) {
  var el = document.getElementById('toast');
  if (!el) return;
  clearTimeout(_toastTimer);
  el.textContent = message;
  el.className = 'toast ' + (kind || 'error');
  el.style.display = 'block';
  _toastTimer = setTimeout(function () {
    el.style.display = 'none';
  }, 4000);
}
