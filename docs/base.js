/* Scroll drives one disc through the page. Each section is a scene: a hold (its own progress) and a crossing into the next. */
(() => {
'use strict';
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const root = document.documentElement, I18N = JSON.parse($('#i18n').textContent);
const still = matchMedia('(prefers-reduced-motion:reduce)'), fine = matchMedia('(hover:hover) and (pointer:fine)');
root.classList.add('js');
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), lerp = (a, b, t) => a + (b - a) * t, ss = (a, b, x) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };

// ---------- words that light up one by one
const lit = $('.lit .pin p'), words = [];
{
  const s = lit.textContent, lang = root.lang; let parts;
  if (lang.startsWith('zh') && window.Intl && Intl.Segmenter) parts = [...new Intl.Segmenter('zh', {granularity: 'word'}).segment(s)].map((x) => x.segment);
  else parts = s.match(/\S+\s*/g);
  const out = []; for (const p of parts) { if (out.length && /^[，。；：、！？,.;:]+$/.test(p)) out[out.length - 1] += p; else out.push(p); }
  lit.textContent = ''; const full = document.createElement('span'); full.className = 'sr'; full.textContent = s; lit.append(full);
  for (const p of out) { const e = document.createElement('span'); e.textContent = p; e.setAttribute('aria-hidden', 'true'); lit.append(e); words.push(e); }
}
let litN = -1;
function light(p) { const n = Math.round(clamp(p) * words.length); if (n === litN) return; litN = n; words.forEach((w, i) => { w.classList.toggle('on', i < n); w.classList.toggle('hot', i >= n - 2 && i < n && n < words.length); }); }

// ---------- arrivals, decoded lines, counters
const scramble = (e) => { const s = e.dataset.s || (e.dataset.s = e.textContent), pool = /[\u3131-\ud7a3\u4e00-\u9fff]/.test(s) ? [...new Set(I18N.pool)] : [...'ABCDEFGHKMNRSTXYZ0123456789#/+-']; e.setAttribute('aria-label', s); let k = 0; const n = [...s].length, id = setInterval(() => { k += .55; e.textContent = [...s].map((c, i) => i < k || c === ' ' ? c : pool[Math.random() * pool.length | 0]).join(''); if (k > n) { clearInterval(id); e.textContent = s; } }, 34); };
const count = (e) => { const s = e.dataset.v, v = parseFloat(s.replace('−', '-')), t0 = performance.now(), f = (t) => { const p = 1 - Math.pow(1 - clamp((t - t0) / 1500), 4); e.firstChild.data = (v < 0 ? '−' : '') + Math.abs(v * p).toFixed(1); if (p < 1) requestAnimationFrame(f); }; f(t0); };
const io = new IntersectionObserver((es) => es.forEach((x) => { if (!x.isIntersecting) return; io.unobserve(x.target); x.target.classList.add('in'); if (still.matches || root.classList.contains('paused')) return; $$('[data-x]', x.target).forEach((e, i) => setTimeout(scramble, i * 130, e)); $$('[data-v]', x.target).forEach(count); }), {threshold: .35});
$$('.pin,.fine').forEach((e) => io.observe(e));

