/* Holder Sfera — клиентская часть.
 * SPA-навигация без перезагрузок, свайпы, живой статус (polling), аккордеон папок,
 * поиск аккаунтов, выбор галочками, тосты. Работает поверх обычных HTML-страниц:
 * без JS панель остаётся рабочей. */
(function () {
  'use strict';

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };
  var FETCH_HEADERS = { 'X-Requested-With': 'fetch' };

  /* ---------- тосты ---------- */
  var toastTimer = null;
  function toast(text, kind) {
    var node = $('#toast');
    if (!node) {
      node = document.createElement('div');
      node.id = 'toast';
      node.setAttribute('role', 'status');
      document.body.appendChild(node);
    }
    node.textContent = text;
    node.className = 'show ' + (kind || '');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { node.className = ''; }, 3200);
  }


  /* ---------- подтверждение в стиле панели (вместо alert/confirm) ---------- */
  function uiConfirm(message, options) {
    var opts = options || {};
    return new Promise(function (resolve) {
      var back = document.createElement('div');
      back.className = 'modal-back';
      var box = document.createElement('div');
      box.className = 'modal';
      box.setAttribute('role', 'alertdialog');
      box.setAttribute('aria-modal', 'true');
      var title = document.createElement('h3');
      title.textContent = opts.title || 'Подтвердите действие';
      var text = document.createElement('p');
      text.textContent = message;
      var actions = document.createElement('div');
      actions.className = 'actions';
      var cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'secondary';
      cancel.textContent = opts.cancel || 'Отмена';
      var ok = document.createElement('button');
      ok.type = 'button';
      ok.className = opts.danger === false ? '' : 'danger';
      ok.textContent = opts.confirm || 'Подтвердить';
      actions.appendChild(cancel);
      actions.appendChild(ok);
      box.appendChild(title);
      box.appendChild(text);
      box.appendChild(actions);
      document.body.appendChild(back);
      document.body.appendChild(box);
      var settled = false;
      function done(value) {
        if (settled) { return; }
        settled = true;
        document.removeEventListener('keydown', onKey, true);
        back.remove();
        box.remove();
        resolve(value);
      }
      function onKey(event) {
        if (event.key === 'Escape') { event.preventDefault(); done(false); }
      }
      back.addEventListener('click', function () { done(false); });
      cancel.addEventListener('click', function () { done(false); });
      ok.addEventListener('click', function () { done(true); });
      document.addEventListener('keydown', onKey, true);
      cancel.focus();
    });
  }

  /* data-confirm на форме: без браузерного confirm(), с обычным fallback при выключенном JS. */
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || form.tagName !== 'FORM' || form.hasAttribute('data-confirmed')) { return; }
    var question = form.getAttribute('data-confirm');
    if (!question) { return; }
    event.preventDefault();
    uiConfirm(question).then(function (ok) {
      if (!ok) { return; }
      form.setAttribute('data-confirmed', '1');
      if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
    });
  }, true);

  /* ---------- права гостей и режим только чтения ---------- */
  var ROLE = document.body.getAttribute('data-role') || 'guest';
  var CAPS = {};
  try { CAPS = JSON.parse(document.body.getAttribute('data-caps') || '{}') || {}; } catch (e) { CAPS = {}; }
  var CAP_TITLES = {
    write: 'аккаунты и папки', sync: 'синхронизация', send: 'отправка сообщений',
    export: 'экспорт сессий и архивов', logs: 'журнал'
  };

  function isAdmin() { return ROLE === 'admin'; }
  function isReadonly() {
    return !isAdmin() && !CAPS.write && !CAPS.sync && !CAPS.send && !CAPS.export;
  }
  function capAllowed(cap) {
    if (!cap) { return true; }
    if (isAdmin()) { return true; }
    if (cap === 'admin') { return false; }
    return !!CAPS[cap];
  }

  /* То же сопоставление, что и на сервере, но по URL действия. */
  function capForHref(action, method) {
    var url;
    try { url = new URL(action, location.href); } catch (e) { return 'admin'; }
    if (url.origin !== location.origin) { return null; }
    var path = url.pathname.replace(/\/+$/, '') || '/';
    var verb = (method || 'get').toUpperCase();
    if (verb === 'GET' || verb === 'HEAD') {
      if (path === '/logs') { return 'logs'; }
      if (/^\/accounts\/\d+\/sessions$/.test(path) || /^\/accounts\/\d+\/session$/.test(path)) { return 'export'; }
      if (path === '/accounts/new' || path === '/folders/new') { return 'write'; }
      if (path.indexOf('/settings/network') === 0 || path.indexOf('/settings/access') === 0
          || path === '/settings/export' || path === '/settings/import') { return 'admin'; }
      return null;
    }
    if (path === '/logout') { return null; }
    if (path.indexOf('/sync/') === 0) { return 'sync'; }
    if (path.indexOf('/settings/') === 0) { return 'admin'; }
    if (path === '/integrity/ack') { return 'admin'; }
    if (/^\/accounts\/\d+\/session$/.test(path)) { return 'export'; }
    if (path.indexOf('/send') === 0 || path.indexOf('/messages/') === 0) { return 'send'; }
    if (path.indexOf('/accounts') === 0 || path.indexOf('/folders') === 0
        || path.indexOf('/imports') === 0 || path.indexOf('/api/accounts') === 0
        || path.indexOf('/api/accounts/import') === 0) { return 'write'; }
    return 'admin';
  }

  function formCap(form) {
    if (!form) { return null; }
    if (form.hasAttribute('data-imp') || form.hasAttribute('data-tdata')) { return 'write'; }
    if (form.getAttribute('data-ajax') === 'sync') { return 'sync'; }
    return capForHref(form.action || location.href, form.method || 'post');
  }

  function deny(cap) {
    closeModal();
    var detail = cap === 'admin'
      ? 'Этот раздел доступен только с устройства, где запущена панель.'
      : 'Нужно разрешение: ' + (CAP_TITLES[cap] || cap) + '. Администратор может выдать его в настройках.';
    var back = document.createElement('div');
    back.className = 'modal-back rights';
    back.setAttribute('data-modal-close', '');
    var box = document.createElement('div');
    box.className = 'modal rights';
    box.setAttribute('role', 'alertdialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML =
      '<div class="lock-ico" aria-hidden="true">' +
      '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
      '<rect x="4.5" y="10.5" width="15" height="10" rx="2.6"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><circle cx="12" cy="15.4" r="1.2"/></svg></div>' +
      '<h3>У вас нету прав на это действие</h3>' +
      '<p class="muted">' + detail + '</p>' +
      '<div class="actions"><button type="button" data-modal-close>Понятно</button></div>';
    document.body.appendChild(back);
    document.body.appendChild(box);
    var button = box.querySelector('button');
    if (button) { button.focus(); }
  }

  function clickCap(el) {
    if (!el) { return null; }
    if (el.closest('[data-sync-toggle]')) { return 'sync'; }
    if (el.closest('[data-sess-revoke]')) { return 'write'; }
    if (el.closest('[data-add-account]') || el.closest('[data-open-import]')
        || el.closest('[data-open-tdata]') || el.closest('[data-open-add-choice]')) { return 'write'; }
    if (el.closest('#access-toggle') || el.closest('#syncstart-toggle')
        || el.closest('#guests-readonly') || el.closest('#access-expiry')
        || el.closest('#guests-panel')) { return 'admin'; }
    if (el.tagName === 'A' && el.getAttribute('href')) { return capForHref(el.href, 'get'); }
    if (el.form) { return formCap(el.form); }
    return null;
  }

  /* Перехват до остальных обработчиков: заблокированное действие не доходит до SPA. */
  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) { return; }
    var el = event.target.closest && event.target.closest('a[href],button,select');
    var cap = clickCap(el);
    if (cap !== null && !capAllowed(cap)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      deny(cap);
    }
  }, true);

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || form.tagName !== 'FORM' || isAdmin()) { return; }
    var cap = formCap(form);
    if (cap !== null && !capAllowed(cap)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      deny(cap);
    }
  }, true);

  function policySummary() {
    if (isReadonly()) { return 'Только чтение'; }
    var names = ['write', 'sync', 'send', 'export', 'logs'].filter(function (cap) { return CAPS[cap]; })
      .map(function (cap) { return CAP_TITLES[cap]; });
    return names.length ? 'Разрешено: ' + names.join(', ') : 'Только чтение';
  }

  function paintPolicy(pol, role) {
    if (pol) {
      CAPS = {};
      ['write', 'sync', 'send', 'export', 'logs'].forEach(function (cap) { CAPS[cap] = !!pol[cap]; });
    }
    if (role === 'admin' || role === 'guest') { ROLE = role; }
    document.body.setAttribute('data-role', ROLE);
    document.body.setAttribute('data-caps', JSON.stringify(CAPS));
    var bar = $('#ro-bar');
    if (bar) {
      var ro = isReadonly();
      bar.hidden = !ro;
      bar.classList.toggle('soft', !ro);
      var text = $('#ro-text');
      if (text && ro) { text.textContent = 'Только чтение: изменения недоступны'; }
    }
    $$('#nav a[data-page="logs"]').forEach(function (a) { a.hidden = !isAdmin() && !CAPS.logs; });
    $$('#guest-panel .cap-line').forEach(function (line) {
      var cap = line.getAttribute('data-cap');
      var badge = $('.badge', line);
      var on = !!CAPS[cap];
      if (badge) {
        badge.textContent = on ? 'можно' : 'нельзя';
        badge.className = 'badge ' + (on ? 'ready' : 'muted');
      }
    });
    $$('#guests-panel [data-guest-cap]').forEach(function (box) {
      box.checked = !!CAPS[box.getAttribute('data-guest-cap')];
    });
    var summary = $('#guests-summary');
    if (summary) { summary.textContent = policySummary(); }
    var here = location.pathname.replace(/\/+$/, '') || '/';
    var need = capForHref(here, 'get');
    if (need !== null && !capAllowed(need)) { window.location.reload(); }
  }

  var guestsTimer = null;
  function saveGuests() {
    var panel = $('#guests-panel');
    if (!panel) { return; }
    var body = new URLSearchParams({ csrf: panel.getAttribute('data-csrf') || '' });
    $$('[data-guest-cap]').forEach(function (box) {
      if (box.checked) { body.append('cap', box.getAttribute('data-guest-cap')); }
    });
    fetch('/settings/guests', {
      method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS, body: body,
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) { toast(data.error || 'Не удалось сохранить права', 'error'); return; }
        paintPolicy(data.policy);
        toast('Права гостей обновлены · ' + data.summary, 'ok');
      })
      .catch(function () { toast('Нет связи с панелью', 'error'); });
  }

  function paintExpiry(seconds) {
    var note = $('#access-expiry-note');
    if (note) {
      note.textContent = seconds === null || seconds === undefined
        ? 'таймер выключен'
        : 'осталось ' + Math.max(1, Math.ceil(seconds / 60)) + ' мин';
    }
    var select = $('#access-expiry');
    if (select && (seconds === null || seconds === undefined)) { select.value = '0'; }
  }

  function saveExpiry(select) {
    select.disabled = true;
    fetch('/settings/access/expiry', {
      method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS,
      body: new URLSearchParams({ csrf: select.getAttribute('data-csrf') || '', minutes: select.value }),
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) { toast(data.error || 'Не удалось сохранить таймер', 'error'); return; }
        paintExpiry(data.expires_in);
        toast(data.expires_in ? 'Внешний доступ закроется через ' + Math.ceil(data.expires_in / 60) + ' мин' : 'Автозакрытие выключено', 'ok');
      })
      .catch(function () { toast('Нет связи с панелью', 'error'); })
      .then(function () { select.disabled = false; });
  }

  document.addEventListener('change', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    if (target.closest('[data-guest-cap]')) {
      window.clearTimeout(guestsTimer);
      guestsTimer = window.setTimeout(saveGuests, 160);
      return;
    }
    if (target.id === 'access-expiry') { saveExpiry(target); }
  });

  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('#guests-readonly');
    if (!button) { return; }
    $$('[data-guest-cap]').forEach(function (box) { box.checked = false; });
    saveGuests();
  });

  /* ---------- индикатор активного раздела ---------- */
  function moveInk(animate) {
    var nav = $('#nav');
    var ink = nav && $('.nav-ink', nav);
    var active = nav && ($('#nav > a.on', nav) || $('.nav-more > summary.on', nav));
    if (!ink || !active) {
      if (ink) { ink.style.opacity = '0'; }
      return;
    }
    if (!animate) { ink.style.transition = 'none'; }
    // offsetLeft у пункта внутри .nav-more считается от другого родителя,
    // поэтому координаты инка берём из прямоугольников относительно nav.
    var navRect = nav.getBoundingClientRect();
    var rect = active.getBoundingClientRect();
    if (!rect.width || !navRect.width) {
      ink.style.opacity = '0';
      return;
    }
    var itemLeft = rect.left - navRect.left + nav.scrollLeft;
    var itemTop = rect.top - navRect.top + nav.scrollTop;
    ink.style.opacity = '1';
    ink.style.width = rect.width + 'px';
    ink.style.height = rect.height + 'px';
    ink.style.transform = 'translate(' + itemLeft + 'px,' + itemTop + 'px)';
    if (!animate) {
      void ink.offsetWidth;
      ink.style.transition = '';
    }
    if (nav.scrollWidth > nav.clientWidth + 4) {
      var itemRight = itemLeft + rect.width;
      var viewLeft = nav.scrollLeft;
      var viewRight = viewLeft + nav.clientWidth;
      if (itemLeft < viewLeft) {
        nav.scrollTo({ left: Math.max(0, itemLeft - 8), behavior: animate ? 'smooth' : 'auto' });
      } else if (itemRight > viewRight) {
        nav.scrollTo({ left: itemRight - nav.clientWidth + 8, behavior: animate ? 'smooth' : 'auto' });
      }
    }
  }

  function syncNav(page) {
    var more = $('#nav-more');
    if (!more) { return; }
    var narrow = window.matchMedia && window.matchMedia('(max-width:1023px)').matches;
    var inMenu = page === 'logs' || page === 'diagnostics' || page === 'expert' || page === 'devices'
      || (narrow && (page === 'send' || page === 'settings'));
    var summary = $('summary', more);
    if (summary) { summary.classList.toggle('on', inMenu); }
  }

  function markNav(page) {
    $$('#nav a').forEach(function (link) {
      link.classList.toggle('on', link.getAttribute('data-page') === page);
    });
    syncNav(page);
    var more = $('#nav-more');
    if (more) { more.open = false; }
  }

  /* ---------- время: локально и по-человечески ---------- */
  var absFmt = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  var relFmt = new Intl.RelativeTimeFormat('ru', { numeric: 'auto' });
  var lastFmt = 0;

  function relTime(date) {
    var seconds = Math.round((date.getTime() - Date.now()) / 1000);
    var abs = Math.abs(seconds);
    if (abs < 60) { return 'только что'; }
    if (abs < 3600) { return relFmt.format(Math.round(seconds / 60), 'minute'); }
    if (abs < 86400) { return relFmt.format(Math.round(seconds / 3600), 'hour'); }
    if (abs < 7 * 86400) { return relFmt.format(Math.round(seconds / 86400), 'day'); }
    return absFmt.format(date);
  }

  function fmtTimes(root) {
    (root || document).querySelectorAll('time[data-t]').forEach(function (node) {
      var raw = node.getAttribute('datetime');
      var date = new Date(raw);
      if (Number.isNaN(date.getTime())) { return; }
      var mode = node.getAttribute('data-t') || 'rel';
      var abs = absFmt.format(date);
      var rel = relTime(date);
      node.title = abs + ' · ' + raw;
      if (mode === 'abs') { node.textContent = abs; }
      else if (mode === 'both') { node.textContent = rel === abs ? abs : abs + ' · ' + rel; }
      else { node.textContent = rel; }
    });
  }

  /* ---------- обратный отсчёт ---------- */
  var overdue = false;
  function human(seconds) {
    if (seconds <= 0) { return 'обновляю…'; }
    var minutes = Math.floor(seconds / 60);
    var rest = seconds % 60;
    if (minutes <= 0) { return 'через ' + rest + ' с'; }
    if (minutes >= 60) {
      var hours = Math.floor(minutes / 60);
      var mins = minutes % 60;
      return 'через ' + hours + ' ч' + (mins ? ' ' + mins + ' мин' : '');
    }
    return 'через ' + minutes + ' мин ' + rest + ' с';
  }

  function tick() {
    var late = false;
    $$('[data-countdown]').forEach(function (node) {
      var target = Date.parse(node.getAttribute('data-countdown'));
      if (Number.isNaN(target)) { node.textContent = '—'; return; }
      var left = Math.round((target - Date.now()) / 1000);
      if (left <= 0) { late = true; }
      node.textContent = human(left);
    });
    if (late && !overdue) { schedulePoll(1500); }
    overdue = late;
    if (Date.now() - lastFmt > 30000) { lastFmt = Date.now(); fmtTimes(); }
  }

  /* ---------- живой статус ---------- */
  var pollTimer = null;
  var pollSig = '';
  var pollBusy = false;
  /* Поколение состояния: растёт при каждом действии пользователя (пауза/продолжить/запуск).
   * Ответ опроса или перезагрузки блока, начатый до действия, устарел и отбрасывается, иначе
   * на медленной мобильной сети он перетирал бы свежую кнопку старым состоянием. */
  var pollEpoch = 0;

  var SYNC_LABELS = {
    paused: 'Продолжить синхронизацию',
    busy: 'Остановить синхронизацию',
    timer: 'Остановить таймер',
  };

  function syncStateOf(sync) {
    return sync.paused ? 'paused' : (sync.busy ? 'busy' : 'timer');
  }

  /* Мгновенно привести кнопки синхронизации к состоянию, не дожидаясь перерисовки страницы. */
  function patchSyncButtons(sync) {
    if (!sync) { return; }
    var state = syncStateOf(sync);
    $$('[data-sync-toggle]').forEach(function (button) {
      if (button.getAttribute('data-state') !== state) { button.setAttribute('data-state', state); }
      button.classList.toggle('resume', state === 'paused');
      button.classList.toggle('danger', state !== 'paused');
      if (button.textContent.trim() !== SYNC_LABELS[state]) { button.textContent = SYNC_LABELS[state]; }
      button.disabled = false;
    });
    $$('form[data-ajax="sync"] button[type=submit]').forEach(function (button) {
      button.disabled = !!sync.busy;
    });
  }

  function schedulePoll(delay) {
    window.clearTimeout(pollTimer);
    pollTimer = window.setTimeout(poll, delay);
  }

  function patchBadges(badges) {
    $$('[data-acc-badge]').forEach(function (badge) {
      var id = badge.getAttribute('data-acc-badge');
      var item = badges[id];
      if (!item) { return; }
      var changed = badge.textContent !== item.label;
      badge.className = 'badge ' + item.status;
      if (changed) {
        badge.textContent = item.label;
        void badge.offsetWidth;
        badge.classList.add('bump');
        badge.addEventListener('animationend', function () { badge.classList.remove('bump'); }, { once: true });
      }
      var q = badge.parentNode && badge.parentNode.querySelector('[data-acc-q="' + id + '"]');
      if (q) { q.hidden = !item.quarantine; }
    });
  }

  function refreshLive() {
    var regions = $$('[data-live]');
    if (!regions.length) { return Promise.resolve(); }
    var epoch = pollEpoch;
    return fetch(location.href, { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.text(); })
      .then(function (html) {
        if (epoch !== pollEpoch) { return; }
        var doc = new DOMParser().parseFromString(html, 'text/html');
        regions.forEach(function (region) {
          var fresh = $('[data-live="' + region.getAttribute('data-live') + '"]', doc);
          if (fresh && fresh.innerHTML !== region.innerHTML) { region.innerHTML = fresh.innerHTML; }
        });
        tick();
        fmtTimes();
        stagger();
      })
      .catch(function () { /* следующий опрос повторит */ });
  }

  var statusDenied = false;

  function poll(force) {
    if (statusDenied || (document.hidden && force !== true)) { schedulePoll(15000); return; }
    var epoch = pollEpoch;
    fetch('/api/status', { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) {
        if (response.status === 403) {
          /* Гость по туннелю не имеет доступа к /api/status: не перезагружаем
             страницу, живые статусы приходят через SSE. */
          statusDenied = true;
          throw new Error('forbidden');
        }
        if (response.redirected || !response.ok) { throw new Error('status'); }
        return response.json();
      })
      .then(function (data) {
        if (epoch !== pollEpoch) { return { stale: true }; }
        var sync = data.sync || {};
        pollBusy = !!sync.busy;
        patchSyncButtons(sync);
        patchBadges(data.account_badges || {});
        var sig = JSON.stringify([sync.busy, sync.paused, sync.left, sync.last_finished_at, sync.next_run_at,
          data.account_badges, data.accounts, data.jobs]);
        var changed = sig !== pollSig;
        pollSig = sig;
        return changed ? refreshLive() : null;
      })
      .then(function (result) {
        if (epoch !== pollEpoch) { return; }
        schedulePoll(pollBusy ? 3000 : (overdue ? 2000 : (sseOpen ? 45000 : 15000)));
      })
      .catch(function () { if (epoch === pollEpoch && !statusDenied) { schedulePoll(20000); } });
  }

  /* ---------- аккордеон папок ---------- */
  var FOLD_KEY = 'holder.folds';
  function openFolds() {
    try { return JSON.parse(window.sessionStorage.getItem(FOLD_KEY) || '[]'); } catch (e) { return []; }
  }
  function saveFolds(list) {
    try { window.sessionStorage.setItem(FOLD_KEY, JSON.stringify(list)); } catch (e) { /* без хранилища */ }
  }
  function setFold(item, open) {
    item.classList.toggle('open', open);
    var head = $(':scope > .fold-head-wrap > .fold-head', item);
    if (head) { head.setAttribute('aria-expanded', open ? 'true' : 'false'); }
  }
  function restoreFolds() {
    var saved = openFolds();
    $$('.fold').forEach(function (item) {
      var open = saved.indexOf(item.getAttribute('data-fold')) !== -1;
      item.classList.add('no-anim');
      setFold(item, open);
      void item.offsetWidth;
      item.classList.remove('no-anim');
    });
  }

  /* ---------- поиск аккаунтов и выбор галочками ---------- */
  var searchTicket = 0;
  var searchTimer = null;

  function pickBar() {
    var picks = $$('input.pick[name="account_ids"]');
    var checked = picks.filter(function (box) { return box.checked; });
    var panel = $('#bulk-bar');
    var count = $('#bulk-n');
    var all = $('#pick-all');
    if (panel) { panel.hidden = checked.length === 0; }
    if (count) { count.textContent = checked.length ? '(' + checked.length + ')' : ''; }
    if (all) { all.checked = picks.length > 0 && checked.length === picks.length; }
  }

  function searchUrl(form) {
    var params = new URLSearchParams();
    var folder = form.elements.folder;
    var query = form.elements.q.value.trim();
    var state = form.elements.status;
    var sort = form.elements.sort;
    if (folder && folder.value) { params.set('folder', folder.value); }
    if (query) { params.set('q', query); }
    if (state && state.value) { params.set('status', state.value); }
    if (sort && sort.value && sort.value !== 'status') { params.set('sort', sort.value); }
    var text = params.toString();
    return '/accounts' + (text ? '?' + text : '');
  }

  function runSearch(form) {
    var mine = ++searchTicket;
    var url = searchUrl(form);
    fetch(url, { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.text(); })
      .then(function (html) {
        if (mine !== searchTicket) { return; }
        var doc = new DOMParser().parseFromString(html, 'text/html');
        ['acc-filter', 'acc-results'].forEach(function (id) {
          var here = document.getElementById(id);
          var there = doc.getElementById(id);
          if (here && there) { here.innerHTML = there.innerHTML; }
        });
        window.history.replaceState(window.history.state, '', url);
        pickBar();
      })
      .catch(function () { /* без сети остаётся обычная отправка формы */ });
  }

  function bindSearch() {
    var form = $('#acc-search');
    if (!form || form.getAttribute('data-bound')) { pickBar(); return; }
    form.setAttribute('data-bound', '1');
    form.elements.q.addEventListener('input', function () {
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () { runSearch(form); }, 180);
    });
    ['status', 'sort'].forEach(function (name) {
      var field = form.elements[name];
      if (field) { field.addEventListener('change', function () { runSearch(form); }); }
    });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      window.clearTimeout(searchTimer);
      runSearch(form);
    });
    pickBar();
  }

  /* ---------- сохранённые виды списка аккаунтов ---------- */
  var ACC_VIEWS_KEY = 'holder.accountViews';
  var ACC_VIEWS_MAX = 20;

  function readAccountViews() {
    try {
      var data = JSON.parse(window.localStorage.getItem(ACC_VIEWS_KEY) || '[]');
      return Array.isArray(data) ? data.filter(function (item) {
        return item && typeof item.name === 'string' && typeof item.query === 'string';
      }).slice(0, ACC_VIEWS_MAX) : [];
    } catch (e) { return []; }
  }

  function writeAccountViews(items) {
    try { window.localStorage.setItem(ACC_VIEWS_KEY, JSON.stringify(items.slice(0, ACC_VIEWS_MAX))); }
    catch (e) { toast('Не удалось сохранить вид в браузере', 'error'); }
  }

  function initAccountViews() {
    var box = $('#saved-views');
    if (!box) { return; }
    var select = $('#saved-view-list');
    var name = $('#saved-view-name');
    var current = location.search.replace(/^\?/, '');

    function fill() {
      var items = readAccountViews();
      select.textContent = '';
      var empty = document.createElement('option');
      empty.value = '';
      empty.textContent = '— выберите сохранённый вид —';
      select.appendChild(empty);
      var match = '';
      items.forEach(function (item, index) {
        var option = document.createElement('option');
        option.value = String(index);
        option.textContent = item.name;
        select.appendChild(option);
        if (item.query === current) { match = String(index); }
      });
      select.value = match;
    }

    if (box.getAttribute('data-bound')) { fill(); return; }
    box.setAttribute('data-bound', '1');
    fill();

    $('#saved-view-save').addEventListener('click', function () {
      var title = (name.value || '').trim();
      if (!title) { toast('Введите название вида', 'error'); name.focus(); return; }
      var items = readAccountViews().filter(function (item) { return item.name !== title; });
      items.unshift({ name: title, query: current });
      writeAccountViews(items);
      name.value = '';
      fill();
      toast('Вид сохранён', 'ok');
    });

    $('#saved-view-apply').addEventListener('click', function () {
      var index = Number(select.value);
      var items = readAccountViews();
      if (!select.value || !items[index]) { toast('Выберите сохранённый вид', 'error'); return; }
      var query = items[index].query;
      load('/accounts' + (query ? '?' + query : ''), null, null, true);
    });

    $('#saved-view-delete').addEventListener('click', function () {
      var index = Number(select.value);
      var items = readAccountViews();
      if (!select.value || !items[index]) { toast('Выберите сохранённый вид', 'error'); return; }
      items.splice(index, 1);
      writeAccountViews(items);
      fill();
      toast('Вид удалён', 'ok');
    });
  }

  /* ---------- SPA-навигация ---------- */
  var navigating = false;

  function currentPage() { return document.body.getAttribute('data-page') || ''; }

  function navOrder() { return $$('#nav a').map(function (a) { return a.getAttribute('data-page'); }); }

  function direction(from, to) {
    var order = navOrder();
    var a = order.indexOf(from);
    var b = order.indexOf(to);
    if (a === -1 || b === -1 || a === b) { return 'fade'; }
    return b > a ? 'next' : 'prev';
  }

  function enter(kind) {
    var main = $('main');
    if (!main) { return; }
    main.classList.remove('enter-next', 'enter-prev', 'enter-fade');
    void main.offsetWidth;
    main.classList.add('enter-' + kind);
    window.clearTimeout(main._enterTimer);
    main._enterTimer = window.setTimeout(function () {
      main.classList.remove('enter-next', 'enter-prev', 'enter-fade');
    }, 460);
  }

  function sameOrigin(url) { return url.origin === location.origin; }

  function skipUrl(url) {
    return /^\/(static|logout|login|healthz)(\/|$)/.test(url.pathname)
      || /\/(avatar|download|file)(\/|$)/.test(url.pathname);
  }

  function render(html, finalUrl, kind, push) {
    var doc = new DOMParser().parseFromString(html, 'text/html');
    if (doc.body.getAttribute('data-layout') !== 'app' || document.body.getAttribute('data-layout') !== 'app') {
      window.location.assign(finalUrl);
      return;
    }
    var page = doc.body.getAttribute('data-page') || '';
    var from = currentPage();
    var main = $('main');
    var fresh = $('main', doc);
    if (!main || !fresh) { window.location.assign(finalUrl); return; }
    dropSheet();
    var way = kind || direction(from, page);
    main.innerHTML = fresh.innerHTML;
    var side = $('.sidenav');
    var freshSide = $('.sidenav', doc);
    if (side && freshSide) { side.innerHTML = freshSide.innerHTML; }
    var slot = $('#notice-slot');
    var freshSlot = $('#notice-slot', doc);
    if (slot && freshSlot) { slot.innerHTML = freshSlot.innerHTML; }
    document.title = doc.title;
    document.body.className = doc.body.className;
    document.body.setAttribute('data-page', page);
    markNav(page);
    moveInk(true);
    if (push) { window.history.pushState({ spa: 1 }, '', finalUrl); }
    window.scrollTo(0, 0);
    enter(way);
    initPage();
    if (window.location.hash) {
      var anchor = document.getElementById(window.location.hash.slice(1));
      if (anchor) { window.setTimeout(function () { anchor.scrollIntoView({ block: 'start' }); }, 80); }
    }
    pollSig = '';
    schedulePoll(400);
  }

  function load(url, options, kind, push) {
    if (navigating) { return Promise.resolve(); }
    navigating = true;
    document.documentElement.classList.add('loading');
    var settings = { credentials: 'same-origin', headers: FETCH_HEADERS, redirect: 'follow' };
    if (options) {
      settings.method = options.method;
      settings.body = options.body;
      settings.headers = Object.assign({}, FETCH_HEADERS, options.headers || {});
    }
    return fetch(url, settings)
      .then(function (response) {
        var type = response.headers.get('content-type') || '';
        if (type.indexOf('text/html') === -1) {
          window.location.assign(response.url || url);
          return null;
        }
        return response.text().then(function (html) {
          var final = response.url || url;
          var hash = '';
          try { hash = new URL(url, location.href).hash || ''; } catch (e) { hash = ''; }
          if (hash && final.indexOf('#') === -1) { final += hash; }
          var changed = final !== location.href;
          render(html, final, kind, push !== false && (changed || !!options));
        });
      })
      .catch(function () { window.location.assign(url); })
      .then(function () {
        navigating = false;
        document.documentElement.classList.remove('loading');
      });
  }

  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey) { return; }
    var link = event.target.closest && event.target.closest('a[href]');
    if (!link || link.target || link.hasAttribute('download') || link.hasAttribute('data-no-spa')) { return; }
    if (link.classList.contains('acard') && $('#sheet')) { return; }
    var url = new URL(link.href, location.href);
    if (!sameOrigin(url) || skipUrl(url)) { return; }
    if (url.pathname === location.pathname && url.search === location.search) {
      if (url.hash) { return; }
      event.preventDefault();
      return;
    }
    event.preventDefault();
    load(url.href, null, null, true);
  });

  window.addEventListener('popstate', function () {
    closeSheet();
    load(location.href, null, 'fade', false);
  });

  /* ---------- формы ---------- */
  function hasFiles(form) {
    return form.enctype === 'multipart/form-data' || !!$('input[type=file]', form);
  }

  function noticeFrom(html) {
    var doc = new DOMParser().parseFromString(html, 'text/html');
    var error = $('main p.error', doc);
    var notice = $('main p.notice', doc);
    if (error) { return { text: error.textContent.trim(), kind: 'error' }; }
    if (notice) { return { text: notice.textContent.trim(), kind: 'ok' }; }
    return null;
  }

  function ajaxForm(form, mode) {
    pollEpoch += 1;
    var button = $('button[type=submit]', form);
    if (button) { button.disabled = true; }
    var headers = Object.assign({ Accept: 'application/json, text/html' }, FETCH_HEADERS);
    return fetch(form.action, {
      method: 'POST', credentials: 'same-origin', headers: headers,
      body: new URLSearchParams(new FormData(form)),
    })
      .then(function (response) {
        var type = response.headers.get('content-type') || '';
        if (type.indexOf('application/json') !== -1) {
          return response.json().then(function (data) {
            if (data.ok) { toast('Синхронизация запущена', 'ok'); }
            else { toast(data.error || 'Не удалось запустить', 'error'); }
          });
        }
        return response.text().then(function (html) {
          var info = noticeFrom(html);
          toast(info ? info.text : (response.ok ? 'Готово' : 'Ошибка'), info ? info.kind : (response.ok ? 'ok' : 'error'));
        });
      })
      .catch(function () { toast('Нет связи с панелью', 'error'); })
      .then(function () {
        if (button && mode !== 'sync') { button.disabled = false; }
        pollSig = '';
        schedulePoll(mode === 'sync' ? 600 : 300);
      });
  }

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (event.defaultPrevented || !form || form.tagName !== 'FORM') { return; }
    var mode = form.getAttribute('data-ajax');
    if (mode) { event.preventDefault(); ajaxForm(form, mode); return; }
    if ((form.method || 'get').toLowerCase() !== 'post' || form.hasAttribute('data-no-spa')) { return; }
    var url = new URL(form.action, location.href);
    if (!sameOrigin(url) || /^\/(logout|login)(\/|$)/.test(url.pathname)) { return; }
    event.preventDefault();
    var submitter = event.submitter || null;
    var formData = new FormData(form);
    if (submitter && submitter.name) { formData.append(submitter.name, submitter.value || ''); }
    var body = hasFiles(form) ? formData : new URLSearchParams(formData);
    load(url.href, { method: 'POST', body: body }, null, true);
  });

  /* ---------- делегированные события ---------- */
  document.addEventListener('click', function (event) {
    var head = event.target.closest && event.target.closest('[data-fold-toggle]');
    if (!head) {
      /* кнопка при нажатии чуть сжимается: отпускание мыши может попасть на обёртку, а не на кнопку */
      var wrap = event.target.closest && event.target.closest('.fold-head-wrap');
      head = wrap && $('[data-fold-toggle]', wrap);
    }
    if (!head) { return; }
    var item = head.closest('.fold');
    var open = !item.classList.contains('open');
    setFold(item, open);
    var list = openFolds().filter(function (key) { return key !== item.getAttribute('data-fold'); });
    if (open) { list.push(item.getAttribute('data-fold')); }
    saveFolds(list);
  });

  document.addEventListener('change', function (event) {
    var node = event.target;
    if (!node) { return; }
    if (node.id === 'pick-all') {
      $$('input.pick[name="account_ids"]').forEach(function (box) { box.checked = node.checked; });
    }
    if (node.classList && node.classList.contains('pick')) { pickBar(); }
    if (node.name === 'mode' && node.form) { node.form.setAttribute('data-mode', node.value); }
  });

  /* ---------- свайпы между разделами ---------- */
  var touch = null;

  function scrollableX(node) {
    while (node && node !== document.body) {
      if (node.scrollWidth > node.clientWidth + 4) {
        var overflow = window.getComputedStyle(node).overflowX;
        if (overflow === 'auto' || overflow === 'scroll') { return true; }
      }
      node = node.parentElement;
    }
    return false;
  }

  document.addEventListener('touchstart', function (event) {
    if (event.touches.length !== 1) { touch = null; return; }
    var target = event.target;
    if (target.closest && target.closest('input,textarea,select,[data-noswipe],.bulk')) { touch = null; return; }
    if (scrollableX(target)) { touch = null; return; }
    touch = { x: event.touches[0].clientX, y: event.touches[0].clientY, t: Date.now() };
  }, { passive: true });

  document.addEventListener('touchend', function (event) {
    if (!touch || !event.changedTouches.length) { return; }
    var dx = event.changedTouches[0].clientX - touch.x;
    var dy = event.changedTouches[0].clientY - touch.y;
    var fast = Date.now() - touch.t < 700;
    touch = null;
    if (!fast || Math.abs(dx) < 70 || Math.abs(dx) < Math.abs(dy) * 1.6) { return; }
    var order = navOrder();
    var index = order.indexOf(currentPage());
    if (index === -1) { return; }
    var next = index + (dx < 0 ? 1 : -1);
    if (next < 0 || next >= order.length) { return; }
    var link = $('#nav a[data-page="' + order[next] + '"]');
    if (link) { load(link.href, null, dx < 0 ? 'next' : 'prev', true); }
  }, { passive: true });


  /* ---------- шторка карточки аккаунта ---------- */
  var sheetOpener = null;

  function row(parent, label, value) {
    var dt = document.createElement('dt');
    var dd = document.createElement('dd');
    dt.textContent = label;
    dd.textContent = value;
    parent.appendChild(dt);
    parent.appendChild(dd);
  }

  function fillSheet(data) {
    $('#sheet-title').textContent = (data.emoji ? data.emoji + ' ' : '') + data.name;
    var tg = $('#sheet-tg');
    tg.textContent = '';
    row(tg, 'Username', data.username ? '@' + data.username : '—');
    row(tg, 'Телефон', data.phone);
    row(tg, 'ID', data.tg_id || '—');
    row(tg, 'Состояние', data.state);
    row(tg, 'Синхронизация', data.synced_at ? data.synced_at.replace('T', ' ').slice(0, 16) : '—');
    $('#sheet-folder').textContent = data.folder || 'Без папки';
    var form = $('#sheet-form');
    form.action = '/accounts/' + data.id + '/customize';
    ['name', 'emoji', 'tag', 'color', 'note'].forEach(function (key) {
      form.elements['custom_' + key].value = data.custom[key] || '';
    });
    $('#sheet-open').href = '/accounts/' + data.id;
  }

  /* Шторка живёт в <main>, у которого есть анимация входа: она создаёт свой слой наложения,
   * и шапка (sticky + backdrop-filter) оказывалась поверх шторки, перекрывая и размывая её верх.
   * Поэтому шторку и подложку переносим в <body>, как и положено оверлею. */
  function portalSheet() {
    var fresh = $$('main #sheet, main #sheet-back, main .modal, main .modal-back');
    $$('body > #sheet, body > #sheet-back, body > .modal, body > .modal-back').forEach(function (node) { node.remove(); });
    fresh.forEach(function (node) { document.body.appendChild(node); });
  }

  function dropSheet() {
    $$('body > #sheet, body > #sheet-back').forEach(function (node) { node.remove(); });
    document.body.classList.remove('sheet-lock');
    sheetOpener = null;
  }

  function openSheet(link) {
    var script = link.parentNode.querySelector('script.card-data');
    if (!script || !$('#sheet')) { return false; }
    try { fillSheet(JSON.parse(script.textContent)); } catch (e) { return false; }
    sheetOpener = link;
    $('#sheet').classList.add('open');
    $('#sheet-back').classList.add('open');
    $('#sheet').setAttribute('aria-hidden', 'false');
    document.body.classList.add('sheet-lock');
    var close = $('[data-sheet-close]');
    if (close) { close.focus(); }
    return true;
  }

  function closeSheet() {
    var box = $('#sheet');
    if (!box || !box.classList.contains('open')) { return; }
    box.classList.remove('open');
    $('#sheet-back').classList.remove('open');
    box.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('sheet-lock');
    if (sheetOpener && sheetOpener.focus) { sheetOpener.focus(); }
  }

  function closeModal() {
    if (tdataTimer) { window.clearTimeout(tdataTimer); tdataTimer = null; }
    $$('.modal, .modal-back').forEach(function (node) {
      if (node.classList.contains('closing')) { return; }
      if (node.hidden) { node.remove(); return; }
      node.classList.add('closing');
      window.setTimeout(function () { node.remove(); }, 190);
    });
  }

  /* перехват в фазе захвата: карточка открывает шторку, без JS остаётся обычная ссылка */
  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var card = target.closest('a.acard');
    if (card && !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button)) {
      if (openSheet(card)) { event.preventDefault(); }
      return;
    }
    if (target.closest('[data-sheet-close]') || target.id === 'sheet-back') { closeSheet(); }
    if (target.closest('[data-modal-close]')) { closeModal(); }
  }, true);

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') { return; }
    var more = $('#nav-more');
    if (more && more.open) { more.open = false; return; }
    closeSheet(); closeModal();
  });
  document.addEventListener('click', function (event) {
    var more = $('#nav-more');
    if (more && more.open && event.target && event.target.closest && !event.target.closest('#nav-more')) {
      more.open = false;
    }
  });

  /* ---------- сессии аккаунта ---------- */
  function when(iso) {
    if (!iso) { return '—'; }
    var date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso
      : date.toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' });
  }

  function sessionCard(item) {
    var card = document.createElement('div');
    card.className = 'sess' + (item.current ? ' current' : '');
    var head = document.createElement('div');
    head.className = 't';
    var name = document.createElement('span');
    name.textContent = ((item.app || 'Клиент') + ' ' + (item.app_version || '')).trim();
    head.appendChild(name);
    if (item.current) {
      var mark = document.createElement('span');
      mark.className = 'badge';
      mark.textContent = 'Текущая сессия панели';
      head.appendChild(mark);
    }
    card.appendChild(head);
    var list = document.createElement('dl');
    list.className = 'kv';
    row(list, 'Устройство', [item.device, item.system].filter(Boolean).join(', ') || '—');
    row(list, 'IP', item.ip || '—');
    row(list, 'Регион', [item.country, item.region].filter(Boolean).join(', ') || '—');
    row(list, 'Создана', when(item.created));
    row(list, 'Активность', when(item.active));
    card.appendChild(list);
    if (!item.current) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary mini';
      button.textContent = 'Завершить';
      button.setAttribute('data-sess-revoke', item.hash);
      card.appendChild(button);
    }
    return card;
  }

  function loadSessions(box) {
    var list = $('.sess-list', box);
    list.textContent = 'Загружаю…';
    fetch(box.getAttribute('data-sessions'), { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        list.textContent = '';
        if (!data.ok) { toast(data.error || 'Не удалось загрузить сессии', 'error'); return; }
        if (!data.sessions.length) { list.textContent = 'Активных сессий нет'; }
        data.sessions.forEach(function (item) { list.appendChild(sessionCard(item)); });
      })
      .catch(function () { list.textContent = ''; toast('Нет связи с панелью', 'error'); });
  }

  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var load = target.closest('[data-sessions-load]');
    if (load) { loadSessions(load.closest('[data-sessions]')); return; }
    var revoke = target.closest('[data-sess-revoke]');
    if (!revoke) { return; }
    var box = revoke.closest('[data-sessions]');
    uiConfirm('Завершить эту сессию? Устройство будет разлогинено.', {
      title: 'Завершить сессию', confirm: 'Завершить'
    }).then(function (ok) {
      if (!ok) { return; }
      revoke.disabled = true;
      fetch(box.getAttribute('data-revoke'), {
        method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS,
        body: new URLSearchParams({ csrf: box.getAttribute('data-csrf'), hash: revoke.getAttribute('data-sess-revoke') }),
      })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          toast(data.ok ? 'Сессия завершена' : (data.error || 'Не удалось завершить'), data.ok ? 'ok' : 'error');
          loadSessions(box);
        })
        .catch(function () { revoke.disabled = false; toast('Нет связи с панелью', 'error'); });
    });
  });

  /* ---------- подсказка тепловой карты не вылезает за экран ---------- */
  document.addEventListener('mouseover', function (event) {
    var cell = event.target.closest && event.target.closest('.heat .cell');
    if (!cell) { return; }
    var rect = cell.getBoundingClientRect();
    cell.classList.toggle('edge-l', rect.left < 130);
    cell.classList.toggle('edge-r', window.innerWidth - rect.right < 130);
  });


  /* ---------- SSE: статусы аккаунтов и доступ в реальном времени ---------- */
  var source = null;
  var sseOpen = false;
  var sseDelay = 1000;
  var sseBlocked = false;
  var sseTimer = null;

  /* Внешний доступ закрыт: переподключения останавливаются полностью, а сервер
   * на обновлении страницы отдаёт свою страницу 403 в стиле панели. */
  function blockAccess() {
    if (sseBlocked) { return; }
    sseBlocked = true;
    sseOpen = false;
    if (source) { source.close(); }
    window.clearTimeout(sseTimer);
    window.clearTimeout(pollTimer);
    window.location.reload();
  }

  /* ---------- пуш от главного администратора ---------- */
  var pendingPush = null;
  var pushTimer = null;

  function showPush(text, ms) {
    var layer = $('#push-layer');
    if (!layer || !text) { return; }
    var node = document.createElement('div');
    node.className = 'push';
    node.setAttribute('role', 'status');
    node.textContent = text;
    layer.appendChild(node);
    void node.offsetWidth;  /* кадр, чтобы анимация входа сработала */
    node.classList.add('in');
    window.clearTimeout(pushTimer);
    pushTimer = window.setTimeout(function () {
      node.classList.remove('in');
      node.classList.add('out');
      window.setTimeout(function () { node.remove(); }, 340);
    }, Math.max(1200, ms || 3000));
  }

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible' && pendingPush) {
      var text = pendingPush;
      pendingPush = null;
      showPush(text, 3000);
    }
  });

  function paintAccess(open, clients, expiresIn) {
    var panel = $('#access-panel');
    if (!panel) { return; }
    panel.setAttribute('data-access-open', open ? '1' : '0');
    var state = $('#access-state');
    if (state) { state.textContent = open ? 'открыт' : 'закрыт'; state.className = open ? 'ok' : 'error'; }
    var count = $('#access-clients');
    if (count && typeof clients === 'number') { count.textContent = String(clients); }
    var online = $('#guests-online');
    if (online && typeof clients === 'number') { online.textContent = String(clients); }
    var button = $('#access-toggle');
    if (button) {
      button.textContent = open ? 'Закрыть внешний доступ' : 'Открыть внешний доступ';
      button.classList.toggle('danger', open);
    }
    if (expiresIn !== undefined) { paintExpiry(open ? expiresIn : null); }
  }

  function refreshAccess() {
    if (!$('#access-panel') || document.hidden) { return; }
    fetch('/settings/access.json', { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) { if (data && data.ok) { paintAccess(data.open, data.clients, data.expires_in); } })
      .catch(function () { /* следующий опрос повторит */ });
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('#access-toggle');
    var panel = $('#access-panel');
    if (!button || !panel) { return; }
    var want = panel.getAttribute('data-access-open') === '1' ? '0' : '1';
    var go = function () {
      button.disabled = true;
      fetch('/settings/access', {
        method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS,
        body: new URLSearchParams({ csrf: panel.getAttribute('data-csrf') || '', open: want }),
      })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (data.ok) {
            paintAccess(data.open, data.clients);
            toast(data.open ? 'Внешний доступ открыт' : 'Внешний доступ закрыт', 'ok');
          } else { toast(data.error || 'Не удалось изменить доступ', 'error'); }
        })
        .catch(function () { toast('Нет связи с панелью', 'error'); })
        .then(function () { button.disabled = false; });
    };
    if (want === '0') {
      uiConfirm('Закрыть внешний доступ? Все внешние подключения будут отключены сразу.', {
        title: 'Закрыть доступ', confirm: 'Закрыть'
      }).then(function (ok) { if (ok) { go(); } });
    } else { go(); }
  });

  /* ---------- остановка и продолжение синхронизации ---------- */
  function csrfToken() {
    var meta = $('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  function syncCall(url, extra) {
    pollEpoch += 1;
    var body = new URLSearchParams(Object.assign({ csrf: csrfToken() }, extra || {}));
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS, body: body })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        pollEpoch += 1;
        if (data && data.ok) { patchSyncButtons(data); }
        pollSig = '';
        schedulePoll(200);
        return data;
      }, function (error) {
        pollEpoch += 1;
        schedulePoll(200);
        throw error;
      });
  }

  function closeSyncDialog() {
    $$('.sync-dlg').forEach(function (node) { node.remove(); });
    document.removeEventListener('keydown', syncDialogKey);
  }

  function syncDialogKey(event) { if (event.key === 'Escape') { closeSyncDialog(); } }

  /* Кастомное окно выбора: зелёная «Продолжить» и красная «Сбросить». Крестика нет, закрыть можно
   * фоном или Esc: синхронизация при этом остаётся остановленной. */
  function openSyncDialog() {
    closeSyncDialog();
    var back = document.createElement('div');
    back.className = 'modal-back sync-dlg';
    var box = document.createElement('div');
    box.className = 'modal sync-dlg';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML = '<h3>Синхронизация остановлена</h3>' +
      '<p>Продолжить с прошлого места или начать отсчёт сначала?</p>' +
      '<div class="dlg-actions">' +
      '<button type="button" class="dlg-ok" data-choice="continue">Продолжить</button>' +
      '<button type="button" class="dlg-reset" data-choice="reset">Сбросить</button></div>';
    back.addEventListener('click', closeSyncDialog);
    box.addEventListener('click', function (event) {
      var choice = event.target.closest && event.target.closest('[data-choice]');
      if (!choice) { return; }
      var mode = choice.getAttribute('data-choice');
      $$('button', box).forEach(function (b) { b.disabled = true; });
      syncCall('/sync/resume', { mode: mode })
        .then(function (data) {
          if (data.ok) { toast(mode === 'reset' ? 'Отсчёт начат сначала' : 'Синхронизация продолжена', 'ok'); }
          else { toast(data.error || 'Не удалось продолжить', 'error'); }
        })
        .catch(function () { toast('Нет связи с панелью', 'error'); })
        .then(closeSyncDialog);
    });
    document.body.appendChild(back);
    document.body.appendChild(box);
    document.addEventListener('keydown', syncDialogKey);
    var first = $('.dlg-ok', box);
    if (first) { first.focus(); }
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('[data-sync-toggle]');
    if (!button) { return; }
    if (button.getAttribute('data-state') === 'paused') { openSyncDialog(); return; }
    button.disabled = true;
    syncCall('/sync/pause')
      .then(function (data) {
        if (data.ok) { toast(data.busy ? 'Останавливаю: доделаю текущий аккаунт' : 'Синхронизация остановлена', 'ok'); }
        else { toast(data.error || 'Не удалось остановить', 'error'); }
      })
      .catch(function () { toast('Нет связи с панелью', 'error'); })
      .then(function () { $$('[data-sync-toggle]').forEach(function (b) { b.disabled = false; }); });
  });

  /* настройка «Синхронизация при запуске» (только админ устройства) */
  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('#syncstart-toggle');
    var panel = $('#syncstart-panel');
    if (!button || !panel) { return; }
    var want = panel.getAttribute('data-on') === '1' ? '0' : '1';
    button.disabled = true;
    fetch('/settings/sync-start', {
      method: 'POST', credentials: 'same-origin', headers: FETCH_HEADERS,
      body: new URLSearchParams({ csrf: panel.getAttribute('data-csrf') || '', enabled: want }),
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) { toast(data.error || 'Не удалось сохранить', 'error'); return; }
        panel.setAttribute('data-on', data.enabled ? '1' : '0');
        var state = $('#syncstart-state');
        if (state) { state.textContent = data.enabled ? 'включена' : 'выключена'; state.className = data.enabled ? 'ok' : 'muted'; }
        button.textContent = data.enabled ? 'Выключить' : 'Включить';
        toast('Сохранено: применится при следующем запуске панели', 'ok');
      })
      .catch(function () { toast('Нет связи с панелью', 'error'); })
      .then(function () { button.disabled = false; });
  });

  function connectEvents() {
    if (sseBlocked || !window.EventSource) { return; }
    source = new window.EventSource('/events');
    source.onopen = function () { sseOpen = true; sseDelay = 1000; };
    source.addEventListener('account.status_changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var item = message.data || {};
      try { window.dispatchEvent(new CustomEvent('holder:panel-event', { detail: { event: 'account.status_changed', data: item } })); } catch (e) { /* вне WebView */ }
      var badges = {};
      badges[item.id] = item;
      patchBadges(badges);
      pollSig = '';
      schedulePoll(250);
    });
    source.addEventListener('access.changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var data = message.data || {};
      paintAccess(!!data.open, data.clients, data.expires_in);
      refreshAccess();
    });
    source.addEventListener('policy.changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var data = message.data || {};
      paintPolicy(data.policy, data.admin ? 'admin' : 'guest');
      toast('Права доступа обновлены', 'ok');
    });
    var lastClients = null;
    source.addEventListener('presence.changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var clients = Number((message.data || {}).clients);
      if (!isFinite(clients)) { return; }
      var count = $('#access-clients');
      if (count) { count.textContent = String(clients); }
      var online = $('#guests-online');
      if (online) { online.textContent = String(clients); }
      if (isAdmin() && lastClients !== null && clients !== lastClients) {
        toast(clients > lastClients ? 'Подключился гость · всего ' + clients : 'Гость отключился · осталось ' + clients, clients > lastClients ? 'ok' : '');
      }
      lastClients = clients;
    });
    source.addEventListener('problems.changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var problems = message.data || {};
      try { window.dispatchEvent(new CustomEvent('holder:panel-event', { detail: { event: 'problems.changed', data: problems } })); } catch (e) { /* вне WebView */ }
      updateProblemTiles(problems);
      refreshDiagnosticsProblems();
    });
    source.addEventListener('access.forbidden', blockAccess);
    source.addEventListener('device.blocked', blockAccess);
    source.addEventListener('device.notice', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var data = message.data || {};
      var text = String(data.text || '');
      if (!text) { return; }
      /* Две вкладки одного устройства не должны показать пуш дважды. */
      if (data.id != null) {
        var key = 'holder.push.' + data.id;
        try {
          if (localStorage.getItem(key)) { return; }
          localStorage.setItem(key, '1');
        } catch (e) { /* приватный режим — покажем как есть */ }
      }
      if (document.hidden) { pendingPush = text; return; }
      showPush(text, Number(data.timeout) || 3000);
    });
    source.addEventListener('device.role_changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      var role = (message.data || {}).role || 'guest';
      var admin = role === 'admin' || role === 'owner';
      var chip = $('.role-chip');
      if (chip) {
        chip.className = 'role-chip ' + role;
        chip.textContent = role === 'owner' ? 'главный' : (role === 'admin' ? 'админ' : 'гость');
      }
      document.body.setAttribute('data-role', admin ? 'admin' : 'guest');
      if (role === 'owner') {
        toast('Вы назначены главным', 'ok');
        window.setTimeout(function () { window.location.reload(); }, 900);
        return;
      }
      /* Роль изменилась — снимок страницы устарел. Перезагрузка текущего
         адреса упёрлась бы в 403 на /devices, поэтому идём на обзор. */
      toast('Роль изменена', 'ok');
      window.setTimeout(function () { window.location.assign('/'); }, 500);
    });
    source.onerror = function () {
      sseOpen = false;
      source.close();
      if (sseBlocked) { return; }
      /* экспоненциальная пауза 1, 2, 4 … 30 с с небольшим разбросом, чтобы клиенты не бились разом */
      var wait = sseDelay + Math.random() * sseDelay * 0.3;
      sseDelay = Math.min(sseDelay * 2, 30000);
      window.clearTimeout(sseTimer);
      sseTimer = window.setTimeout(connectEvents, wait);
    };
  }


  /* ---------- темы: пресеты и Material You (палитра из цвета) ---------- */
  var THEME_KEY = 'holder.theme';
  var SEED_KEY = 'holder.seed';
  var MODE_KEY = 'holder.seedmode';
  var PAL_KEY = 'holder.palette';
  var PALETTE_VARS = ['--bg', '--bg-2', '--panel', '--raise', '--line', '--text', '--muted', '--accent', '--on',
    '--hover', '--glass', '--tag', '--ok', '--warn', '--err', '--orange', '--scrim', '--sheen',
    '--glow-1', '--glow-2', '--glow-3', '--grad', '--shadow-sm', '--shadow-md', '--shadow-lg',
    '--primary', '--surface', '--background'];
  var CUSTOM_KEY = 'holder.custom';
  var CUSTOM_DEFAULTS = {
    mode: 'dark', bg: '#0b0e14', panel: '#121826', accent: '#6aa8ff',
    effect: 'none', strength: 70, speed: 100, radius: 100, scale: 100,
    image: '', fit: 'zoom', surfaces: {}
  };
  var FX_EFFECTS = ['aurora', 'waves', 'stars', 'grid', 'embers', 'rain'];
  var BG_FIT = {
    zoom: { size: 'cover', repeat: 'no-repeat' },
    scaled: { size: 'contain', repeat: 'no-repeat' },
    stretched: { size: '100% 100%', repeat: 'no-repeat' },
    centered: { size: 'auto', repeat: 'no-repeat' },
    wallpaper: { size: 'auto', repeat: 'repeat' }
  };
  var CUSTOM_VARS = ['--c-bg', '--c-panel', '--c-accent', '--c-on', '--custom-bg', '--custom-bg-size', '--custom-bg-repeat',
    '--fx-strength', '--fx-glow', '--fx-dur-slow', '--fx-dur-mid', '--fx-dur-fast', '--fx-a', '--fx-b', '--fx-c',
    '--r-xs', '--r-sm', '--r-md', '--r-lg', '--r-xl'];
  var mcuLoading = null;

  function store(key, value) {
    try {
      if (value === null) { window.localStorage.removeItem(key); }
      else { window.localStorage.setItem(key, value); }
    } catch (e) { /* без хранилища тема живёт до перезагрузки */ }
  }
  function load_(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  function clearInline() {
    var root = document.documentElement;
    PALETTE_VARS.forEach(function (name) { root.style.removeProperty(name); });
    CUSTOM_VARS.forEach(function (name) { root.style.removeProperty(name); });
    root.style.removeProperty('color-scheme');
    root.style.removeProperty('font-size');
    root.removeAttribute('data-mode');
    FX_EFFECTS.forEach(function (fx) { root.classList.remove('fx-' + fx); });
    root.classList.remove('has-bg-image');
  }

  /* ---------- своя тема: палитра, фон, эффект, углы, масштаб ---------- */
  function loadCustom() {
    var result = Object.assign({}, CUSTOM_DEFAULTS);
    try {
      var raw = JSON.parse(load_(CUSTOM_KEY) || 'null');
      if (raw && typeof raw === 'object') { result = Object.assign(result, raw); }
    } catch (e) { /* битое значение — берём значения по умолчанию */ }
    result.mode = result.mode === 'light' ? 'light' : 'dark';
    if (!result.surfaces || typeof result.surfaces !== 'object') { result.surfaces = {}; }
    result.surfaces[result.mode] = { bg: result.bg, panel: result.panel };
    return result;
  }

  function mixHex(a, b, t) {
    var parse = function (hex) {
      var m = /^#?([0-9a-f]{6})$/i.exec(String(hex || '').trim());
      return m ? m[1] : '000000';
    };
    var ha = parse(a), hb = parse(b), out = '#';
    for (var i = 0; i < 6; i += 2) {
      var va = parseInt(ha.slice(i, i + 2), 16), vb = parseInt(hb.slice(i, i + 2), 16);
      var n = Math.max(0, Math.min(255, Math.round(va * (1 - t) + vb * t)));
      out += (n < 16 ? '0' : '') + n.toString(16);
    }
    return out;
  }

  function switchCustomMode(newMode) {
    var c = readCustomControls();
    var mode = newMode === 'light' ? 'light' : 'dark';
    if (!c.surfaces || typeof c.surfaces !== 'object') { c.surfaces = {}; }
    c.surfaces[c.mode] = { bg: c.bg, panel: c.panel };
    var target = c.surfaces[mode];
    if (!target) {
      target = mode === 'light'
        ? { bg: mixHex(c.bg, '#ffffff', 0.92), panel: mixHex(c.panel, '#ffffff', 0.95) }
        : { bg: mixHex(c.bg, '#0b0e14', 0.92), panel: mixHex(c.panel, '#121826', 0.92) };
      c.surfaces[mode] = target;
    }
    c.mode = mode;
    c.bg = target.bg;
    c.panel = target.panel;
    applyCustomTheme(c, true);
  }

  /* ---------- матовость панелей (общая для всех тем) ---------- */
  var MATTE_KEY = 'holder.matte';
  var MATTE_DEFAULTS = { panel: 86, glass: 72, blur: 16 };

  function loadMatte() {
    var result = Object.assign({}, MATTE_DEFAULTS);
    try {
      var raw = JSON.parse(load_(MATTE_KEY) || 'null');
      if (raw && typeof raw === 'object') { result = Object.assign(result, raw); }
    } catch (e) { /* значения по умолчанию */ }
    return result;
  }
  function syncMatteControls(m) {
    if (!document.getElementById('matte-panel')) { return; }
    var set = function (id, value) { var el = document.getElementById(id); if (el && String(el.value) !== String(value)) { el.value = value; } };
    set('matte-panel', m.panel); set('matte-glass', m.glass); set('matte-blur', m.blur);
    var out = function (id, text) { var el = document.getElementById(id); if (el) { el.textContent = text; } };
    out('matte-panel-out', m.panel + '%');
    out('matte-glass-out', m.glass + '%');
    out('matte-blur-out', m.blur + ' px');
  }
  function applyMatte(m, save) {
    m = Object.assign({}, MATTE_DEFAULTS, m || {});
    var panel = Math.max(10, Math.min(100, Number(m.panel) || 86));
    var glass = Math.max(10, Math.min(100, Number(m.glass) || 72));
    var blur = Math.max(0, Math.min(60, Number.isFinite(Number(m.blur)) ? Number(m.blur) : 16));
    var root = document.documentElement;
    root.style.setProperty('--panel-alpha', panel + '%');
    root.style.setProperty('--glass-alpha', glass + '%');
    root.style.setProperty('--glass-blur', blur + 'px');
    if (save) { store(MATTE_KEY, JSON.stringify({ panel: panel, glass: glass, blur: blur })); }
    syncMatteControls({ panel: panel, glass: glass, blur: blur });
  }
  function matteFromControls() {
    var num = function (id, fallback) {
      var el = document.getElementById(id);
      var n = el ? parseInt(el.value, 10) : NaN;
      return Number.isFinite(n) ? n : fallback;
    };
    return { panel: num('matte-panel', 86), glass: num('matte-glass', 72), blur: num('matte-blur', 16) };
  }
  document.addEventListener('input', function (event) {
    var id = event.target && event.target.id;
    if (id === 'matte-panel' || id === 'matte-glass' || id === 'matte-blur') {
      applyMatte(matteFromControls(), true);
    }
  });

  /* ---------- фоновая графика: canvas-движок анимированных тем и эффектов ---------- */
  var PRESET_FX = { aurora: 'aurora', nebula: 'nebula', ocean: 'ocean', ember: 'embers',
    matrix: 'matrix', sakura: 'sakura', cyber: 'grid' };

  function syncBackgroundFx(kind, strength, speed, light) {
    if (!window.BGFX || typeof window.BGFX.set !== 'function') { return; }
    window.BGFX.set({
      kind: kind || 'none',
      strength: strength == null ? 0.75 : strength,
      speed: speed == null ? 1 : speed,
      light: !!light
    });
  }

  function shiftHue(hex, degrees) {
    var m = /^#?([0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!m) { return hex; }
    var n = parseInt(m[1], 16), r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    var max = Math.max(r, g, b), min = Math.min(r, g, b), h, s, l = (max + min) / 2;
    if (max === min) { h = 0; s = 0; } else {
      var d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === r) { h = (g - b) / d + (g < b ? 6 : 0); }
      else if (max === g) { h = (b - r) / d + 2; }
      else { h = (r - g) / d + 4; }
      h /= 6;
    }
    h = (h + degrees / 360 + 1) % 1;
    var q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
    var hue = function (t) {
      if (t < 0) { t += 1; }
      if (t > 1) { t -= 1; }
      if (t < 1 / 6) { return p + (q - p) * 6 * t; }
      if (t < 1 / 2) { return q; }
      if (t < 2 / 3) { return p + (q - p) * (2 / 3 - t) * 6; }
      return p;
    };
    var toHex = function (v) { var x = Math.round(v * 255); return (x < 16 ? '0' : '') + x.toString(16); };
    return '#' + toHex(hue(h + 1 / 3)) + toHex(hue(h)) + toHex(hue(h - 1 / 3));
  }

  function pickOnColor(hex) {
    var m = /^#?([0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!m) { return '#081020'; }
    var n = parseInt(m[1], 16), r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    var lin = function (v) { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    var lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    return lum > 0.179 ? '#081020' : '#ffffff';
  }

  function customImageHref(image) {
    var value = String(image || '').trim();
    if (!value) { return ''; }
    if (/^data:/i.test(value)) { return value; }
    if (/^https?:\/\//i.test(value)) {
      // Прокси панели: сам скачает картинку, а если ссылка ведёт на страницу — найдёт обои на ней.
      return '/api/theme/wallpaper?url=' + encodeURIComponent(value);
    }
    return value;
  }

  function cssUrl(image) {
    return 'url("' + customImageHref(image).replace(/\\/g, '%5C').replace(/"/g, '%22').replace(/[\r\n]/g, '') + '")';
  }

  /* Подгонка загруженной картинки под фон: уменьшаем до разумного размера и жмём в JPEG,
     чтобы обои любого разрешения помещались в localStorage и не мылились. */
  function compressWallpaper(file) {
    return new Promise(function (resolve, reject) {
      var objectUrl = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () {
        URL.revokeObjectURL(objectUrl);
        var steps = [
          { max: 2560, q: 0.86 }, { max: 2200, q: 0.82 },
          { max: 1920, q: 0.78 }, { max: 1600, q: 0.72 }, { max: 1280, q: 0.66 }
        ];
        var canvas = document.createElement('canvas');
        var ctx = canvas.getContext('2d');
        var attempt = 0;
        var next = function () {
          if (attempt >= steps.length) { reject(new Error('size')); return; }
          var step = steps[attempt++];
          var scale = Math.min(1, step.max / Math.max(img.naturalWidth || img.width, img.naturalHeight || img.height));
          var w = Math.max(1, Math.round((img.naturalWidth || img.width) * scale));
          var h = Math.max(1, Math.round((img.naturalHeight || img.height) * scale));
          canvas.width = w;
          canvas.height = h;
          ctx.imageSmoothingEnabled = true;
          ctx.imageSmoothingQuality = 'high';
          ctx.drawImage(img, 0, 0, w, h);
          var data = canvas.toDataURL('image/jpeg', step.q);
          if (data.length <= 1300000) { resolve(data); } else { next(); }
        };
        next();
      };
      img.onerror = function () { URL.revokeObjectURL(objectUrl); reject(new Error('decode')); };
      img.src = objectUrl;
    });
  }

  var lastWallpaperProbe = '';
  function probeWallpaper(c) {
    var note = document.getElementById('ct-note');
    if (!note || !c.image || String(c.image).indexOf('data:') === 0) { return; }
    var href = customImageHref(c.image);
    if (href === lastWallpaperProbe) { return; }
    lastWallpaperProbe = href;
    note.textContent = 'Загружаем обои по ссылке…';
    var probe = new Image();
    probe.onload = function () {
      note.textContent = 'Обои загружены (' + probe.naturalWidth + '×' + probe.naturalHeight + ').';
    };
    probe.onerror = function () {
      lastWallpaperProbe = '';
      note.textContent = 'Не удалось загрузить обои по ссылке — проверьте адрес или загрузите файл.';
    };
    probe.src = href;
  }

  function buildCustomVars(c) {
    var speed = Math.max(0.3, (Number(c.speed) || 100) / 100);
    var strength = Math.max(10, Math.min(100, Number(c.strength) || 70));
    var radius = Math.max(0, Number(c.radius));
    var r = (Number.isFinite(radius) ? radius : 100) / 100;
    var vars = {
      '--c-bg': c.bg, '--c-panel': c.panel, '--c-accent': c.accent, '--c-on': pickOnColor(c.accent),
      '--fx-a': c.accent, '--fx-b': shiftHue(c.accent, 46), '--fx-c': shiftHue(c.accent, -52),
      '--fx-strength': (strength / 100).toFixed(2),
      '--fx-glow': Math.round(strength * 0.16) + '%',
      '--fx-dur-slow': (24 / speed).toFixed(1) + 's',
      '--fx-dur-mid': (12 / speed).toFixed(1) + 's',
      '--fx-dur-fast': (6 / speed).toFixed(1) + 's',
      '--r-xs': Math.round(10 * r) + 'px',
      '--r-sm': Math.round(14 * r) + 'px',
      '--r-md': Math.round(18 * r) + 'px',
      '--r-lg': Math.round(24 * r) + 'px',
      '--r-xl': Math.round(30 * r) + 'px'
    };
    var fit = BG_FIT[c.fit] || BG_FIT.zoom;
    vars['--custom-bg-size'] = fit.size;
    vars['--custom-bg-repeat'] = fit.repeat;
    if (c.image) { vars['--custom-bg'] = cssUrl(c.image); }
    return vars;
  }

  function syncCustomControls(c) {
    if (!document.getElementById('custom-theme')) { return; }
    var setVal = function (id, value) {
      var el = document.getElementById(id);
      if (el && el.value !== String(value)) { el.value = value; }
      if (el && window.HolderSelect) { window.HolderSelect.refresh(el); }
    };
    setVal('ct-bg', c.bg); setVal('ct-panel', c.panel); setVal('ct-accent', c.accent);
    setVal('ct-effect', c.effect); setVal('ct-strength', c.strength);
    setVal('ct-speed', c.speed); setVal('ct-radius', c.radius); setVal('ct-scale', c.scale);
    setVal('ct-image-fit', BG_FIT[c.fit] ? c.fit : 'zoom');
    var imageEl = document.getElementById('ct-image');
    if (imageEl) {
      var isData = String(c.image || '').indexOf('data:') === 0;
      imageEl.value = isData ? '' : (c.image || '');
      imageEl.setAttribute('placeholder', isData ? 'загруженный файл сохранён' : 'https://… или загрузите файл');
    }
    var out = function (key, text) { var el = document.getElementById('ct-' + key + '-out'); if (el) { el.textContent = text; } };
    out('strength', c.strength + '%');
    out('speed', (Number(c.speed) / 100).toFixed(1).replace(/\.0$/, '') + 'x');
    out('radius', c.radius + '%');
    out('scale', Number(c.scale) === 100 ? 'авто' : c.scale + '%');
    $$('[data-ct-mode]').forEach(function (btn) {
      var on = btn.getAttribute('data-ct-mode') === (c.mode === 'light' ? 'light' : 'dark');
      btn.classList.toggle('on', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  function readCustomControls() {
    var base = loadCustom();
    var val = function (id, fallback) { var el = document.getElementById(id); return el ? el.value : fallback; };
    var num = function (id, fallback) {
      var n = parseInt(val(id, ''), 10);
      return Number.isFinite(n) ? n : fallback;
    };
    var url = String(val('ct-image', base.image) || '').trim();
    var image = url || (String(base.image || '').indexOf('data:') === 0 ? base.image : '');
    return Object.assign({}, base, {
      mode: base.mode === 'light' ? 'light' : 'dark',
      bg: val('ct-bg', base.bg) || base.bg,
      panel: val('ct-panel', base.panel) || base.panel,
      accent: val('ct-accent', base.accent) || base.accent,
      effect: val('ct-effect', base.effect) || 'none',
      strength: num('ct-strength', base.strength),
      speed: num('ct-speed', base.speed),
      radius: num('ct-radius', base.radius),
      scale: num('ct-scale', base.scale),
      image: image,
      fit: BG_FIT[val('ct-image-fit', base.fit)] ? val('ct-image-fit', base.fit) : 'zoom'
    });
  }

  function applyCustomTheme(c, save) {
    c = Object.assign({}, CUSTOM_DEFAULTS, c || {});
    var root = document.documentElement;
    if (save) { themeFade(); }
    clearInline();
    root.setAttribute('data-theme', 'custom');
    root.setAttribute('data-mode', c.mode === 'light' ? 'light' : 'dark');
    var vars = buildCustomVars(c);
    Object.keys(vars).forEach(function (k) { root.style.setProperty(k, vars[k]); });
    var classes = [];
    if (c.effect && c.effect !== 'none' && FX_EFFECTS.indexOf(c.effect) !== -1) { classes.push('fx-' + c.effect); }
    if (c.image) { classes.push('has-bg-image'); }
    classes.forEach(function (cl) { root.classList.add(cl); });
    if (c.scale && Number(c.scale) !== 100) { root.style.fontSize = Number(c.scale) + '%'; }
    if (save) {
      store(CUSTOM_KEY, JSON.stringify(Object.assign({}, c, {
        _vars: vars, _classes: classes,
        _font: (c.scale && Number(c.scale) !== 100) ? Number(c.scale) + '%' : ''
      })));
      store(THEME_KEY, 'custom');
      store(PAL_KEY, null);
    }
    markTheme();
    syncCustomControls(c);
    syncThemeColor();
    syncBackgroundFx(
      c.effect && c.effect !== 'none' ? c.effect : 'none',
      (Number(c.strength) || 70) / 100,
      (Number(c.speed) || 100) / 100,
      c.mode === 'light'
    );
    // Масштаб и углы меняют геометрию шапки: пересчитываем подушку активного пункта.
    window.requestAnimationFrame(function () {
      syncNav(currentPage());
      moveInk(false);
    });
  }

  function applyCustomFromControls() {
    var c = readCustomControls();
    applyCustomTheme(c, true);
    var note = document.getElementById('ct-note');
    if (note) { note.textContent = 'Своя тема сохранена в этом браузере.'; }
    probeWallpaper(c);
  }

  function initCustomTheme() {
    if (!document.getElementById('custom-theme')) { return; }
    syncCustomControls(loadCustom());
  }

  document.addEventListener('input', function (event) {
    var id = event.target && event.target.id;
    if (['ct-bg', 'ct-panel', 'ct-accent', 'ct-strength', 'ct-speed', 'ct-radius', 'ct-scale'].indexOf(id) !== -1) {
      applyCustomFromControls();
    }
  });
  document.addEventListener('change', function (event) {
    var target = event.target;
    if (!target) { return; }
    if (['ct-bg', 'ct-panel', 'ct-accent', 'ct-effect', 'ct-image', 'ct-image-fit', 'ct-strength', 'ct-speed', 'ct-radius', 'ct-scale'].indexOf(target.id) !== -1) {
      applyCustomFromControls();
      return;
    }
    if (target.id !== 'ct-image-file') { return; }
    var file = target.files && target.files[0];
    if (!file) { return; }
    if (file.size > 40 * 1024 * 1024) {
      toast('Файл больше 40 МБ — слишком большой для обоев', 'error');
      target.value = '';
      return;
    }
    var note = document.getElementById('ct-note');
    if (note) { note.textContent = 'Готовим картинку…'; }
    compressWallpaper(file).then(function (data) {
      var c = readCustomControls();
      c.image = data;
      applyCustomTheme(c, true);
      if (note) { note.textContent = 'Картинка сжата и сохранена в браузере.'; }
    }).catch(function () {
      toast('Не удалось обработать картинку', 'error');
      if (note) { note.textContent = 'Не удалось обработать картинку.'; }
    });
    target.value = '';
  });
  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var modeBtn = target.closest('[data-ct-mode]');
    if (modeBtn) {
      switchCustomMode(modeBtn.getAttribute('data-ct-mode'));
      return;
    }
    if (target.closest('#ct-image-clear')) {
      var clear = readCustomControls();
      clear.image = '';
      applyCustomTheme(clear, true);
      return;
    }
    if (target.closest('#ct-reset')) {
      store(CUSTOM_KEY, null);
      applyPreset('dark');
      syncCustomControls(loadCustom());
      var note = document.getElementById('ct-note');
      if (note) { note.textContent = 'Своя тема сброшена.'; }
    }
  });

  function markTheme() {
    var current = load_(THEME_KEY) || 'system';
    $$('[data-theme-set]').forEach(function (button) {
      var on = button.getAttribute('data-theme-set') === current;
      button.classList.toggle('on', on);
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    var mode = load_(MODE_KEY) || 'dark';
    $$('[data-seed-mode]').forEach(function (button) {
      var on = current === 'seed' && button.getAttribute('data-seed-mode') === mode;
      button.classList.toggle('on', on);
    });
    var seed = $('#seed-color');
    if (seed && load_(SEED_KEY)) { seed.value = load_(SEED_KEY); }
  }

  /* Плавная смена темы: на время перехода все цвета анимируются одним и тем же таймингом,
   * иначе фон страницы плавно меняется, а панели и текст прыгают сразу, и экран «моргает». */
  var themeTimer = null;
  function themeFade() {
    var root = document.documentElement;
    root.classList.add('theme-anim');
    void root.offsetWidth;
    window.clearTimeout(themeTimer);
    themeTimer = window.setTimeout(function () { root.classList.remove('theme-anim'); }, 520);
  }

  function syncThemeColor() {
    var color = window.getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
    if (!color) { return; }
    $$('meta[name="theme-color"]').forEach(function (meta) { meta.setAttribute('content', color); });
  }

  function applyPreset(name) {
    if (name === 'custom') {
      var custom = readCustomControls();
      applyCustomTheme(custom, true);
      var note = document.getElementById('ct-note');
      if (note) { note.textContent = 'Своя тема применена и сохранена в этом браузере.'; }
      return;
    }
    themeFade();
    clearInline();
    var root = document.documentElement;
    if (name === 'system') { root.removeAttribute('data-theme'); store(THEME_KEY, null); }
    else { root.setAttribute('data-theme', name); store(THEME_KEY, name); }
    store(PAL_KEY, null);
    markTheme();
    syncThemeColor();
    syncBackgroundFx(PRESET_FX[name] || 'none', 0.85, 1, false);
  }

  function ensureMcu() {
    if (window.MCU) { return Promise.resolve(window.MCU); }
    if (!mcuLoading) {
      mcuLoading = new Promise(function (resolve, reject) {
        var script = document.createElement('script');
        script.src = '/static/mcu.js';
        script.onload = function () { resolve(window.MCU); };
        script.onerror = function () { mcuLoading = null; reject(new Error('mcu')); };
        document.head.appendChild(script);
      });
    }
    return mcuLoading;
  }

  /* Серый заданной светлоты (тон по шкале L*, как в Material): для чёрного, белого и серых сидов. */
  function gray(tone) {
    var y = tone > 8 ? Math.pow((tone + 16) / 116, 3) : tone / 903.3;
    var v = y <= 0.0031308 ? 12.92 * y : 1.055 * Math.pow(y, 1 / 2.4) - 0.055;
    var n = Math.max(0, Math.min(255, Math.round(v * 255))).toString(16);
    return '#' + (n.length === 1 ? '0' + n : n).repeat(3);
  }

  /* У чёрного и белого в HCT нет своего оттенка: библиотека берёт случайный (красноватый у чёрного,
   * голубоватый у белого) и красит им все поверхности. Для таких сидов палитра строится из чистых серых. */
  function achromatic(hex) {
    var r = parseInt(hex.slice(1, 3), 16);
    var g = parseInt(hex.slice(3, 5), 16);
    var b = parseInt(hex.slice(5, 7), 16);
    return Math.max(r, g, b) - Math.min(r, g, b) <= 14;
  }

  function paletteFor(MCU, hex, mode) {
    var dark = mode !== 'light';
    var mono = achromatic(hex);
    var pal = MCU.themeFromSourceColor(MCU.argbFromHex(hex)).palettes;
    var pick = function (palette, tone) {
      return mono ? gray(tone) : MCU.hexFromArgb(palette.tone(tone));
    };
    var P = pal.primary;
    var N = pal.neutral;
    var V = pal.neutralVariant;
    var c;
    if (dark) {
      c = {
        bg: pick(N, 6), panel: pick(N, 10), raise: pick(N, 17), hover: pick(N, 12), tag: pick(N, 12),
        line: pick(V, 30), text: pick(N, 92), muted: pick(V, 75),
        accent: mono ? gray(90) : pick(P, 80), on: mono ? gray(10) : pick(P, 20)
      };
    } else {
      c = {
        bg: pick(N, 98), panel: pick(N, 100), raise: pick(N, 94), hover: pick(N, 96), tag: pick(N, 94),
        line: pick(V, 85), text: pick(N, 10), muted: pick(V, 40),
        accent: mono ? gray(20) : pick(P, 40), on: mono ? gray(100) : pick(P, 100)
      };
    }
    return {
      '--bg': c.bg,
      '--panel': c.panel,
      '--raise': c.raise,
      '--line': c.line,
      '--text': c.text,
      '--muted': c.muted,
      '--accent': c.accent,
      '--on': c.on,
      '--hover': c.hover,
      '--glass': 'color-mix(in srgb, ' + c.bg + ' 82%, transparent)',
      '--tag': c.tag,
      '--ok': dark ? '#4ade80' : '#16a34a',
      '--warn': dark ? '#fbbf24' : '#b45309',
      '--err': dark ? '#fb7185' : '#dc2626',
      '--primary': c.accent,
      '--surface': c.panel,
      '--background': c.bg,
      '--bg-2': dark ? pick(N, 8) : pick(N, 96),
      '--orange': dark ? '#ffa063' : '#b04a0e',
      '--scrim': dark ? 'rgba(0,0,0,.64)' : 'rgba(15,23,42,.42)',
      '--sheen': dark ? 'rgba(255,255,255,.06)' : 'rgba(255,255,255,.55)',
      '--glow-1': dark ? '12%' : '14%',
      '--glow-2': '6%',
      '--glow-3': '8%',
      '--grad': 'linear-gradient(180deg,rgba(255,255,255,' + (dark ? '.12' : '.20') + '),rgba(255,255,255,0) 60%)',
      '--shadow-sm': dark ? '0 1px 2px rgba(0,0,0,.3)' : '0 1px 2px rgba(31,45,74,.10)',
      '--shadow-md': dark ? '0 14px 34px -16px rgba(0,0,0,.75)' : '0 14px 34px -16px rgba(31,45,74,.20)',
      '--shadow-lg': dark ? '0 28px 70px -24px rgba(0,0,0,.88)' : '0 28px 70px -24px rgba(31,45,74,.30)'
    };
  }

  function applySeed(hex, mode) {
    return ensureMcu().then(function (MCU) {
      var vars = paletteFor(MCU, hex, mode);
      var root = document.documentElement;
      themeFade();
      root.setAttribute('data-theme', 'seed');
      Object.keys(vars).forEach(function (name) { root.style.setProperty(name, vars[name]); });
      root.style.setProperty('color-scheme', mode === 'light' ? 'light' : 'dark');
      store(THEME_KEY, 'seed');
      store(SEED_KEY, hex);
      store(MODE_KEY, mode);
      store(PAL_KEY, JSON.stringify(Object.assign({ 'color-scheme': mode === 'light' ? 'light' : 'dark' }, vars)));
      markTheme();
      syncThemeColor();
      syncBackgroundFx('none');
    }).catch(function () { toast('Не удалось построить палитру', 'error'); });
  }

  var seedTimer = null;
  document.addEventListener('click', function (event) {
    var node = event.target.closest && event.target.closest('[data-theme-set], [data-seed-mode]');
    if (!node) { return; }
    if (node.hasAttribute('data-theme-set')) { applyPreset(node.getAttribute('data-theme-set')); return; }
    var seed = $('#seed-color');
    applySeed(seed ? seed.value : (load_(SEED_KEY) || '#3390ec'), node.getAttribute('data-seed-mode'));
  });
  document.addEventListener('input', function (event) {
    if (!event.target || event.target.id !== 'seed-color') { return; }
    window.clearTimeout(seedTimer);
    var value = event.target.value;
    seedTimer = window.setTimeout(function () { applySeed(value, load_(MODE_KEY) || 'dark'); }, 90);
  });

  /* ---------- добавление аккаунта: выбор способа и импорт Telethon ---------- */
  var IMPORT_ENDPOINT = '/api/accounts/import/telethon/';
  var TDATA_ENDPOINT = '/api/accounts/import/tdata';
  var PREVIEW_ENDPOINT = '/api/import/tdata';
  var tdataTimer = null;

  function openTemplateModal(id) {
    var tpl = $('#' + id);
    if (!tpl) { return null; }
    closeModal();
    var back = document.createElement('div');
    back.className = 'modal-back';
    back.setAttribute('data-modal-close', '');
    var box = document.createElement('div');
    box.className = 'modal imp';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML = tpl.innerHTML;
    document.body.appendChild(back);
    document.body.appendChild(box);
    return box;
  }

  function impError(form, text) {
    var node = $('.imp-err', form);
    if (!node) { return; }
    node.textContent = text || '';
    node.hidden = !text;
  }

  function impSwitch(box, kind) {
    $$('[data-imp-tab]', box).forEach(function (tab) {
      var on = tab.getAttribute('data-imp-tab') === kind;
      tab.classList.toggle('on', on);
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('form[data-imp]', box).forEach(function (form) {
      form.hidden = form.getAttribute('data-imp') !== kind;
    });
  }

  function impRequest(form) {
    var kind = form.getAttribute('data-imp');
    var apiId = form.elements.api_id.value.trim();
    var apiHash = form.elements.api_hash.value.trim();
    var headers = Object.assign({ 'X-CSRF-Token': csrfToken() }, FETCH_HEADERS);
    var options = { method: 'POST', credentials: 'same-origin', headers: headers };
    if (kind === 'string') {
      var payload = { session: form.elements.session.value };
      if (apiId) { payload.api_id = apiId; }
      if (apiHash) { payload.api_hash = apiHash; }
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(payload);
      return { url: IMPORT_ENDPOINT + 'string', options: options };
    }
    var file = form.elements.file.files[0];
    if (!file) { return null; }
    var data = new FormData();
    data.append('file', file);
    if (apiId) { data.append('api_id', apiId); }
    if (apiHash) { data.append('api_hash', apiHash); }
    options.body = data;
    return { url: IMPORT_ENDPOINT + 'file', options: options };
  }

  function impSubmit(form) {
    impError(form, '');
    var request = impRequest(form);
    if (!request) { impError(form, 'Выберите файл сессии.'); return; }
    var button = $('button[type=submit]', form);
    if (button) { button.disabled = true; }
    pollEpoch += 1;
    fetch(request.url, request.options)
      .then(function (response) {
        return response.json().catch(function () {
          return { success: false, message: 'Ответ панели не распознан.' };
        });
      })
      .then(function (data) {
        if (data && data.success) {
          var warning = data.warnings && data.warnings[0];
          closeModal();
          toast(warning ? 'Аккаунт добавлен. ' + warning.message : 'Аккаунт успешно добавлен', warning ? '' : 'ok');
          pollSig = '';
          load(location.href, null, 'fade', false);
          return;
        }
        impError(form, (data && data.message) || 'Не удалось импортировать сессию.');
      })
      .catch(function () { impError(form, 'Нет связи с панелью.'); })
      .then(function () { if (button) { button.disabled = false; } });
  }

  function tdataStatus(form, text) {
    var node = $('.imp-status', form);
    if (!node) { return; }
    node.textContent = text || '';
    node.hidden = !text;
  }

  function tdataSubmit(form) {
    impError(form, '');
    tdataStatus(form, '');
    var file = form.elements.file.files[0];
    if (!file) { impError(form, 'Выберите архив .zip или .tar.gz.'); return; }
    var data = new FormData();
    data.append('file', file);
    ['local_passcode', 'dry_run', 'engine'].forEach(function (name) {
      var node = form.elements[name];
      if (node && (node.type === 'checkbox' ? node.checked : String(node.value || '').trim())) {
        data.append(name, node.type === 'checkbox' ? '1' : node.value.trim());
      }
    });
    var button = $('button[type=submit]', form);
    if (button) { button.disabled = true; }
    tdataStatus(form, 'Анализируем архив...');
    fetch(PREVIEW_ENDPOINT + '/analyze', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'X-CSRF-Token': csrfToken() }, body: data
    })
      .then(function (response) {
        return response.json().catch(function () {
          return { success: false, message: 'Ответ панели не распознан.' };
        });
      })
      .then(function (result) {
        if (!form.isConnected) { return; }
        if (!result || !result.success) {
          tdataStatus(form, '');
          impError(form, (result && result.message) || 'Не удалось разобрать архив.');
          if (button) { button.disabled = false; }
          return;
        }
        if (result.dry_run) {
          tdataStatus(form, 'Архив читается. Найдено аккаунтов: ' + result.total +
            ' · парсер ' + (result.parser_version || '—') + '. Ничего не импортировано.');
          if (button) { button.disabled = false; }
          return;
        }
        showTdataSelection(form, result);
      })
      .catch(function () {
        tdataStatus(form, '');
        impError(form, 'Нет связи с панелью.');
        if (button) { button.disabled = false; }
      });
  }

  function showTdataSelection(form, result) {
    var box = form.parentNode;
    var panel = box ? box.querySelector('.tdata-select') : null;
    if (!panel) { return; }
    form.hidden = true;
    var accounts = result.accounts || [];
    var rows = accounts.map(function (item) {
      var checked = item.duplicate ? '' : ' checked';
      return '<tr>' +
        '<td><input type="checkbox" data-tdata-pick value="' + item.index + '"' + checked + '></td>' +
        '<td>' + (item.active ? '<span class="badge ok">Активный</span>' : '') + '</td>' +
        '<td>' + (item.user_id || '—') + '</td>' +
        '<td>' + (item.dc_id || '—') + '</td>' +
        '<td>' + (item.slot || '—') + '</td>' +
        '<td>' + (item.duplicate ? 'Уже в панели' : 'Новый') + '</td>' +
        '</tr>';
    }).join('');
    panel.innerHTML =
      '<h3>Найдено аккаунтов: ' + accounts.length + '</h3>' +
      '<p class="muted small">Парсер ' + (result.parser_version || '—') + '. Дубликаты сняты по умолчанию.</p>' +
      '<div class="table-box"><table class="log"><thead><tr><th></th><th></th><th>Telegram ID</th><th>DC</th><th>Слот</th><th>Статус</th></tr></thead><tbody>' +
      rows + '</tbody></table></div>' +
      '<p class="error imp-err" role="alert" hidden></p>' +
      '<p class="muted small imp-status" role="status" hidden></p>' +
      '<div class="actions">' +
      '<button type="button" class="secondary" data-tdata-all>Выбрать все</button>' +
      '<button type="button" class="secondary" data-tdata-none>Снять все</button>' +
      '<button type="button" data-tdata-import>Импортировать выбранные</button>' +
      '<button type="button" class="link" data-tdata-back>Назад</button>' +
      '</div>';
    panel.hidden = false;
    var apiId = form.elements.api_id ? form.elements.api_id.value.trim() : '';
    var apiHash = form.elements.api_hash ? form.elements.api_hash.value.trim() : '';
    var picks = function () {
      return $$('[data-tdata-pick]:checked', panel).map(function (node) { return Number(node.value); });
    };
    var update = function () {
      var button = $('[data-tdata-import]', panel);
      var count = picks().length;
      if (button) {
        button.textContent = 'Импортировать выбранные (' + count + ')';
        button.disabled = count === 0;
      }
    };
    $$('[data-tdata-pick]', panel).forEach(function (node) { node.addEventListener('change', update); });
    var all = $('[data-tdata-all]', panel);
    if (all) { all.addEventListener('click', function () {
      $$('[data-tdata-pick]', panel).forEach(function (node) { node.checked = true; }); update();
    }); }
    var none = $('[data-tdata-none]', panel);
    if (none) { none.addEventListener('click', function () {
      $$('[data-tdata-pick]', panel).forEach(function (node) { node.checked = false; }); update();
    }); }
    var back = $('[data-tdata-back]', panel);
    if (back) { back.addEventListener('click', function () {
      panel.hidden = true; form.hidden = false;
      var button = $('button[type=submit]', form); if (button) { button.disabled = false; }
    }); }
    var commit = $('[data-tdata-import]', panel);
    if (commit) { commit.addEventListener('click', function () {
      var indexes = picks();
      if (!indexes.length) { return; }
      commit.disabled = true;
      var payload = { preview_id: result.preview_id, indexes: indexes };
      if (apiId) { payload.api_id = apiId; }
      if (apiHash) { payload.api_hash = apiHash; }
      fetch(PREVIEW_ENDPOINT + '/commit', {
        method: 'POST', credentials: 'same-origin',
        headers: Object.assign({ 'X-CSRF-Token': csrfToken(), 'Content-Type': 'application/json' }, FETCH_HEADERS),
        body: JSON.stringify(payload)
      })
        .then(function (response) { return response.json().catch(function () { return null; }); })
        .then(function (data) {
          if (!data || !data.success) {
            var err = $('.imp-err', panel);
            if (err) { err.textContent = (data && data.message) || 'Не удалось запустить импорт.'; err.hidden = false; }
            commit.disabled = false;
            return;
          }
          pollPreviewJob(panel, data.job_id);
        })
        .catch(function () { commit.disabled = false; });
    }); }
    update();
  }

  function pollPreviewJob(panel, jobId) {
    var status = $('.imp-status', panel);
    fetch(TDATA_ENDPOINT + '/status/' + encodeURIComponent(jobId), {
      credentials: 'same-origin', headers: FETCH_HEADERS
    })
      .then(function (response) { return response.json().catch(function () { return null; }); })
      .then(function (data) {
        if (!panel.isConnected) { return; }
        if (!data) { window.setTimeout(function () { pollPreviewJob(panel, jobId); }, 2000); return; }
        if (data.status === 'completed') {
          if (status) { status.textContent = data.message || 'Готово.'; status.hidden = false; }
          closeModal(); toast('Импорт завершён', 'ok');
          pollSig = ''; load(location.href, null, 'fade', false);
          return;
        }
        if (data.status === 'failed') {
          if (status) { status.textContent = 'Ошибка: ' + (data.message || data.error_code || 'импорт не удался'); status.hidden = false; }
          return;
        }
        if (status) { status.textContent = data.message || 'Обрабатываем архив...'; status.hidden = false; }
        window.setTimeout(function () { pollPreviewJob(panel, jobId); }, 1500);
      })
      .catch(function () { window.setTimeout(function () { pollPreviewJob(panel, jobId); }, 2500); });
  }

  function pollTdata(form, jobId) {
    fetch(TDATA_ENDPOINT + '/status/' + encodeURIComponent(jobId), {
      credentials: 'same-origin', headers: FETCH_HEADERS
    })
      .then(function (response) {
        return response.json().catch(function () { return null; });
      })
      .then(function (data) {
        if (!form.isConnected) { return; }
        if (!data) { throw new Error('bad answer'); }
        if (data.status === 'completed' && data.success) {
          var added = (data.accounts && data.accounts.length) || 1;
          var failed = (data.errors && data.errors.length) || 0;
          var warning = data.warnings && data.warnings[0];
          var text = added > 1 ? 'Добавлено аккаунтов: ' + added : 'Аккаунт успешно добавлен';
          if (failed) { text += '. Не импортировано: ' + failed; }
          if (warning) { text += '. ' + warning.message; }
          closeModal();
          toast(text, warning || failed ? '' : 'ok');
          pollSig = '';
          load(location.href, null, 'fade', false);
          return;
        }
        if (data.status === 'failed') {
          tdataStatus(form, '');
          if (data.error_code === 'WRONG_LOCAL_PASSCODE' || data.error_code === 'ENCRYPTED_TDATA') {
            form.elements.local_passcode.value = '';
          }
          impError(form, data.message || 'Не удалось импортировать TData.');
          var button = $('button[type=submit]', form);
          if (button) { button.disabled = false; }
          return;
        }
        tdataStatus(form, data.message || 'Обрабатываем архив...');
        tdataTimer = window.setTimeout(function () { pollTdata(form, jobId); }, 1500);
      })
      .catch(function () {
        if (!form.isConnected) { return; }
        tdataStatus(form, '');
        impError(form, 'Нет связи с панелью.');
        var button = $('button[type=submit]', form);
        if (button) { button.disabled = false; }
      });
  }

  function tdataFileName(input) {
    var form = input.closest('form');
    var node = form && $('.tdata-file', form);
    if (!node) { return; }
    var file = input.files && input.files[0];
    node.textContent = file ? 'Выбран файл: ' + file.name : '';
    node.hidden = !file;
  }

  /* перехват в фазе захвата: без JS кнопка остаётся обычной ссылкой на ввод номера */
  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var add = target.closest('[data-add-account]');
    if (add && !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button)) {
      if (openTemplateModal('add-choice-tpl')) { event.preventDefault(); }
      return;
    }
    if (target.closest('[data-open-add-choice]')) {
      openTemplateModal('add-choice-tpl');
      return;
    }
    if (target.closest('[data-open-import]')) {
      var box = openTemplateModal('import-tpl');
      var area = box && $('textarea', box);
      if (area) { area.focus(); }
      return;
    }
    if (target.closest('[data-open-tdata]')) {
      var tbox = openTemplateModal('tdata-tpl');
      var input = tbox && $('input[type=file]', tbox);
      if (input) { input.focus(); }
      refreshConvertedExportAvailability();
      return;
    }
    var tab = target.closest('[data-imp-tab]');
    if (tab) { impSwitch(tab.closest('.modal'), tab.getAttribute('data-imp-tab')); }
  }, true);

  document.addEventListener('change', function (event) {
    var input = event.target;
    if (input && input.matches && input.matches('form[data-tdata] input[type=file]')) {
      tdataFileName(input);
    }
  });

  document.addEventListener('dragover', function (event) {
    var zone = event.target.closest && event.target.closest('[data-tdata-drop]');
    if (!zone) { return; }
    event.preventDefault();
    zone.classList.add('drop');
  });

  document.addEventListener('dragleave', function (event) {
    var zone = event.target.closest && event.target.closest('[data-tdata-drop]');
    if (zone) { zone.classList.remove('drop'); }
  });

  document.addEventListener('drop', function (event) {
    var zone = event.target.closest && event.target.closest('[data-tdata-drop]');
    if (!zone) { return; }
    event.preventDefault();
    zone.classList.remove('drop');
    var input = $('input[type=file]', zone);
    if (!input || !event.dataTransfer || !event.dataTransfer.files.length) { return; }
    try {
      input.files = event.dataTransfer.files;
      tdataFileName(input);
    } catch (error) {
      impError(input.closest('form'), 'Перетащите один архив .zip или .tar.gz.');
    }
  });

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || !form.getAttribute) { return; }
    if (form.hasAttribute('data-imp')) {
      event.preventDefault();
      impSubmit(form);
      return;
    }
    if (form.hasAttribute('data-tdata')) {
      event.preventDefault();
      tdataSubmit(form);
    }
  }, true);

  /* ---------- уведомления в Telegram ---------- */
  function refreshAlerts() {
    var panel = $('#alerts-panel');
    if (!panel) { return; }
    var url = panel.getAttribute('data-status-url');
    if (!url) { return; }
    fetch(url, { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.json().catch(function () { return null; }); })
      .then(function (data) {
        if (!data || !data.ok) { return; }
        var state = $('#alerts-state');
        if (state) {
          var wasBound = state.getAttribute('data-bound') === '1';
          var bound = !!data.bound;
          state.textContent = bound ? 'привязан' : (data.configured ? 'ожидает привязки' : 'не настроен');
          state.className = bound ? 'ok' : (data.configured ? 'warn' : 'muted');
          state.setAttribute('data-bound', bound ? '1' : '0');
          if (bound && !wasBound) { location.reload(); return; }
        }
        var running = $('#alerts-running');
        if (running) { running.textContent = data.running ? ' · на связи' : ''; }
        var error = $('#alerts-error');
        if (error) { error.textContent = data.last_error ? ' · ' + data.last_error : ''; }
        var enabled = $('#alerts-enabled');
        if (enabled) { enabled.checked = !!data.enabled; }
        var code = $('#alerts-code');
        var value = $('#alerts-code-value');
        var command = $('#alerts-code-command');
        var seconds = $('#alerts-code-seconds');
        if (code && value && command) {
          if (data.bind_code) {
            value.textContent = data.bind_code;
            command.textContent = '/start ' + data.bind_code;
            if (seconds) { seconds.textContent = data.bind_seconds; }
            code.hidden = false;
          } else {
            code.hidden = true;
          }
        }
      })
      .catch(function () {});
  }


  /* ---------- диагностика, экспорт, профили ---------- */
  var diagBound = false;
  var exportBound = false;
  var profilesBound = false;
  var packageBound = false;
  var downloadsBound = false;

  function esc(text) {
    return String(text == null ? '' : text).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function diagShow(name) {
    $$('[data-diag-tab]').forEach(function (button) {
      var on = button.getAttribute('data-diag-tab') === name;
      button.classList.toggle('on', on);
      button.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('[data-diag-panel]').forEach(function (panel) {
      panel.hidden = panel.getAttribute('data-diag-panel') !== name;
    });
    if (name === 'metrics') { loadDiagnosticsMetrics('24h'); }
  }

  function applyProblemFilters() {
    var sevNode = $('[data-problem-severity]');
    var activeNode = $('[data-problem-active]');
    var queryNode = $('[data-problem-search]');
    var sev = sevNode ? sevNode.value : '';
    var active = activeNode ? activeNode.checked : false;
    var query = queryNode ? queryNode.value.toLowerCase() : '';
    $$('tr[data-problem]').forEach(function (row) {
      var show = (!sev || row.getAttribute('data-severity') === sev)
        && (!active || row.getAttribute('data-muted') === '0')
        && (!query || (row.getAttribute('data-text') || '').indexOf(query) >= 0);
      row.hidden = !show;
    });
  }

  function problemRow(item) {
    var tr = document.createElement('tr');
    tr.setAttribute('data-problem', item.uid);
    tr.setAttribute('data-severity', item.severity);
    tr.setAttribute('data-muted', item.muted ? '1' : '0');
    tr.setAttribute('data-text', [item.title, item.key, item.subject_label, item.detail].join(' ').toLowerCase());
    if (item.muted) { tr.classList.add('muted-row'); }
    var cells = [];
    var severity = document.createElement('td');
    severity.innerHTML = '<span class="lvl ' + (item.severity === 'critical' ? 'error' : 'warn') + '">' + esc(item.severity) + '</span>';
    cells.push(severity);
    var title = document.createElement('td');
    title.innerHTML = esc(item.title) + '<div class="muted small">' + esc(item.key) + '</div>';
    cells.push(title);
    var subject = document.createElement('td');
    subject.textContent = item.subject_label || '';
    cells.push(subject);
    var detail = document.createElement('td');
    detail.className = 'muted small';
    detail.textContent = item.detail || '';
    cells.push(detail);
    var actions = document.createElement('td');
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'mini secondary';
    if (item.muted) {
      button.setAttribute('data-unmute', item.uid);
      button.textContent = 'Вернуть';
    } else {
      button.setAttribute('data-mute', item.uid);
      button.textContent = 'Скрыть';
    }
    actions.appendChild(button);
    cells.push(actions);
    cells.forEach(function (cell) { tr.appendChild(cell); });
    return tr;
  }

  function refreshDiagnosticsProblems() {
    if (document.body.getAttribute('data-page') !== 'diagnostics') { return; }
    fetch('/api/diagnostics/problems', { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data || !data.success) { return; }
        var body = $('#diag-problems-body');
        if (body) {
          body.innerHTML = '';
          (data.problems || []).forEach(function (item) { body.appendChild(problemRow(item)); });
          applyProblemFilters();
        }
      })
      .catch(function () {});
    fetch('/api/diagnostics/summary', { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data || !data.success || !data.problems) { return; }
        var tile = $('[data-diag-panel="overview"] .state-tile');
        if (tile) {
          var value = $('.v', tile);
          var small = $('.small', tile);
          if (value) { value.textContent = data.problems.label; }
          if (small) { small.textContent = problemsLine(data.problems); }
          tile.classList.remove('ok', 'warning', 'critical');
          tile.classList.add(data.problems.severity === 'ok' ? 'ok' : data.problems.severity);
        }
      })
      .catch(function () {});
  }

  function problemsLine(data) {
    if (!data || !(data.total || data.critical || data.warning)) { return 'нажмите, чтобы открыть диагностику'; }
    var head = data.critical ? ('критических: ' + data.critical) : ('предупреждений: ' + (data.warning || 0));
    return head + ' · разобрать →';
  }

  function updateProblemTiles(data) {
    $$('[data-live="problems"]').forEach(function (tile) {
      var value = $('.v', tile);
      var small = $('.small', tile);
      if (value) { value.textContent = data.label || ''; }
      if (small) { small.textContent = problemsLine(data); }
      tile.classList.remove('ok', 'warning', 'critical');
      tile.classList.add(data.severity === 'ok' ? 'ok' : (data.severity || ''));
    });
  }

  function loadDiagnosticsMetrics(period) {
    fetch('/api/diagnostics/metrics?period=' + encodeURIComponent(period), {
      credentials: 'same-origin', headers: FETCH_HEADERS
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        var box = $('#diag-metrics-box');
        if (!box || !data || !data.success) { return; }
        var rows = [];
        var metrics = data.metrics || {};
        Object.keys(metrics).forEach(function (key) {
          (metrics[key] || []).forEach(function (row) {
            rows.push('<tr><td>' + esc(key) + '</td><td class="muted small">' + esc(JSON.stringify(row.labels || {})) + '</td><td>' + esc(row.value) + '</td></tr>');
          });
        });
        box.innerHTML = '<table class="log"><thead><tr><th>Метрика</th><th>Ярлыки</th><th>Значение</th></tr></thead><tbody>'
          + (rows.join('') || '<tr><td class="muted" colspan="3">Нет данных за период.</td></tr>')
          + '</tbody></table>';
      })
      .catch(function () {});
  }

  function postCsrf(url, body) {
    var options = { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrfToken() } };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    return fetch(url, options).then(function (response) { return response.json(); });
  }

  function initDiagnostics() {
    if (diagBound) { return; }
    diagBound = true;
    document.addEventListener('click', function (event) {
      var tab = event.target.closest('[data-diag-tab]');
      if (tab) { diagShow(tab.getAttribute('data-diag-tab')); return; }
      var mute = event.target.closest('[data-mute]');
      if (mute) {
        var uid = mute.getAttribute('data-mute');
        postCsrf('/api/diagnostics/problems/' + encodeURIComponent(uid) + '/mute', {}).then(function () { refreshDiagnosticsProblems(); });
        return;
      }
      var unmute = event.target.closest('[data-unmute]');
      if (unmute) {
        var id = unmute.getAttribute('data-unmute');
        fetch('/api/diagnostics/problems/' + encodeURIComponent(id) + '/mute', {
          method: 'DELETE', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrfToken() }
        }).then(function () { refreshDiagnosticsProblems(); });
        return;
      }
      var period = event.target.closest('[data-metric-period]');
      if (period) {
        $$('[data-metric-period]').forEach(function (button) { button.classList.toggle('on', button === period); });
        loadDiagnosticsMetrics(period.getAttribute('data-metric-period'));
        return;
      }
      if (event.target.closest('#maintenance-run')) {
        var status = $('#maintenance-result');
        if (status) { status.textContent = 'Обслуживаем...'; }
        postCsrf('/api/maintenance/run', {}).then(function (data) {
          if (status) {
            status.textContent = data && data.ok
              ? 'Готово: ' + ((data.actions || []).join(', ') || 'нечего делать')
              : 'Ошибка: ' + ((data && data.error) || 'обслуживание не удалось');
          }
        }).catch(function () { if (status) { status.textContent = 'Нет связи с панелью.'; } });
      }
    });
    document.addEventListener('input', function (event) {
      if (event.target.matches('[data-problem-severity],[data-problem-active],[data-problem-search]')) {
        applyProblemFilters();
      }
    });
    document.addEventListener('change', function (event) {
      if (event.target.matches('[data-problem-severity],[data-problem-active],[data-problem-search]')) {
        applyProblemFilters();
      }
    });
  }

  function exportIds() {
    return $$('input.pick[name="account_ids"]:checked').map(function (node) { return Number(node.value); });
  }

  function refreshConvertedExportAvailability() {
    var convertedCard = $('[data-export-format="converted"]');
    var desktopCard = $('[data-export-format="opentele2"]');
    var importOption = document.querySelector('[data-opentele2-engine]');
    if (!convertedCard && !desktopCard && !importOption) { return; }
    fetch('/api/converters/catalog', { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { if (!response.ok) throw new Error('not available'); return response.json(); })
      .then(function (data) {
        var rows = (data && data.converters) || [];
        applyImportEngine(rows);
        markExportEngine(desktopCard, rowById(rows, 'opentele2'), 'OpenTele2',
          'Настоящий tdata Telegram Desktop через OpenTele2');
        markExportEngine(convertedCard, rowById(rows, 'tgconvertor'), 'TGConvertor',
          'Pyrogram, Kurigram или GramJS через TGConvertor');
      }).catch(function () {
        markExportEngine(desktopCard, null, 'OpenTele2', 'Настоящий tdata Telegram Desktop через OpenTele2');
        markExportEngine(convertedCard, null, 'TGConvertor', 'Pyrogram, Kurigram или GramJS через TGConvertor');
      });
  }

  function rowById(rows, id) {
    for (var index = 0; index < (rows || []).length; index += 1) {
      if (rows[index] && rows[index].id === id) { return rows[index]; }
    }
    return null;
  }

  function markExportEngine(card, row, label, copyText) {
    if (!card) { return; }
    if (!card.getAttribute('data-copy')) { card.setAttribute('data-copy', copyText); }
    var base = card.getAttribute('data-copy') || copyText;
    var copy = card.querySelector('small');
    var ready = Boolean(row && row.can_select);
    card.disabled = !ready;
    card.title = ready ? label + ' готов к экспорту' : label + ' не установлен — поставьте его в разделе «Конвертеры»';
    if (copy) {
      copy.textContent = ready && row.installed_version ? base + ' · ' + row.installed_version : base;
    }
    if (card.disabled && card.classList.contains('is-active')) {
      var first = $('[data-export-format="telethon"]');
      if (first) { first.click(); }
    }
  }

  function applyImportEngine(rows) {
    var option = document.querySelector('[data-opentele2-engine]');
    if (!option) { return; }
    var installed = (rows || []).some(function (row) {
      return row.id === 'opentele2' && row.can_select;
    });
    option.disabled = !installed;
    option.textContent = installed
      ? 'OpenTele2 (если установлен)'
      : 'OpenTele2 не установлен';
  }

  function initExport() {
    refreshConvertedExportAvailability();
    if (exportBound) { return; }
    exportBound = true;
    document.addEventListener('click', function (event) {
      var formatCard = event.target.closest('[data-export-format]');
      if (formatCard) {
        if (formatCard.disabled) { return; }
        var formatValue = formatCard.getAttribute('data-export-format');
        var endpoint = formatValue === 'opentele2' ? 'tdata' : formatValue;
        var formatSelect = $('#export-format');
        var engineInput = $('#export-engine');
        var hint = $('#export-engine-hint');
        if (engineInput) { engineInput.value = formatValue === 'opentele2' ? 'opentele2' : 'native'; }
        if (hint) {
          hint.textContent = formatValue === 'opentele2'
            ? 'OpenTele2 собирает настоящий tdata Telegram Desktop.'
            : 'Встроенный движок Holder — резервная копия, не для прямой подмены Telegram Desktop.';
        }
        if (formatSelect && (endpoint === 'telethon' || endpoint === 'tdata' || endpoint === 'converted')) {
          formatSelect.value = endpoint;
          formatSelect.dispatchEvent(new Event('change', { bubbles: true }));
          $$('[data-export-format]').forEach(function (card) {
            var active = card === formatCard;
            card.classList.toggle('is-active', active);
            card.setAttribute('aria-pressed', active ? 'true' : 'false');
          });
        }
        return;
      }
      var open = event.target.closest('#export-open');
      if (open) {
        var selectedCount = exportIds().length;
        if (!selectedCount) { return; }
        var modal = $('#export-modal');
        var back = $('#export-back');
        var count = $('#export-selected-count');
        var progress = $('#export-progress');
        var error = $('#export-err');
        var progressTrack = $('#export-progress .export-progress-track');
        var submitButton = $('#export-form [type="submit"]');
        var progressTitle = $('#export-progress-title');
        var statusNode = $('#export-status');
        if (count) { count.textContent = String(selectedCount); }
        if (progress) { progress.hidden = true; }
        if (error) { error.hidden = true; }
        if (progressTrack) { progressTrack.classList.remove('is-complete'); }
        if (submitButton) { submitButton.disabled = false; submitButton.classList.remove('is-busy'); }
        if (progressTitle) { progressTitle.textContent = 'Подготовка архива'; }
        if (statusNode) { statusNode.textContent = 'Экспорт запускается…'; }
        if (modal) { modal.hidden = false; }
        if (back) { back.hidden = false; }
        return;
      }
      if (event.target.closest('#export-close, [data-export-cancel]') || event.target.id === 'export-back') {
        var box = $('#export-modal');
        var backdrop = $('#export-back');
        if (box) { box.hidden = true; }
        if (backdrop) { backdrop.hidden = true; }
      }
    });
    document.addEventListener('change', function (event) {
      if (event.target && event.target.id === 'export-format') {
        var mode = $('[data-tdata-mode]');
        var converted = $('[data-converted-format]');
        if (mode) { mode.hidden = event.target.value !== 'tdata'; }
        if (converted) { converted.hidden = event.target.value !== 'converted'; }
      }
    });
    document.addEventListener('submit', function (event) {
      var form = event.target;
      if (!form || form.id !== 'export-form') { return; }
      event.preventDefault();
      var accounts = exportIds();
      if (!accounts.length) { return; }
      var format = form.elements.format.value;
      var password = form.elements.password.value;
      var payload = { account_ids: accounts };
      if (password) {
        if (format === 'tdata') { payload.passcode = password; } else { payload.password = password; }
      }
      if (format === 'tdata') {
      payload.mode = form.elements.mode.value;
      if (form.elements.engine) { payload.engine = form.elements.engine.value; }
    }
      if (format === 'converted') { payload.target_format = form.elements.target_format.value; }
      var error = $('#export-err');
      var status = $('#export-status');
      var progress = $('#export-progress');
      var progressTitle = $('#export-progress-title');
      var submit = form.querySelector('[type="submit"]');
      if (error) { error.hidden = true; }
      if (progress) { progress.hidden = false; }
      if (progressTitle) { progressTitle.textContent = 'Запускаем экспорт'; }
      if (status) { status.textContent = 'Создаём задачу и проверяем выбранные аккаунты…'; }
      if (submit) { submit.disabled = true; submit.classList.add('is-busy'); }
      var exportUrl = format === 'converted' ? '/api/accounts/export/converted' : '/api/accounts/export/' + format;
      postCsrf(exportUrl, payload).then(function (data) {
        if (!data || !data.success) {
          if (error) { error.textContent = (data && data.message) || 'Не удалось запустить экспорт'; error.hidden = false; }
          if (progress) { progress.hidden = true; }
          if (submit) { submit.disabled = false; submit.classList.remove('is-busy'); }
          return;
        }
        if (progressTitle) { progressTitle.textContent = 'Формируем архив'; }
        if (status) { status.textContent = 'Экспорт выполняется в фоновом режиме…'; }
        pollExport(data.job_id);
      }).catch(function () {
        if (error) { error.textContent = 'Нет связи с панелью.'; error.hidden = false; }
        if (progress) { progress.hidden = true; }
        if (submit) { submit.disabled = false; submit.classList.remove('is-busy'); }
      });
    });
  }

  function pollExport(jobId) {
    fetch('/api/export/jobs/' + encodeURIComponent(jobId), { credentials: 'same-origin', headers: FETCH_HEADERS })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        var status = $('#export-status');
        if (!status) { return; }
        if (!data || !data.success) { status.textContent = 'Ошибка: ' + ((data && data.message) || ''); return; }
        var progressTitle = $('#export-progress-title');
        var submit = $('#export-form [type="submit"]');
        var track = $('#export-progress .export-progress-track');
        if (data.status === 'completed') {
          if (progressTitle) { progressTitle.textContent = 'Архив готов'; }
          status.innerHTML = 'Экспорт завершён. <a class="export-download" href="/api/export/jobs/' + encodeURIComponent(jobId) + '/download">Скачать архив <span aria-hidden="true">↓</span></a>';
          if (track) { track.classList.add('is-complete'); }
          if (submit) { submit.disabled = false; submit.classList.remove('is-busy'); }
          return;
        }
        if (data.status === 'failed') {
          if (progressTitle) { progressTitle.textContent = 'Не удалось создать архив'; }
          status.textContent = 'Ошибка: ' + (data.message || data.error_code || '');
          if (submit) { submit.disabled = false; submit.classList.remove('is-busy'); }
          return;
        }
        if (progressTitle) { progressTitle.textContent = 'Формируем архив'; }
        status.textContent = data.message || 'Обрабатываем…';
        window.setTimeout(function () { pollExport(jobId); }, 1500);
      })
      .catch(function () { window.setTimeout(function () { pollExport(jobId); }, 2500); });
  }

  function downloadName(header, fallback) {
    if (!header) { return fallback; }
    var star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(header);
    if (star) {
      try { return decodeURIComponent(star[1].trim().replace(/^["']|["']$/g, '')); } catch (e) { /* keep fallback */ }
    }
    var plain = /filename="?([^";]+)"?/i.exec(header);
    return plain ? plain[1].trim() : fallback;
  }

  function saveBlob(blob, name) {
    if (window.HolderApp && typeof window.HolderApp.saveBase64 === 'function') {
      var reader = new FileReader();
      reader.onloadend = function () {
        var data = String(reader.result || '');
        var comma = data.indexOf(',');
        window.HolderApp.saveBase64(name, blob.type || 'application/octet-stream',
          comma >= 0 ? data.slice(comma + 1) : data);
      };
      reader.readAsDataURL(blob);
      return;
    }
    var link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(function () { URL.revokeObjectURL(link.href); }, 4000);
  }

  function nativeDownload(url, options) {
    var settings = Object.assign({ credentials: 'same-origin' }, options || {});
    return fetch(url, settings).then(function (response) {
      if (!response.ok) { throw new Error('HTTP ' + response.status); }
      var header = response.headers.get('Content-Disposition') || '';
      var fallback = (new URL(url, location.href)).pathname.split('/').pop() || 'holder-download';
      return response.blob().then(function (blob) {
        saveBlob(blob, downloadName(header, fallback));
      });
    });
  }

  function initDownloads() {
    if (downloadsBound) { return; }
    downloadsBound = true;
    document.addEventListener('click', function (event) {
      if (!window.HolderApp) { return; }
      var link = event.target.closest && event.target.closest('a[data-native-download], a[href*="/download"]');
      if (!link || link.target || link.hasAttribute('download')) { return; }
      event.preventDefault();
      nativeDownload(link.href).catch(function () { window.location.assign(link.href); });
    }, true);
    document.addEventListener('submit', function (event) {
      var form = event.target;
      if (!window.HolderApp || !form || !form.action || !/\/session$/.test(form.action)) { return; }
      event.preventDefault();
      nativeDownload(form.action, {
        method: 'POST',
        body: new URLSearchParams(new FormData(form)),
        headers: FETCH_HEADERS
      }).catch(function () { toast('Не удалось скачать файл', 'error'); });
    }, true);
  }

  function initDeviceProfiles() {
    if (profilesBound) { return; }
    profilesBound = true;
    document.addEventListener('click', function (event) {
      var release = event.target.closest('[data-profile-release]');
      if (release) {
        postCsrf('/api/device-profiles/' + release.getAttribute('data-profile-release') + '/release', {}).then(function () { location.reload(); });
        return;
      }
      var disable = event.target.closest('[data-profile-disable]');
      if (disable) {
        postCsrf('/api/device-profiles/' + disable.getAttribute('data-profile-disable') + '/disable', {}).then(function () { location.reload(); });
        return;
      }
      if (event.target.closest('#profiles-check')) {
        var result = $('#profiles-result');
        if (result) { result.textContent = 'Проверяем...'; }
        postCsrf('/api/device-profiles/check', {}).then(function (data) {
          if (result) {
            result.textContent = data && data.success
              ? ('Проблем: ' + data.issues + ', освобождено резервов: ' + data.released)
              : 'Ошибка проверки';
          }
        }).catch(function () { if (result) { result.textContent = 'Нет связи с панелью.'; } });
      }
    });
  }

  function initPackageImport() {
    if (packageBound) { return; }
    packageBound = true;
    document.addEventListener('submit', function (event) {
      var form = event.target;
      if (!form || form.id !== 'package-import') { return; }
      event.preventDefault();
      var status = $('#package-status');
      if (status) { status.textContent = 'Импортируем...'; }
      fetch('/api/import/telethon/package', {
        method: 'POST', credentials: 'same-origin', body: new FormData(form)
      })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (!status) { return; }
          if (!data || !data.success) { status.textContent = 'Ошибка: ' + ((data && data.message) || 'импорт не удался'); return; }
          status.textContent = 'Создано: ' + (data.created || 0) + ', восстановлено: ' + (data.restored || 0) + ', ошибок: ' + ((data.errors || []).length);
        })
        .catch(function () { if (status) { status.textContent = 'Нет связи с панелью.'; } });
    });
  }

  /* ---------- вкладки настроек и копирование секретов ---------- */
  var SETTINGS_TAB_KEY = 'holder.settingsTab';

  function showSettingsTab(name, save) {
    var groups = $$('[data-settings-group]');
    if (!groups.length) { return; }
    var names = groups.map(function (g) { return g.getAttribute('data-settings-group'); });
    if (names.indexOf(name) === -1) { name = names[0]; }
    groups.forEach(function (group) {
      group.classList.toggle('on', group.getAttribute('data-settings-group') === name);
    });
    $$('[data-settings-tab]').forEach(function (tab) {
      var on = tab.getAttribute('data-settings-tab') === name;
      tab.classList.toggle('on', on);
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    if (save) {
      try { window.localStorage.setItem(SETTINGS_TAB_KEY, name); } catch (e) { /* без хранилища */ }
      try {
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, '', '#settings-' + name);
        }
      } catch (e) { /* история недоступна */ }
    }
  }

  function initSettingsTabs() {
    var tabs = $$('[data-settings-tab]');
    if (!tabs.length) { return; }
    var names = $$('[data-settings-group]').map(function (g) { return g.getAttribute('data-settings-group'); });
    tabs.forEach(function (tab) {
      tab.hidden = names.indexOf(tab.getAttribute('data-settings-tab')) === -1;
    });
    var active = null;
    var hash = (window.location.hash || '').replace('#', '');
    if (hash) {
      if (hash.indexOf('settings-') === 0) {
        active = hash.slice(9);
      } else {
        var target = document.getElementById(hash);
        var group = target && target.closest ? target.closest('[data-settings-group]') : null;
        if (group) { active = group.getAttribute('data-settings-group'); }
      }
    }
    if (!active) { try { active = window.localStorage.getItem(SETTINGS_TAB_KEY); } catch (e) { active = null; } }
    showSettingsTab(active || names[0], false);
    if (hash && hash.indexOf('settings-') !== 0) {
      var anchor = document.getElementById(hash);
      if (anchor && !anchor.hasAttribute('data-settings-group')) {
        window.requestAnimationFrame(function () { anchor.scrollIntoView({ block: 'start' }); });
      }
    }
  }

  function copyValue(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      try {
        if (document.execCommand('copy')) { resolve(); } else { reject(new Error('copy')); }
      } catch (e) { reject(e); }
      area.remove();
    });
  }

  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var tab = target.closest('[data-settings-tab]');
    if (tab) { showSettingsTab(tab.getAttribute('data-settings-tab'), true); return; }
    var copy = target.closest('[data-copy]');
    if (copy) {
      copyValue(copy.getAttribute('data-copy') || '').then(function () { toast('Скопировано', 'ok'); })
        .catch(function () { toast('Не удалось скопировать', 'error'); });
      return;
    }
    var reveal = target.closest('[data-reveal]');
    if (reveal) {
      var box = reveal.closest('[data-secret-box]');
      if (!box) { return; }
      var on = box.classList.toggle('revealed');
      reveal.textContent = on ? 'Скрыть' : 'Показать';
      reveal.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
  });

  /* ---------- живые мелочи: уведомления, риппл, стаггер ---------- */
  function applyNotices(root) {
    $$('[data-notice-id]', root || document).forEach(function (bar) {
      var id = bar.getAttribute('data-notice-id');
      var dismissed = false;
      try { dismissed = window.localStorage.getItem('holder.notice.' + id) === '1'; } catch (e) { /* без хранилища */ }
      if (dismissed && !bar.classList.contains('notice-out')) { bar.hidden = true; }
    });
  }

  function dismissNotice(button) {
    var bar = button.closest('[data-notice-id]');
    if (!bar) { return; }
    var id = bar.getAttribute('data-notice-id');
    try { if (id) { window.localStorage.setItem('holder.notice.' + id, '1'); } } catch (e) { /* без хранилища */ }
    bar.classList.add('notice-out');
    window.setTimeout(function () { bar.hidden = true; }, 340);
  }

  function stagger() {
    $$('[data-stagger]').forEach(function (box) {
      Array.prototype.forEach.call(box.children, function (child, index) {
        child.style.setProperty('--i', String(Math.min(index, 14)));
      });
    });
  }

  function ripple(host, event) {
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) { return; }
    var rect = host.getBoundingClientRect();
    var size = Math.max(rect.width, rect.height) * 2.2;
    var span = document.createElement('span');
    span.className = 'ripple';
    span.style.width = span.style.height = size + 'px';
    span.style.left = (event.clientX - rect.left - size / 2) + 'px';
    span.style.top = (event.clientY - rect.top - size / 2) + 'px';
    host.appendChild(span);
    window.setTimeout(function () { span.remove(); }, 620);
  }

  document.addEventListener('pointerdown', function (event) {
    if (event.button && event.button !== 0) { return; }
    var target = event.target;
    if (!target || !target.closest) { return; }
    var notice = target.closest('[data-notice-dismiss]');
    if (notice) { dismissNotice(notice); return; }
    var host = target.closest('button, a.button, .mini, .chip, .seg-btn, .fold-head, .export-format-card');
    if (!host || host.disabled || host.getAttribute('aria-disabled') === 'true') { return; }
    ripple(host, event);
  });

  /* ---------- запуск ---------- */
  function initPage() {
    markTheme();
    restoreFolds();
    bindSearch();
    initAccountViews();
    initDiagnostics();
    initExport();
    initDownloads();
    initDeviceProfiles();
    initPackageImport();
    portalSheet();
    refreshAccess();
    tick();
    fmtTimes();
    stagger();
    applyNotices();
    initSettingsTabs();
    initCustomTheme();
    applyMatte(loadMatte(), false);
    document.dispatchEvent(new Event('holder:page-init'));
  }

  function boot() {
    initPage();
    var navEl = $('#nav');
    if (navEl && window.ResizeObserver) {
      new window.ResizeObserver(function () { moveInk(false); }).observe(navEl);
    }
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () { moveInk(false); });
    }
    if ((load_(THEME_KEY) || '') === 'seed' && load_(SEED_KEY)) {
      // Пересобираем seed-палитру, чтобы подтянуть новые токены (свечение, тени, scrim).
      applySeed(load_(SEED_KEY), load_(MODE_KEY) || 'dark');
    }
    if ((load_(THEME_KEY) || '') === 'custom') {
      applyCustomTheme(loadCustom(), false);
    } else if (PRESET_FX[load_(THEME_KEY) || '']) {
      syncBackgroundFx(PRESET_FX[load_(THEME_KEY) || ''], 0.85, 1, false);
    } else {
      syncBackgroundFx('none');
    }
    syncNav(currentPage());
    moveInk(false);
    window.setInterval(tick, 1000);
    window.addEventListener('resize', function () { syncNav(currentPage()); moveInk(false); });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) { poll(true); }
    });
    window.history.replaceState({ spa: 1 }, '', location.href);
    schedulePoll(1500);
    connectEvents();
    window.setInterval(refreshAccess, 5000);
    refreshAlerts();
    window.setInterval(refreshAlerts, 5000);
  }

  window.toast = toast;
  window.openTemplateModal = openTemplateModal;

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', boot); }
  else { boot(); }
})();
