/* state.js — state plain-object + pub/sub kecil (RL.on / RL.emit) */
(function () {
  'use strict';
  window.RL = window.RL || {};

  var state = {
    session: null,        // { token, role, username, expires_at }
    files: [],            // listing direktori sekarang
    currentPath: '',
    includeHidden: false,
    uploads: {},          // uploadId -> { name, progress, status, error }
    theme: 'light',
    capabilities: {},     // dari /api/info
    serverInfo: null,     // full /api/info payload
    wsConnected: false,
    serverOnline: false
  };

  var listeners = {};

  function on(event, cb) {
    if (!listeners[event]) { listeners[event] = []; }
    listeners[event].push(cb);
  }

  function off(event, cb) {
    var arr = listeners[event] || [];
    var i = arr.indexOf(cb);
    if (i >= 0) { arr.splice(i, 1); }
  }

  function emit(event, data) {
    var arr = listeners[event] || [];
    for (var i = 0; i < arr.length; i++) {
      try { arr[i](data); } catch (e) { /* listener error jangan matikan app */ }
    }
  }

  window.RL.state = state;
  window.RL.on = on;
  window.RL.off = off;
  window.RL.emit = emit;
})();
