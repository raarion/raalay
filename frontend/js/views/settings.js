/* views/settings.js — tema manual, info server (folder display, port), QR pairing host */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  function applyTheme(theme) {
    state.theme = theme;
    document.body.setAttribute('data-theme', theme);
    try { localStorage.setItem('rl_theme', theme); } catch (e) { /* privat mode */ }
    RL.emit('theme.changed', theme);
  }

  function render(container) {
    container.innerHTML = '';
    var info = state.serverInfo || {};
    var isHost = !!(state.session && state.session.role === 'host');

    // ---- tampilan ----
    var themeBtn = dom.el('button', {
      class: 'btn',
      text: state.theme === 'dark' ? 'Mode terang' : 'Mode gelap',
      onclick: function () {
        applyTheme(state.theme === 'dark' ? 'light' : 'dark');
        themeBtn.textContent = state.theme === 'dark' ? 'Mode terang' : 'Mode gelap';
      }
    });
    container.appendChild(dom.el('section', { class: 'settings-section' }, [
      dom.el('h2', { text: 'Tampilan' }),
      dom.el('div', { class: 'settings-row' }, [
        dom.el('span', { class: 'settings-row-label', text: 'Tema (toggle manual)' }),
        themeBtn
      ]),
      dom.el('p', { class: 'settings-row-hint', text: 'Tema disimpan di perangkat ini.' })
    ]));

    // ---- server ----
    var portInput = dom.el('input', { class: 'input', type: 'text', value: String(info.port || '') });
    portInput.disabled = true; // port ditetapkan waktu startup (kontrak §5.6); tampilan saja
    container.appendChild(dom.el('section', { class: 'settings-section' }, [
      dom.el('h2', { text: 'Server' }),
      kv('Folder transfer', info.transfer_dir_display || '-'),
      kv('Platform', info.platform || '-'),
      kv('Nama host', info.host_name || '-'),
      kv('IP LAN', info.host_ip || '-'),
      dom.el('div', { class: 'settings-row' }, [
        dom.el('span', { class: 'settings-row-label', text: 'Port' }),
        dom.el('span', { style: 'max-width:120px' }, [portInput])
      ]),
      dom.el('p', { class: 'settings-row-hint', text: 'Port ditetapkan waktu server jalan (default 8080, kalau kepakai dicari kosong berikutnya di 8080-8180).' })
    ]));

    // ---- alamat buat guest ----
    var guestUrl = 'http://' + (info.host_ip || '<ip-host>') + ':' + (info.port || '') + '/';
    var guestUrlEl = dom.el('span', { class: 'mono', text: guestUrl });
    container.appendChild(dom.el('section', { class: 'settings-section' }, [
      dom.el('h2', { text: 'Ajak guest' }),
      dom.el('div', { class: 'kv' }, [guestUrlEl]),
      dom.el('p', { class: 'settings-row-hint', text: 'Guest di LAN yang sama buka alamat ini di browser, lalu login pakai password atau kode QR.' })
    ]));

    // ---- akses host (backend yang belum punya endpoint ini: section nggak muncul)
    if (isHost) {
      var accessSlot = dom.el('div');
      container.appendChild(accessSlot);
      RL.api.hostAccess().then(function (res) {
        accessSlot.appendChild(accessSection(res));
      }, function () {});
    }

    // ---- QR pairing (host only, kontrak §2.5) ----
    if (isHost && (state.capabilities || {}).qr_pairing) {
      container.appendChild(qrSection());
    }

    function kv(k, v) {
      return dom.el('div', { class: 'kv' }, [
        dom.el('span', { class: 'kv-key', text: k }),
        dom.el('span', { text: v })
      ]);
    }
  }

  function accessSection(res) {
    var armed = false;
    var stopBtn = dom.el('button', { class: 'btn', text: 'Hentikan server' });
    stopBtn.addEventListener('click', function () {
      if (!armed) {
        armed = true;
        stopBtn.textContent = 'Klik lagi untuk menghentikan';
        setTimeout(function () { armed = false; stopBtn.textContent = 'Hentikan server'; }, 4000);
        return;
      }
      RL.api.hostStop().then(function () {
        document.body.innerHTML = '';
        document.body.appendChild(dom.el('p', {
          style: 'padding:24px',
          text: 'Server RaaLay sudah berhenti. Buka lagi dari menu aplikasi.'
        }));
      }, function (err) {
        dom.toast('Gagal menghentikan: ' + err.message, 'err');
      });
    });
    function row(k, v) {
      return dom.el('div', { class: 'kv' }, [
        dom.el('span', { class: 'kv-key', text: k }),
        dom.el('span', { class: 'mono', text: v })
      ]);
    }
    return dom.el('section', { class: 'settings-section' }, [
      dom.el('h2', { text: 'Akses host' }),
      row('Alamat', res.lan_url),
      row('Password', res.password),
      stopBtn
    ]);
  }

  function qrSection() {
    var box = dom.el('div', { class: 'qr-box' });
    var codeText = dom.el('div', { class: 'qr-code-text mono' });
    var expiry = dom.el('div', { class: 'qr-expiry' });
    var generateBtn = dom.el('button', { class: 'btn btn-primary', text: 'Bikin kode QR' });

    var section = dom.el('section', { class: 'settings-section' }, [
      dom.el('h2', { text: 'Pairing QR' }),
      dom.el('p', { class: 'settings-row-hint', text: 'Bikin kode sekali-pakai (10 menit). Guest scan atau ngetik manual di layar login.' }),
      generateBtn,
      box, codeText, expiry
    ]);

    var countdownTimer = null;

    function stopCountdown() {
      if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
    }

    function startCountdown(expiresAt) {
      stopCountdown();
      countdownTimer = setInterval(function () {
        var left = Math.round(expiresAt - Date.now() / 1000);
        if (left <= 0) {
          stopCountdown();
          expiry.textContent = 'Kode kadaluarsa. Bikin lagi.';
          box.innerHTML = '';
          codeText.textContent = '';
          return;
        }
        expiry.textContent = 'Kadaluarsa dalam ' + dom.formatDuration(left);
      }, 1000);
    }

    generateBtn.addEventListener('click', function () {
      RL.api.qrGenerate().then(function (res) {
        // render QR pakai qrcode-generator (vendored, offline)
        box.innerHTML = '';
        try {
          var qr = window.qrcode(0, 'M');
          qr.addData(res.qr_url);
          qr.make();
          box.innerHTML = qr.createSvgTag({ cellSize: 4, margin: 4 });
        } catch (e) {
          box.textContent = 'URL terlalu panjang buat QR.';
        }
        codeText.textContent = res.qr_code;
        startCountdown(res.expires_at);
      }, function (err) {
        dom.toast('Gagal bikin QR: ' + err.message, 'err');
      });
    });

    return section;
  }

  RL.views = RL.views || {};
  RL.views.settings = {
    render: render,
    applyTheme: applyTheme,
    loadTheme: function () {
      var t = 'light';
      try { t = localStorage.getItem('rl_theme') || 'light'; } catch (e) { /* privat mode */ }
      applyTheme(t);
    }
  };
})();
