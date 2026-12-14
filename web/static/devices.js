/* Страница «Устройства»: живой список, роли, уведомления, блокировка.
   Скрипт подключён глобально и включается по `holder:page-init`: переходы
   внутри панели не перезагружают страницу, и тег <script> в разметке не
   выполнился бы. */
(function () {
  'use strict';

  var CONFIRMS = {
    admin: {
      title: 'Сделать админом?',
      text: 'Устройство получит полный доступ: аккаунты и папки, синхронизация, отправка, ' +
            'экспорт, настройки и диагностика. Раздел «Устройства» останется закрытым — ' +
            'он только у главного.',
      send: function (id) { return post(id, 'role', { role: 'admin', confirm: '1' }); }
    },
    guest: {
      title: 'Сделать гостем?',
      text: 'Устройство перейдёт на гостевые права из настроек: видно только то, что разрешено ' +
            'гостям. Изменения сразу применятся у него на экране.',
      send: function (id) { return post(id, 'role', { role: 'guest' }); }
    },
    block: {
      title: 'Заблокировать устройство?',
      text: 'Оно сразу получит страницу 403, сессия закроется, переподключение остановится. ' +
            'Строка останется здесь: разблокировать можно в любой момент.',
      send: function (id) { return post(id, 'block', { blocked: '1' }); }
    },
    unblock: {
      title: 'Разблокировать?',
      text: 'Устройство снова сможет войти по токену. Права останутся гостевыми, пока не назначишь админа.',
      send: function (id) { return post(id, 'block', { blocked: '0' }); }
    },
    owner: {
      title: 'Передать роль главного?',
      text: 'Это устройство станет главным: полный доступ и страница «Устройства». ' +
            'Текущий главный станет обычным админом. Роль сохранится до перезапуска панели.',
      send: function (id) { return post(id, 'owner', { confirm: '1' }); }
    },
    remove: {
      title: 'Удалить устройство из списка?',
      text: 'Строка исчезнет вместе с ролью и уведомлениями. Если это устройство снова ' +
            'откроет панель, оно появится как новое — гостем.',
      send: function (id) { return post(id, 'remove', {}); }
    }
  };

  var root = null;
  var list = null;
  var blockedList = null;
  var blockedBox = null;
  var blockedCount = null;
  var countNode = null;
  var csrf = '';
  var source = null;
  var retry = 1000;
  var helloAt = 0;
  var lastPaint = '';
  var boundRoot = null;
  var entropyAsked = false;
  var heartbeat = null;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text != null) { node.textContent = text; }
    return node;
  }

  function button(label, act, kind) {
    var node = el('button', 'mini' + (kind ? ' ' + kind : ''), label);
    node.type = 'button';
    node.setAttribute('data-dev-act', act);
    return node;
  }

  function row(device) {
    var node = el('article', 'dev-row' + (device.online ? ' on' : '') +
      (device.blocked ? ' blocked' : '') + (device.current ? ' self' : ''));
    node.setAttribute('data-dev-id', device.id);
    node.setAttribute('data-role', device.role);
    node.appendChild(el('span', 'dev-dot'));

    var body = el('div', 'dev-body');
    var title = el('p', 'dev-title');
    title.appendChild(el('b', null, device.title));
    if (device.current) { title.appendChild(el('span', 'dev-self', 'это устройство')); }
    body.appendChild(title);

    var meta = el('p', 'dev-meta');
    meta.appendChild(el('span', null, device.seen_text));
    if (device.page && device.page !== '—') { meta.appendChild(document.createTextNode(' · ' + device.page)); }
    if (device.meta_line) { meta.appendChild(document.createTextNode(' · ' + device.meta_line)); }
    body.appendChild(meta);
    node.appendChild(body);

    var side = el('div', 'dev-side');
    side.appendChild(el('span', 'role-chip ' + device.role, device.role_title));
    side.appendChild(el('span', 'dev-ip', device.ip || 'адрес неизвестен'));
    node.appendChild(side);

    var actions = el('div', 'dev-actions');
    if (device.blocked) {
      actions.appendChild(button('Разблокировать', 'unblock', ''));
      if (!device.current && !device.owner) { actions.appendChild(button('Удалить', 'remove', 'link danger')); }
    } else {
      if (device.role === 'guest') { actions.appendChild(button('Сделать админом', 'admin', '')); }
      if (device.role === 'admin') { actions.appendChild(button('Сделать гостем', 'guest', '')); }
      if (!device.owner) { actions.appendChild(button('Главным', 'owner', 'secondary')); }
      actions.appendChild(button('Уведомление', 'notice', 'secondary'));
      actions.appendChild(button('Заблокировать', 'block', 'danger'));
      if (!device.current && !device.owner) { actions.appendChild(button('Удалить', 'remove', 'link danger')); }
    }
    node.appendChild(actions);
    return node;
  }

  /* Снимок перерисовывается только когда видимое содержимое изменилось:
     иначе клик по кнопке попадал бы в строку, которую вот-вот заменили. */
  function paint(snapshot) {
    if (!list || !blockedList) { return; }
    var devices = snapshot.devices || [];
    var key = (snapshot.online || 0) + '|' + devices.map(function (item) {
      return [item.id, item.title, item.role, item.role_title, item.blocked, item.online,
        item.current, item.ip, item.page, item.meta_line, item.seen_text].join('~');
    }).join(';');
    if (key === lastPaint) { return; }
    lastPaint = key;

    var active = devices.filter(function (item) { return !item.blocked; });
    var blocked = devices.filter(function (item) { return item.blocked; });

    list.textContent = '';
    active.forEach(function (item) { list.appendChild(row(item)); });
    if (!active.length) { list.appendChild(el('p', 'muted small dev-empty', 'Пока никто не подключался.')); }

    blockedList.textContent = '';
    blocked.forEach(function (item) { blockedList.appendChild(row(item)); });
    if (!blocked.length) { blockedList.appendChild(el('p', 'muted small dev-empty', 'Ничего не заблокировано.')); }

    if (blockedCount) { blockedCount.textContent = String(blocked.length); }
    if (blockedBox) { blockedBox.open = blocked.length > 0; }
    if (countNode) {
      countNode.textContent = '';
      countNode.appendChild(el('span', 'dev-dot'));
      countNode.appendChild(document.createTextNode(' ' + (snapshot.online || 0) + ' подключено'));
    }
  }

  function request(url, body) {
    var init = {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams(body)
    };
    return fetch(url, init).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        data.status = response.status;
        return data;
      });
    });
  }

  function post(deviceId, action, extra) {
    var body = { csrf: csrf };
    Object.keys(extra || {}).forEach(function (key) { body[key] = extra[key]; });
    return request('/api/devices/' + encodeURIComponent(deviceId) + '/' + action, body);
  }

  /* ---------- модалки ---------- */

  function openTemplate(id) {
    if (typeof window.openTemplateModal === 'function') { return window.openTemplateModal(id); }
    var tpl = document.getElementById(id);
    if (!tpl) { return null; }
    var back = el('div', 'modal-back');
    back.setAttribute('data-modal-close', '');
    var box = el('div', 'modal');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML = tpl.innerHTML;
    document.body.appendChild(back);
    document.body.appendChild(box);
    return box;
  }

  function closeModal() {
    var nodes = document.querySelectorAll('.modal, .modal-back');
    for (var i = 0; i < nodes.length; i += 1) {
      (function (node) {
        if (node.classList.contains('closing')) { return; }
        node.classList.add('closing');
        window.setTimeout(function () { node.remove(); }, 190);
      })(nodes[i]);
    }
  }

  /* После смены роли сервер отдаёт новый снимок. Если текущее устройство
     перестало быть главным, страница ему больше не положена — уводим на
     обзор, не дожидаясь события по SSE. */
  function absorb(data) {
    if (!data || !data.devices) { return false; }
    var self = data.devices.filter(function (item) { return item.current; })[0];
    if (self && self.role !== 'owner') {
      window.location.assign('/');
      return true;
    }
    paint(data);
    return false;
  }

  function confirmAction(kind, deviceId) {
    var spec = CONFIRMS[kind];
    if (!spec) { return; }
    var box = openTemplate('dev-confirm-tpl');
    if (!box) { return; }
    box.querySelector('[data-dev-title]').textContent = spec.title;
    box.querySelector('[data-dev-text]').textContent = spec.text;
    var error = box.querySelector('[data-dev-err]');
    var ok = box.querySelector('[data-dev-ok]');
    ok.addEventListener('click', function () {
      ok.disabled = true;
      spec.send(deviceId).then(function (data) {
        if (data.ok) {
          closeModal();
          absorb(data);
          return;
        }
        ok.disabled = false;
        error.textContent = data.error || 'Не получилось';
        error.hidden = false;
      }).catch(function () {
        ok.disabled = false;
        error.textContent = 'Нет связи с панелью';
        error.hidden = false;
      });
    });
  }

  function notice(deviceId) {
    var box = openTemplate('dev-notice-tpl');
    if (!box) { return; }
    var form = box.querySelector('[data-dev-notice]');
    var error = box.querySelector('[data-dev-err]');
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var text = form.elements.text.value.trim();
      if (!text) { form.elements.text.focus(); return; }
      post(deviceId, 'notice', { text: text }).then(function (data) {
        if (!data.ok) {
          error.textContent = data.error || 'Не удалось отправить';
          error.hidden = false;
          return;
        }
        closeModal();
        if (typeof window.toast === 'function') {
          window.toast(data.live ? 'Уведомление отправлено' : 'Устройство не на связи — придёт при подключении', 'ok');
        }
      }).catch(function () {
        error.textContent = 'Нет связи с панелью';
        error.hidden = false;
      });
    });
    var field = form.elements.text;
    if (field) { field.focus(); }
  }

  function onRowClick(event) {
    var trigger = event.target.closest('[data-dev-act]');
    if (!trigger) { return; }
    var rowNode = trigger.closest('[data-dev-id]');
    if (!rowNode) { return; }
    var deviceId = rowNode.getAttribute('data-dev-id');
    var action = trigger.getAttribute('data-dev-act');
    if (action === 'notice') { notice(deviceId); return; }
    confirmAction(action, deviceId);
  }

  /* ---------- мета браузера ---------- */

  function browserMeta() {
    var nav = navigator;
    var meta = {
      screen: window.screen ? (screen.width + '×' + screen.height) : '',
      dpr: window.devicePixelRatio || 1,
      lang: nav.language || '',
      langs: nav.languages || [],
      cores: nav.hardwareConcurrency || 0,
      touch: nav.maxTouchPoints || 0,
      type: (nav.maxTouchPoints > 0 ? 'телефон или планшет' : 'компьютер')
    };
    try { meta.tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { /* нет Intl */ }
    if (nav.deviceMemory) { meta.mem = nav.deviceMemory; }
    var conn = nav.connection || nav.mozConnection || nav.webkitConnection;
    if (conn) {
      var net = conn.effectiveType || '';
      if (conn.downlink) { net += (net ? ' · ' : '') + conn.downlink + ' Мбит/с'; }
      if (conn.rtt) { net += (net ? ' · ' : '') + conn.rtt + ' мс'; }
      meta.net = net;
    }
    try {
      var canvas = document.createElement('canvas');
      var gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
      if (gl) {
        var info = gl.getExtension('WEBGL_debug_renderer_info');
        if (info) { meta.gpu = String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL) || '').slice(0, 120); }
      }
    } catch (e) { /* WebGL может быть выключен */ }
    return meta;
  }

  function sendMeta(extra) {
    var meta = browserMeta();
    Object.keys(extra || {}).forEach(function (key) { meta[key] = extra[key]; });
    helloAt = Date.now();
    fetch('/api/devices/hello', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ meta: meta, path: location.pathname })
    }).catch(function () { /* тихо: мета не критична */ });
  }

  /* Client Hints приходят асинхронно и один раз: раньше ответ снова звал
     сборку меты, и запросы уходили бесконечной цепочкой. */
  function askEntropy() {
    var ua = navigator.userAgentData;
    if (entropyAsked || !ua || !ua.getHighEntropyValues) { return; }
    entropyAsked = true;
    ua.getHighEntropyValues(['platform', 'platformVersion', 'model', 'architecture'])
      .then(function (values) {
        var extra = {};
        if (values.platform) {
          extra.platform = values.platformVersion ? values.platform + ' ' + values.platformVersion : values.platform;
        }
        if (values.model) { extra.model = values.model; }
        if (values.architecture) { extra.arch = values.architecture; }
        if (root) { sendMeta(extra); }
      }).catch(function () { /* необязательно */ });
  }

  function touchPath() {
    if (!root || document.hidden || Date.now() - helloAt < 20000) { return; }
    helloAt = Date.now();
    fetch('/api/devices/hello', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ path: location.pathname })
    }).catch(function () { /* тихо */ });
  }

  /* ---------- SSE ---------- */

  function connect() {
    if (!window.EventSource || !root || source) { return; }
    source = new EventSource('/api/devices/events');
    source.onopen = function () { retry = 1000; };
    source.addEventListener('devices.changed', function (event) {
      var message;
      try { message = JSON.parse(event.data); } catch (e) { return; }
      paint(message.data || {});
    });
    source.onerror = function () {
      if (source) { source.close(); }
      source = null;
      if (!root) { return; }
      var wait = retry + Math.random() * retry * 0.3;
      retry = Math.min(retry * 2, 30000);
      window.setTimeout(connect, wait);
    };
  }

  function teardown() {
    if (source) { source.close(); source = null; }
    if (heartbeat) { window.clearInterval(heartbeat); heartbeat = null; }
    root = null; list = null; blockedList = null; blockedBox = null;
    blockedCount = null; countNode = null; boundRoot = null;
    lastPaint = '';
  }

  function init() {
    var fresh = document.querySelector('[data-devices]');
    if (!fresh) { teardown(); return; }
    var isNew = boundRoot !== fresh;
    root = fresh;
    list = root.querySelector('[data-dev-list]');
    blockedList = root.querySelector('[data-dev-blocked]');
    blockedBox = root.querySelector('[data-dev-blocked-box]');
    blockedCount = root.querySelector('[data-dev-blocked-count]');
    countNode = root.querySelector('[data-dev-count]');
    csrf = root.getAttribute('data-csrf') || '';
    if (isNew) {
      boundRoot = root;
      root.addEventListener('click', onRowClick);
      lastPaint = '';
    }
    if (!heartbeat) { heartbeat = window.setInterval(touchPath, 45000); }
    if (isNew) {
      sendMeta();
      askEntropy();
    }
    connect();
  }

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') { touchPath(); }
  });
  document.addEventListener('holder:page-init', init);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
