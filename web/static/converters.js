(function () {
  'use strict';
  var source = null;
  var initialized = false;
  var gridClickHandler = null;

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
    });
  }
  function statusInfo(row) {
    var map = {
      built_in: ['Встроен', 'ok'], installed: ['Установлен', 'ok'],
      not_installed: ['Не установлен', ''], update_available: ['Есть обновление', 'warn'],
      error: ['Ошибка', 'err'], not_integrated: ['Подключение адаптера', ''],
      installing: ['Устанавливается', 'warn']
    };
    return map[row.status] || ['Не проверен', ''];
  }
  function render(data) {
    var grid = document.getElementById('converter-grid');
    if (!grid || !data || !Array.isArray(data.converters)) return;
    var cooldown = document.getElementById('converter-cooldown');
    var platform = document.getElementById('converter-platform');
    var p = data.platform || {};
    if (platform) platform.textContent = 'Платформа: ' + [p.system, p.machine, 'Python ' + p.python].filter(Boolean).join(' · ');
    if (cooldown) cooldown.textContent = data.cooldown_seconds > 0
      ? 'Следующая проверка через ' + Math.ceil(data.cooldown_seconds / 60) + ' мин.'
      : 'Проверка GitHub доступна';
    var progress = document.getElementById('converter-install-progress');
    var install = data.install_progress || {};
    if (progress) {
      progress.hidden = !install.stage || install.stage === 'idle';
      var title = document.getElementById('converter-install-title');
      var message = document.getElementById('converter-install-message');
      var percent = document.getElementById('converter-install-percent');
      var bar = document.getElementById('converter-install-bar');
      var logBox = document.getElementById('converter-install-log');
      var logText = document.getElementById('converter-install-log-text');
      if (title) title.textContent = install.stage === 'failed' ? 'Установка не завершена' : (install.stage === 'completed' ? 'Установка завершена' : 'Установка TGConvertor');
      if (message) message.textContent = install.message || 'Ожидание…';
      if (percent) percent.textContent = String(install.percent || 0) + '%';
      if (bar) bar.style.width = String(install.percent || 0) + '%';
      if (logBox) logBox.hidden = !install.log;
      if (logText) logText.textContent = install.log || '';
    }
    grid.innerHTML = data.converters.map(function (row) {
      var st = statusInfo(row);
      var version = row.latest_version ? 'Последний релиз: ' + row.latest_version : 'Релиз не проверен';
      var baseline = row.reference_version ? 'Контрольная версия: ' + row.reference_version : 'Встроенный компонент';
      var updateText = row.update_available ? 'Обнаружен новый релиз. Обновление будет доступно после проверки закреплённой сборки.'
        : (row.id === 'holder-native' ? 'Обновляется вместе с Holder.'
          : (row.id === 'tgconvertor' ? (row.can_select ? 'Изолированное окружение готово. Поддерживаются Pyrogram, Kurigram и GramJS.' : 'Pure Python wheel; SHA-256 проверяется перед установкой.') : 'Адаптер будет подключён отдельным этапом.'));
      var repo = row.repository ? '<a class="mini secondary" href="' + escapeHtml(row.repository) + '" target="_blank" rel="noopener noreferrer">Репозиторий</a>' : '<span class="converter-tag">Native</span>';
      return '<article class="converter-card" data-converter="' + escapeHtml(row.id) + '">' +
        '<div class="converter-card-head"><h2>' + escapeHtml(row.name) + '</h2><span class="converter-status ' + st[1] + '">' + st[0] + '</span></div>' +
        '<div class="converter-direction">' + escapeHtml(row.direction) + '</div>' +
        '<p class="converter-description">' + escapeHtml(row.description) + '</p>' +
        '<p class="converter-scope">' + escapeHtml(row.scope) + '</p>' +
        '<div class="converter-meta"><span class="converter-tag">' + escapeHtml(version) + '</span>' +
        '<span class="converter-tag">' + escapeHtml(baseline) + '</span></div>' +
        '<div class="converter-actions"><small>' + escapeHtml(updateText) + '</small>' +
        (row.can_select ? '<button type="button" class="mini secondary converter-select" data-select-converter="' + escapeHtml(row.id) + '">' + (row.selected ? 'Выбран' : 'Выбрать') + '</button>' :
          (row.install_supported ? '<button type="button" class="mini secondary converter-install" data-install-converter="' + escapeHtml(row.id) + '" ' + (row.installing ? 'disabled' : '') + '>' + (row.installing ? 'Установка…' : 'Установить') + '</button>' : '<span class="converter-tag">Недоступен для выбора</span>')) + repo + '</div></article>';
    }).join('');
  }
  async function load() {
    var grid = document.getElementById('converter-grid');
    if (!grid) return;
    try {
      var response = await fetch('/api/converters/catalog', { credentials: 'same-origin', headers: { 'Accept': 'application/json' } });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      render(await response.json());
    } catch (error) {
      grid.innerHTML = '<div class="panel converter-loading">Не удалось загрузить каталог: ' + escapeHtml(error.message) + '</div>';
    }
  }
  async function selectConverter(converterId) {
    var csrf = document.querySelector('meta[name="csrf-token"]');
    try {
      var response = await fetch('/api/converters/select', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ converter_id: converterId }) });
      var data = await response.json();
      if (!response.ok) throw new Error(data.error || ('HTTP ' + response.status));
      render(data);
    } catch (error) {
      var result = document.getElementById('converter-check-result');
      if (result) result.textContent = 'Не удалось выбрать движок: ' + error.message;
    }
  }
  async function installConverter(converterId) {
    var button = document.querySelector('[data-install-converter="' + converterId + '"]');
    var result = document.getElementById('converter-check-result');
    var csrf = document.querySelector('meta[name="csrf-token"]');
    if (button) button.disabled = true;
    if (result) result.textContent = 'Установка ' + converterId + ' выполняется в отдельном окружении…';
    try {
      var response = await fetch('/api/converters/install', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ converter_id: converterId })
      });
      var data = await response.json();
      if (data && data.converters) render(data);
      if (!response.ok || !data.installed) throw new Error(data.error || 'Установка не прошла; откройте журнал ниже.');
      if (result) result.textContent = 'TGConvertor установлен. Теперь выберите его в каталоге.';
    } catch (error) {
      if (result) result.textContent = 'Ошибка установки: ' + error.message;
      load();
    } finally {
      if (button) button.disabled = false;
    }
  }
  async function check() {
    var button = document.getElementById('converter-check');
    var result = document.getElementById('converter-check-result');
    if (button) button.disabled = true;
    if (result) result.textContent = 'Запрос к официальным GitHub Releases выполняется…';
    try {
      var csrf = document.querySelector('meta[name="csrf-token"]');
      var response = await fetch('/api/converters/check', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf ? csrf.content : '' },
        body: JSON.stringify({ force: false })
      });
      var data = await response.json();
      if (!response.ok) throw new Error(data.error || ('HTTP ' + response.status));
      render(data);
      var errors = (data.results || []).filter(function (item) { return !item.ok; });
      if (result) result.textContent = errors.length
        ? 'Проверка завершилась частично: ' + errors.map(function (item) { return item.id + ' — ' + item.error; }).join(' | ')
        : (data.checked ? 'Проверка релизов завершена. Установка новых версий будет включена после подключения проверенных платформенных пакетов.' : 'Часовой интервал ещё не истёк; повторный сетевой запрос не выполнялся.');
    } catch (error) {
      if (result) result.textContent = 'Ошибка проверки: ' + error.message;
    } finally {
      if (button) button.disabled = false;
    }
  }
  function init() {
    var grid = document.getElementById('converter-grid');
    if (!grid) {
      if (source) { source.close(); source = null; }
      initialized = false;
      return;
    }
    if (!initialized) {
      initialized = true;
      var button = document.getElementById('converter-check');
      if (button) button.addEventListener('click', check);
      gridClickHandler = function (event) {
        var target = event.target.closest('[data-select-converter]');
        if (target) { selectConverter(target.getAttribute('data-select-converter')); return; }
        var installTarget = event.target.closest('[data-install-converter]');
        if (installTarget) installConverter(installTarget.getAttribute('data-install-converter'));
      };
      grid.addEventListener('click', gridClickHandler);
      if (window.EventSource) {
        source = new EventSource('/api/converters/events');
        source.addEventListener('converter.catalog', function (event) {
          try { render(JSON.parse(event.data).data); } catch (_) { /* malformed event */ }
        });
      }
    }
    load();
  }
  document.addEventListener('holder:page-init', init);
  init();
  window.addEventListener('pagehide', function () { if (source) source.close(); });
}());
