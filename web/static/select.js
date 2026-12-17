/* Holder Sfera — свои выпадающие списки вместо нативных <select>.
 * Скрытый select остаётся в форме (значение уходит как обычно), а рисуем
 * кнопку-триггер и меню в стиле панели: тема, матовость, акцент, клавиатура. */
(function () {
  'use strict';

  var openWrap = null;

  function optionsOf(select) { return Array.prototype.slice.call(select.options); }

  function refresh(select) {
    if (!select || !select._selWrap) { return; }
    var wrap = select._selWrap;
    var text = wrap.querySelector('.sel-text');
    var trigger = wrap.querySelector('.sel-trigger');
    var current = select.options[select.selectedIndex];
    var label = '';
    if (current) {
      var copy = current.cloneNode(true);
      copy.textContent = current.textContent;
      label = copy.textContent.replace(/\s+/g, ' ').trim();
    }
    if (text) { text.textContent = label; }
    if (trigger) {
      var disabled = !!select.disabled;
      trigger.disabled = disabled;
      wrap.classList.toggle('is-disabled', disabled);
      trigger.setAttribute('aria-label', label || 'Выбор');
    }
    var items = wrap.querySelectorAll('.sel-opt');
    Array.prototype.forEach.call(items, function (item, idx) {
      var on = select.options[idx] && select.options[idx].selected;
      item.classList.toggle('on', !!on);
      item.setAttribute('aria-selected', on ? 'true' : 'false');
    });
  }

  function closeOpen() {
    if (openWrap) {
      if (!document.documentElement.contains(openWrap)) { openWrap = null; return; }
      setOpen(openWrap, false);
      openWrap = null;
    }
  }

  function setOpen(wrap, open) {
    var trigger = wrap.querySelector('.sel-trigger');
    wrap.classList.toggle('open', open);
    if (trigger) { trigger.setAttribute('aria-expanded', open ? 'true' : 'false'); }
    if (!open) { return; }
    var rect = trigger.getBoundingClientRect();
    var spaceBelow = window.innerHeight - rect.bottom;
    wrap.classList.toggle('drop-up', spaceBelow < 220 && rect.top > spaceBelow);
    var selected = wrap.querySelector('.sel-opt.on');
    if (selected && selected.scrollIntoView) { selected.scrollIntoView({ block: 'nearest' }); }
  }

  function commitIndex(select, index) {
    if (index < 0 || index >= select.options.length) { return; }
    if (select.selectedIndex === index) { return; }
    select.selectedIndex = index;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function enhance(select) {
    if (!select || select._selWrap || select.multiple || select.size > 1) { return; }
    if (select.hasAttribute('data-native') || select.getAttribute('aria-hidden') === 'true') { return; }
    if (select.classList.contains('export-native-select')) { return; }
    if (select.closest && select.closest('.sel')) { return; }
    var wrap = document.createElement('span');
    wrap.className = 'sel';
    select.parentNode.insertBefore(wrap, select);

    var trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'sel-trigger';
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    if (select.id) { trigger.setAttribute('data-for', select.id); }
    var text = document.createElement('span');
    text.className = 'sel-text';
    var arrow = document.createElement('span');
    arrow.className = 'sel-arrow';
    arrow.setAttribute('aria-hidden', 'true');
    trigger.appendChild(text);
    trigger.appendChild(arrow);

    var menu = document.createElement('div');
    menu.className = 'sel-menu';
    menu.setAttribute('role', 'listbox');
    optionsOf(select).forEach(function (opt, idx) {
      var item = document.createElement('button');
      item.type = 'button';
      item.className = 'sel-opt' + (opt.disabled ? ' disabled' : '');
      item.setAttribute('role', 'option');
      item.setAttribute('data-index', String(idx));
      item.disabled = !!opt.disabled;
      item.textContent = opt.textContent.replace(/\s+/g, ' ').trim();
      menu.appendChild(item);
    });

    wrap.appendChild(trigger);
    wrap.appendChild(menu);
    // Скрытый select — в конце: тогда клик по <label> активирует триггер,
    // а не невидимый нативный контрол.
    wrap.appendChild(select);
    select._selWrap = wrap;
    select.setAttribute('tabindex', '-1');
    select.setAttribute('aria-hidden', 'true');

    trigger.addEventListener('click', function (event) {
      event.preventDefault();
      event.stopPropagation();
      var opening = !wrap.classList.contains('open');
      if (openWrap && openWrap !== wrap) { closeOpen(); }
      if (opening) { openWrap = wrap; } else { openWrap = null; }
      setOpen(wrap, opening);
    });

    menu.addEventListener('click', function (event) {
      var item = event.target.closest && event.target.closest('.sel-opt');
      if (!item || item.disabled) { return; }
      event.preventDefault();
      event.stopPropagation();
      var idx = parseInt(item.getAttribute('data-index'), 10);
      if (Number.isFinite(idx)) { commitIndex(select, idx); }
      openWrap = null;
      setOpen(wrap, false);
      refresh(select);
      trigger.focus();
    });

    trigger.addEventListener('keydown', function (event) {
      var key = event.key;
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        event.preventDefault();
        if (!wrap.classList.contains('open')) { openWrap = wrap; setOpen(wrap, true); return; }
        var dir = key === 'ArrowDown' ? 1 : -1;
        var next = select.selectedIndex + dir;
        while (next >= 0 && next < select.options.length && select.options[next].disabled) { next += dir; }
        if (next >= 0 && next < select.options.length) {
          commitIndex(select, next);
          refresh(select);
          var active = menu.querySelector('.sel-opt.on');
          if (active && active.scrollIntoView) { active.scrollIntoView({ block: 'nearest' }); }
        }
      } else if (key === 'Enter' || key === ' ') {
        event.preventDefault();
        if (wrap.classList.contains('open')) { openWrap = null; setOpen(wrap, false); }
        else { openWrap = wrap; setOpen(wrap, true); }
      } else if (key === 'Escape' || key === 'Tab') {
        if (wrap.classList.contains('open')) {
          if (key === 'Escape') { event.preventDefault(); }
          openWrap = null;
          setOpen(wrap, false);
          if (key === 'Escape') { trigger.focus(); }
        }
      } else if (key === 'Home' || key === 'End') {
        event.preventDefault();
        var first = key === 'Home' ? 0 : select.options.length - 1;
        commitIndex(select, first);
        refresh(select);
      }
    });

    select.addEventListener('change', function () { refresh(select); });
    refresh(select);
  }

  function enhanceAll(root) {
    if (!root || !root.querySelectorAll) { return; }
    var list = root.querySelectorAll('select');
    Array.prototype.forEach.call(list, enhance);
  }

  document.addEventListener('click', function (event) {
    if (!openWrap) { return; }
    var inside = event.target && event.target.closest && event.target.closest('.sel');
    if (inside === openWrap) { return; }
    closeOpen();
  }, true);

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') { closeOpen(); }
  });

  window.addEventListener('resize', closeOpen);

  var pending = false;
  function scheduleEnhance() {
    if (pending) { return; }
    pending = true;
    window.requestAnimationFrame(function () {
      pending = false;
      enhanceAll(document);
    });
  }
  if (window.MutationObserver) {
    new window.MutationObserver(function (mutations) {
      for (var i = 0; i < mutations.length; i += 1) {
        if (mutations[i].addedNodes && mutations[i].addedNodes.length) { scheduleEnhance(); break; }
      }
    }).observe(document.documentElement, { childList: true, subtree: true });
  }
  document.addEventListener('reset', function (event) {
    var form = event.target;
    window.setTimeout(function () { enhanceAll(form); }, 0);
  }, true);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { enhanceAll(document); });
  } else {
    enhanceAll(document);
  }

  window.HolderSelect = { enhance: enhance, enhanceAll: enhanceAll, refresh: refresh, close: closeOpen };
})();
