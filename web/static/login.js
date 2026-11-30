(function () {
  'use strict';

  var form = document.querySelector('.login form');
  if (!form || !window.fetch || !window.FormData) return;

  var veil = document.getElementById('login-veil');
  var veilText = document.getElementById('login-veil-text');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var busy = false;

  function showVeil(state, label) {
    if (!veil) return;
    veil.hidden = false;
    veil.classList.toggle('err', state === 'err');
    veil.classList.toggle('ok', state === 'ok');
    veil.classList.toggle('wait', state === 'wait');
    if (veilText) veilText.textContent = label;
    requestAnimationFrame(function () {
      veil.classList.add('on');
      document.body.classList.add('veil-on');
    });
  }

  function hideVeil() {
    if (!veil) return;
    veil.classList.remove('on');
    document.body.classList.remove('veil-on');
    window.setTimeout(function () {
      veil.classList.remove('err', 'ok', 'wait');
      if (!veil.classList.contains('on')) veil.hidden = true;
    }, reduce ? 0 : 320);
  }

  function inlineError(message) {
    var box = document.querySelector('.login .error');
    if (!box) {
      box = document.createElement('p');
      box.className = 'error';
      form.parentNode.insertBefore(box, form);
    }
    box.textContent = message;
  }

  function release() {
    busy = false;
    form.classList.remove('busy');
    var button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = false;
  }

  function fail(message) {
    release();
    inlineError(message);
    showVeil('err', message);
    window.setTimeout(function () {
      hideVeil();
      var input = form.querySelector('input[name="token"]');
      if (input) input.focus();
    }, reduce ? 0 : 1100);
  }

  function done(url) {
    document.body.classList.add('leaving');
    showVeil('ok', 'Готово');
    try {
      sessionStorage.setItem('holder.enter', '1');
    } catch (e) {}
    window.setTimeout(function () {
      var target = '/';
      try {
        var parsed = new URL(url, window.location.origin);
        if (parsed.origin === window.location.origin && parsed.pathname !== '/login') {
          target = parsed.pathname + parsed.search;
        }
      } catch (e) {}
      window.location.replace(target);
    }, reduce ? 0 : 480);
  }

  form.addEventListener('submit', function (event) {
    if (busy) {
      event.preventDefault();
      return;
    }
    event.preventDefault();
    busy = true;
    form.classList.add('busy');
    var button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
    showVeil('wait', 'Проверяем токен…');

    fetch(form.action, {
      method: 'POST',
      body: new FormData(form),
      credentials: 'same-origin',
      redirect: 'follow',
      headers: { 'X-Requested-With': 'fetch' }
    }).then(function (response) {
      return response.text().then(function (html) {
        return { response: response, html: html };
      });
    }).then(function (result) {
      var doc = new DOMParser().parseFromString(result.html, 'text/html');
      var loginForm = doc.querySelector('.login form');
      var failed = loginForm || result.response.status === 401 || result.response.status === 429;
      if (failed) {
        var box = doc.querySelector('.login .error');
        var message = box && box.textContent.trim();
        fail(message || 'Неверный токен');
        return;
      }
      done(result.response.url);
    }).catch(function () {
      fail('Нет связи с панелью. Проверь подключение.');
    });
  });
})();
