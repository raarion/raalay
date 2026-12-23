/* dom.js — helper DOM, escaping, format, toast, modal (Chromium 53) */
(function () {
  'use strict';
  window.RL = window.RL || {};

  function qs(sel, root) { return (root || document).querySelector(sel); }
  function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  // Bikin elemen: el('div', {class:'x', onclick: fn}, [children])
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) { return; }
        if (k === 'class') { node.className = v; }
        else if (k === 'text') { node.textContent = v; }
        else if (k === 'html') { node.innerHTML = v; }
        else if (k.indexOf('on') === 0 && typeof v === 'function') { node.addEventListener(k.slice(2), v); }
        else if (v === true) { node.setAttribute(k, ''); }
        else { node.setAttribute(k, String(v)); }
      });
    }
    if (children) {
      for (var i = 0; i < children.length; i++) {
        var c = children[i];
        if (c === null || c === undefined) { continue; }
        node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
      }
    }
    return node;
  }

  // Escape HTML buat interpolasi ke innerHTML (waJIB buat semua nilai user)
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function formatBytes(n) {
    if (n === null || n === undefined) { return ''; }
    if (n < 1024) { return n + ' B'; }
    var units = ['KB', 'MB', 'GB', 'TB'];
    var v = n;
    for (var i = 0; i < units.length; i++) {
      v = v / 1024;
      if (v < 1024 || i === units.length - 1) {
        return (v >= 100 ? Math.round(v) : v.toFixed(1)) + ' ' + units[i];
      }
    }
    return n + ' B';
  }

  function formatTime(unix) {
    if (!unix) { return '-'; }
    var d = new Date(unix * 1000);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) +
      ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function formatDuration(sec) {
    sec = Math.max(0, Math.round(sec));
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return m + ':' + pad2(s);
  }

  // Toast non-blocking (docs ideas §8: nggak ada alert() di production)
  function toast(msg, kind, ms) {
    var root = qs('#toastRoot');
    if (!root) { return; }
    var t = el('div', { class: 'toast' + (kind ? ' ' + kind : ''), text: msg });
    root.appendChild(t);
    setTimeout(function () {
      if (t.parentNode) { t.parentNode.removeChild(t); }
    }, ms || 3200);
  }

  // Modal generik: closeModal() utk nutup; isi ditentukan caller
  function openModal(contentEl, opts) {
    var root = qs('#modalRoot');
    root.innerHTML = '';
    var modal = el('div', { class: 'modal' + (opts && opts.wide ? ' modal-wide' : '') });
    modal.appendChild(contentEl);
    root.appendChild(modal);
    root.hidden = false;
    // klik backdrop nutup (kecuali dimatikan)
    if (!opts || !opts.locked) {
      root.addEventListener('click', function (e) {
        if (e.target === root) { closeModal(); }
      });
    }
    return modal;
  }

  function closeModal() {
    var root = qs('#modalRoot');
    root.hidden = true;
    root.innerHTML = '';
  }

  function confirmModal(title, message, okLabel, onOk, danger) {
    var content = el('div', null, [
      el('h3', { text: title }),
      el('p', { text: message }),
      el('div', { class: 'modal-acts' }, [
        el('button', { class: 'btn', text: 'Batal', onclick: closeModal }),
        el('button', {
          class: 'btn ' + (danger ? 'btn-danger' : 'btn-primary'),
          text: okLabel || 'OK',
          onclick: function () { closeModal(); onOk(); }
        })
      ])
    ]);
    openModal(content);
  }

  // Prompt modal balikin Promise<string|null>
  function promptModal(title, placeholder, value, onOk) {
    var input = el('input', { class: 'input', type: 'text', placeholder: placeholder || '' });
    if (value) { input.value = value; }
    var okBtn = el('button', {
      class: 'btn btn-primary', text: 'OK',
      onclick: function () {
        var v = input.value;
        closeModal();
        if (v) { onOk(v); }
      }
    });
    var content = el('div', null, [
      el('h3', { text: title }),
      input,
      el('div', { class: 'modal-acts' }, [
        el('button', { class: 'btn', text: 'Batal', onclick: closeModal }),
        okBtn
      ])
    ]);
    var modal = openModal(content);
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { okBtn.click(); } });
    setTimeout(function () { input.focus(); }, 50);
    return modal;
  }

  // Ikon SVG inline per kind (docs ideas §4.6: SVG inline, nggak ada icon font)
  var KIND_ICONS = {
    directory: 'M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8l-2-2z',
    text: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zM8 12h8v2H8v-2zm0 4h8v2H8v-2zm0-8h5v2H8V8z',
    image: 'M21 19V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2zM8.5 9a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zM5 17l3.5-4.5 2.5 3 3.5-4.5L19 17H5z',
    video: 'M17 10.5V7a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-3.5l4 4v-11l-4 4z',
    audio: 'M12 3v10.55A4 4 0 1 0 14 17V7h4V3h-6z',
    pdf: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zM8 14h8v2H8v-2zm0-4h8v2H8v-2z',
    archive: 'M20 6h-8l-2-2H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2zm-6 10h-4v-2h4v2zm0-4h-4v-2h4v2z',
    other: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6z'
  };

  function kindIcon(kind) {
    var d = KIND_ICONS[kind] || KIND_ICONS.other;
    return '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="' + d + '"/></svg>';
  }

  window.RL.dom = {
    qs: qs,
    qsa: qsa,
    el: el,
    escapeHtml: escapeHtml,
    formatBytes: formatBytes,
    formatTime: formatTime,
    formatDuration: formatDuration,
    toast: toast,
    openModal: openModal,
    closeModal: closeModal,
    confirmModal: confirmModal,
    promptModal: promptModal,
    kindIcon: kindIcon
  };
})();
