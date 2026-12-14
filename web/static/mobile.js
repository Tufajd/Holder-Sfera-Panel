/* Holder Sfera — нижняя панель вкладок: подсветка активного раздела и облегчённый режим. */
(function () {
  'use strict';

  function sync() {
    var page = document.body.getAttribute('data-page') || '';
    var bar = document.getElementById('tabbar');
    if (!bar) { return; }
    var links = bar.querySelectorAll('a[data-page]');
    var inMore = false;
    Array.prototype.forEach.call(links, function (link) {
      var on = link.getAttribute('data-page') === page;
      link.classList.toggle('on', on);
      if (on) { link.setAttribute('aria-current', 'page'); } else { link.removeAttribute('aria-current'); }
      if (on && link.closest('.more-menu')) { inMore = true; }
    });
    var more = bar.querySelector('details');
    if (more) {
      more.removeAttribute('open');
      more.classList.toggle('on', inMore);
    }
  }

  document.addEventListener('holder:page-init', sync);
  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', sync); } else { sync(); }

  /* закрыть меню «Ещё» тапом вне его и по Escape */
  document.addEventListener('click', function (event) {
    var more = document.querySelector('#tabbar details[open]');
    if (more && !more.contains(event.target)) { more.removeAttribute('open'); }
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') { return; }
    var more = document.querySelector('#tabbar details[open]');
    if (more) { more.removeAttribute('open'); }
  });
})();
