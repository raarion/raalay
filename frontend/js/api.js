/* api.js — satu-satunya module yang ngobrol ke server (docs ideas §4.4).
   fetch buat endpoint biasa, XHR buat upload (butuh progress, Chromium 53).
   Error envelope kontrak (api-contract.md §1.4) di-parse jadi err.code. */
(function () {
  'use strict';
  window.RL = window.RL || {};

  var api = {};
  var TOKEN_KEY = 'rl_token';
  var ws = null;            // WebSocket aktif
  var wsAttempts = 0;       // utk exponential backoff
  var wsTimer = null;
  var wsClosedByUs = false;

  function token() { return sessionStorage.getItem(TOKEN_KEY) || ''; }
  function setToken(t) {
    if (t) { sessionStorage.setItem(TOKEN_KEY, t); }
    else { sessionStorage.removeItem(TOKEN_KEY); }
  }

  // Query builder sederhana (object -> "a=b&c=d", di-encode)
  function buildQuery(params) {
    var parts = [];
    Object.keys(params || {}).forEach(function (k) {
      var v = params[k];
      if (v === null || v === undefined || v === '') { return; }
      parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
    });
    return parts.join('&');
  }

  function apiUrl(path, params) {
    var q = buildQuery(params);
    return path + (q ? '?' + q : '');
  }

  // URL download/preview dengan token di query (kontrak §1.3, docs D7)
  function fileUrl(path, inline, name) {
    return apiUrl('/api/files/download', {
      path: path,
      token: token(),
      inline: inline ? '1' : ''
    });
  }

  // Parse response error envelope -> Error dgn .code/.status
  function parseErrorResponse(status, bodyText) {
    var code = 'INTERNAL';
    var message = 'HTTP ' + status;
    if (bodyText) {
      try {
        var parsed = JSON.parse(bodyText);
        if (parsed && parsed.error) {
          code = parsed.error.code || code;
          message = parsed.error.message || message;
        }
      } catch (e) { /* body bukan JSON */ }
    }
    var err = new Error(message);
    err.code = code;
    err.status = status;
    return err;
  }

  // Request generik dgn fetch. opts: { method, params, body, raw }
  function request(method, path, opts) {
    opts = opts || {};
    var url = apiUrl(path, opts.params);
    var headers = {};
    var t = token();
    if (t) { headers['Authorization'] = 'Bearer ' + t; }
    var body = null;
    if (opts.body !== undefined && opts.body !== null) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(opts.body);
    }
    return fetch(url, { method: method, headers: headers, body: body }).then(function (res) {
      if (res.status === 204) { return null; }
      if (opts.raw) {
        if (!res.ok) {
          return res.text().then(function (txt) { throw parseErrorResponse(res.status, txt); });
        }
        return res.blob();
      }
      return res.text().then(function (txt) {
        if (!res.ok) { throw parseErrorResponse(res.status, txt); }
        if (!txt) { return null; }
        return JSON.parse(txt);
      });
    }).then(function (data) {
      RL.emit('api.ok');
      return data;
    }, function (err) {
      if (err && err.code === 'AUTH_REQUIRED') {
        // Sesi kadaluarsa / token invalid (docs ideas §6.3)
        RL.emit('session.expired', err);
      }
      if (err && err.status >= 500) { RL.emit('api.serverError', err); }
      throw err;
    });
  }

  // ---- Endpoint kontrak (api-contract.md §2, §3) ----

  function health() { return request('GET', '/api/health'); }

  function info() { return request('GET', '/api/info'); }

  function login(username, password) {
    return request('POST', '/api/auth/login', { body: { username: username, password: password } })
      .then(function (res) {
        setToken(res.token);
        return res;
      });
  }

  function qrLogin(qrCode) {
    return request('POST', '/api/auth/qr', { body: { qr_code: qrCode } })
      .then(function (res) {
        setToken(res.token);
        return res;
      });
  }

  function qrGenerate() { return request('GET', '/api/auth/qr/generate'); }

  function logout() {
    return request('POST', '/api/auth/logout').then(function (res) {
      setToken('');
      return res;
    }, function (err) {
      setToken('');
      throw err;
    });
  }

  function me() { return request('GET', '/api/auth/me'); }

  function listFiles(path, includeHidden) {
    return request('GET', '/api/files', {
      params: { path: path || '', include_hidden: includeHidden ? 'true' : '' }
    });
  }

  function statFile(path) {
    return request('GET', '/api/files/stat', { params: { path: path } });
  }

  function getContent(path) {
    return request('GET', '/api/files/content', { params: { path: path } });
  }

  function putContent(path, content, ifModifiedSince) {
    var body = { path: path, content: content, encoding: 'utf-8' };
    if (ifModifiedSince) { body.if_modified_since = ifModifiedSince; }
    return request('PUT', '/api/files/content', { body: body });
  }

  function removeFile(path, recursive) {
    return request('DELETE', '/api/files', {
      params: { path: path, token: token(), recursive: recursive ? 'true' : '' }
    });
  }

  function mkdir(path) {
    return request('POST', '/api/files/mkdir', { body: { path: path } });
  }

  function rename(from, to) {
    return request('POST', '/api/files/rename', { body: { from: from, to: to } });
  }

  // Upload via XHR (kontrak §3.4: fetch nggak expose upload progress di Chromium 53)
  function uploadFile(file, dirPath, onProgress, overwrite) {
    return new Promise(function (resolve, reject) {
      var form = new FormData();
      form.append('file', file, file.name);
      if (dirPath) { form.append('path', dirPath); }
      if (overwrite) { form.append('overwrite', 'true'); }
      var xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/files/upload');
      var t = token();
      if (t) { xhr.setRequestHeader('Authorization', 'Bearer ' + t); }
      xhr.upload.onprogress = function (e) {
        if (e.lengthComputable && onProgress) {
          onProgress(e.loaded, e.total);
        }
      };
      xhr.onerror = function () {
        var err = new Error('Koneksi server terputus');
        err.code = 'INTERNAL';
        reject(err);
      };
      xhr.onload = function () {
        var txt = xhr.responseText || '';
        if (xhr.status >= 200 && xhr.status < 300) {
          try { resolve(JSON.parse(txt)); } catch (e) { resolve(null); }
        } else {
          reject(parseErrorResponse(xhr.status, txt));
        }
      };
      xhr.send(form);
    });
  }

  // ---- WebSocket (kontrak §4) ----
  function wsConnect() {
    if (!window.WebSocket) { return; }
    wsClosedByUs = false;
    var proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
    var url = proto + location.host + '/ws?token=' + encodeURIComponent(token());
    try { ws = new WebSocket(url); } catch (e) { scheduleReconnect(); return; }

    ws.onopen = function () {
      wsAttempts = 0;
      RL.state.wsConnected = true;
      RL.emit('ws.open');
      sendWs({ action: 'subscribe', topic: 'files' });
    };
    ws.onmessage = function (e) {
      var msg = null;
      try { msg = JSON.parse(e.data); } catch (ignore) { return; }
      if (msg && msg.event) { RL.emit('ws.' + msg.event, msg.data || {}); }
    };
    ws.onclose = function (e) {
      RL.state.wsConnected = false;
      RL.emit('ws.close', { code: e.code });
      if (!wsClosedByUs && e.code !== 4401) { scheduleReconnect(); }
    };
    ws.onerror = function () { /* onclose yang ngurus reconnect */ };
  }

  function sendWs(obj) {
    if (ws && ws.readyState === 1) {
      ws.send(JSON.stringify(obj));
      return true;
    }
    return false;
  }

  function scheduleReconnect() {
    // exponential backoff 1s, 2s, 4s ... max 30s (kontrak §4.3)
    if (wsClosedByUs || !token()) { return; }
    var delay = Math.min(30000, 1000 * Math.pow(2, wsAttempts));
    wsAttempts++;
    if (wsTimer) { clearTimeout(wsTimer); }
    wsTimer = setTimeout(function () {
      if (token()) { wsConnect(); }
    }, delay);
  }

  function wsDisconnect() {
    wsClosedByUs = true;
    if (wsTimer) { clearTimeout(wsTimer); wsTimer = null; }
    if (ws) { try { ws.close(); } catch (e) { /* sudah tutup */ } ws = null; }
    RL.state.wsConnected = false;
  }

  // Ping berkala biar koneksi WS dianggap hidup
  setInterval(function () {
    if (RL.state.wsConnected) { sendWs({ action: 'ping' }); }
  }, 30000);

  api.token = token;
  api.setToken = setToken;
  api.fileUrl = fileUrl;
  api.request = request;
  api.health = health;
  api.info = info;
  api.login = login;
  api.qrLogin = qrLogin;
  api.hostAccess = function () { return request('GET', '/api/host/access'); };
  api.hostStop = function () { return request('POST', '/api/host/stop'); };
  api.qrGenerate = qrGenerate;
  api.logout = logout;
  api.me = me;
  api.listFiles = listFiles;
  api.statFile = statFile;
  api.getContent = getContent;
  api.putContent = putContent;
  api.removeFile = removeFile;
  api.mkdir = mkdir;
  api.rename = rename;
  api.uploadFile = uploadFile;
  api.wsConnect = wsConnect;
  api.wsDisconnect = wsDisconnect;

  window.RL.api = api;
})();
