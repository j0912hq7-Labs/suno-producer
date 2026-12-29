/* Scroll drives one piece of metal through the page. Each section is a scene: a hold (its own progress) and a crossing into the next. */
(() => {
'use strict';
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const root = document.documentElement, I18N = JSON.parse($('#i18n').textContent);
const still = matchMedia('(prefers-reduced-motion:reduce)'), fine = matchMedia('(hover:hover) and (pointer:fine)');
root.classList.add('js');
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), lerp = (a, b, t) => a + (b - a) * t, ss = (a, b, x) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };
const bump = (x) => 4 * x * (1 - x), ease = (t) => t * t * (3 - 2 * t), spring = (t) => t >= 1 ? 1 : 1 - Math.exp(-5.2 * t) * Math.cos(7.4 * t);

// ---------- words that light up one by one
const lit = $('.lit .say'), words = [];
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
const count = (e) => { const s = e.dataset.v, d = (s.split('.')[1] || '').length, v = parseFloat(s.replace('−', '-')), t0 = performance.now(), f = (t) => { const p = 1 - Math.pow(1 - clamp((t - t0) / 1500), 4); e.firstChild.data = (v < 0 ? '−' : '') + Math.abs(v * p).toFixed(d); if (p < 1) requestAnimationFrame(f); }; f(t0); };
const io = new IntersectionObserver((es) => es.forEach((x) => { if (!x.isIntersecting) return; io.unobserve(x.target); x.target.classList.add('in'); if (still.matches || root.classList.contains('paused')) return; $$('[data-x]', x.target).forEach((e, i) => setTimeout(scramble, i * 130, e)); $$('[data-v]', x.target).forEach(count); }), {threshold: .3});
$$('.pin').forEach((e) => io.observe(e));

