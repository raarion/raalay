/* views/preview.js — preview modal per kind (docs ideas §2.6).
   text: editable in-place; image/video/audio: URL inline; pdf: iframe; other: download. */
(function () {
  'use strict';
  var dom = RL.dom;
  var state = RL.state;

  function show(entry) {
    var kind = entry.kind || 'other';
    var cap = state.capabilities || {};

    var title = dom.el('h3', { text: entry.name, title: entry.name });
    var metaLine = dom.el('p', {
      class: 'file-meta',
      text: dom.formatBytes(entry.size) + (entry.modified_at ? ' - ' + dom.formatTime(entry.modified_at) : '')
    });
    var body = dom.el('div', { class: 'preview-body' });
    var acts = dom.el('div', { class: 'modal-acts' });

    var content = dom.el('div', null, [title, metaLine, body, acts]);
    dom.openModal(content, { wide: true });

    // tombol download selalu ada (kalau capability)
    if (cap.download) {
      acts.appendChild(dom.el('button', {
        class: 'btn',
        text: 'Download',
        onclick: function () {
          var a = document.createElement('a');
          a.href = RL.api.fileUrl(entry.path, false);
          a.download = entry.name;
          document.body.appendChild(a);
          a.click();
          setTimeout(function () { document.body.removeChild(a); }, 1000);
        }
      }));
    }
    acts.appendChild(dom.el('button', { class: 'btn', text: 'Tutup', onclick: dom.closeModal }));

    // ---- routing per kind, hormati capabilities (kontrak §1.6) ----
    if (kind === 'text') {
      renderText(entry, body, acts);
    } else if (kind === 'image' && cap.preview_image) {
      body.appendChild(dom.el('div', { class: 'preview-media' }, [
        dom.el('img', { src: RL.api.fileUrl(entry.path, true), alt: entry.name })
      ]));
    } else if (kind === 'video' && cap.preview_video) {
      body.appendChild(dom.el('div', { class: 'preview-media' }, [
        dom.el('video', { controls: true, src: RL.api.fileUrl(entry.path, true), preload: 'metadata' })
      ]));
    } else if (kind === 'audio' && cap.preview_audio) {
      body.appendChild(dom.el('div', { class: 'preview-media' }, [
        dom.el('audio', { controls: true, src: RL.api.fileUrl(entry.path, true), preload: 'metadata' })
      ]));
    } else if (kind === 'pdf' && cap.preview_pdf) {
      body.appendChild(dom.el('div', { class: 'preview-media' }, [
        dom.el('iframe', { src: RL.api.fileUrl(entry.path, true) })
      ]));
    } else if (kind === 'pdf') {
      body.appendChild(dom.el('p', { text: 'Preview PDF nggak didukung di perangkat ini. Silakan download.' }));
    } else {
      body.appendChild(dom.el('p', { text: 'Nggak ada preview buat file ini. Silakan download.' }));
    }
  }

  // text: GET content -> textarea editable -> PUT content (kontrak §3.5, §3.6)
  function renderText(entry, body, acts) {
    if (!capCheck('preview_text', body)) { return; }
    var loading = dom.el('div', { style: 'text-align:center;padding:20px' }, [dom.el('div', { class: 'spinner' })]);
    body.appendChild(loading);

    RL.api.getContent(entry.path).then(function (res) {
      body.removeChild(loading);
      var ta = dom.el('textarea', { class: 'input preview-text', spellcheck: 'false' });
      ta.value = res.content;
      body.appendChild(ta);

      var saveBtn = dom.el('button', {
        class: 'btn btn-primary',
        text: 'Simpan',
        onclick: function () {
          saveBtn.disabled = true;
          RL.api.putContent(entry.path, ta.value, res.modified_at).then(function () {
            dom.toast('Tersimpan.', 'ok');
            entry.modified_at = null; // force refresh meta saat buka lagi
            RL.emit('files.changed', state.files);
            saveBtn.disabled = false;
          }, function (err) {
            saveBtn.disabled = false;
            if (err.code === 'CONFLICT') {
              dom.toast('File diubah orang lain duluan. Muat ulang sebelum simpan.', 'err');
            } else if (err.code === 'TOO_LARGE') {
              dom.toast('Konten kegedean (maks 2 MiB).', 'err');
            } else {
              dom.toast('Gagal simpan: ' + err.message, 'err');
            }
          });
        }
      });
      // simpan nempel di modal-acts sebelum tombol Download/Tutup
      acts.insertBefore(saveBtn, acts.firstChild);
    }, function (err) {
      body.removeChild(loading);
      var msg = err.code === 'TOO_LARGE' ? 'File kegedean buat diedit (maks 2 MiB).'
        : err.code === 'INVALID_BODY' ? 'File bukan teks UTF-8 yang valid.'
        : err.message;
      body.appendChild(dom.el('p', { text: 'Gagal buka: ' + msg }));
    });
  }

  function capCheck(key, body) {
    if (state.capabilities && state.capabilities[key] === false) {
      body.appendChild(dom.el('p', { text: 'Fitur ini nggak didukung server.' }));
      return false;
    }
    return true;
  }

  RL.views = RL.views || {};
  RL.views.preview = { show: show };
})();
