/* Holder Sfera — фоновый canvas-движок для анимированных тем и эффектов своей темы.
 * Рисует в fixed-canvas за контентом (z-index:-1), уважает prefers-reduced-motion и html.lite.
 * Скорость меняет только темп анимации, сила — только яркость/плотность. */
(function () {
  'use strict';

  var canvas = document.getElementById('bg-canvas');
  if (!canvas) { return; }
  var ctx = canvas.getContext && canvas.getContext('2d', { alpha: true });
  if (!ctx) { return; }

  var root = document.documentElement;
  var view = { w: 0, h: 0, dpr: 1 };
  var state = { kind: 'none', colors: ['#6aa8ff', '#a855f7', '#22d3ee'], strength: 0.75, speed: 1, light: false };
  var raf = 0, last = 0, clock = 0, running = false;
  var parts = [], stars = [], ripples = [];
  var ALLOWED = ['aurora', 'nebula', 'ocean', 'embers', 'stars', 'grid', 'rain', 'waves',
    'snow', 'matrix', 'sakura', 'fireflies', 'meteor', 'bubbles'];

  function reduced() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function hexToRgb(hex) {
    var m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!m) { return { r: 106, g: 168, b: 255 }; }
    var h = m[1];
    if (h.length === 3) { h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]; }
    var n = parseInt(h, 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }
  function rgba(hex, alpha) {
    var c = hexToRgb(hex);
    return 'rgba(' + c.r + ',' + c.g + ',' + c.b + ',' + Math.max(0, Math.min(1, alpha)).toFixed(3) + ')';
  }
  function mixRgb(a, b, t) {
    return {
      r: Math.round(a.r + (b.r - a.r) * t),
      g: Math.round(a.g + (b.g - a.g) * t),
      b: Math.round(a.b + (b.b - a.b) * t)
    };
  }
  function readVar(name, fallback) {
    var value = getComputedStyle(root).getPropertyValue(name).trim();
    return /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(value) ? value : fallback;
  }
  function opacity() {
    return Math.max(0.15, Math.min(1.5, state.strength * 1.15 + 0.1));
  }
  function rand(min, max) { return min + Math.random() * (max - min); }

  function resize() {
    view.dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    view.w = Math.max(1, window.innerWidth);
    view.h = Math.max(1, window.innerHeight);
    canvas.width = Math.round(view.w * view.dpr);
    canvas.height = Math.round(view.h * view.dpr);
    ctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0);
    initStuff();
  }

  function initStuff() {
    var kind = state.kind;
    parts = [];
    stars = [];
    ripples = [];
    if (kind === 'stars' || kind === 'nebula' || kind === 'meteor') { initStars(); }
    if (kind === 'embers') { initEmbers(); }
    if (kind === 'rain') { initRain(); }
    if (kind === 'snow') { initSnow(); }
    if (kind === 'sakura') { initPetals(); }
    if (kind === 'fireflies') { initFireflies(); }
    if (kind === 'bubbles') { initBubbles(); }
    if (kind === 'matrix') { initMatrix(); }
  }

  /* ---------- снег ---------- */
  function initSnow() {
    var count = Math.round(Math.min(240, Math.max(70, view.w * view.h / 14000)));
    for (var i = 0; i < count; i += 1) { parts.push(newFlake(true)); }
  }
  function newFlake(initial) {
    var depth = Math.random();
    return {
      x: Math.random() * view.w,
      y: initial ? Math.random() * view.h : rand(-30, -8),
      depth: depth, r: 1.2 + depth * 3.2,
      vy: 26 + depth * 70, sway: 16 + depth * 34,
      phase: Math.random() * Math.PI * 2, tw: 0.4 + Math.random() * 1.1
    };
  }
  function drawSnow(dt) {
    var w = view.w, h = view.h, t = clock, s = opacity(), cols = state.colors;
    var plain = state.light ? '#0f172a' : '#ffffff';
    for (var i = 0; i < parts.length; i += 1) {
      var p = parts[i];
      p.y += p.vy * dt * state.speed;
      p.x += (Math.sin(t * 0.0009 * p.tw + p.phase) * p.sway + 8) * dt * state.speed;
      if (p.y > h + 8) { parts[i] = newFlake(false); continue; }
      if (p.x > w + 20) { p.x = -10; }
      ctx.fillStyle = rgba(i % 5 === 0 ? cols[i % cols.length] : plain, (0.32 + 0.55 * p.depth) * s);
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  /* ---------- лепестки сакуры ---------- */
  function initPetals() {
    var count = Math.round(Math.min(95, Math.max(26, view.w * view.h / 32000)));
    for (var i = 0; i < count; i += 1) { parts.push(newPetal(true)); }
  }
  function newPetal(initial) {
    var depth = Math.random();
    return {
      x: rand(-20, view.w + 20),
      y: initial ? Math.random() * view.h : rand(-40, -12),
      depth: depth, r: 4 + depth * 7,
      vy: 34 + depth * 64, drift: 22 + depth * 40,
      phase: Math.random() * Math.PI * 2, spin: Math.random() * Math.PI * 2,
      spinV: (Math.random() - 0.5) * 2.4, wob: 0.5 + Math.random()
    };
  }
  function drawPetals(dt) {
    var w = view.w, h = view.h, t = clock, cols = state.colors, s = opacity();
    for (var i = 0; i < parts.length; i += 1) {
      var p = parts[i];
      p.y += p.vy * dt * state.speed;
      p.x += (Math.sin(t * 0.0012 * p.wob + p.phase) * p.drift + p.drift * 0.5) * dt * state.speed;
      p.spin += p.spinV * dt * state.speed;
      if (p.y > h + 24) { parts[i] = newPetal(false); continue; }
      if (p.x > w + 30) { p.x = -20; }
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.spin);
      ctx.fillStyle = rgba(cols[i % cols.length], (0.32 + 0.5 * p.depth) * s);
      ctx.beginPath();
      ctx.ellipse(0, 0, p.r, p.r * 0.55, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  }

  /* ---------- светлячки ---------- */
  function initFireflies() {
    var count = Math.round(26 + state.strength * 34);
    for (var i = 0; i < count; i += 1) {
      parts.push({
        x: Math.random() * view.w, y: Math.random() * view.h,
        r: rand(1.4, 3.2), phase: Math.random() * Math.PI * 2,
        tw: rand(0.5, 1.4), speed: rand(0.5, 1.4), vx: rand(-8, 8), vy: rand(-8, 8)
      });
    }
  }
  function drawFireflies(dt) {
    var w = view.w, h = view.h, t = clock, cols = state.colors, s = opacity();
    for (var i = 0; i < parts.length; i += 1) {
      var p = parts[i];
      var v = dt * state.speed * p.speed;
      p.x += (Math.sin(t * 0.00045 * p.tw + p.phase) * 16 + p.vx) * v;
      p.y += (Math.cos(t * 0.00038 * p.tw + p.phase * 1.3) * 14 + p.vy) * v;
      if (p.x < -20) { p.x = w + 10; } else if (p.x > w + 20) { p.x = -10; }
      if (p.y < -20) { p.y = h + 10; } else if (p.y > h + 20) { p.y = -10; }
      var flick = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 0.0026 * p.tw + p.phase));
      var col = cols[i % cols.length];
      ctx.fillStyle = rgba(col, 0.12 * flick * s);
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r * 7, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = rgba(col, 0.3 * flick * s);
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r * 2.6, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = rgba('#ffffff', 0.85 * flick * s);
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r * 0.8, 0, Math.PI * 2); ctx.fill();
    }
  }

  /* ---------- пузыри ---------- */
  function initBubbles() {
    var count = Math.round(18 + state.strength * 22);
    for (var i = 0; i < count; i += 1) { parts.push(newBubble(true)); }
  }
  function newBubble(initial) {
    var depth = Math.random();
    return {
      x: Math.random() * view.w, y: initial ? Math.random() * view.h : view.h + rand(10, 60),
      depth: depth, r: 4 + depth * 18, vy: 16 + depth * 44,
      phase: Math.random() * Math.PI * 2, wob: 0.6 + Math.random()
    };
  }
  function drawBubbles(dt) {
    var w = view.w, h = view.h, t = clock, cols = state.colors, s = opacity();
    for (var i = 0; i < parts.length; i += 1) {
      var p = parts[i];
      p.y -= p.vy * dt * state.speed;
      p.x += Math.sin(t * 0.0012 * p.wob + p.phase) * 18 * dt * state.speed;
      if (p.y < -30) { parts[i] = newBubble(false); continue; }
      var col = cols[i % cols.length];
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = rgba(col, 0.05 * s);
      ctx.fill();
      ctx.strokeStyle = rgba(col, 0.36 * s);
      ctx.lineWidth = 1.1;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(p.x - p.r * 0.32, p.y - p.r * 0.32, p.r * 0.24, 0, Math.PI * 2);
      ctx.fillStyle = rgba('#ffffff', 0.55 * s);
      ctx.fill();
    }
  }

  /* ---------- метеоры ---------- */
  var meteorNext = 0;
  function drawMeteor(dt) {
    var w = view.w, h = view.h, cols = state.colors, s = opacity(), t = clock;
    drawStars(dt, 0.75);
    meteorNext -= dt * state.speed;
    if (meteorNext <= 0 && parts.length < 4) {
      meteorNext = rand(1.1, 3.2);
      var fromLeft = Math.random() < 0.5;
      parts.push({
        x: fromLeft ? rand(-40, w * 0.45) : rand(w * 0.55, w + 40),
        y: rand(-30, h * 0.35),
        vx: (fromLeft ? 1 : -1) * rand(320, 520),
        vy: rand(200, 340),
        len: rand(90, 170), life: 1, age: rand(0.5, 1.4)
      });
    }
    for (var i = parts.length - 1; i >= 0; i -= 1) {
      var m = parts[i];
      m.x += m.vx * dt * state.speed;
      m.y += m.vy * dt * state.speed;
      m.age -= dt * state.speed;
      if (m.age <= 0 || m.x < -200 || m.x > w + 200 || m.y > h + 200) { parts.splice(i, 1); continue; }
      var speedLen = Math.sqrt(m.vx * m.vx + m.vy * m.vy) || 1;
      var tx = m.x - m.vx / speedLen * m.len;
      var ty = m.y - m.vy / speedLen * m.len;
      var grd = ctx.createLinearGradient(m.x, m.y, tx, ty);
      grd.addColorStop(0, rgba('#ffffff', 0.9 * s));
      grd.addColorStop(0.25, rgba(cols[i % cols.length], 0.7 * s));
      grd.addColorStop(1, rgba(cols[i % cols.length], 0));
      ctx.strokeStyle = grd;
      ctx.lineWidth = 2;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(m.x, m.y);
      ctx.lineTo(tx, ty);
      ctx.stroke();
    }
  }

  /* ---------- цифровой дождь (матрица) ---------- */
  var matrixCols = [];
  var MATRIX_GLYPHS = 'アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン0123456789ABCDEFXZ#$%&*+=<>/?';
  function initMatrix() {
    matrixCols = [];
    var step = 22;
    var cols = Math.ceil(view.w / step) + 1;
    for (var i = 0; i < cols; i += 1) {
      matrixCols.push({
        x: i * step + 4,
        y: rand(-view.h, view.h),
        speed: rand(140, 360),
        trail: Math.round(rand(8, 22)),
        seed: Math.random() * 1000
      });
    }
  }
  function drawMatrix(dt) {
    var w = view.w, h = view.h, t = clock, s = opacity(), cols = state.colors;
    var fontSize = 16;
    ctx.font = '600 ' + fontSize + 'px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
    ctx.textBaseline = 'top';
    for (var i = 0; i < matrixCols.length; i += 1) {
      var col = matrixCols[i];
      col.y += col.speed * dt * state.speed;
      if (col.y > h + col.trail * fontSize + 40) {
        col.y = rand(-view.h * 0.9, -fontSize * 4);
        col.speed = rand(140, 360);
        col.trail = Math.round(rand(8, 22));
      }
      var headRow = Math.floor(col.y / fontSize);
      for (var k = 0; k < col.trail; k += 1) {
        var yPos = col.y - k * fontSize;
        if (yPos < -fontSize || yPos > h + fontSize) { continue; }
        var gi = Math.abs(Math.floor(col.seed + (headRow - k) * 7.3 + i * 3.1)) % MATRIX_GLYPHS.length;
        var ch = MATRIX_GLYPHS.charAt(gi);
        var alpha = Math.pow(1 - k / col.trail, 1.5) * (k === 0 ? 1 : 0.72) * s;
        ctx.fillStyle = k === 0 ? rgba('#ffffff', Math.min(1, alpha)) : rgba(cols[k % cols.length], Math.min(1, alpha * 0.9));
        ctx.fillText(ch, col.x, yPos);
      }
    }
  }

  /* ---------- звёзды ---------- */
  function initStars() {
    var count = Math.round(Math.min(280, Math.max(90, view.w * view.h / 9000)));
    for (var i = 0; i < count; i += 1) {
      stars.push({
        x: Math.random() * view.w, y: Math.random() * view.h,
        r: 0.4 + Math.random() * 1.7, p: Math.random() * Math.PI * 2,
        tw: 0.5 + Math.random() * 1.8, drift: 0.2 + Math.random() * 1.2
      });
    }
  }
  function drawStars(dt, alphaMul) {
    var w = view.w, h = view.h, t = clock;
    var plain = state.light ? '#0f172a' : '#ffffff';
    var accent = state.colors[0];
    var s = opacity() * (alphaMul || 1);
    var move = dt * 5 * state.speed;
    for (var i = 0; i < stars.length; i += 1) {
      var st = stars[i];
      st.y -= st.drift * move;
      if (st.y < -4) { st.y += h + 8; st.x = Math.random() * w; }
      var a = (0.3 + 0.6 * (0.5 + 0.5 * Math.sin(t * 0.0018 * st.tw + st.p))) * s;
      ctx.fillStyle = rgba(st.r > 1.25 ? accent : plain, a);
      ctx.beginPath();
      ctx.arc(st.x, st.y, st.r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  /* ---------- искры / угли ---------- */
  function initEmbers() {
    var count = Math.round(55 + state.strength * 55);
    for (var i = 0; i < count; i += 1) { parts.push(newEmber(true)); }
  }
  function newEmber(initial) {
    return {
      x: Math.random() * view.w,
      y: initial ? Math.random() * view.h : view.h + rand(10, 40),
      r: rand(1, 3),
      vy: rand(22, 74), vx: rand(-16, 16),
      phase: Math.random() * Math.PI * 2, tw: rand(0.8, 2.2)
    };
  }
  function drawEmbers(dt) {
    var w = view.w, h = view.h, cols = state.colors, s = opacity(), t = clock;
    // дышащее свечение снизу
    var pulse = 0.72 + 0.28 * Math.sin(t * 0.0015);
    var g = ctx.createLinearGradient(0, h, 0, h * 0.42);
    g.addColorStop(0, rgba(cols[0], 0.34 * s * pulse));
    g.addColorStop(0.5, rgba(cols[1], 0.10 * s * pulse));
    g.addColorStop(1, rgba(cols[0], 0));
    ctx.fillStyle = g;
    ctx.fillRect(0, h * 0.42, w, h * 0.58);
    for (var i = 0; i < parts.length; i += 1) {
      var p = parts[i];
      var v = state.speed;
      p.y -= p.vy * dt * v;
      p.x += (p.vx + Math.sin(t * 0.001 * p.tw + p.phase) * 16) * dt * v;
      if (p.y < -20) { parts[i] = newEmber(false); p = parts[i]; }
      var flick = 0.5 + 0.5 * Math.sin(t * 0.004 * p.tw + p.phase);
      var alpha = (0.3 + 0.55 * flick) * s;
      var col = cols[i % cols.length];
      ctx.fillStyle = rgba(col, alpha * 0.16);
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r * 3.4, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = rgba(col, Math.min(1, alpha));
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill();
    }
  }

  /* ---------- дождь ---------- */
  function initRain() {
    var count = Math.round(Math.min(330, Math.max(140, view.w * view.h / 4300)));
    for (var i = 0; i < count; i += 1) { parts.push(newDrop(true)); }
  }
  function newDrop(initial) {
    var depth = Math.random();
    return {
      x: rand(-60, view.w + 180),
      y: initial ? rand(-view.h, view.h) : rand(-90, -10),
      depth: depth,
      len: 10 + depth * 26,
      speed: 640 + depth * 820,
      weight: 0.6 + depth * 1.25,
      alpha: 0.12 + depth * 0.46
    };
  }
  function drawRain(dt) {
    var w = view.w, h = view.h, s = opacity();
    var base = hexToRgb(state.light ? '#0f172a' : '#ffffff');
    var col = mixRgb(base, hexToRgb(state.colors[0]), 0.38);
    var colText = col.r + ',' + col.g + ',' + col.b;
    var slant = 0.19;
    ctx.lineCap = 'round';
    for (var i = 0; i < parts.length; i += 1) {
      var d = parts[i];
      var v = d.speed * state.speed;
      d.y += v * dt;
      d.x -= v * slant * dt;
      if (d.y > h + d.len + 4) {
        if (d.depth > 0.35 && Math.random() < 0.22) {
          ripples.push({ x: d.x + d.len * slant, y: rand(h * 0.86, h * 0.985), r: 0.5, life: 1, size: rand(5, 13) });
        }
        parts[i] = newDrop(false);
        continue;
      }
      var a = d.alpha * s * 1.25;
      if (a <= 0.01) { continue; }
      ctx.strokeStyle = 'rgba(' + colText + ',' + Math.min(1, a).toFixed(3) + ')';
      ctx.lineWidth = d.weight;
      ctx.beginPath();
      ctx.moveTo(d.x, d.y);
      ctx.lineTo(d.x - d.len * slant, d.y + d.len);
      ctx.stroke();
    }
    // круги на «земле» от капель
    for (var j = ripples.length - 1; j >= 0; j -= 1) {
      var rp = ripples[j];
      rp.life -= dt * 2.4 * state.speed;
      if (rp.life <= 0) { ripples.splice(j, 1); continue; }
      rp.r += dt * state.speed * 34;
      ctx.strokeStyle = 'rgba(' + colText + ',' + (0.3 * rp.life * s).toFixed(3) + ')';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.ellipse(rp.x, rp.y, Math.min(rp.size, rp.r), Math.min(rp.size, rp.r) * 0.32, 0, 0, Math.PI * 2);
      ctx.stroke();
    }
  }

  /* ---------- волны (океан и свой эффект) ---------- */
  function drawWaves() {
    var w = view.w, h = view.h, cols = state.colors, s = opacity(), t = clock;
    for (var layer = 0; layer < 3; layer += 1) {
      var col = cols[layer % cols.length];
      var base = h * (0.7 + layer * 0.075);
      var amp = h * (0.035 + layer * 0.022);
      var phase = t * 0.0011 * (layer + 1) * 0.7 + layer * 2.1;
      var freq = 0.0026 * (layer + 1) * 0.85;
      ctx.beginPath();
      ctx.moveTo(0, base);
      for (var x = 0; x <= w + 16; x += 16) {
        var y = base + Math.sin(x * freq + phase) * amp + Math.sin(x * freq * 1.8 - phase * 1.25) * amp * 0.42;
        ctx.lineTo(x, y);
      }
      ctx.lineTo(w, h);
      ctx.lineTo(0, h);
      ctx.closePath();
      var g = ctx.createLinearGradient(0, base - amp, 0, h);
      g.addColorStop(0, rgba(col, 0.34 * s));
      g.addColorStop(0.5, rgba(col, 0.14 * s));
      g.addColorStop(1, rgba(col, 0.04 * s));
      ctx.fillStyle = g;
      ctx.fill();
    }
  }

  /* ---------- сетка ---------- */
  function drawGrid() {
    var w = view.w, h = view.h, t = clock, s = opacity(), cols = state.colors;
    var horizon = h * 0.54, cx = w / 2;
    var glow = ctx.createLinearGradient(0, horizon - h * 0.24, 0, horizon + 8);
    glow.addColorStop(0, rgba(cols[1], 0));
    glow.addColorStop(0.72, rgba(cols[1], 0.16 * s));
    glow.addColorStop(1, rgba(cols[0], 0.34 * s));
    ctx.fillStyle = glow;
    ctx.fillRect(0, horizon - h * 0.24, w, h * 0.24 + 8);
    ctx.lineWidth = 1.1;
    ctx.strokeStyle = rgba(cols[0], 0.3 * s);
    ctx.beginPath();
    for (var i = -12; i <= 12; i += 1) {
      ctx.moveTo(cx + i * (w * 0.105), h + 40);
      ctx.lineTo(cx + i * (w * 0.105) * 0.035, horizon);
    }
    ctx.stroke();
    var lines = 13;
    var shift = (t * 0.00016 * state.speed) % 1;
    for (var j = 0; j < lines; j += 1) {
      var p = (j + shift) / lines;
      var y = horizon + (h - horizon) * Math.pow(p, 2.1);
      ctx.strokeStyle = rgba(cols[0], (0.1 + 0.5 * p) * s);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
  }

  /* ---------- аврора: вертикальные шторы-ленты ---------- */
  function drawAurora() {
    var w = view.w, h = view.h, cols = state.colors, s = opacity(), t = clock;
    ctx.globalCompositeOperation = 'lighter';
    for (var i = 0; i < 5; i += 1) {
      var col = cols[i % cols.length];
      var base = h * (0.12 + i * 0.105);
      var amp = h * (0.045 + 0.02 * i);
      var phase = t * 0.0011 * (0.7 + 0.22 * i) + i * 1.7;
      var freq = 0.0011 * (0.8 + 0.25 * i);
      ctx.beginPath();
      ctx.moveTo(-10, base);
      for (var x = -10; x <= w + 20; x += 22) {
        var y = base + Math.sin(x * freq + phase) * amp + Math.sin(x * freq * 2.4 - phase * 1.35 + i) * amp * 0.45;
        ctx.lineTo(x, y);
      }
      ctx.lineTo(w + 20, base + h * 0.5);
      ctx.lineTo(-10, base + h * 0.5);
      ctx.closePath();
      var g = ctx.createLinearGradient(0, base - amp, 0, base + h * 0.46);
      g.addColorStop(0, rgba(col, 0));
      g.addColorStop(0.16, rgba(col, Math.min(1, 0.42 * s)));
      g.addColorStop(0.5, rgba(cols[(i + 1) % cols.length], Math.min(1, 0.16 * s)));
      g.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = g;
      ctx.fill();
    }
    ctx.globalCompositeOperation = 'source-over';
  }

  /* ---------- небула: облака туманности + мерцающие звёзды ---------- */
  function drawNebula(dt) {
    var w = view.w, h = view.h, cols = state.colors, s = opacity(), t = clock;
    ctx.globalCompositeOperation = 'lighter';
    for (var i = 0; i < 5; i += 1) {
      var col = cols[i % cols.length];
      var px = w * (0.5 + 0.4 * Math.sin(t * 0.00009 * (i + 1) + i * 1.9));
      var py = h * (0.5 + 0.36 * Math.cos(t * 0.00008 * (i + 2) + i * 1.3));
      var rad = Math.max(w, h) * (0.26 + 0.05 * (i % 3));
      var g = ctx.createRadialGradient(px, py, 0, px, py, rad);
      g.addColorStop(0, rgba(col, Math.min(1, 0.33 * s)));
      g.addColorStop(0.45, rgba(col, Math.min(1, 0.12 * s)));
      g.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    }
    ctx.globalCompositeOperation = 'source-over';
    drawStars(dt, 1.15);
  }

  function draw(dt) {
    ctx.clearRect(0, 0, view.w, view.h);
    switch (state.kind) {
      case 'aurora': drawAurora(); break;
      case 'nebula': drawNebula(dt); break;
      case 'ocean': drawWaves(); break;
      case 'embers': drawEmbers(dt); break;
      case 'waves': drawWaves(); break;
      case 'stars': drawStars(dt, 1); break;
      case 'grid': drawGrid(); break;
      case 'rain': drawRain(dt); break;
      case 'snow': drawSnow(dt); break;
      case 'sakura': drawPetals(dt); break;
      case 'fireflies': drawFireflies(dt); break;
      case 'bubbles': drawBubbles(dt); break;
      case 'meteor': drawMeteor(dt); break;
      case 'matrix': drawMatrix(dt); break;
      default: break;
    }
  }

  function frame(ts) {
    if (!running) { return; }
    raf = window.requestAnimationFrame(frame);
    if (document.hidden) { last = ts; return; }
    var dt = last ? Math.min(0.05, (ts - last) / 1000) : 0.016;
    last = ts;
    clock += dt * 1000;
    draw(dt);
  }

  function start() {
    if (running) { return; }
    running = true;
    last = 0;
    raf = window.requestAnimationFrame(frame);
  }
  function stop() {
    running = false;
    if (raf) { window.cancelAnimationFrame(raf); raf = 0; }
  }

  function set(opts) {
    opts = opts || {};
    var kind = String(opts.kind || 'none');
    state.kind = ALLOWED.indexOf(kind) !== -1 ? kind : 'none';
    state.strength = Math.max(0.05, Math.min(1.5, Number(opts.strength) || 0.75));
    state.speed = Math.max(0.1, Math.min(4, Number(opts.speed) || 1));
    state.light = !!opts.light;
    state.colors = [
      readVar('--fx-a', '#6aa8ff'),
      readVar('--fx-b', '#a855f7'),
      readVar('--fx-c', '#22d3ee')
    ];
    if (state.kind === 'none') {
      root.classList.remove('bgfx-on');
      stop();
      ctx.clearRect(0, 0, view.w || 1, view.h || 1);
      return;
    }
    root.classList.add('bgfx-on');
    resize();
    if (reduced() || root.classList.contains('lite')) {
      // Без анимации, но со статичным кадром темы/эффекта.
      draw(0);
      stop();
      return;
    }
    start();
  }

  var resizeTimer = 0;
  window.addEventListener('resize', function () {
    if (!running && state.kind === 'none') { return; }
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      if (state.kind !== 'none' && root.classList.contains('bgfx-on')) {
        resize();
        if (!running) { draw(0); }
      }
    }, 120);
  });
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && running) { last = 0; }
  });
  if (window.matchMedia) {
    var mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    var lastOpts = { kind: 'none' };
    var origSet = set;
    set = function (opts) { lastOpts = opts || {}; origSet(opts); };
    var onChange = function () { set(lastOpts); };
    if (mq.addEventListener) { mq.addEventListener('change', onChange); }
    else if (mq.addListener) { mq.addListener(onChange); }
  }

  window.BGFX = { set: set };
})();
