/* views/uploads.js — antrian upload dgn progress XHR (kontrak §3.4) */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  var seq = 0;

  function nextId() {
    seq++;
    return 'u' + seq;
  }

  function renderPanel() {
    var panel = dom.qs('#uploadPanel');
    var list = dom.qs('#uploadList');
    if (!panel || !list) { return; }
    var ids = Object.keys(state.uploads);
    panel.hidden = ids.length === 0;
    list.innerHTML = '';
    ids.forEach(function (id) {
      var u = state.uploads[id];
      var statusCls = u.status === 'error' ? 'err' : (u.status === 'done' ? 'done' : '');
      var statusText = u.status === 'done' ? 'selesai'
        : u.status === 'error' ? 'gagal'
        : Math.round(u.progress * 100) + '%';
      var bar = dom.el('div', {
        class: 'progress-bar' + (u.status === 'done' ? ' done' : '') + (u.status === 'error' ? ' err' : '')
      });
      bar.style.width = Math.max(4, Math.round(u.progress * 100)) + '%';
      var item = dom.el('div', { class: 'upload-item' }, [
        dom.el('div', { class: 'upload-item-row' }, [
          dom.el('span', { class: 'upload-item-name', title: u.name, text: u.name }),
          dom.el('span', { class: 'upload-item-status ' + statusCls, text: statusText })
        ]),
        dom.el('div', { class: 'progress' }, [bar]),
        u.error ? dom.el('div', { class: 'upload-item-status err', text: u.error }) : null
      ]);
      list.appendChild(item);
    });
  }

  function setUpload(id, patch) {
    var u = state.uploads[id];
    if (!u) { return; }
    Object.keys(patch).forEach(function (k) { u[k] = patch[k]; });
    renderPanel();
    RL.emit('upload.progress', { upload_id: id, upload: u });
  }

  // enqueue: FileList -> antrian sequential (jangan spam server paralel)
  function enqueue(fileList, dirPath) {
    var cap = state.capabilities || {};
    var max = cap.max_upload_bytes || 0;
    var files = [];
    for (var i = 0; i < fileList.length; i++) { files.push(fileList[i]); }

    // file kegedean ditolak SEKARANG dan nggak masuk antrian upload (kontrak §3.4:
    // frontend WAJIB nolak sebelum upload, bukan cuma tos lalu upload tetap jalan)
    var accepted = [];
    files.forEach(function (f) {
      if (max && f.size > max) {
        dom.toast('"' + f.name + '" kegedean (maks ' + dom.formatBytes(max) + ')', 'err');
        return;
      }
      var id = nextId();
      state.uploads[id] = { name: f.name, progress: 0, status: 'active', error: null };
      accepted.push({ file: f, id: id });
    });
    renderPanel();
    if (accepted.length) { dom.qs('#uploadPanel').hidden = false; }

    // proses satu per satu dgn pasangan (file, id) eksplisit —
    // dua file bernama sama tetap ke-track masing-masing
    var queue = accepted.slice();
    function drain() {
      if (!queue.length) { return; }
      var item = queue.shift();
      RL.api.uploadFile(item.file, dirPath || '', function (loaded, total) {
        setUpload(item.id, { progress: total ? loaded / total : 0 });
      }).then(function (res) {
        setUpload(item.id, { progress: 1, status: 'done' });
        RL.emit('upload.done', { upload_id: item.id, res: res });
        setTimeout(function () {
          delete state.uploads[item.id];
          renderPanel();
        }, 2500);
        drain();
      }, function (err) {
        setUpload(item.id, { status: 'error', error: err.message || 'gagal' });
        dom.toast('Upload "' + item.file.name + '" gagal: ' + err.message, 'err');
        drain();
      });
    }
    drain();
  }

  function init() {
    var closeBtn = dom.qs('#uploadPanelClose');
    if (closeBtn) {
      closeBtn.addEventListener('click', function () {
        dom.qs('#uploadPanel').hidden = true;
      });
    }
    RL.on('ws.upload.complete', function (data) {
      // event dari WS (kalau backend korelasi upload) — frontend utama andelin XHR
      dom.toast('Server konfirmasi: ' + (data.path || 'file'), 'ok');
    });
  }

  RL.views = RL.views || {};
  RL.views.uploads = { init: init, enqueue: enqueue, renderPanel: renderPanel };
})();