// ---------- buttons lean toward the pointer
if (fine.matches && !still.matches) $$('.btn').forEach((b) => { b.addEventListener('pointermove', (e) => { const r = b.getBoundingClientRect(); b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .16}px,${(e.clientY - r.top - r.height / 2) * .28}px)`; }); b.addEventListener('pointerleave', () => { b.style.transform = ''; }); });

// ---------- the stage
const canvas = $('#stage'), E = window.MetalEngine && MetalEngine(canvas, {text: I18N.style, relief: innerWidth < 900 ? 768 : 1024});
const secs = $$('.s'), names = secs.map((s) => s.dataset.s), ix = Object.fromEntries(names.map((n, i) => [n, i]));
const title = $('h1'); let titleX = 0, glow = -1e4;
let tops = [], VW = 0, VH = 0, A = 1.78, scroll = scrollY, shown = scrollY;
const measure = () => { VW = innerWidth; VH = innerHeight; A = Math.max(VW, VH) / Math.min(VW, VH); tops = secs.map((s) => [s.offsetTop, s.offsetHeight]); };
const portrait = () => VW <= VH;
const news = $$('.news li').map((e) => { const b = $('b', e), i = $('.bar', e); return {b, a: +i.dataset.a, z: +i.dataset.b, from: +b.dataset.from, to: +b.dataset.to, d: +b.dataset.d}; });

const plain = () => { root.classList.add('nogl'); const f = () => { measure(); const t = tops[ix.lit]; light((scrollY - t[0]) / (t[1] - VH) * 1.15); }; addEventListener('scroll', f, {passive: true}); addEventListener('resize', f); f(); };
if (!E) { plain(); return; }
E.setStems(window.STEMS);
const DIM = I18N.dims, KO_EN = !root.lang.startsWith('zh'), counts = ATOMS.map((a) => a.length);
const over = $('.over'), add = (cls, html) => { const e = document.createElement('div'); e.className = cls; e.innerHTML = html; over.append(e); return e; };
const MARK = [[-.62, .30], [-.30, -.60], [.12, .66], [.50, -.36], [.78, .30]];
const axis = DIM.map((d) => add('axis', d)), tag = add('tag', ''), marks = MARK.map((_, i) => add('mark', `<b>${i + 1}</b>`)), checks = $$('.meas li'), laneText = $$('.lanes li'), splitText = $$('.split .head');
let atomL = null, picked = -1, qual = 1, tail = 0, fit = {}, G = {};
const px2 = (x, y) => [(x * Math.min(VW, VH) + VW) / 2, (VH - y * Math.min(VW, VH)) / 2];
// strands and bars are laid out by the page itself; the metal only fills the slots it is given
const slots = (name, sel) => { const p = $('.pin', secs[ix[name]]), P = p.getBoundingClientRect(), m = Math.min(VW, VH), L = $$(sel, p).map((e) => { const r = e.getBoundingClientRect(); return [(r.left * 2 - VW) / m, (r.right * 2 - VW) / m, (VH - (r.top + r.bottom - 2 * P.top)) / m, r.height / m]; }); return {x0: L[0][0], x1: L.map((q) => q[1]), y: L.map((q) => q[2]), r: L[0][3]}; };
// the disc takes the room the words leave: beside them on a wide screen, above them on a tall one
const edges = (e) => { const R = $$('.ln,.t,.cap,li,.btn', e).map((x) => x.getBoundingClientRect()); return [(Math.min(...R.map((r) => r.left)) * 2 - VW) / VH, (Math.max(...R.map((r) => r.right)) * 2 - VW) / VH]; };
const fitDiscs = () => {
  fit = {};
  if (portrait()) { for (const n of ['write', 'pick', 'sketch', 'fix', 'join', 'measure', 'together']) { const p = $('.pin', secs[ix[n]]), t = $('h2', p).getBoundingClientRect().top - p.getBoundingClientRect().top - 24, a = 66, s = (t - a) / VW / .98; fit[n] = {scale: clamp(s, .16, .92), y: (VH - (t + a)) / VW, low: (VH - 2 * (t - 48)) / VW}; } if (getComputedStyle($('.pin', secs[ix.together])).position === 'relative') fit.together.slide = 2 * (tops[ix.together][1] - VH) / VW; { const l = $('.lede').getBoundingClientRect(), g = $('.hero .go').getBoundingClientRect(); fit.hy = (VH - 2 * ((l.height ? l.top : g.top) + scrollY - (VH > 480 ? 50 : 18))) / VW; } return; }
  const col = (n) => edges($('.col', secs[ix[n]]));
  for (const [n, big, out] of [['write', .92, .10], ['together', .94, .16], ['fix', 1.18, .62]]) { const l = col(n)[1] + .11, r = Math.min(big, (A + out - l) / 2.1); fit[n] = {scale: r, x: Math.max(l + r * 1.05, A * (n === 'fix' ? .66 : .50))}; }
  for (const n of ['sketch', 'measure']) { const l = col(n)[0] - .13, r = Math.min(.92, (l + A + .10) / 2.1); fit[n] = {scale: r, x: Math.min(l - r * 1.05, -A * .50)}; }
  { const l = col('join')[1], r = edges($('.stats'))[0], s = Math.min(.74, (r - l - .16) / 2.1); fit.join = {scale: s, x: (l + r) / 2}; }
  fit.pick = {left: Math.max(-A * .10, col('pick')[1] + .12)};
};
function layout() {
  measure(); fitDiscs(); titleX = title.getBoundingClientRect().left; const p = portrait(), m = p ? 1 : A, M = p ? A : 1;                                    // half width, half height in units
  let q = Math.min(2, devicePixelRatio || 1); const cap = VW < 900 ? 1.7e6 : 3.6e6; q = Math.min(q, Math.sqrt(cap / (VW * VH))); q = Math.max(q, .75); E.size(VW, VH, q, qual);
  const g = Math.max(.055, 2 * parseFloat(getComputedStyle($('.nav')).paddingLeft) / Math.min(VW, VH));
  const ph = p ? {y0: fit.pick.low, y1: fit.pick.y + fit.pick.scale * .94} : null;
  const lean = p || (m - g - fit.pick.left) * VH / 20 < Math.max(...axis.map((e) => e.offsetWidth)) + 8, base = p ? ph.y0 : lean ? -.72 : -.80;             // narrow bars: their names lean, or they would run into each other
  atomL = E.layoutAtoms(counts, p ? {x0: -.94, x1: .94, ...ph} : {x0: fit.pick.left, x1: m - g - (lean ? .06 : 0), y0: base, y1: .66});
  axis.forEach((e, i) => { const [x, y] = px2(atomL.bars[i][0], base); e.style.transform = lean ? `translate(${x - 4}px,${y + 7}px) rotate(38deg)` : `translate(calc(${x}px - 50%),${y + 12}px)`; e.style.transformOrigin = '0 0'; });
  G = {split: slots('split', '.bar'), news: slots('news', '.bar')};
}

// camera helper: where a point of the disc lands on screen, and the way back
const proj = (s, X, Z) => { const c = Math.cos(s.pitch), n = Math.sin(s.pitch), D = s.dist, y = s.thick || .05, qz = -(n * (y - n * D)) - c * (Z - c * D), qx = X, qy = c * (y - n * D) - n * (Z - c * D), k = D / qz; return [qx * k * s.scale + s.x, qy * k * s.scale + s.y]; };
const unproj = (s, x, y) => { const c = Math.cos(s.pitch), n = Math.sin(s.pitch), D = s.dist, a = (x - s.x) / s.scale, b = (y - s.y) / s.scale, d = [a, -n * D + c * b, -c * D - n * b], t = (.05 - n * D) / d[1]; return t > 0 ? [a * t, c * D + d[2] * t] : [9, 9]; };

// ---------- scenes. h is the hold, 0 to 1
const lastRow = $('.start .last'); let under = 9;                    // where the last line of the install part ends: the pool stays below it
const hy = (a, h) => Math.max(-.30 * a, fit.hy ?? -9) + .06 * a * h;          // tall screens: the pool stands between the title and the words under it
const at = (L, P) => portrait() ? P(A) : L(A), mid = (a) => (Math.min(...a) + Math.max(...a)) / 2;
const EDGE = (k) => { const g = G[k]; return {pitch: .030, dist: 3.4, scale: at(() => .62, () => .60), x: at(() => 0, () => 0), y: mid(g.y), fade: 0, spin: 3}; };
const R = {
  hero: (h) => ({spike: 1, wet: 1, groove: 0, flow: .002, dof: lerp(.75, 1.6, h), pitch: lerp(.25, .17, h), dist: lerp(1.75, 1.28, h), focus: lerp(1.52, .92, h), scale: at(() => lerp(2.30, 2.45, h), () => 2.05), x: 0, y: at(() => lerp(-.86, -.62, h), (a) => hy(a, h)), rise: .42}),
  lit: (h) => { const k = ss(.40, 1, h); return {spike: 1 - ss(.30, .82, h), wet: 1 - ss(.50, .96, h), groove: ss(.62, 1, h), flow: .002, dof: lerp(2.4, 0, ss(.5, 1, h)), pitch: lerp(.17, .42, k), dist: lerp(1.28, 3.4, k), focus: lerp(.92, 3, k), scale: at(() => lerp(2.45, 3.7, k), () => lerp(2.05, 3.4, k)), x: at(() => .5 * k, () => .3 * k), y: at(() => lerp(-.62, -1.04, k), (a) => lerp(hy(a, 1), -.60 * a, k)), gain: lerp(.40, .30, k), rise: .40, spin: .7}; },
  write: (h) => ({pitch: 1.02 + .1 * h, scale: at(() => .92, () => .90), x: at((a) => .50 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'type', b: 'type', spin: 1.2 + h * .5, env: -.5 + h * 1.1, gain: 1.05}),
  pick: () => ({pitch: .95, scale: at(() => .85, () => .85), x: at((a) => .42 * a, () => 0), y: at(() => 0, (a) => .43 * a), fade: 0, bits: 1, s0: 'home', s1: 'atoms', p: 1, spin: 2}),
  sketch: (h) => ({pitch: 1.08, scale: at(() => .92, () => .90), x: at((a) => -.50 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'pencil', b: 'metal', mask: 'sweep', mix: ss(.58, .96, h), draw: lerp(.12, 1, ss(0, .52, h)), spin: 2.4, env: h * .5}),
  split: () => EDGE('split'),
  fix: (h) => ({pitch: 1.16, scale: at(() => 1.18, () => .94), x: at((a) => .66 * a, () => 0), y: at(() => -.03, (a) => .43 * a), a: 'metal', b: 'xray', mask: 'lens', mix: .5, lr: lerp(.40, 2.7, ss(.74, 1, h)), spin: 3.4 + h * .3, env: .2}),
  join: (h) => ({pitch: 1.30, scale: at((a) => Math.min(.74, .37 * a), () => .74), x: at((a) => .04 * a, () => 0), y: at(() => -.03, (a) => .50 * a), a: 'metal', b: 'metal', spin: 4.2 + h * 1.2, env: h * .9, play: .1 + h * .8, heat: 1.2}),
  measure: (h) => { const k = h * 3, i = Math.min(2, Math.floor(k)), L = ['metal', 'dither', 'contour', 'metal'], f = ss(.12, .88, k - i); return {pitch: 1.02, scale: at(() => .92, () => .90), x: at((a) => -.50 * a, () => 0), y: at(() => -.02, (a) => .43 * a), a: L[i], b: L[i + 1], mask: 'scan', mix: f, spin: 5.4, env: .3 + h * .3}; },
  news: () => EDGE('news'),
  together: (h) => ({pitch: .98, scale: at(() => .94, () => .90), x: at((a) => .50 * a, () => 0), y: at(() => -.02, (a) => .43 * a), a: 'metal', b: 'metal', wedge: ss(.05, .55, h), draw: ss(.12, .8, h), spin: 5.55 + h * .12, env: -.2 + h * .3}),
  start: () => ({spike: lerp(.55, 1, tail), wet: 1, groove: 0, flow: .002, dof: .9, pitch: lerp(.30, .22, tail), dist: lerp(2.0, 1.62, tail), focus: lerp(1.7, 1.36, tail), scale: at(() => lerp(2.1, 2.4, tail), () => 2.05), x: 0, y: Math.min(under - at(() => .56, () => .74), at(() => lerp(-1.30, -.70, tail), (a) => lerp(-1.02, -.34, tail) * a)), rise: .40, spin: 6.2}),
};
const D0 = {pitch: .6, dist: 3.4, scale: .9, x: 0, y: 0, amp: 0, groove: 1, thick: .05, spin: 0, gain: 1, env: 0, hot: 1, heat: 1, bloom: 1, fade: 1, bits: 0, wedge: 0, draw: 1, play: .3, lr: .4, spike: 0, wet: 0, flow: 0, dof: 0, focus: 2, rise: .42, sharp: 8, fall: [.95, .30], a: 'metal', b: 'metal', mask: 'fade', mix: 0, s0: 'home', s1: 'home', p: 0, swirl: 0, stag: .7, warp: 0};
const scene = (n, h) => { const o = Object.assign({}, D0, R[n](h), fit[n]); if (o.slide) o.y += o.slide * h; return o; };          // on the smallest phones this part is longer than the screen: the disc goes up with its words
// crossings: t from 0 to 1 while one text leaves and the next arrives. The record tilts until it is a line, and the line is what splits
const EASE = {sketch: (t) => ease(clamp(t / .56)), measure: (t) => ease(clamp(t / .56)), split: (t) => ease(clamp((t - .46) / .54)), news: (t) => ease(clamp((t - .46) / .54))};
const X = {
  lit: (t) => ({a: 'metal', b: 'type', mask: 'burst', mix: clamp((t - .26) / .66), bits: 0}),
  write: (t) => ({a: 'type', b: 'none', mask: 'pixel', mix: clamp((t - .04) / .42), fade: t < .5 ? 1 : 0, bits: ss(.04, .32, t), s0: 'home', s1: 'atoms', p: clamp((t - .30) / .70)}),
  pick: (t) => ({fade: ss(.55, .85, t), bits: 1 - ss(.66, .96, t), s0: 'atoms', s1: 'home', p: clamp(t / .74), swirl: .55, a: 'pencil', b: 'pencil', mix: 0, draw: lerp(0, .12, ss(.6, 1, t))}),
  sketch: (t) => ({a: 'metal', b: 'metal', mix: 0, bits: 0, fade: 1 - ss(.53, .66, t)}),
  split: (t) => ({a: 'metal', b: 'xray', mask: 'lens', mix: .5, fade: ss(.44, .56, t), lr: .40 * ss(.86, 1, t)}),
  fix: (t) => ({a: 'xray', b: 'metal', mask: 'vortex', mix: clamp((t - .28) / .62), warp: 1.1 * Math.sin(Math.PI * clamp((t - .05) / .9)) ** 1.5}),
  join: () => ({a: 'metal', b: 'metal', mix: 0}),
  measure: (t) => ({a: 'metal', b: 'metal', mix: 0, fade: 1 - ss(.53, .66, t)}),
  news: (t) => ({a: 'metal', b: 'metal', mix: 0, fade: ss(.44, .56, t)}),
  together: (t) => ({wedge: 1 - ss(0, .40, t), a: 'metal', b: 'metal', mix: 0, groove: 1 - ss(.30, .80, t), wet: ss(.35, .80, t), spike: .55 * ss(.55, 1, t), fade: 1 - .5 * ss(.2, .5, t) * (1 - ss(.6, 1, t))}),
};
function where(y) { let i = 0; for (let k = 0; k < tops.length; k++) if (y >= tops[k][0]) i = k; const [t, h] = tops[i], hold = Math.max(1, h - VH), last = i === tops.length - 1; return {i, h: clamp((y - t) / hold), t: last ? 0 : clamp((y - t - hold) / VH)}; }
function mixState(w) {
  const n = names[w.i], a = scene(n, w.h); if (w.t <= 0) return a; const m = names[w.i + 1], b = scene(m, 0), e = EASE[n] ? EASE[n](w.t) : ease(w.t), o = Object.assign({}, e < .5 ? a : b);
  for (const k in a) if (typeof a[k] === 'number' && typeof b[k] === 'number') o[k] = lerp(a[k], b[k], e);
  return Object.assign(o, X[n] ? X[n](w.t) : null);
}

// ---------- strands: one line of metal that opens into stems, or into figures, and closes again
const plucks = [...Array(7)].map(() => [0, 0, 0, 2]), grown = [0, 0, 0, 0, 0]; let near = -1, bend = 0, pull = 0;
const grow = (i, h) => clamp((h - (.20 + i * .075)) / .22);
function strands(w) {
  const n = names[w.i], t = w.t, h = w.h; let k, inn = 1, out = 0, H = 0;
  if ((n === 'sketch' || n === 'measure') && t > .5) { k = names[w.i + 1]; inn = t; } else if (n === 'split' || n === 'news') { k = n; H = h; out = t; } else { grown.fill(n === 'measure' || w.i < ix.news ? 0 : 1); return null; }
  const g = G[k], s = EDGE(k), L = 1.046 * s.scale, N = g.y.length, fade = ss(.52, .62, inn) * (1 - ss(.48, .58, out)), wide = ss(.62, 1, inn) * (1 - ss(.22, .46, out)), shut = 1 - ss(0, .26, out), R0 = .031 * s.scale;
  const open = g.y.map((_, i) => ss(.02 + i * .022, .17 + i * .022, H) * shut), all = open.reduce((a, b) => a + b) / N, x0 = lerp(s.x - L, g.x0, wide), y = g.y.map((v, i) => lerp(s.y, v, open[i])), pluck = plucks.map((q, i) => { const b = i < N ? bump(open[i]) : 0; return b > .02 ? [g.r * .55 * b, 5.24, .3, 2 + i % 4] : [q[0], q[1], clock - q[2], q[3]]; });
  const q = {x0, y, pluck, fade, k: .010 + .085 * bump(all), even: 1};
  if (k === 'split') { const wave = ss(.20, .46, H) * shut; Object.assign(q, {x1: g.x1.map((v) => lerp(s.x + L, v, wide)), tone: g.y.map((_, i) => i ? 0 : wave), wave, r: lerp(R0, g.r * .43, wave), min: lerp(0, .0040, wave), head: wave > .5 ? lerp(g.x0, g.x1[0], clock * .045 % 1) : -9, mag: [mx, my, bend, Math.abs(g.y[0] - g.y[1]) * .55]}); }
  else {
    const f = ss(.60, .74, H) * shut, thin = lerp(R0, Math.min(.034, g.r * .5), all); news.forEach((e, i) => { grown[i] = out > 0 ? 1 : spring(grow(i, H)); });
    Object.assign(q, {x1: g.x1.map((v, i) => { const e = news[i], to = lerp(e.a, e.z, grown[i]); return Math.max(x0 + 2 * thin, lerp(s.x + L, lerp(g.x0 + (v - g.x0) * to, v, 1 - shut), wide)); }), wave: 0, r: thin, min: 0, tone: news.map((_, i) => { const c = grow(i, H); return shut * ss(0, .12, c) * (1 - ss(.45, 1, c)); }), oldY: g.y, old: news.map((e, i) => shut > .98 && e.z < e.a && grown[i] > .05 ? g.x0 + (g.x1[i] - g.x0) * e.a : 0)});
    q.y[N - 1] -= 2.4 * f * f;                                       // nothing left of this one: the last drop falls
  }
  return [q];
}

// ---------- the magnet, touch, ripples and a small metal voice
let mx = 0, my = 0, has = false, hits = [], lastMove = 0, clock = 0, st = null, ac = null, wet = null, lensX = 0, lensY = 0, lensOn = false, mg = [.1, -.2, 0], lastHand = -99;
const unit = (e) => [(e.clientX * 2 - VW) / Math.min(VW, VH), (VH - e.clientY * 2) / Math.min(VW, VH)];
const onDisc = () => { if (!st) return null; const [X, Z] = unproj(st, mx, my); return Math.hypot(X, Z) < .98 ? [X, Z] : st.spike > .3 && my < .1 ? [clamp(mx * .5, -.7, .7), -.45] : null; };
const laneAt = () => { if (!st || names[w0.i] !== 'split' || w0.h < .4 || w0.t > .1) return -1; const g = G.split, d = Math.abs(g.y[0] - g.y[1]) * .55; return mx < g.x0 || mx > g.x1[0] ? -1 : g.y.findIndex((y) => Math.abs(y - my) < d); };
let w0 = {i: 0, h: 0, t: 0};
addEventListener('pointermove', (e) => { [mx, my] = unit(e); has = true; lastHand = clock; const l = laneAt(); if (l !== near) { if (near >= 0 && e.pointerType !== 'touch') pluckLane(near, .5); near = l; } if (e.pointerType !== 'touch' && st && st.spike > .3 && clock - lastMove > .14) { const p = onDisc(); if (p) { hits.push([p[0], p[1], clock, .008]); lastMove = clock; } } }, {passive: true});
const strike = (p) => { hits.push([p[0], p[1], clock, st.spike > .3 ? .030 : .036 * (st.groove > .5 ? .5 : 1)]); note(SCALE[Math.min(SCALE.length - 1, Math.round(Math.hypot(p[0], p[1]) * 9))], p[0] * .6, 1); }; let down = null;
addEventListener('pointerdown', (e) => { [mx, my] = unit(e); has = true; lastHand = clock; down = e.isPrimary && !e.target.closest('a,button') ? [e.clientX, e.clientY, e.timeStamp] : null; }, {passive: true});
addEventListener('pointerup', (e) => { const d = down; down = null; if (e.pointerType === 'touch') has = false; if (!d || Math.hypot(e.clientX - d[0], e.clientY - d[1]) > 8 || e.timeStamp - d[2] > 600) return; const l = laneAt(); if (l >= 0) { pluckLane(l, 1, true); return; } const p = onDisc(); if (p && st.fade >= .5) strike(p); }, {passive: true});       // a tap, not the start of a swipe
addEventListener('pointercancel', () => { down = null; has = false; });
const hint = $('.hint'); hint.addEventListener('click', () => { if (st) { const a = clock * 2.4; strike([.45 * Math.cos(a), .45 * Math.sin(a)]); } });
document.addEventListener('pointerleave', () => { has = false; });
const SCALE = [146.83, 174.61, 196, 220, 261.63, 293.66, 349.23, 392, 440, 523.25];
function pluckLane(l, a, loud) { if (l < 0) return; plucks[l] = [G.split.r * .42 * a, 34 + l * 5, clock, 1 + l % 3]; if (loud || (ac && ac.state === 'running')) note([293.66, 440, 146.83, 220, 349.23, 392, 523.25][l] || 220, 0, a * .8); }
function note(f, pan, v) {
  try {
    if (!ac) { ac = new (window.AudioContext || webkitAudioContext)(); wet = ac.createDelay(1); wet.delayTime.value = .31; const fb = ac.createGain(), lp = ac.createBiquadFilter(); fb.gain.value = .34; lp.type = 'lowpass'; lp.frequency.value = 2400; wet.connect(lp); lp.connect(fb); fb.connect(wet); lp.connect(ac.destination); }
    if (ac.state === 'suspended') ac.resume(); const t = ac.currentTime, out = ac.createGain(), p = ac.createStereoPanner(), send = ac.createGain(); out.gain.value = .15 * v; send.gain.value = .28; p.pan.value = clamp(pan, -.6, .6); out.connect(p); p.connect(ac.destination); p.connect(send); send.connect(wet);
    [[1, .8, 3.2], [2.01, .32, 2.3], [2.76, .20, 1.5], [5.4, .09, .8], [8.93, .04, .4]].forEach(([k, g, d]) => { const o = ac.createOscillator(), q = ac.createGain(); o.frequency.value = f * k; q.gain.setValueAtTime(0, t); q.gain.linearRampToValueAtTime(g, t + .006); q.gain.exponentialRampToValueAtTime(.0001, t + d); o.connect(q); q.connect(out); o.start(t); o.stop(t + d + .05); });
  } catch (_) {}
}

// ---------- overlays
let autoT = 0, autoK = 0;
const showTag = (k, a) => { if (k !== picked) { if (picked >= 0) E.lightAtom(picked, 0); picked = k; if (k >= 0) { E.lightAtom(k, 1); const [, , b, i] = atomL.pos[k], n = ATOMS[b][i][KO_EN ? 1 : 0], [X, Y] = px2(...atomL.bars[b]); tag.innerHTML = '<i></i><span></span>'; tag.firstChild.textContent = DIM[b]; tag.lastChild.textContent = n; const w = tag.offsetWidth; tag.style.transform = `translate(${clamp(X - w / 2, 24, VW - w - 24)}px,${Math.max(58, Y - 38)}px)`; } } tag.style.opacity = k >= 0 ? a : 0; };
function overlay(w, s) {
  const n = names[w.i], vis = (name, a = .6, b = .25) => n === name ? 1 - ss(0, b, w.t) : names[w.i + 1] === name ? ss(a, 1, w.t) : 0;
  const a = vis('pick', .85); axis.forEach((e) => { e.style.opacity = a; });
  if (a > .5) { let k = -1; if (has && fine.matches) { let bd = atomL.step * 1.4; atomL.pos.forEach((q, i) => { const d = Math.hypot(q[0] - mx, q[1] - my); if (d < bd) { bd = d; k = i; } }); } if (k < 0) { if (clock - autoT > 1.7) { autoT = clock; autoK = Math.random() * atomL.pos.length | 0; } k = autoK; } showTag(k, 1); } else showTag(-1, 0);
  const l = n === 'split' ? ss(.18, .34, w.h) * (1 - ss(0, .15, w.t)) : 0; laneText.forEach((e, i) => { e.style.opacity = clamp(l * 1.6 - i * .1); });
  news.forEach((e, i) => { const v = lerp(e.from, e.to, n === 'news' ? grown[i] : w.i > ix.news ? 1 : 0), x = Math.abs(v).toFixed(e.d); if (e.b.firstChild.data !== x) e.b.firstChild.data = x; });
  marks.forEach((e, i) => { const k = n === 'measure' ? w.h * 3 : -1, pass = (MARK[i][0] + 1.02) / 2.04, seen = ss(pass * .8 + .08, pass * .8 + .16, k); checks[i].classList.toggle('on', seen > .5 || w.i > ix.measure); if (n !== 'measure') { e.style.opacity = 0; return; } const [x, y] = proj(s, ...MARK[i]), [u, v] = px2(x, y); e.style.opacity = seen * (1 - ss(0, .3, w.t)); const b = e.offsetWidth / 2 || 22; e.style.transform = `translate(${u - b}px,${v - b}px) scale(${lerp(1.9, 1, seen)})`; });
}

// ---------- the loop
let raf = 0, last = 0, slow = 0, frames = 0, awake = 0, skip = false, dead = false, paused = false, born = 0, dirty = true, prevScene = '', tried = false, fixed = false, was = null;
function frame(now) {
  raf = 0; if (dead) return; if (now - awake > 25000 && !dirty && (skip = !skip)) { go(); return; }                     // nobody has touched the page for a while: half the frames
  const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; const calm = still.matches || paused;
  if (!E.ready()) { if (E.failed) { dead = true; plain(); return; } go(); return; }
  if (!born) { born = now; canvas.classList.add('on'); dirty = true; }
  if (!calm) clock += dt; else if (!clock) { clock = 21.4; for (let k = 0; k < 120; k++) E.ferro.step(1 / 60, {t: clock - (120 - k) / 60, clock, gain: .42, drift: .2, mag: [.12, .1, .8]}); }
  scroll = scrollY; shown = calm ? scroll : lerp(shown, scroll, 1 - Math.exp(-dt * 9)); if (Math.abs(shown - scroll) < .3) shown = scroll;
  { const [a, h] = tops[tops.length - 1], end = root.scrollHeight - VH, from = a + h - VH; tail = ss(0, 1, (shown - from) / Math.max(1, end - from)); under = (VH - 2 * lastRow.getBoundingClientRect().bottom) / Math.min(VW, VH); }
  root.classList.toggle('top', shown < VH * .4);
  const w = w0 = where(shown), n = names[w.i], s = mixState(w); st = s;
  light(n === 'lit' ? .04 + w.h * 1.12 : w.i > ix.lit ? 1 : 0);
  if (n !== prevScene) { if (n === 'join' && !calm) hits.push([0, 0, clock + .05, .02]); prevScene = n; }
  hits = hits.filter((q) => clock - q[2] < 3.2).slice(-6);
  // the magnet: the pointer when it is here, otherwise it wanders. Its warmth goes with it
  if (s.spike > .02) {
    const hand = has && (fine.matches || clock - lastHand < 2.5) && clock - lastHand < 6, p = hand ? onDisc() : null, to = p || [.40 * Math.sin(clock * .33), -.06 + .30 * Math.sin(clock * .47 + 1.2)], k = 1 - Math.exp(-dt * (p ? 7 : 1.6)); mg[0] = lerp(mg[0], to[0], k); mg[1] = lerp(mg[1], to[1], k); mg[2] = lerp(mg[2], p ? 1 : .62 + .2 * Math.sin(clock * .8), 1 - Math.exp(-dt * 3));
    const up = calm ? 1 : ss(.15, 1.9, (now - born) / 1000);
    if (!calm) E.ferro.step(dt, {t: clock + 14, clock, gain: s.rise * up, drift: clock * .0060, mag: [mg[0], mg[1], mg[2] * up], hits, kick: 1}); s.lamp = [mg[0], mg[1], .36];
    if (w.i === 0 && qual > .6) { const X = px2(...proj(s, mg[0], mg[1]))[0] - titleX; if (Math.abs(X - glow) > 1.5) { glow = X; title.style.setProperty('--lx', X.toFixed(1) + 'px'); } }           // the title behind it takes some of that warmth
  }
  bend = lerp(bend, near >= 0 && has && fine.matches ? .82 : 0, 1 - Math.exp(-dt * 9)); s.rods = strands(w);
  pull = lerp(pull, n === 'pick' && w.t < .1 && has && fine.matches ? 1 : 0, 1 - Math.exp(-dt * 7)); s.magnet = [mx, my, pull];
  // the lens follows the pointer, or wanders by itself
  if (s.mask === 'lens') { const c = [s.x + .46 * s.scale * Math.cos(clock * .55), s.y + .40 * s.scale * Math.sin(clock * .8)], over_ = has && fine.matches && Math.hypot(mx - s.x, my - s.y) < s.scale * 1.15, g = over_ ? [mx, my] : c; if (!lensOn) { [lensX, lensY] = g; lensOn = true; } const k = calm ? 1 : 1 - Math.exp(-dt * 7); lensX = lerp(lensX, g[0], k); lensY = lerp(lensY, g[1], k); const o = ss(.6, 2.4, s.lr); s.lens = [lerp(lensX, s.x, o), lerp(lensY, s.y, o), s.lr * s.scale]; } else lensOn = false;
  if (qual < .7 || VW < 700) s.dof *= qual < .7 ? 0 : .7;
  E.render(Object.assign(s, {t: clock, spin: s.spin + clock * .10, hits, cell: VW < 700 ? 9.5 : clamp(VW / 118, 11, 17), aberr: s.warp ? .006 * s.warp : 0, play: s.play + (n === 'join' ? 0 : clock * .012)}));
  overlay(w, s);
  if (!calm && now - born > 2600) { frames++; slow += dt; if (frames >= (slow > 1.6 ? 12 : 50)) { const f = slow / frames; frames = slow = 0; if (was && f > was.f * .88) { qual = was.q; was = null; fixed = true; layout(); } else if (f > 1 / 40 && qual > .4 && !fixed) { was = {q: qual, f}; qual = Math.max(.4, f > 1 / 20 ? qual * .6 : qual - .2); tried = true; layout(); } else if (!tried && f < 1 / 54 && (devicePixelRatio || 1) < 1.6 && VW > 900) { tried = true; qual = 1.4; layout(); } } }
  if (!calm || shown !== scrollY || dirty) { dirty = false; go(); }
}
const go = () => { if (!raf && !document.hidden && !dead) raf = requestAnimationFrame(frame); };
addEventListener('scroll', () => { awake = performance.now(); go(); }, {passive: true}); for (const k of ['pointermove', 'pointerdown', 'keydown']) addEventListener(k, () => { awake = performance.now(); }, {passive: true}); document.addEventListener('visibilitychange', () => { last = performance.now(); go(); }); still.addEventListener('change', go);
let rz = 0; addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { const w = VW, h = VH; if (innerWidth === w && Math.abs(innerHeight - h) < 90 && w < 900) return; layout(); dirty = true; go(); }, 80); });
canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); if (!dead) { dead = true; plain(); } });
const btn = $('.nav button'); btn.addEventListener('click', () => { paused = !paused; root.classList.toggle('paused', paused); btn.setAttribute('aria-label', paused ? I18N.play : I18N.pause); go(); });
layout(); (document.fonts ? document.fonts.ready : Promise.resolve()).then(() => { layout(); dirty = true; go(); }); go();
window.__stage = {E, where, tops: () => tops, names, get state() { return st; }, get q() { return qual; }, set clock(v) { clock = v; }, get clock() { return clock; }};
})();
