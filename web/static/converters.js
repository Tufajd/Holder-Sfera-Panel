(function () {
  'use strict';

  var source = null;
  var initialized = false;
  var hubBusy = false;
  var progressTimer = null;
  var progressDismissed = '';

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
    });
  }

  function statusInfo(row) {
    var map = {
      built_in: ['Встроен', 'ok'], installed: ['Установлен', 'ok'],
      not_installed: ['Не установлен', ''], error: ['Ошибка', 'err'],
      not_integrated: ['Нужен адаптер', ''], installing: ['Устанавливается', 'warn'],
      update_available: ['Есть обновление', 'warn']
    };
    return map[row.status] || ['Не проверен', ''];
  }

  function sourceLabel(source) {
    return ({ releases: 'GitHub Releases', tags: 'GitHub tags', redirect: 'HTML релиза' })[source] || '';
  }

  function plural(count, one, few, many) {
    var mod10 = count % 10;
    var mod100 = count % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }

  function timeAgo(timestamp) {
    if (!timestamp) return '';
    var seconds = Math.max(0, Math.floor(Date.now() / 1000 - Number(timestamp)));
    if (seconds < 60) return 'только что';
    if (seconds < 3600) return Math.floor(seconds / 60) + ' мин назад';
    if (seconds < 86400) return Math.floor(seconds / 3600) + ' ч назад';
    return Math.floor(seconds / 86400) + ' дн назад';
  }

  function setStream(active) {
    var dot = document.getElementById('converter-stream-dot');
    var text = document.getElementById('converter-stream');
    if (dot) {
      dot.className = 'converter-dot' + (active ? ' live' : ' wait');
    }
    if (text) {
      text.textContent = active ? 'Поток обновлений активен' : 'Переподключение к потоку…';
    }
  }

  function setResult(message, isError) {
    var result = document.getElementById('converter-check-result');
    if (!result) return;
    result.textContent = message;
    result.classList.toggle('error', Boolean(isError));
  }

  function converterName(data, converterId) {
    var rows = (data && data.converters) || [];
    for (var index = 0; index < rows.length; index += 1) {
      if (rows[index].id === converterId) return rows[index].name;
    }
    return 'Конвертер';
  }

  function renderProgress(install, data) {
    var panel = document.getElementById('converter-install-progress');
    if (!panel) return;
    var stage = install.stage || 'idle';
    var key = stage + ':' + String(install.updated_at || '');
    if (stage === 'idle' || !stage) {
      panel.hidden = true;
      window.clearTimeout(progressTimer);
      return;
    }
    if (stage === 'completed' && progressDismissed === key) {
      panel.hidden = true;
      return;
    }
    if (stage === 'completed' && install.updated_at
        && Date.now() / 1000 - Number(install.updated_at) > 120) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    var title = document.getElementById('converter-install-title');
    var message = document.getElementById('converter-install-message');
    var percent = document.getElementById('converter-install-percent');
    var bar = document.getElementById('converter-install-bar');
    var logBox = document.getElementById('converter-install-log');
    var logText = document.getElementById('converter-install-log-text');
    if (title) {
      title.textContent = stage === 'failed' ? 'Установка не завершена'
        : (stage === 'completed' ? 'Установка завершена'
          : 'Установка ' + converterName(data, install.converter_id));
    }
    if (message) message.textContent = install.message || 'Ожидание…';
    if (percent) percent.textContent = String(install.percent || 0) + '%';
    if (bar) bar.style.width = String(install.percent || 0) + '%';
    if (logBox) logBox.hidden = !install.log;
    if (logText) logText.textContent = install.log || '';
    window.clearTimeout(progressTimer);
    if (stage === 'completed') {
      progressTimer = window.setTimeout(function () {
        progressDismissed = key;
        panel.hidden = true;
      }, 7000);
    }
  }

  function renderCard(row) {
    var st = statusInfo(row);
    var metaParts = [];
    if (row.installed_version && row.installed_version !== 'Встроен') {
      metaParts.push(row.installed_version + (!row.update_available && row.latest_version ? ' · актуально' : ''));
    } else if (row.installed_version === 'Встроен') {
      metaParts.push('встроен');
    }
    if (row.update_available && row.latest_version) metaParts.push('на GitHub ' + row.latest_version);
    if (!row.installed_version && row.latest_version) metaParts.push('релиз ' + row.latest_version);
    if (row.reference_version && row.reference_version !== row.installed_version) {
      metaParts.push('закреплено ' + row.reference_version);
    }
    if (row.pypi_version && row.id === 'tgconvertor') metaParts.push('PyPI ' + row.pypi_version);
    var meta = metaParts.length
      ? '<p class="converter-metaline">' + escapeHtml(metaParts.join(' · ')) + '</p>'
      : '';
    var note;
    if (row.update_available) {
      note = 'На GitHub вышел ' + (row.latest_version || 'новый релиз')
        + '. Он станет доступен после проверки и закрепления, текущая версия продолжает работать.';
    } else if (row.id === 'holder-native') {
      note = 'Обновляется вместе с Holder.';
    } else if (row.can_select) {
      note = 'Изолированное окружение готово: адаптер подключён к операциям.';
    } else if (row.install_supported) {
      note = 'Установка в отдельное окружение с проверкой SHA-256 и smoke-тестом.';
    } else if (row.id === 'opentele2') {
      note = 'Для этой платформы нет проверенного wheel; нативная сборка не выполняется.';
    } else {
      note = 'Установка недоступна в этом окружении.';
    }
    var checked = row.release_source
      ? 'Источник: ' + sourceLabel(row.release_source) + (row.last_checked ? ', ' + timeAgo(row.last_checked) : '')
      : (row.last_checked ? 'Проверено ' + timeAgo(row.last_checked) : '');
    var action;
    if (row.selected) {
      action = '<span class="converter-status ok">Выбран</span>';
    } else if (row.can_select) {
      action = '<button type="button" class="mini secondary" data-select-converter="'
        + escapeHtml(row.id) + '">Выбрать</button>';
    } else if (row.installing) {
      action = '<button type="button" class="mini secondary" disabled>Установка…</button>';
    } else if (row.install_supported) {
      action = '<button type="button" class="mini secondary" data-install-converter="'
        + escapeHtml(row.id) + '">Установить</button>';
    } else {
      action = '<span class="muted small">Установка недоступна</span>';
    }
    var repo = row.repository
      ? '<a class="button secondary mini" href="' + escapeHtml(row.repository)
        + '" target="_blank" rel="noopener noreferrer">Репозиторий</a>'
      : '';
    return '<article class="card glass converter-card" data-converter="' + escapeHtml(row.id) + '">'
      + '<div class="converter-head"><h3>' + escapeHtml(row.name) + '</h3>'
      + '<span class="converter-status ' + st[1] + '">' + st[0] + '</span></div>'
      + '<div class="converter-direction">' + escapeHtml(row.direction) + '</div>'
      + '<p class="converter-description">' + escapeHtml(row.description) + '</p>'
      + '<p class="converter-scope">' + escapeHtml(row.scope) + '</p>'
      + meta
      + (checked ? '<p class="converter-checked">' + escapeHtml(checked) + '</p>' : '')
      + '<p class="converter-note">' + escapeHtml(note) + '</p>'
      + '<div class="converter-actions">' + action + repo + '</div>'
      + '</article>';
  }

  function render(data) {
    var grid = document.getElementById('converter-grid');
    if (!grid || !data || !Array.isArray(data.converters)) return;
    var cooldown = document.getElementById('converter-cooldown');
    var platform = document.getElementById('converter-platform');
    var count = document.getElementById('converter-count');
    var p = data.platform || {};
    if (platform) {
      var parts = [p.system, p.machine, p.python ? 'Python ' + p.python : ''].filter(Boolean);
      if (data.install_supported === false) parts.push('установка недоступна');
      platform.textContent = parts.join(' · ');
    }
    if (cooldown) {
      cooldown.textContent = data.cooldown_seconds > 0
        ? 'Плановая проверка через ' + Math.ceil(data.cooldown_seconds / 60) + ' мин.'
        : 'Проверка GitHub доступна';
    }
    var checkButton = document.getElementById('converter-check');
    if (checkButton) {
      var forced = data.cooldown_seconds > 0;
      checkButton.dataset.force = forced ? '1' : '0';
      checkButton.textContent = forced ? 'Проверить сейчас' : 'Проверить обновления';
    }
    if (count) {
      count.textContent = String(data.converters.length) + ' '
        + plural(data.converters.length, 'движок', 'движка', 'движков');
    }
    renderProgress(data.install_progress || {}, data);
    grid.setAttribute('aria-busy', 'false');
    if (!data.converters.length) {
      grid.innerHTML = '<div class="panel converter-empty">Каталог пуст.</div>';
      return;
    }
    grid.innerHTML = data.converters.map(renderCard).join('');
  }

  function renderError(message) {
    var grid = document.getElementById('converter-grid');
    if (!grid) return;
    var platform = document.getElementById('converter-platform');
    var count = document.getElementById('converter-count');
    if (platform) platform.textContent = 'Платформа недоступна';
    if (count) count.textContent = 'нет данных';
    grid.setAttribute('aria-busy', 'false');
    grid.innerHTML = '<div class="panel converter-empty"><p>Не удалось загрузить каталог: '
      + escapeHtml(message) + '</p><div class="actions">'
      + '<button type="button" class="mini secondary" data-converter-retry>Повторить</button>'
      + '</div></div>';
  }

  function renderHub(data) {
    var status = document.getElementById('core-hub-status');
    var detail = document.getElementById('core-hub-detail');
    if (!status || !detail) return;
    if (!data || data.host === 'desktop') {
      status.textContent = 'Desktop: нативный мост недоступен';
      status.classList.remove('error');
      detail.textContent = 'Конвертация tdata идёт встроенным Python-движком.';
      return;
    }
    if (data.ok && data.core) {
      status.textContent = 'Ядро на связи';
      status.classList.remove('error');
      detail.textContent = 'Hub ' + (data.version || '1.0.0')
        + ' · API ' + (data.api || 0) + ' · ' + (data.core_version || 'OpenTele2');
      return;
    }
    status.classList.add('error');
    if (data.ok && !data.core) {
      status.textContent = 'Мост работает, нативное ядро не загружено';
      detail.textContent = data.error || 'Проверьте установку Core Hub.';
      return;
    }
    status.textContent = 'Core Hub не отвечает';
    detail.textContent = data.error || 'Установите ядро через экран запуска панели.';
  }

  async function loadHub() {
    try {
      var response = await fetch('/api/converters/hub', {
        credentials: 'same-origin', headers: { 'Accept': 'application/json' }
      });
      var data = await parseJson(response);
      renderHub(data);
    } catch (error) {
      renderHub({ host: 'android', ok: false, error: error.message });
    }
  }

  async function checkHub() {
    if (hubBusy) return;
    hubBusy = true;
    var button = document.getElementById('core-hub-check');
    var status = document.getElementById('core-hub-status');
    if (button) button.disabled = true;
    if (status) { status.textContent = 'Проверяем ядро…'; status.classList.remove('error'); }
    try {
      var csrf = document.querySelector('meta[name="csrf-token"]');
      var response = await fetch('/api/converters/hub/check', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: '{}'
      });
      renderHub(await parseJson(response));
    } catch (error) {
      renderHub({ host: 'android', ok: false, error: error.message });
    } finally {
      hubBusy = false;
      if (button) button.disabled = false;
    }
  }

  function parseJson(response) {
    return response.json().catch(function () { return {}; });
  }

  async function load() {
    var grid = document.getElementById('converter-grid');
    if (!grid) return;
    grid.setAttribute('aria-busy', 'true');
    try {
      var response = await fetch('/api/converters/catalog', {
        credentials: 'same-origin', headers: { 'Accept': 'application/json' }
      });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      render(await response.json());
    } catch (error) {
      renderError(error.message);
    }
  }

  async function selectConverter(converterId) {
    var csrf = document.querySelector('meta[name="csrf-token"]');
    try {
      var response = await fetch('/api/converters/select', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ converter_id: converterId })
      });
      var data = await parseJson(response);
      if (!response.ok) throw new Error(data.error || ('HTTP ' + response.status));
      render(data);
      setResult('Выбран движок ' + converterId + '.', false);
    } catch (error) {
      setResult('Не удалось выбрать движок: ' + error.message, true);
    }
  }

  async function installConverter(converterId) {
    var button = document.querySelector('[data-install-converter="' + converterId + '"]');
    var csrf = document.querySelector('meta[name="csrf-token"]');
    if (button) { button.disabled = true; button.textContent = 'Установка…'; }
    setResult('Установка ' + converterId + ' в отдельном окружении. Журнал обновляется ниже.', false);
    try {
      var response = await fetch('/api/converters/install', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ converter_id: converterId })
      });
      var data = await parseJson(response);
      if (data && data.converters) render(data);
      if (!response.ok || !data.installed) {
        throw new Error(data.error || 'Установка не прошла, откройте журнал ниже.');
      }
      setResult('Движок установлен. Выберите его в каталоге.', false);
    } catch (error) {
      setResult('Ошибка установки: ' + error.message, true);
    } finally {
      var current = document.querySelector('[data-install-converter="' + converterId + '"]');
      if (current) { current.disabled = false; current.textContent = 'Установить'; }
      load();
    }
  }

  async function check() {
    var button = document.getElementById('converter-check');
    var force = Boolean(button && button.dataset.force === '1');
    if (button) button.disabled = true;
    setResult('Проверяю GitHub и PyPI…', false);
    try {
      var csrf = document.querySelector('meta[name="csrf-token"]');
      var response = await fetch('/api/converters/check', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ force: force })
      });
      var data = await parseJson(response);
      if (!response.ok) throw new Error(data.error || ('HTTP ' + response.status));
      render(data);
      if (!data.checked) {
        var minutes = Math.max(1, Math.ceil((data.cooldown || 0) / 60));
        setResult('Часовой интервал ещё не истёк. Повторный сетевой запрос будет доступен через '
          + minutes + ' мин.', false);
        return;
      }
      var results = data.results || [];
      var errors = results.filter(function (item) {
        return item && item.ok === false && item.error;
      });
      var succeeded = Number(data.succeeded);
      if (!Number.isFinite(succeeded) || succeeded < 0) {
        succeeded = Math.max(0, results.length - errors.length);
      }
      var retry = data.cooldown_seconds > 0
        ? 'Повтор через ' + Math.ceil(data.cooldown_seconds / 60) + ' мин.'
        : 'Повтор доступен сразу.';
      var details = errors.slice(0, 2).map(function (item) {
        return item.id + ': ' + item.error;
      }).join('; ');
      if (!succeeded && errors.length) {
        setResult('Ни один источник не ответил: ' + details + '. ' + retry, true);
      } else if (errors.length) {
        setResult('Проверено источников: ' + succeeded + '. Ошибки: ' + details + '.', true);
      } else {
        setResult('Проверено источников: ' + Math.max(succeeded, results.length)
          + '. Список релизов обновлён.', false);
      }
    } catch (error) {
      setResult('Ошибка проверки: ' + error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function connectStream() {
    if (source || !window.EventSource) return;
    source = new EventSource('/api/converters/events');
    source.addEventListener('open', function () {
      setStream(true);
      load();
    });
    source.addEventListener('error', function () { setStream(false); });
    source.addEventListener('converter.catalog', function (event) {
      try {
        var payload = JSON.parse(event.data);
        if (payload && payload.data) render(payload.data);
      } catch (_) { /* malformed event */ }
    });
  }

  function disconnectStream() {
    if (source) { source.close(); source = null; }
  }

  function init() {
    var grid = document.getElementById('converter-grid');
    if (!grid) {
      disconnectStream();
      initialized = false;
      return;
    }
    if (!initialized) {
      initialized = true;
      var button = document.getElementById('converter-check');
      if (button) button.addEventListener('click', check);
      var hubButton = document.getElementById('core-hub-check');
      if (hubButton) hubButton.addEventListener('click', checkHub);
      grid.addEventListener('click', function (event) {
        var retry = event.target.closest('[data-converter-retry]');
        if (retry) { load(); return; }
        var selectTarget = event.target.closest('[data-select-converter]');
        if (selectTarget) { selectConverter(selectTarget.getAttribute('data-select-converter')); return; }
        var installTarget = event.target.closest('[data-install-converter]');
        if (installTarget) installConverter(installTarget.getAttribute('data-install-converter'));
      });
    }
    connectStream();
    load();
    loadHub();
  }

  document.addEventListener('holder:page-init', init);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible' && document.getElementById('converter-grid')) load();
  });
  window.addEventListener('pageshow', function (event) {
    if (event.persisted) init();
  });
  window.addEventListener('pagehide', disconnectStream);
  init();
}());