// ---------- buttons lean toward the pointer
if (fine.matches && !still.matches) $$('.btn').forEach((b) => { b.addEventListener('pointermove', (e) => { const r = b.getBoundingClientRect(); b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .16}px,${(e.clientY - r.top - r.height / 2) * .28}px)`; }); b.addEventListener('pointerleave', () => { b.style.transform = ''; }); });

// ---------- flip dots at the very end
{
  const c = $('#flip'), x = c.getContext('2d'); let cols = 0, rows = 17, on = null, st = null, cs = 0, seen = false, px = -99, py = -99, t0 = 0;
  const lay = () => { const w = c.parentElement.clientWidth - 2 * parseFloat(getComputedStyle(c.parentElement).paddingLeft), d = Math.min(2, devicePixelRatio || 1); cols = w < 700 ? 74 : 104; cs = w / cols; rows = w < 700 ? 15 : 19; c.width = Math.round(w * d); c.height = Math.round(rows * cs * d); c.style.aspectRatio = `${c.width}/${c.height}`; x.setTransform(d, 0, 0, d, 0, 0);
    const o = document.createElement('canvas'); o.width = cols; o.height = rows; const y = o.getContext('2d', {willReadFrequently: true}); y.fillStyle = '#fff'; y.textAlign = 'center'; y.textBaseline = 'middle'; let f = rows * 1.02; do { y.font = `700 ${f}px G,Arial,sans-serif`; f -= .5; } while (y.measureText('suno-producer').width > cols - 4); y.fillText('suno-producer', cols / 2, rows / 2 - .3); const a = y.getImageData(0, 0, cols, rows).data; on = new Float32Array(cols * rows).map((_, i) => a[i * 4 + 3] > 118 ? 1 : 0); st = new Float32Array(cols * rows); };
  const draw = (t) => { const w = cols * cs; x.clearRect(0, 0, w, rows * cs); for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) { const k = j * cols + i; const wave = (t - t0) / 1000 * 70 - i - j * 1.5; let go = wave > 0 ? on[k] : 0; const d = Math.hypot(i - px, j - py); if (d < 4.2) go = 1 - go; st[k] += (go - st[k]) * (still.matches ? 1 : .16); const v = st[k], sq = Math.abs(v - .5) * 2, X = (i + .5) * cs, Y = (j + .5) * cs; x.fillStyle = v > .5 ? (d < 4.2 ? '#ff7a33' : '#e8ebef') : '#1d2024'; x.beginPath(); x.ellipse(X, Y, cs * .36, cs * .36 * Math.max(.12, sq), 0, 0, 7); x.fill(); } };
  const loop = (t) => { if (!seen) return; if (!root.classList.contains('paused')) draw(t); if (!still.matches) requestAnimationFrame(loop); };
  c.addEventListener('pointermove', (e) => { const r = c.getBoundingClientRect(); px = (e.clientX - r.left) / r.width * cols; py = (e.clientY - r.top) / r.height * rows; }); c.addEventListener('pointerleave', () => { px = py = -99; });
  (document.fonts ? document.fonts.ready : Promise.resolve()).then(() => { lay(); new IntersectionObserver(([e]) => { const was = seen; seen = e.isIntersecting; if (seen && !was) { t0 = still.matches ? -1e6 : performance.now(); requestAnimationFrame(loop); } }).observe(c); addEventListener('resize', lay); });
}

// ---------- the stage
const canvas = $('#stage'), E = window.MetalEngine && MetalEngine(canvas, {text: I18N.style});
const secs = $$('.s'), names = secs.map((s) => s.dataset.s), ix = Object.fromEntries(names.map((n, i) => [n, i]));
let tops = [], VW = 0, VH = 0, A = 1.78, tall = false, scroll = scrollY, shown = scrollY;
const measure = () => { VW = innerWidth; VH = innerHeight; A = Math.max(VW, VH) / Math.min(VW, VH); tall = VW <= VH || VW <= 820; if (tall && VW > VH) tall = VW <= 820; tops = secs.map((s) => [s.offsetTop, s.offsetHeight]); };
const portrait = () => VW <= VH;

const plain = () => { root.classList.add('nogl'); const f = () => { measure(); const t = tops[ix.lit]; light((scrollY - t[0]) / (t[1] - VH) * 1.15); }; addEventListener('scroll', f, {passive: true}); addEventListener('resize', f); f(); };
if (!E) { plain(); return; }
E.setStems(window.STEMS);
const DIM = I18N.dims, KO_EN = !root.lang.startsWith('zh'), counts = ATOMS.map((a) => a.length);
const over = $('.over'), add = (cls, html) => { const e = document.createElement('div'); e.className = cls; e.innerHTML = html; over.append(e); return e; };
const MARK = [[-.62, .30], [-.30, -.60], [.12, .66], [.50, -.36], [.78, .30]];
const axis = DIM.map((d) => add('axis', d)), lanes = I18N.stems.map((d) => add('lane', d)), tag = add('tag', ''), marks = MARK.map((_, i) => add('mark', `<b>${i + 1}</b>`)), checks = $$('.meas li');
let atomL = null, laneL = null, picked = -1;
const px2 = (x, y) => [(x * Math.min(VW, VH) + VW) / 2, (VH - y * Math.min(VW, VH)) / 2];
function layout() {
  measure(); fitDiscs(); const p = portrait(), m = p ? 1 : A, M = p ? A : 1;                                    // half width, half height in units
  let q = Math.min(2, devicePixelRatio || 1); const cap = VW < 900 ? 1.5e6 : 3.2e6; q = Math.min(q, Math.sqrt(cap / (VW * VH))); q = Math.max(q, .75); E.size(VW, VH, q, qual);
  const g = Math.max(.055, 2 * parseFloat(getComputedStyle($('.nav')).paddingLeft) / Math.min(VW, VH));
  atomL = E.layoutAtoms(counts, p ? {x0: -.96, x1: .96, y0: .10 * M, y1: .84 * M} : {x0: -m * .13, x1: m - g, y0: -.80, y1: .62});
  laneL = E.layoutLanes(p ? {x0: -.74, x1: .96, y0: .10 * M, y1: .80 * M} : {x0: -m + g + .26, x1: m - g, y0: -.90, y1: .18}, [0, 1, 2, 3, 4, 5, 6]);
  axis.forEach((e, i) => { const [x, y] = px2(atomL.bars[i][0], (p ? .10 * M : -.80)); e.style.transform = p && I18N.dims.join('').length > 34 ? `translate(${x - 5}px,${y + 8}px) rotate(38deg)` : `translate(calc(${x}px - 50%),${y + 12}px)`; e.style.transformOrigin = '0 0'; });
  const q1 = $('.lines h2'), q2 = $('.lines ul'); lineY = (VH - (q1.offsetTop + q1.offsetHeight + q2.offsetTop)) / Math.min(VW, VH);
  lanes.forEach((e, i) => { const [x, y] = px2(p ? -.96 : -m + g, laneL.rows[i]); e.style.transform = `translate(${x}px,calc(${y}px - 50%))`; });
}
const fitDiscs = () => { fit = {}; flow = {}; if (!portrait()) return; for (const n of ['write', 'pick', 'sketch', 'split', 'fix', 'join', 'measure', 'together']) { const p = $('.pin', secs[ix[n]]), b = $('.brow', p), t = b.getBoundingClientRect().top - p.getBoundingClientRect().top - 14, a = 62, s = Math.min(.90, (t - a) / VW / .95); fit[n] = {scale: Math.max(.28, s), y: (VH - (t + a)) / VW}; flow[n] = getComputedStyle(p).position === 'relative'; } };
let qual = 1, lineY = .1, tail = 0;

// camera helper: where a point of the disc lands on screen, and the way back
const proj = (s, X, Z) => { const c = Math.cos(s.pitch), n = Math.sin(s.pitch), D = s.dist, y = s.thick || .05, qz = -(n * (y - n * D)) - c * (Z - c * D), qx = X, qy = c * (y - n * D) - n * (Z - c * D), k = D / qz; return [qx * k * s.scale + s.x, qy * k * s.scale + s.y]; };
const unproj = (s, x, y) => { const c = Math.cos(s.pitch), n = Math.sin(s.pitch), D = s.dist, a = (x - s.x) / s.scale, b = (y - s.y) / s.scale; const d = [a, -n * D + c * b, -c * D - n * b], t = (.05 - n * D) / d[1]; return [a * t, c * D + d[2] * t]; };

// ---------- scenes. h is the hold, 0 to 1
const at = (L, P) => portrait() ? P(A) : L(A);
const R = {
  hero: (h) => ({pitch: .62 + .04 * h, scale: at(() => 1.30, () => 1.10), x: 0, y: at(() => -.76, (a) => lerp(-.46, -.40, h) * a), amp: .062 * (1 - ss(.15, .75, h)), groove: ss(.45, .95, h), thick: .05, spin: 0, gain: 1, env: 0}),
  lit: (h) => ({pitch: .40 + .06 * h, scale: at(() => 3.7, () => 3.4), x: at(() => .5, () => .3), y: at(() => -1.12 + .1 * h, (a) => -.62 * a), gain: .30, env: .5 * h, spin: .7}),
  write: (h) => ({pitch: 1.02 + .1 * h, scale: at(() => .90, () => .90), x: at((a) => .53 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'type', b: 'type', spin: 1.2 + h * .5, env: -.5 + h * 1.1, gain: 1.05}),
  pick: (h) => ({pitch: .95, scale: at(() => .85, () => .85), x: at((a) => .42 * a, () => 0), y: at(() => 0, (a) => .43 * a), fade: 0, bits: 1, s0: 'home', s1: 'atoms', p: 1, spin: 2}),
  sketch: (h) => ({pitch: 1.08, scale: at(() => .90, () => .90), x: at((a) => -.54 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'pencil', b: 'metal', mask: 'sweep', mix: ss(.60, .97, h), draw: lerp(.12, 1, ss(0, .52, h)), spin: 2.4, env: h * .5}),
  split: (h) => ({pitch: .80, scale: at(() => .70, () => .80), x: 0, y: at(() => -.30, (a) => .43 * a), fade: 0, bits: 1, s0: 'burst', s1: 'lanes', p: ss(0, .40, h), spin: 3, stag: .7}),
  fix: (h) => ({pitch: 1.16, scale: at(() => 1.16, () => .94), x: at((a) => .68 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'metal', b: 'xray', mask: 'lens', mix: .5, lr: lerp(.40, 2.7, ss(.72, 1, h)), spin: 3.4 + h * .3, env: .2}),
  join: (h) => ({pitch: 1.30, scale: at((a) => Math.min(.72, .36 * a), () => .74), x: at((a) => .03 * a, () => 0), y: at(() => -.03, (a) => .50 * a), a: 'metal', b: 'metal', spin: 4.2 + h * 1.2, env: h * .9, play: .1 + h * .8, heat: 1.2}),
  measure: (h) => { const k = h * 3, i = Math.min(2, Math.floor(k)), L = ['metal', 'dither', 'contour', 'metal'], f = ss(.12, .88, k - i); return {pitch: 1.02, scale: at(() => .90, () => .90), x: at((a) => -.54 * a, () => 0), y: at(() => -.02, (a) => .43 * a), a: L[i], b: L[i + 1], mask: 'scan', mix: f, spin: 5.4, env: .3 + h * .3}; },
  together: (h) => ({pitch: .98, scale: at(() => .92, () => .90), x: at((a) => .54 * a, () => 0), y: at(() => -.02, (a) => .43 * a), a: 'metal', b: 'metal', wedge: ss(.05, .55, h), draw: ss(.12, .8, h), spin: 5.55 + h * .12, env: -.2 + h * .3}),
  lines: (h) => ({pitch: .035, scale: at((a) => 1.25 * Math.min(1.25, a / 1.6), () => .92), x: 0, y: lineY, a: 'metal', b: 'metal', spin: 6, env: h * 1.6, hot: 1.6, gain: 1.7, bloom: 1.6, wedge: 0}),
  start: (h) => ({pitch: .50, scale: at(() => lerp(1.30, .84, tail), () => lerp(1.02, .92, tail)), x: 0, y: at(() => lerp(-1.10, .42, tail), (a) => lerp(-.90, .22, tail) * a), amp: .05, groove: 0, spin: 6.2, env: 0}),
};
const D0 = {pitch: .6, dist: 3.4, scale: .9, x: 0, y: 0, amp: 0, groove: 1, thick: .05, spin: 0, gain: 1, env: 0, hot: 1, heat: 1, bloom: 1, fade: 1, bits: 0, wedge: 0, draw: 1, play: .3, lr: .4, a: 'metal', b: 'metal', mask: 'fade', mix: 0, s0: 'home', s1: 'home', p: 0, swirl: 0, stag: .7, warp: 0};
// upright screens: the disc takes whatever room is left above the words of that section
let fit = {}, flow = {};
const scene = (n, h) => { const o = Object.assign({}, D0, R[n](h), portrait() ? fit[n] : null); if (flow[n] && portrait()) o.y += 2 * Math.max(0, shown - tops[ix[n]][0]) / VW; return o; };
// crossings: t from 0 to 1 while one text leaves and the next arrives
const X = {
  lit: (t) => ({a: 'metal', b: 'type', mask: 'burst', mix: clamp((t - .30) / .62), bits: 0}),
  write: (t) => t < .5 ? {a: 'type', b: 'none', mask: 'pixel', mix: clamp((t - .06) / .40), bits: ss(.02, .34, t), s0: 'home', s1: 'home', p: 0, fade: 1} : {fade: 0, bits: 1, s0: 'home', s1: 'atoms', p: clamp((t - .46) / .54)},
  pick: (t) => ({fade: ss(.55, .85, t), bits: 1 - ss(.66, .96, t), s0: 'atoms', s1: 'home', p: clamp(t / .74), swirl: .55, a: 'pencil', b: 'pencil', mix: 0, draw: lerp(0, .12, ss(.6, 1, t))}),
  sketch: (t) => t < .42 ? {a: 'metal', b: 'metal', fade: 1, bits: 0} : {a: 'metal', b: 'none', mask: 'burst', mix: clamp((t - .42) / .22), fade: 1, bits: 1, s0: 'home', s1: 'burst', p: clamp((t - .44) / .56), stag: .5},
  split: (t) => ({s0: 'lanes', s1: 'home', p: clamp(t / .80), swirl: 1.15, bits: 1 - ss(.76, .98, t), fade: ss(.70, .92, t), a: 'metal', b: 'xray', mask: 'lens', mix: .5, lr: .40 * ss(.86, 1, t)}),
  fix: (t) => ({a: 'xray', b: 'metal', mask: 'vortex', mix: clamp((t - .28) / .62), warp: 1.1 * Math.sin(Math.PI * clamp((t - .05) / .9)) ** 1.5}),
  join: () => ({a: 'metal', b: 'metal', mix: 0}),
  measure: () => ({a: 'metal', b: 'metal', mix: 0}),
  together: (t) => ({wedge: 1 - ss(0, .45, t), a: 'metal', b: 'metal', mix: 0}),
  lines: (t) => ({groove: 1 - ss(.35, .9, t), amp: .05 * ss(.6, 1, t)}),
};
const ease = (t) => t * t * (3 - 2 * t);
function where(y) { let i = 0; for (let k = 0; k < tops.length; k++) if (y >= tops[k][0]) i = k; const [t, h] = tops[i], hold = Math.max(1, h - VH), last = i === tops.length - 1; return {i, h: clamp((y - t) / hold), t: last ? 0 : clamp((y - t - hold) / VH)}; }
function mixState(w) {
  const n = names[w.i], a = scene(n, w.h); if (w.t <= 0) return a; const m = names[w.i + 1], b = scene(m, 0), e = ease(w.t), o = Object.assign({}, e < .5 ? a : b);
  for (const k in a) if (typeof a[k] === 'number' && typeof b[k] === 'number') o[k] = lerp(a[k], b[k], e);
  return Object.assign(o, X[n] ? X[n](w.t) : null);
}

// ---------- touch, ripples and a small metal voice
let mx = 0, my = 0, has = false, hits = [], lastMove = 0, mode = 0, modeT = 0, modeMix = 0, clock = 0, st = null, ac = null, lensX = 0, lensY = 0, lensOn = false;
const MODES = [[6, 24, 196], [8, 27, 233.08], [5, 21, 174.61], [12, 32, 293.66], [4, 19, 146.83], [10, 29, 261.63], [7, 25, 220]]; let next = 1;
const unit = (e) => [(e.clientX * 2 - VW) / Math.min(VW, VH), (VH - e.clientY * 2) / Math.min(VW, VH)];
const onDisc = () => { if (!st) return null; const [X, Z] = unproj(st, mx, my); return Math.hypot(X, Z) < .98 ? [X, Z] : null; };
addEventListener('pointermove', (e) => { [mx, my] = unit(e); has = true; if (e.pointerType !== 'touch' && st && st.amp > .004 && clock - lastMove > .11) { const p = onDisc(); if (p) { hits.push([p[0], p[1], clock, .013]); lastMove = clock; } } }, {passive: true});
const strike = (p) => { hits.push([p[0], p[1], clock, .036 * (st.groove > .5 ? .5 : 1)]); ring(p); }; let down = null;
addEventListener('pointerdown', (e) => { [mx, my] = unit(e); has = true; down = e.isPrimary && !e.target.closest('a,button,#flip') ? [e.clientX, e.clientY, e.timeStamp] : null; }, {passive: true});
addEventListener('pointerup', (e) => { const d = down; down = null; if (!d || Math.hypot(e.clientX - d[0], e.clientY - d[1]) > 8 || e.timeStamp - d[2] > 600) return; const p = onDisc(); if (p && st.fade >= .5) strike(p); }, {passive: true});       // a tap, not the start of a swipe
addEventListener('pointercancel', () => { down = null; });
$('.hint').addEventListener('click', () => { if (st) { const a = clock * 2.4; strike([.45 * Math.cos(a), .45 * Math.sin(a)]); } });
document.addEventListener('pointerleave', () => { has = false; });
function ring(p) {
  modeMix = 0; mode = next; next = (next + 1) % MODES.length; modeT = clock;
  try {
    ac = ac || new (window.AudioContext || webkitAudioContext)(); if (ac.state === 'suspended') ac.resume(); const f = MODES[next][2] * (1 + .5 * Math.round(2 * Math.hypot(p[0], p[1])) / 2), t = ac.currentTime, out = ac.createGain(), pan = ac.createStereoPanner(); out.gain.value = .16; pan.pan.value = clamp(p[0] * .6, -.6, .6); out.connect(pan); pan.connect(ac.destination);
    [[1, .8, 3.2], [2.01, .32, 2.3], [2.76, .22, 1.5], [5.4, .10, .8], [8.93, .05, .4]].forEach(([k, g, d]) => { const o = ac.createOscillator(), v = ac.createGain(); o.frequency.value = f * k; v.gain.setValueAtTime(0, t); v.gain.linearRampToValueAtTime(g, t + .006); v.gain.exponentialRampToValueAtTime(.0001, t + d); o.connect(v); v.connect(out); o.start(t); o.stop(t + d + .05); });
  } catch (_) {}
}

// ---------- overlays
let autoT = 0, autoK = 0;
const showTag = (k, a) => { if (k !== picked) { if (picked >= 0) E.lightAtom(picked, 0); picked = k; if (k >= 0) { E.lightAtom(k, 1); const [, , b, i] = atomL.pos[k], n = ATOMS[b][i][KO_EN ? 1 : 0], [X, Y] = px2(...atomL.bars[b]); tag.innerHTML = '<i></i><span></span>'; tag.firstChild.textContent = DIM[b]; tag.lastChild.textContent = n; const w = tag.offsetWidth; tag.style.transform = `translate(${clamp(X - w / 2, 24, VW - w - 24)}px,${Y - 34}px)`; } } tag.style.opacity = k >= 0 ? a : 0; };
function overlay(w, s) {
  const n = names[w.i], vis = (name, a = .6, b = .25) => n === name ? 1 - ss(0, b, w.t) : names[w.i + 1] === name ? ss(a, 1, w.t) : 0;
  const a = vis('pick', .85); axis.forEach((e) => { e.style.opacity = a; });
  if (a > .5) { let k = -1; if (has && fine.matches) { let bd = atomL.step * 1.4; atomL.pos.forEach((q, i) => { const d = Math.hypot(q[0] - mx, q[1] - my); if (d < bd) { bd = d; k = i; } }); } if (k < 0) { if (clock - autoT > 1.5) { autoT = clock; autoK = Math.random() * atomL.pos.length | 0; } k = autoK; } showTag(k, 1); } else showTag(-1, 0);
  const l = n === 'split' ? ss(.36, .50, w.h) * (1 - ss(0, .15, w.t)) : 0; lanes.forEach((e, i) => { e.style.opacity = l; e.style.color = i ? '' : '#ff7a33'; });
  marks.forEach((e, i) => { const k = n === 'measure' ? w.h * 3 : -1, pass = (MARK[i][0] + 1.02) / 2.04, seen = ss(pass * .8 + .08, pass * .8 + .16, k); checks[i].classList.toggle('on', seen > .5 || w.i > ix.measure); if (n !== 'measure') { e.style.opacity = 0; return; } const [x, y] = proj(s, ...MARK[i]), [u, v] = px2(x, y); e.style.opacity = seen * (1 - ss(0, .3, w.t)); e.style.transform = `translate(${u - 22}px,${v - 22}px) scale(${lerp(1.9, 1, seen)})`; });
}

// ---------- the loop
let raf = 0, last = 0, slow = 0, frames = 0, awake = 0, skip = false, dead = false, paused = false, born = 0, dirty = true, prevScene = '';
function frame(now) {
  raf = 0; if (dead) return; if (now - awake > 20000 && !dirty && (skip = !skip)) { go(); return; }                     // nobody has touched the page for a while: half the frames
  const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; const calm = still.matches || paused;
  if (!E.ready()) { if (E.failed) { dead = true; plain(); return; } go(); return; }
  if (!born) { born = now; canvas.classList.add('on'); dirty = true; }
  if (!calm) clock += dt; else if (!clock) clock = .35;
  scroll = scrollY; shown = calm ? scroll : lerp(shown, scroll, 1 - Math.exp(-dt * 9)); if (Math.abs(shown - scroll) < .3) shown = scroll;
  { const [a, h] = tops[tops.length - 1], end = root.scrollHeight - VH, from = a + h - VH; tail = ss(0, 1, (shown - from) / Math.max(1, end - from)); }
  const w = where(shown), n = names[w.i], s = mixState(w); st = s;
  light(n === 'lit' ? w.h * 1.18 : w.i > ix.lit ? 1 : 0);
  if (clock - modeT > 5.2) { modeT = clock; mode = next; next = (next + 1) % MODES.length; modeMix = 0; } modeMix = ss(0, 1.6, clock - modeT);
  if (n !== prevScene) { if (n === 'join' && !calm) hits.push([0, 0, clock + .05, .02]); prevScene = n; }
  hits = hits.filter((h) => clock - h[2] < 3.2).slice(-6);
  // the intro: metal comes in through a vortex
  const born_ = calm ? 1 : clamp((now - born) / 2600); if (born_ < 1 && w.i === 0) { const e = ss(0, 1, born_); s.a = 'none'; s.b = 'metal'; s.mask = 'vortex'; s.mix = lerp(.02, 1, e); s.warp = 1.5 * (1 - e) ** 1.6; s.amp *= ss(.55, 1, born_); }
  // the lens follows the pointer, or wanders by itself
  if (s.mask === 'lens') { const c = [s.x + .46 * s.scale * Math.cos(clock * .55), s.y + .40 * s.scale * Math.sin(clock * .8)], over_ = has && fine.matches && Math.hypot(mx - s.x, my - s.y) < s.scale * 1.15, g = over_ ? [mx, my] : c; if (!lensOn) { [lensX, lensY] = g; lensOn = true; } const k = calm ? 1 : 1 - Math.exp(-dt * 7); lensX = lerp(lensX, g[0], k); lensY = lerp(lensY, g[1], k); const o = ss(.6, 2.4, s.lr); s.lens = [lerp(lensX, s.x, o), lerp(lensY, s.y, o), s.lr * s.scale]; } else lensOn = false;
  E.render(Object.assign(s, {t: clock, spin: s.spin + clock * .10, n1: MODES[mode][0], k1: MODES[mode][1], n2: MODES[next][0], k2: MODES[next][1], modeMix, hits, cell: VW < 700 ? 9.5 : clamp(VW / 118, 11, 17), aberr: s.warp ? .006 * s.warp : 0, play: s.play + (n === 'join' ? 0 : clock * .012)}));
  overlay(w, s);
  if (!calm && now - born > 3200) { frames++; slow += dt; if (frames >= (slow > 1.6 ? 12 : 45)) { const f = slow / frames; frames = slow = 0; if (f > 1 / 36 && qual > .4) { qual = Math.max(.4, f > 1 / 18 ? qual * .6 : qual - .17); layout(); } } }
  if (!calm || shown !== scrollY || dirty) { dirty = false; go(); }
}
const go = () => { if (!raf && !document.hidden && !dead) raf = requestAnimationFrame(frame); };
addEventListener('scroll', () => { awake = performance.now(); go(); }, {passive: true}); for (const k of ['pointermove', 'pointerdown', 'keydown']) addEventListener(k, () => { awake = performance.now(); }, {passive: true}); document.addEventListener('visibilitychange', () => { last = performance.now(); go(); }); still.addEventListener('change', go);
let rz = 0; addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { const w = VW, h = VH; if (innerWidth === w && Math.abs(innerHeight - h) < 90 && w < 900) return; layout(); dirty = true; go(); }, 80); });
canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); if (!dead) { dead = true; plain(); } });
const btn = $('.nav button'); btn.addEventListener('click', () => { paused = !paused; root.classList.toggle('paused', paused); btn.setAttribute('aria-label', paused ? I18N.play : I18N.pause); go(); });
layout(); (document.fonts ? document.fonts.ready : Promise.resolve()).then(() => { layout(); dirty = true; go(); }); go();
window.__stage = {E, where, get state() { return st; }, get q() { return qual; }};
})();
