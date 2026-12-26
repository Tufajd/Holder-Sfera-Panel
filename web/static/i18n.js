/* Holder Sfera UI localization engine (RU <-> EN, live switch without reload). */
(function () {
  'use strict';

  var DICT = window.HOLDER_I18N_EN || {};
  var STORAGE_KEY = 'holder.lang';
  var COOKIE = 'holder_lang';
  var CYR = /[\u0400-\u04FF]/;
  var PH = /\{([0-9]+)\}/g;
  var SKIP_TAGS = {
    SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, CODE: 1, PRE: 1, KBD: 1, SAMP: 1,
    TEXTAREA: 1, SVG: 1, CANVAS: 1
  };
  var ATTRS = [
    'title', 'placeholder', 'aria-label', 'aria-description', 'aria-placeholder',
    'alt', 'data-confirm', 'data-title', 'data-tip', 'data-label',
    'data-placeholder', 'data-message', 'data-empty',
    'data-empty-text', 'data-tooltip', 'data-caption', 'data-ok',
    'data-cancel', 'data-prompt', 'data-default', 'data-success', 'data-error',
    'data-content', 'data-original-title'
  ];
  var OBS_ATTRS = ATTRS.concat(['value']);
  var SRC = '__holderI18nSrc';
  var DST = '__holderI18nDst';
  var ATTR_STORE = '__holderI18nAttrs';
  var EXACT = Object.create(null);
  var PATTERNS = [];
  var RULES = [];
  var current = 'ru';
  var switching = false;
  var observer = null;

  var MONTHS_SHORT = {
    'янв.': 'Jan', 'февр.': 'Feb', 'мар.': 'Mar', 'апр.': 'Apr', 'мая': 'May',
    'июн.': 'Jun', 'июл.': 'Jul', 'авг.': 'Aug', 'сент.': 'Sep', 'окт.': 'Oct',
    'нояб.': 'Nov', 'дек.': 'Dec'
  };
  var MONTHS_LONG = {
    'января': 'January', 'февраля': 'February', 'марта': 'March', 'апреля': 'April',
    'мая': 'May', 'июня': 'June', 'июля': 'July', 'августа': 'August',
    'сентября': 'September', 'октября': 'October', 'ноября': 'November', 'декабря': 'December'
  };
  var REL_UNITS = {
    'минуту': ['minute', 'minutes'], 'минуты': ['minute', 'minutes'], 'минут': ['minute', 'minutes'],
    'час': ['hour', 'hours'], 'часа': ['hour', 'hours'], 'часов': ['hour', 'hours'],
    'день': ['day', 'days'], 'дня': ['day', 'days'], 'дней': ['day', 'days'],
    'секунду': ['second', 'seconds'], 'секунды': ['second', 'seconds'], 'секунд': ['second', 'seconds']
  };

  function escapeRe(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function hasCyr(s) {
    return typeof s === 'string' && CYR.test(s);
  }

  function normSpace(s) {
    return s.replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
  }

  function pluralEn(n, pair) {
    return pair[n === 1 ? 0 : 1];
  }

  function addRule(rx, fn) {
    RULES.push({ rx: rx, fn: fn });
  }

  /* Date and relative-time phrases produced by Intl in app.js. */
  addRule(/^(\d{1,2}) (янв\.|февр\.|мар\.|апр\.|мая|июн\.|июл\.|авг\.|сент\.|окт\.|нояб\.|дек\.) (\d{4}) г\., (\d{2}):(\d{2})(.*)$/, function (m) {
    var tail = m[6] || '';
    if (hasCyr(tail)) {
      var tm = tail.match(/^(\s*·\s*)([\s\S]+)$/);
      var tr = tm ? translateCore(normSpace(tm[2]), 0) : translateCore(normSpace(tail), 0);
      if (tr != null) { tail = tm ? tm[1] + tr : ' ' + tr; }
    }
    return m[1] + ' ' + MONTHS_SHORT[m[2]] + ' ' + m[3] + ', ' + m[4] + ':' + m[5] + tail;
  });
  addRule(/^(\d{1,2}) (января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря) (\d{4}) г\.(.*)$/, function (m) {
    return m[1] + ' ' + MONTHS_LONG[m[2]] + ' ' + m[3] + m[4];
  });
  addRule(/^(\d{2})\.(\d{2})\.(\d{4}), (\d{2}):(\d{2})$/, function (m) {
    var mm = parseInt(m[2], 10);
    var names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return parseInt(m[1], 10) + ' ' + names[mm - 1] + ' ' + m[3] + ', ' + m[4] + ':' + m[5];
  });
  addRule(/^только что$/, function () { return 'just now'; });
  addRule(/^(вчера|позавчера)$/, function (m) { return m[1] === 'вчера' ? 'yesterday' : '2 days ago'; });
  addRule(/^(завтра|послезавтра)$/, function (m) { return m[1] === 'завтра' ? 'tomorrow' : 'in 2 days'; });
  addRule(/^(\d+)\s+(минуту|минуты|минут|час|часа|часов|день|дня|дней|секунду|секунды|секунд)\s+назад$/, function (m) {
    var n = parseInt(m[1], 10);
    return n + ' ' + pluralEn(n, REL_UNITS[m[2]]) + ' ago';
  });
  addRule(/^через\s+(\d+)\s+(минуту|минуты|минут|час|часа|часов|день|дня|дней|секунду|секунды|секунд)$/, function (m) {
    var n = parseInt(m[1], 10);
    return 'in ' + n + ' ' + pluralEn(n, REL_UNITS[m[2]]);
  });
  addRule(/^через (\d+) с$/, function (m) { return 'in ' + m[1] + ' sec'; });
  addRule(/^через (\d+) мин (\d+) с$/, function (m) { return 'in ' + m[1] + ' min ' + m[2] + ' sec'; });
  addRule(/^через (\d+) ч$/, function (m) { return 'in ' + m[1] + ' h'; });
  addRule(/^через (\d+) ч (\d+) мин$/, function (m) { return 'in ' + m[1] + ' h ' + m[2] + ' min'; });
  addRule(/^обновляю…$/, function () { return 'refreshing…'; });
  addRule(/^(\d+) мин назад$/, function (m) { return m[1] + ' min ago'; });
  addRule(/^(\d+) ч назад$/, function (m) { return m[1] + ' h ago'; });
  addRule(/^(\d+) дн назад$/, function (m) { return m[1] + ' days ago'; });
  addRule(/^Источник: (.+), (\d+) (мин|ч|дн) назад$/, function (m) {
    var unit = m[3] === 'мин' ? 'min' : (m[3] === 'ч' ? 'h' : 'days');
    return 'Source: ' + m[1] + ', ' + m[2] + ' ' + unit + ' ago';
  });
  addRule(/^Проверено (\d+) (мин|ч|дн) назад$/, function (m) {
    var unit = m[2] === 'мин' ? 'min' : (m[2] === 'ч' ? 'h' : 'days');
    return 'Checked ' + m[1] + ' ' + unit + ' ago';
  });

  function splitPattern(key) {
    var parts = [];
    var tokens = [];
    var last = 0;
    var m;
    PH.lastIndex = 0;
    while ((m = PH.exec(key))) {
      parts.push(key.slice(last, m.index));
      tokens.push(m[1]);
      last = m.index + m[0].length;
    }
    parts.push(key.slice(last));
    return { parts: parts, tokens: tokens };
  }

  function buildIndex() {
    var order = 0;
    for (var key in DICT) {
      if (!Object.prototype.hasOwnProperty.call(DICT, key)) { continue; }
      var val = DICT[key];
      if (typeof val !== 'string' || !hasCyr(key)) { continue; }
      PH.lastIndex = 0;
      if (PH.test(key)) {
        var sp = splitPattern(key);
        var literal = sp.parts.join('');
        if (!literal) { continue; }
        var rx = '^';
        var firstLiteral = sp.parts[0] ? 1 : 0;
        for (var i = 0; i < sp.parts.length; i++) {
          rx += escapeRe(sp.parts[i]);
          if (i < sp.tokens.length) {
            rx += (sp.parts[i + 1] ? '(.+?)' : '(.+)');
          }
        }
        rx += '$';
        PATTERNS.push({
          val: val,
          tokens: sp.tokens,
          rx: new RegExp(rx),
          literal: literal.length,
          anchored: !!(sp.parts[0] && sp.parts[sp.parts.length - 1]),
          weight: literal.length,
          order: order++
        });
      } else {
        EXACT[key] = val;
      }
    }
    PATTERNS.sort(function (a, b) {
      return (b.weight - a.weight) || (a.order - b.order);
    });
  }

  function fillPattern(p, queues) {
    return p.val.replace(PH, function (all, tok) {
      var q = queues[tok];
      if (!q || !q.length) { return all; }
      return q.shift();
    });
  }

  function translateCore(s, depth) {
    if (!hasCyr(s)) { return null; }
    if (depth === undefined) { depth = 0; }
    if (depth > 4) { return null; }
    var exact = EXACT[s];
    if (exact !== undefined) { return exact; }
    var i;
    for (i = 0; i < RULES.length; i++) {
      var rm = RULES[i].rx.exec(s);
      if (rm) { return RULES[i].fn(rm); }
    }
    for (i = 0; i < PATTERNS.length; i++) {
      var p = PATTERNS[i];
      var m = p.rx.exec(s);
      if (!m) { continue; }
      var strict = p.literal < 6;
      var queues = {};
      var ok = true;
      for (var j = 1; j < m.length; j++) {
        var cap = m[j] || '';
        var tok = p.tokens[j - 1];
        if (hasCyr(cap)) {
          if (strict) { ok = false; break; }
          var lead = cap.match(/^\s*/)[0];
          var trail = cap.match(/\s*$/)[0];
          var core = cap.slice(lead.length, cap.length - trail.length);
          var tr = translateCore(core, depth + 1);
          if (tr == null) { ok = false; break; }
          cap = lead + tr + trail;
        }
        var q = queues[tok] || (queues[tok] = []);
        q.push(cap);
      }
      if (ok) { return fillPattern(p, queues); }
    }
    return null;
  }

  function translateText(raw) {
    if (!hasCyr(raw)) { return null; }
    var lead = raw.match(/^\s*/)[0];
    var trail = raw.match(/\s*$/)[0];
    if (lead.length + trail.length >= raw.length) { return null; }
    var core = raw.slice(lead.length, raw.length - trail.length);
    var norm = normSpace(core);
    if (!norm) { return null; }
    var out = translateCore(norm, 0);
    if (out == null || out === norm || out === core) { return null; }
    return lead + out + trail;
  }

  function skipElement(el) {
    if (!el || el.nodeType !== 1) { return false; }
    var tag = el.tagName ? el.tagName.toUpperCase() : '';
    if (SKIP_TAGS[tag]) { return true; }
    if (el.getAttribute('data-i18n-skip') !== null) { return true; }
    if (el.getAttribute('translate') === 'no') { return true; }
    try {
      if (el.isContentEditable) { return true; }
    } catch (e) { /* ignore */ }
    return false;
  }

  function inSkippedContext(node) {
    var p = node ? node.parentNode : null;
    while (p && p.nodeType === 1) {
      if (skipElement(p)) { return true; }
      p = p.parentNode;
    }
    return false;
  }

  function attrNamesFor(el) {
    var names = ATTRS;
    if (el.tagName === 'INPUT') {
      var type = (el.getAttribute('type') || '').toLowerCase();
      if (type === 'button' || type === 'submit' || type === 'reset') {
        return names.concat(['value']);
      }
    }
    return names;
  }

  function processTextEn(node) {
    if (!node || node.nodeType !== 3) { return; }
    var val = node.nodeValue;
    if (!val) { return; }
    if (node[DST] === val) { return; }
    var out = translateText(val);
    if (out == null) {
      node[SRC] = undefined;
      node[DST] = undefined;
      return;
    }
    node[SRC] = val;
    node[DST] = out;
    node.nodeValue = out;
  }

  function restoreText(node) {
    if (!node || node[DST] === undefined) { return; }
    if (node.nodeValue === node[DST]) {
      node.nodeValue = node[SRC];
    }
    node[SRC] = undefined;
    node[DST] = undefined;
  }

  function processAttrEn(el, name) {
    if (!el || el.nodeType !== 1 || !el.hasAttribute(name)) { return; }
    var val = el.getAttribute(name);
    var store = el[ATTR_STORE];
    if (!store) { store = el[ATTR_STORE] = {}; }
    if (store[name] && store[name].dst === val) { return; }
    if (!hasCyr(val)) {
      delete store[name];
      return;
    }
    var out = translateText(val);
    if (out == null) {
      delete store[name];
      return;
    }
    store[name] = { src: val, dst: out };
    el.setAttribute(name, out);
  }

  function restoreAttr(el, name) {
    var store = el && el[ATTR_STORE];
    if (!store || !store[name]) { return; }
    var item = store[name];
    if (el.getAttribute(name) === item.dst) {
      el.setAttribute(name, item.src);
    }
    delete store[name];
  }

  function processAttrsEn(el) {
    var names = attrNamesFor(el);
    for (var i = 0; i < names.length; i++) {
      if (el.hasAttribute(names[i])) { processAttrEn(el, names[i]); }
    }
  }

  function restoreAttrs(el) {
    var store = el && el[ATTR_STORE];
    if (!store) { return; }
    for (var name in store) {
      if (Object.prototype.hasOwnProperty.call(store, name)) { restoreAttr(el, name); }
    }
    if (!Object.keys(store).length) { el[ATTR_STORE] = undefined; }
  }

  function walkEn(node) {
    if (!node) { return; }
    if (node.nodeType === 3) {
      processTextEn(node);
      return;
    }
    if (node.nodeType !== 1 && node.nodeType !== 9 && node.nodeType !== 11) { return; }
    if (node.nodeType === 1) {
      if (skipElement(node)) { return; }
      processAttrsEn(node);
    }
    for (var c = node.firstChild; c; c = c.nextSibling) { walkEn(c); }
  }

  function walkRu(node) {
    if (!node) { return; }
    if (node.nodeType === 3) {
      restoreText(node);
      return;
    }
    if (node.nodeType !== 1) { return; }
    restoreAttrs(node);
    for (var c = node.firstChild; c; c = c.nextSibling) { walkRu(c); }
  }

  function applyLanguage(lang) {
    if (lang === 'en') {
      current = 'en';
      walkEn(document.documentElement);
    } else {
      current = 'ru';
      walkRu(document.documentElement);
    }
    document.documentElement.lang = lang;
    document.documentElement.classList.toggle('lang-en', lang === 'en');
  }

  function readLang() {
    try {
      var stored = window.localStorage.getItem(STORAGE_KEY);
      if (stored === 'en' || stored === 'ru') { return stored; }
    } catch (e) { /* storage disabled */ }
    try {
      var m = document.cookie.match(new RegExp('(?:^|;\\s*)' + COOKIE + '=(en|ru)(?:;|$)'));
      if (m) { return m[1]; }
    } catch (e2) { /* cookie disabled */ }
    return 'ru';
  }

  function persistLang(lang) {
    try { window.localStorage.setItem(STORAGE_KEY, lang); } catch (e) { /* ignore */ }
    try {
      var secure = window.location.protocol === 'https:' ? '; Secure' : '';
      document.cookie = COOKIE + '=' + lang + '; path=/; max-age=31536000; SameSite=Lax' + secure;
    } catch (e2) { /* ignore */ }
  }

  function syncToggle() {
    var btns = document.querySelectorAll('[data-set-lang]');
    for (var i = 0; i < btns.length; i++) {
      var btn = btns[i];
      var on = btn.getAttribute('data-set-lang') === current;
      btn.classList.toggle('on', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      var box = btn.parentNode;
      while (box && box.nodeType === 1 && !box.classList.contains('login-lang')) {
        box = box.parentNode;
      }
      if (box && box.nodeType === 1) { box.setAttribute('data-lang', current); }
    }
  }

  function patchDialogs() {
    ['alert', 'confirm', 'prompt'].forEach(function (name) {
      var native = window[name];
      if (typeof native !== 'function' || native.__holderI18n) { return; }
      var wrapped = function (message) {
        var args = Array.prototype.slice.call(arguments);
        if (current === 'en' && typeof message === 'string') {
          var out = translateText(message);
          if (out != null) { args[0] = out; }
        }
        return native.apply(window, args);
      };
      wrapped.__holderI18n = true;
      window[name] = wrapped;
    });
  }

  function handleAdded(node) {
    if (!node) { return; }
    if (node.nodeType === 3) {
      if (!inSkippedContext(node)) { processTextEn(node); }
      return;
    }
    if (node.nodeType !== 1) { return; }
    if (skipElement(node) || inSkippedContext(node)) { return; }
    processAttrsEn(node);
    for (var c = node.firstChild; c; c = c.nextSibling) { handleAdded(c); }
  }

  function startObserver() {
    if (!window.MutationObserver) { return; }
    observer = new MutationObserver(function (mutations) {
      if (current !== 'en') { return; }
      for (var i = 0; i < mutations.length; i++) {
        var m = mutations[i];
        if (m.type === 'characterData') {
          if (!inSkippedContext(m.target)) { processTextEn(m.target); }
        } else if (m.type === 'attributes') {
          if (!skipElement(m.target) && !inSkippedContext(m.target)) {
            processAttrEn(m.target, m.attributeName);
          }
        } else if (m.type === 'childList') {
          for (var a = 0; a < m.addedNodes.length; a++) { handleAdded(m.addedNodes[a]); }
        }
      }
    });
    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: OBS_ATTRS
    });
  }

  function setLang(lang, opts) {
    if (lang !== 'en' && lang !== 'ru') { return; }
    if (switching) { return; }
    if (lang === current) {
      persistLang(lang);
      syncToggle();
      return;
    }
    var reduce = false;
    try {
      reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch (e) { /* ignore */ }
    persistLang(lang);
    syncToggle();
    if (reduce || !document.body) {
      applyLanguage(lang);
      syncToggle();
      return;
    }
    switching = true;
    var root = document.documentElement;
    var x = Math.round(window.innerWidth / 2);
    var y = Math.round(window.innerHeight - 46);
    var btn = (opts && opts.origin) || document.querySelector('[data-set-lang].on');
    if (btn && btn.getBoundingClientRect) {
      var r = btn.getBoundingClientRect();
      if (r.width || r.height) { x = Math.round(r.left + r.width / 2); y = Math.round(r.top + r.height / 2); }
    }
    var sweep = document.createElement('div');
    sweep.className = 'i18n-sweep';
    sweep.setAttribute('aria-hidden', 'true');
    sweep.style.setProperty('--sx', x + 'px');
    sweep.style.setProperty('--sy', y + 'px');
    root.classList.add('i18n-switching');
    root.setAttribute('aria-busy', 'true');
    document.body.appendChild(sweep);
    // Force a reflow so the clip-path transition starts from zero radius.
    void sweep.offsetWidth;
    sweep.classList.add('run');
    window.setTimeout(function () {
      applyLanguage(lang);
      syncToggle();
    }, 150);
    window.setTimeout(function () {
      root.classList.remove('i18n-switching');
      root.removeAttribute('aria-busy');
      sweep.classList.add('out');
      window.setTimeout(function () {
        if (sweep.parentNode) { sweep.parentNode.removeChild(sweep); }
        switching = false;
      }, 360);
    }, 430);
  }

  function bindToggle() {
    if (document.__holderI18nBound) { return; }
    document.__holderI18nBound = true;
    document.addEventListener('click', function (event) {
      var target = event.target;
      while (target && target !== document) {
        if (target.getAttribute && target.getAttribute('data-set-lang')) {
          setLang(target.getAttribute('data-set-lang'), { origin: target });
          return;
        }
        target = target.parentNode;
      }
    });
  }

  function init() {
    buildIndex();
    patchDialogs();
    var lang = readLang();
    bindToggle();
    applyLanguage(lang);
    syncToggle();
    startObserver();
    document.documentElement.classList.remove('i18n-loading');
    document.documentElement.classList.add('i18n-ready');
  }

  window.HolderI18n = {
    get lang() { return current; },
    setLang: setLang,
    apply: function (lang) { if (lang === 'en' || lang === 'ru') { applyLanguage(lang); syncToggle(); } },
    translateRoot: function (node) { if (current === 'en' && node) { handleAdded(node); } },
    t: function (s) {
      if (current !== 'en' || typeof s !== 'string') { return s; }
      var out = translateText(s);
      return out == null ? s : out;
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
