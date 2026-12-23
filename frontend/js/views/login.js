/* views/login.js — login password + tab kode QR (kontrak §2.3, §2.4) */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  function render(container) {
    var info = state.serverInfo || {};
    var hostLabel = info.host_name ? 'Nyambung ke ' + info.host_name : 'Menyambung ke server...';

    var tabPassword = dom.el('button', { class: 'tab active', type: 'button', text: 'Password' });
    var tabQr = dom.el('button', { class: 'tab', type: 'button', text: 'Kode QR' });
    var tabs = dom.el('div', { class: 'tabs' }, [tabPassword, tabQr]);

    var panePassword = dom.el('div', null, passwordPane());
    var paneQr = dom.el('div', { hidden: true }, qrPane());
    var errLine = dom.el('p', { class: 'banner warn', hidden: true });
    var busy = dom.el('div', { class: 'spinner', hidden: true });

    function showError(msg) {
      errLine.textContent = msg;
      errLine.hidden = false;
      busy.hidden = true;
    }

    function hideError() { errLine.hidden = true; }

    // Tab switch
    tabPassword.addEventListener('click', function () {
      tabPassword.classList.add('active'); tabQr.classList.remove('active');
      panePassword.hidden = false; paneQr.hidden = true; hideError();
    });
    tabQr.addEventListener('click', function () {
      tabQr.classList.add('active'); tabPassword.classList.remove('active');
      panePassword.hidden = true; paneQr.hidden = false; hideError();
    });

    function loginSuccess(res) {
      busy.hidden = true;
      // app.js yang denger 'session.new' -> masuk files view
      RL.emit('session.new', {
        token: RL.api.token(),
        role: res.role,
        username: res.username || null,
        expires_at: res.expires_at
      });
      try { localStorage.setItem('rl_last_user', res.username || ''); } catch (e) { /* privat mode */ }
    }

    function doPasswordLogin(user, pass, remember) {
      hideError();
      busy.hidden = false;
      RL.api.login(user, pass).then(loginSuccess, function (err) {
        if (err.code === 'AUTH_FAILED') { showError('Username atau password salah.'); }
        else if (err.code === 'RATE_LIMITED') { showError('Kebanyakan percobaan. Coba lagi semenit.'); }
        else { showError('Login gagal: ' + err.message); }
      });
    }

    function doQrLogin(code) {
      hideError();
      busy.hidden = false;
      RL.api.qrLogin(code).then(loginSuccess, function (err) {
        if (err.code === 'RATE_LIMITED') { showError('Kebanyakan percobaan. Coba lagi semenit.'); }
        else { showError('Kode QR nggak dikenal, udah kepakai, atau kadaluarsa.'); }
      });
    }

    // ---- pane password ----
    function passwordPane() {
      var lastUser = '';
      try { lastUser = localStorage.getItem('rl_last_user') || ''; } catch (e) { /* privat mode */ }
      var userInput = dom.el('input', { class: 'input', type: 'text', placeholder: 'guest', value: lastUser, autocomplete: 'username' });
      var passInput = dom.el('input', { class: 'input', type: 'password', placeholder: 'password', autocomplete: 'current-password' });
      var btn = dom.el('button', { class: 'btn btn-primary btn-block', type: 'submit', text: 'Masuk' });
      var form = dom.el('form', null, [
        dom.el('div', { class: 'field' }, [dom.el('label', { text: 'Username' }), userInput]),
        dom.el('div', { class: 'field' }, [dom.el('label', { text: 'Password' }), passInput]),
        btn
      ]);
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        if (!passInput.value) { showError('Password kosong.'); return; }
        doPasswordLogin(userInput.value || 'guest', passInput.value);
      });
      return [form];
    }

    // ---- pane QR ----
    function qrPane() {
      var codeInput = dom.el('input', {
        class: 'input', type: 'text', placeholder: 'RL-XXXXXX-YYYYYY',
        autocomplete: 'off'
      });
      var btn = dom.el('button', { class: 'btn btn-primary btn-block', type: 'submit', text: 'Tukar kode' });
      var form = dom.el('form', null, [
        dom.el('p', { class: 'login-host', text: 'Tempel kode pairing dari QR yang ditampilkan host.' }),
        dom.el('div', { class: 'field' }, [dom.el('label', { text: 'Kode pairing' }), codeInput]),
        btn
      ]);
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var code = (codeInput.value || '').trim();
        if (!code) { showError('Kode QR kosong.'); return; }
        doQrLogin(code);
      });
      return [form];
    }

    var logoHtml = '<svg class="brand-logo" viewBox="0 0 24 24" width="40" height="40" aria-hidden="true"><path fill="currentColor" d="M4 5h6v2H6v4H4V5zm16 0v6h-2V7h-4V5h6zM4 19v-6h2v4h4v2H4zm16 0h-6v-2h4v-4h2v6z"/><circle cx="12" cy="12" r="2.4" fill="currentColor"/></svg>';
    var card = dom.el('div', { class: 'login-card' }, [
      dom.el('div', { class: 'login-brand' }, [
        dom.el('div', { html: logoHtml }),
        dom.el('h1', { text: 'RaaLay' })
      ]),
      dom.el('p', { class: 'login-host', text: hostLabel }),
      tabs,
      errLine,
      panePassword,
      paneQr,
      dom.el('div', { style: 'text-align:center;margin-top:10px' }, [busy])
    ]);

    container.innerHTML = '';
    container.appendChild(dom.el('div', { class: 'login-wrap' }, [card]));

    // Auto tukar kode QR kalau dibuka dari link scan (?qr=...)
    if (state.pendingQrCode) {
      var code = state.pendingQrCode;
      state.pendingQrCode = null;
      tabQr.click();
      doQrLogin(code);
    }
  }

  RL.views = RL.views || {};
  RL.views.login = { render: render };
})();
