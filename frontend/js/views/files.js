/* views/files.js — browse, upload, download, delete, rename, mkdir (kontrak §3) */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  // listener aktif saat ini (satu set; render() baru WAJIB menggantikan yang lama)
  var activeWsListener = null;
  var activeViewListener = null;

  // Frontend sortir default (kontrak §3.2): dir dulu, lalu file, alfabetis case-insensitive
  function sortEntries(entries) {
    return entries.slice().sort(function (a, b) {
      if (a.type !== b.type) { return a.type === 'directory' ? -1 : 1; }
      var an = a.name.toLowerCase();
      var bn = b.name.toLowerCase();
      return an < bn ? -1 : (an > bn ? 1 : 0);
    });
  }

  function render(container) {
    container.innerHTML = '';
    var toolbar = dom.el('div', { class: 'toolbar files-head' });
    var crumbs = dom.el('div', { class: 'crumbs' });
    var listBox = dom.el('div');
    container.appendChild(toolbar);
    container.appendChild(crumbs);
    container.appendChild(listBox);

    var cap = state.capabilities || {};

    // ---- toolbar ----
    var fileInput = dom.el('input', { type: 'file', multiple: true, hidden: true });
    var uploadBtn = dom.el('button', { class: 'btn btn-primary', text: '+ Upload' });
    var mkdirBtn = dom.el('button', { class: 'btn', text: '+ Folder' });
    var refreshBtn = dom.el('button', { class: 'btn btn-ghost', text: 'Muat ulang' });
    var hiddenChk = dom.el('input', { type: 'checkbox' });
    hiddenChk.checked = !!state.includeHidden;
    var hiddenLabel = dom.el('label', { class: 'hidden-toggle' }, [hiddenChk, 'Tampilkan dotfile']);
    toolbar.appendChild(uploadBtn);
    toolbar.appendChild(mkdirBtn);
    toolbar.appendChild(refreshBtn);
    toolbar.appendChild(dom.el('span', { class: 'spacer' }));
    toolbar.appendChild(hiddenLabel);
    toolbar.appendChild(fileInput);

    uploadBtn.disabled = !cap.upload;
    mkdirBtn.disabled = !cap.mkdir;

    uploadBtn.addEventListener('click', function () { fileInput.click(); });
    fileInput.addEventListener('change', function () {
      if (fileInput.files && fileInput.files.length) {
        RL.views.uploads.enqueue(fileInput.files, state.currentPath);
        fileInput.value = '';
      }
    });
    mkdirBtn.addEventListener('click', function () {
      dom.promptModal('Folder baru', 'nama-folder', '', function (name) {
        var target = state.currentPath ? state.currentPath + '/' + name : name;
        RL.api.mkdir(target).then(refresh, opError);
      });
    });
    refreshBtn.addEventListener('click', refresh);
    hiddenChk.addEventListener('change', function () {
      state.includeHidden = hiddenChk.checked;
      refresh();
    });

    // Drag-drop upload ke area list (kalau capability upload)
    if (cap.upload) {
      container.addEventListener('dragover', function (e) { e.preventDefault(); });
      container.addEventListener('drop', function (e) {
        e.preventDefault();
        if (e.dataTransfer && e.dataTransfer.files.length) {
          RL.views.uploads.enqueue(e.dataTransfer.files, state.currentPath);
        }
      });
    }

    // ---- breadcrumb ----
    function renderCrumbs() {
      crumbs.innerHTML = '';
      crumbs.appendChild(crumbBtn('', 'RaaLay', !state.currentPath));
      var parts = state.currentPath ? state.currentPath.split('/') : [];
      var acc = '';
      for (var i = 0; i < parts.length; i++) {
        acc = acc ? acc + '/' + parts[i] : parts[i];
        crumbs.appendChild(dom.el('span', { class: 'crumb-sep', text: '/' }));
        crumbs.appendChild(crumbBtn(acc, parts[i], i === parts.length - 1));
      }
    }

    function crumbBtn(path, label, current) {
      var b = dom.el('button', { class: 'crumb' + (current ? ' current' : '') });
      b.textContent = label;
      if (!current) {
        b.addEventListener('click', function () { navigate(path); });
      }
      return b;
    }

    // ---- list ----
    function entryRow(entry) {
      var isDir = entry.type === 'directory';
      var kind = isDir ? 'directory' : (entry.kind || 'other');
      var icon = dom.el('span', { class: 'file-icon', html: dom.kindIcon(kind) });
      var name = dom.el('div', { class: 'file-name', text: entry.name });
      var meta = dom.el('div', { class: 'file-meta' }, [
        isDir ? 'folder' : (dom.formatBytes(entry.size) + (entry.modified_at ? ' - ' + dom.formatTime(entry.modified_at) : ''))
      ]);
      var main = dom.el('div', { class: 'file-main' }, [name, meta]);

      var acts = dom.el('div', { class: 'file-acts' });
      if (!isDir && cap.download) {
        var dl = dom.el('button', { class: 'btn-icon', title: 'Download', text: '\u2193' });
        dl.addEventListener('click', function (e) {
          e.stopPropagation();
          triggerDownload(entry);
        });
        acts.appendChild(dl);
      }
      if (cap.rename) {
        var rn = dom.el('button', { class: 'btn-icon', title: 'Rename', text: 'Aa' });
        rn.addEventListener('click', function (e) {
          e.stopPropagation();
          dom.promptModal('Rename', 'nama baru', entry.name, function (newName) {
            var parent = state.currentPath;
            var from = parent ? parent + '/' + entry.name : entry.name;
            var to = parent ? parent + '/' + newName : newName;
            RL.api.rename(from, to).then(refresh, opError);
          });
        });
        acts.appendChild(rn);
      }
      if (cap.delete) {
        var del = dom.el('button', { class: 'btn-icon danger', title: 'Hapus', text: '\u00d7' });
        del.addEventListener('click', function (e) {
          e.stopPropagation();
          askDelete(entry);
        });
        acts.appendChild(del);
      }

      var row = dom.el('div', { class: 'file-row kind-' + kind }, [icon, main, acts]);
      row.addEventListener('click', function () {
        if (isDir) { navigate(entry.path); }
        else if (RL.views.preview) { RL.views.preview.show(entry); }
      });
      return row;
    }

    function triggerDownload(entry) {
      // <a download> nggak bisa bawa header -> token di query (kontrak §3.3)
      var a = document.createElement('a');
      a.href = RL.api.fileUrl(entry.path, false);
      a.download = entry.name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () {
        document.body.removeChild(a);
      }, 1000);
    }

    function askDelete(entry) {
      var msg = entry.type === 'directory'
        ? 'Hapus folder "' + entry.name + '" beserta seluruh isinya?'
        : 'Hapus "' + entry.name + '"?';
      dom.confirmModal('Konfirmasi', msg, 'Hapus', function () {
        RL.api.removeFile(entry.path, entry.type === 'directory').then(function () {
          dom.toast('Terhapus: ' + entry.name, 'ok');
          refresh();
        }, opError);
      }, true);
    }

    function opError(err) {
      var map = {
        CONFLICT: 'File atau folder dengan nama ini udah ada.',
        INVALID_PATH: 'Nama atau path nggak valid.',
        TOO_LARGE: 'Kelebihan batas ukuran.',
        NOT_FOUND: 'Item nggak ditemukan.'
      };
      dom.toast(map[err.code] || (err.message || 'Operasi gagal'), 'err');
    }

    function navigate(path) {
      state.currentPath = path;
      render(container);
    }

    function refresh() {
      RL.api.listFiles(state.currentPath, state.includeHidden).then(function (res) {
        state.currentPath = res.path || '';
        state.files = res.entries || [];
        RL.emit('files.changed', state.files);
        renderCrumbs();
        renderList();
      }, function (err) {
        if (err.code === 'INVALID_PATH') {
          state.currentPath = ''; // path rusak -> balik root
          refresh();
          return;
        }
        renderCrumbs();
        listBox.innerHTML = '';
        listBox.appendChild(dom.el('div', { class: 'banner warn', text: 'Gagal muat daftar file: ' + err.message }));
      });
    }

    function renderList() {
      listBox.innerHTML = '';
      var entries = sortEntries(state.files);
      if (!entries.length) {
        listBox.appendChild(dom.el('div', { class: 'file-list' }, [
          dom.el('div', { class: 'files-empty' }, [
            dom.el('img', { src: 'assets/icons/raalay.svg', alt: '' }),
            'Belum ada file di sini. Tekan Upload untuk mengirim yang pertama.'
          ])
        ]));
        return;
      }
      var list = dom.el('div', { class: 'file-list' });
      for (var i = 0; i < entries.length; i++) {
        list.appendChild(entryRow(entries[i]));
      }
      listBox.appendChild(list);
    }

    // Redraw kalau ada perubahan dari WS (file.changed) atau upload selesai.
    // render() jalan lagi tiap navigasi folder (bukan cuma saat ganti view), dan
    // closure per-render beda referensi — listener lama WAJIB dibuang manual
    // pakai var module-level, kalau nggak tiap event WS memicu N refresh.
    if (activeViewListener) { RL.off('view.changed', activeViewListener); }
    if (activeWsListener) {
      RL.off('ws.file.changed', activeWsListener);
      RL.off('upload.done', activeWsListener);
    }
    activeWsListener = function () { refresh(); };
    activeViewListener = function () {
      RL.off('ws.file.changed', activeWsListener);
      RL.off('upload.done', activeWsListener);
      RL.off('view.changed', activeViewListener);
      activeWsListener = null;
    };
    RL.on('ws.file.changed', activeWsListener);
    RL.on('upload.done', activeWsListener);
    RL.on('view.changed', activeViewListener);

    renderCrumbs();
    refresh();
  }

  RL.views = RL.views || {};
  RL.views.files = { render: render };
})();
