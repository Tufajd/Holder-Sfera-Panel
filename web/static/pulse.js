/* Живой пульс панели: карточка на обзоре и график на диагностике. */
(function () {
  'use strict';

  var INTERVAL = 3000;
  var timer = null;
  var chart = null;
  var chartNode = null;
  var lastWidth = 0;
  var ready = false;

  function hasTargets() {
    return Boolean(document.querySelector('[data-pulse-card], [data-pulse-chart], [data-pulse]'));
  }

  function fmtUptime(seconds) {
    var total = Math.max(0, Math.floor(Number(seconds) || 0));
    var days = Math.floor(total / 86400);
    var hours = Math.floor((total % 86400) / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    if (days > 0) { return days + ' д ' + hours + ' ч'; }
    if (hours > 0) { return hours + ' ч ' + minutes + ' мин'; }
    return minutes + ' мин';
  }

  function setText(name, value) {
    var nodes = document.querySelectorAll('[data-pulse="' + name + '"]');
    for (var i = 0; i < nodes.length; i += 1) { nodes[i].textContent = value; }
  }

  function applyPulse(pulse) {
    if (!pulse) { return; }
    setText('cpu_pct', String(pulse.cpu_pct != null ? pulse.cpu_pct : 0));
    setText('rss_mb', String(pulse.rss_mb != null ? pulse.rss_mb : 0));
    setText('threads', String(pulse.threads != null ? pulse.threads : 0));
    setText('db_mb', String(pulse.db_mb != null ? pulse.db_mb : 0));
    setText('wal_mb', String(pulse.wal_mb != null ? pulse.wal_mb : 0));
    setText('jobs_queued', String(pulse.jobs_queued != null ? pulse.jobs_queued : 0));
    setText('jobs_running', String(pulse.jobs_running != null ? pulse.jobs_running : 0));
    var free = document.querySelectorAll('[data-pulse="disk_free_mb"]');
    for (var i = 0; i < free.length; i += 1) {
      free[i].textContent = (Number(pulse.disk_free_mb || 0) / 1024).toFixed(1);
    }
    var uptime = document.querySelectorAll('[data-pulse="uptime"]');
    for (var j = 0; j < uptime.length; j += 1) {
      uptime[j].setAttribute('data-pulse-seconds', String(pulse.uptime_s || 0));
      uptime[j].textContent = fmtUptime(pulse.uptime_s);
    }
  }

  function chartData(history, pulse) {
    var points = (history || []).slice();
    if (!points.length && pulse) { points = [pulse]; }
    var seen = {};
    var xs = [];
    var cpu = [];
    var mem = [];
    points.forEach(function (point) {
      var ts = Number(point.ts) || 0;
      if (!ts || seen[ts]) { return; }
      seen[ts] = 1;
      xs.push(ts);
      cpu.push(Number(point.cpu_pct) || 0);
      mem.push(Number(point.rss_mb) || 0);
    });
    return [xs, cpu, mem];
  }

  function status(text) {
    var node = document.querySelector('[data-pulse-status]');
    if (node) { node.textContent = text; }
  }

  function horizontalSpace(node) {
    var width = node.clientWidth;
    if (!width && node.parentElement) { width = node.parentElement.clientWidth; }
    return Math.max(240, Math.round(width || 640));
  }

  function destroyChart() {
    if (chart && chart.destroy) { chart.destroy(); }
    chart = null;
    chartNode = null;
    lastWidth = 0;
  }

  function drawChart(history, pulse) {
    var node = document.querySelector('[data-pulse-chart]');
    if (!node) { destroyChart(); return; }
    if (!window.uPlot) {
      status('График недоступен: библиотека не загрузилась.');
      return;
    }
    if (chart && chartNode !== node) { destroyChart(); }
    var data = chartData(history, pulse);
    var width = horizontalSpace(node);
    if (chart) {
      if (width !== lastWidth) {
        chart.setSize({ width: width, height: 220 });
        lastWidth = width;
      }
      chart.setData(data);
      return;
    }
    chartNode = node;
    lastWidth = width;
    chart = new window.uPlot({
      width: width,
      height: 220,
      legend: { show: true },
      cursor: { drag: { x: false, y: false } },
      series: [
        {},
        { label: 'ЦП, %', scale: 'cpu', stroke: '#3ddc97', width: 2, fill: 'rgba(61,220,151,.14)' },
        { label: 'ОЗУ, МБ', scale: 'mem', stroke: '#6aa8ff', width: 2 }
      ],
      axes: [
        { stroke: '#94a0b8', grid: { stroke: 'rgba(148,160,184,.18)', width: 1 } },
        { scale: 'cpu', stroke: '#94a0b8', label: 'ЦП, %', labelSize: 26, size: 42,
          grid: { stroke: 'rgba(148,160,184,.14)', width: 1 }, ticks: { stroke: 'rgba(148,160,184,.35)' } },
        { scale: 'mem', side: 1, stroke: '#94a0b8', label: 'ОЗУ, МБ', labelSize: 26, size: 52,
          grid: { show: false }, ticks: { stroke: 'rgba(148,160,184,.35)' } }
      ],
      scales: {
        x: { time: true },
        cpu: { auto: true },
        mem: { auto: true }
      }
    }, data, node);
  }

  function refresh() {
    if (!hasTargets()) { return; }
    fetch('/api/live/pulse', {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    }).then(function (response) {
      if (!response.ok) { throw new Error('HTTP ' + response.status); }
      return response.json();
    }).then(function (data) {
      if (!data || !data.success) { throw new Error('bad payload'); }
      applyPulse(data.pulse);
      if (document.querySelector('[data-pulse-chart]')) {
        drawChart(data.history, data.pulse);
        var count = (data.history || []).length;
        status('Точек: ' + count + ' · обновлено ' + new Date().toLocaleTimeString('ru-RU'));
      }
    }).catch(function () {
      if (document.querySelector('[data-pulse-status]')) {
        status('Нет связи с панелью — повторим через несколько секунд.');
      }
    });
  }

  function tick() {
    if (!hasTargets()) { stop(); return; }
    refresh();
  }

  function stop() {
    if (timer) { window.clearInterval(timer); timer = null; }
  }

  function start() {
    stop();
    if (document.hidden || !hasTargets()) { return; }
    refresh();
    timer = window.setInterval(tick, INTERVAL);
  }

  document.addEventListener('holder:page-init', function () {
    ready = true;
    chart = null;
    chartNode = null;
    lastWidth = 0;
    start();
  });

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { stop(); } else { start(); }
  });

  window.addEventListener('resize', function () {
    if (!chart || !chartNode || !chartNode.isConnected) { return; }
    var width = horizontalSpace(chartNode);
    if (width !== lastWidth) {
      chart.setSize({ width: width, height: 220 });
      lastWidth = width;
    }
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      if (!ready) { start(); }
    });
  } else if (!ready) {
    start();
  }
})();
