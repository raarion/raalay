/* splash.js — sambutan singkat, sekali per tab; ketuk untuk lewati */
(function () {
  'use strict';
  var box = document.getElementById('splash');
  if (!box) { return; }
  function done() {
    box.className = 'splash off';
    setTimeout(function () { if (box.parentNode) { box.parentNode.removeChild(box); } }, 400);
  }
  var seen = false;
  try {
    seen = sessionStorage.getItem('rl_splash') === '1';
    sessionStorage.setItem('rl_splash', '1');
  } catch (e) { /* mode privat */ }
  if (seen) { box.parentNode.removeChild(box); return; }
  box.addEventListener('click', done);
  setTimeout(done, 2400);
})();
