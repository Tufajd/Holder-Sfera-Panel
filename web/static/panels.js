/* Справочник IP и QR-код адреса панели в настройках. */
(function () {
  'use strict';

  var lookupSeq = 0;

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text != null) { node.textContent = String(text); }
    return node;
  }

  function field(dl, label, value) {
    if (!value) { return; }
    dl.appendChild(el('dt', null, label));
    dl.appendChild(el('dd', null, value));
  }

  function renderLookup(box, data) {
    box.hidden = false;
    box.innerHTML = '';
    if (!data || !data.ok) {
      box.appendChild(el('p', 'lookup-error', (data && data.error) || 'Не удалось получить данные.'));
      return;
    }
    var head = el('div', 'lookup-head');
    if (data.flag) { head.appendChild(el('span', 'lookup-flag', data.flag)); }
    head.appendChild(el('b', null, data.country || 'Страна не указана'));
    var place = [data.city, data.region].filter(Boolean).join(', ');
    if (place) { head.appendChild(el('span', 'muted', '· ' + place)); }
    box.appendChild(head);

    var dl = el('dl', 'lookup-grid');
    field(dl, 'Адрес', data.host || data.ip);
    field(dl, 'IP', data.ip);
    field(dl, 'Провайдер', data.isp);
    field(dl, 'Организация', data.org);
    field(dl, 'ASN', data.asn);
    field(dl, 'Часовой пояс', data.timezone);
    var source = data.source || '—';
    if (data.cached) { source += ' · из кэша'; }
    field(dl, 'Источник', source);
    box.appendChild(dl);
  }

  function runLookup(form) {
    var input = form.querySelector('input[name="host"]');
    var box = document.querySelector('[data-net-lookup-result]');
    var button = form.querySelector('button[type="submit"]');
    if (!input || !box) { return; }
    var host = String(input.value || '').trim();
    if (!host) {
      renderLookup(box, { ok: false, error: 'Укажите IP-адрес или домен' });
      input.focus();
      return;
    }
    var seq = ++lookupSeq;
    if (button) { button.disabled = true; }
    box.hidden = false;
    box.innerHTML = '';
    box.appendChild(el('p', 'muted small', 'Запрашиваем справочник…'));
    fetch('/settings/net-lookup.json?host=' + encodeURIComponent(host), {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    }).then(function (response) {
      return response.json().then(function (data) {
        return { status: response.status, data: data };
      });
    }).then(function (result) {
      if (seq !== lookupSeq) { return; }
      var data = result.data || {};
      if (result.status !== 200) {
        renderLookup(box, { ok: false, error: data.error || ('Ошибка ' + result.status) });
      } else {
        renderLookup(box, data);
      }
    }).catch(function () {
      if (seq !== lookupSeq) { return; }
      renderLookup(box, { ok: false, error: 'Нет связи с панелью или сервис недоступен' });
    }).then(function () {
      if (button) { button.disabled = false; }
    });
  }

  function renderQr() {
    var boxes = document.querySelectorAll('[data-qr-box]');
    for (var i = 0; i < boxes.length; i += 1) {
      var box = boxes[i];
      var url = window.location.origin + '/';
      if (box.getAttribute('data-qr-done') === url) { continue; }
      box.innerHTML = '';
      if (typeof window.QRCode === 'undefined') {
        box.appendChild(el('span', 'qr-fallback', 'QR-код недоступен: библиотека не загрузилась.'));
        continue;
      }
      try {
        new window.QRCode(box, {
          text: url,
          width: 168,
          height: 168,
          colorDark: '#000000',
          colorLight: '#ffffff',
          correctLevel: window.QRCode.CorrectLevel.M
        });
        box.setAttribute('data-qr-done', url);
        box.setAttribute('data-qr-value', url);
      } catch (error) {
        box.appendChild(el('span', 'qr-fallback', 'Не удалось построить QR-код.'));
      }
    }
  }

  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || !form.matches || !form.matches('form[data-net-lookup]')) { return; }
    event.preventDefault();
    runLookup(form);
  });

  document.addEventListener('holder:page-init', renderQr);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', renderQr);
  } else {
    renderQr();
  }
})();
