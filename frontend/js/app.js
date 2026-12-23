/* app.js — bootstrap, router sederhana, handling sesi (docs ideas §4) */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  var viewEl = null;

  // ---- render header sesuai status login ----
  function setHeader(show) {
    var header = dom.qs('#appHeader');
    header.hidden = !show;
    document.body.classList.toggle('has-header', !!show);
    var nav = dom.qs('#topNav');
    nav.style.display = show ? '' : 'none';
  }

  function setConn(ok, label) {
    state.serverOnline = ok;
    var dot = dom.qs('#connDot');
    var txt = dom.qs('#connText');
    dot.className = 'conn-dot ' + (ok ? 'ok' : 'bad');
    txt.textContent = label || (ok ? 'terhubung' : 'offline');
  }

  function setView(name) {
    state.currentView = name;
    var navFiles = dom.qs('#navFiles');
    var navSettings = dom.qs('#navSettings');
    navFiles.classList.toggle('active', name === 'files');
    navSettings.classList.toggle('active', name === 'settings');
    RL.emit('view.changed', name);
    if (name === 'files') { RL.views.files.render(viewEl); }
    else if (name === 'settings') { RL.views.settings.render(viewEl); }
    else if (name === 'login') { RL.views.login.render(viewEl); }
  }

  // ---- sesi ----
  function enterSession(session) {
    state.session = session;
    setHeader(true);
    setConn(true, (state.serverInfo && state.serverInfo.host_name) || 'terhubung');
    RL.api.wsConnect();
    RL.emit('session.changed', session);
    setView('files');
  }

  function exitSession(reason) {
    state.session = null;
    state.currentPath = '';
    state.files = [];
    RL.api.wsDisconnect();
    setHeader(false);
    RL.emit('session.changed', null);
    if (reason === 'expired') {
      dom.toast('Sesi kadaluarsa. Silakan login lagi.', 'err');
    }
    setView('login');
  }

  function validateExistingToken() {
    var t = RL.api.token();
    if (!t) { return false; }
    RL.api.me().then(function (res) {
      enterSession({
        token: t,
        role: res.role,
        username: res.username,
        expires_at: res.expires_at
      });
    }, function () {
      RL.api.setToken('');
      exitSession();
    });
    return true;
  }

  // ---- boot ----
  function boot() {
    viewEl = dom.qs('#view');
    RL.views.settings.loadTheme();
    RL.views.uploads.init();

    // nav header
    dom.qs('#navFiles').addEventListener('click', function () { setView('files'); });
    dom.qs('#navSettings').addEventListener('click', function () { setView('settings'); });
    dom.qs('#navLogout').addEventListener('click', function () {
      RL.api.logout().then(function () {
        exitSession();
        dom.toast('Keluar.', 'ok');
      }, function () {
        exitSession();
      });
    });
    dom.qs('#uploadPanelClose');

    // 401 global -> kembali ke login (docs ideas §6.3)
    RL.on('session.expired', function () {
      if (state.session) { exitSession('expired'); }
      else { RL.api.setToken(''); setView('login'); }
    });

    // login view selesai -> masuk sesi
    RL.on('session.new', function (sess) { enterSession(sess); });

    // kesehatan server
    RL.on('api.serverError', function () { setConn(false, 'server error'); });
    RL.on('api.ok', function () {
      if (!state.serverOnline) { setConn(true, (state.serverInfo && state.serverInfo.host_name) || 'terhubung'); }
    });

    // fetch info server dulu (guest butuh ini sebelum login, kontrak §2.2)
    RL.api.info().then(function (info) {
      state.serverInfo = info;
      state.capabilities = info.capabilities || {};
      RL.emit('capabilities.changed', state.capabilities);

      // warning non-blocking kalau contract_version beda (kontrak §8)
      if (info.contract_version !== '1.0') {
        dom.toast('Versi kontrak beda: server ' + info.contract_version, 'err', 6000);
      }

      // prioritas query param: host_token (auto-login host) > qr (pairing)
      var params = new URLSearchParams(location.search);
      var hostToken = params.get('host_token');
      var qrCode = params.get('qr');

      if (hostToken) {
        // auto-login host dari dalam app (docs ideas §3.2); token disingle-use dari URL
        RL.api.setToken(hostToken);
        stripQuery();
        if (!validateExistingToken()) { RL.api.setToken(''); setView('login'); }
        return;
      }
      if (qrCode) {
        state.pendingQrCode = qrCode;
        stripQuery();
      }
      if (!validateExistingToken()) { setView('login'); }
    }, function (err) {
      // server nggak reach (docs ideas §6.3)
      setConn(false, 'server nggak reach');
      setHeader(false);
      viewEl.innerHTML = '';
      viewEl.appendChild(dom.el('div', { class: 'login-wrap' }, [
        dom.el('div', { class: 'login-card' }, [
          dom.el('div', { class: 'login-brand' }, [dom.el('h1', { text: 'RaaLay' })]),
          dom.el('p', { class: 'login-host', text: 'Nggak bisa reach server di ' + location.host }),
          dom.el('button', {
            class: 'btn btn-primary btn-block',
            text: 'Coba lagi',
            onclick: function () { location.reload(); }
          }),
          err && err.message ? dom.el('p', { class: 'login-host', text: err.message }) : null
        ])
      ]));
    });
  }

  function stripQuery() {
    try {
      history.replaceState(null, '', location.pathname);
    } catch (e) { /* file:// atau konteks aneh: biarkan */ }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
