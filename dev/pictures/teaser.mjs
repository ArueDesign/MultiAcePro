// Records loading, unloading and tool changes of the live picture, from dev/mock.py, frame by frame:
//   node dev/pictures/teaser.mjs <output folder> <scene> [first second] [last second] [frames per second]
// scene: one (one ACE unit loads and unloads), four (four units, tool changes while printing) or end (the last card)
// The pictures are 1080 x 1350; put them together with ffmpeg.
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)('playwright');
const [out = 'teaser', scene = 'one', from = 0, to = 1e9, rate = 30] = process.argv.slice(2);
const FPS = +rate;
mkdirSync(out, { recursive: true });

// steps: [second, what happens]; heads: e empty, l loading, f full, u unloading
// view: [second, scale, middle of the picture from the left (0 to 1), its top edge in the film]; text: [from, to, title, line below]
const COLORS = ['#f2b705', '#2f7de1', '#2fae4e', '#e0452f'];   // easy to follow in a small film
const NAME = 'MultiAce Pro for the Snapmaker U1';
const SCENES = {
  one: { query: 'n=1', end: 20.4, view: [[0, 1.36, .5, 214], [.9, 1.36, .5, 214], [2.7, 2.22, .5, 214]],
    steps: [[0, { heads: 'eeee' }], [.8, { heads: 'leee' }], [6, { heads: 'feee' }], [6.5, { heads: 'flee' }], [11.7, { heads: 'ffee' }], [12.8, { heads: 'ufee' }], [18.9, { heads: 'efee' }]],
    text: [[0, .9, 'MultiAce Pro', 'Live picture of the Snapmaker U1 and the ACE 2 Pro'], [.9, 6.4, 'Loading toolhead 1', NAME], [6.4, 12.4, 'Loading toolhead 2', NAME], [12.4, 99, 'Unloading toolhead 1', NAME]] },
  four: { query: 'n=4&print=1', end: 10.6, view: [[0, 1.6, .5, 200]], text: [[0, 99, 'Up to four ACE units', 'Tool changes during a print']],
    steps: [[0, { active: 0 }], [1.6, { active: 1 }], [4.6, { active: 2 }], [7.6, { active: 3 }]] },
  end: { query: 'n=1', end: .1, view: [[0, 0, .5, 3000]], steps: [[0, { heads: 'eeee' }]], text: [], card: true },
};
const { query, end, steps, view, text, card } = SCENES[scene];

const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ viewport: { width: 1440, height: 1350 }, deviceScaleFactor: 1 });
await context.addInitScript(() => {
  for (const [k, v] of Object.entries({ look: '3', tab: 'dashboard', uiTheme: 'dark', support: '*' })) localStorage.setItem('multiace.' + k, v);
});
const page = await context.newPage();
page.on('pageerror', e => console.log('page error:', e.message));
let now = steps[0][1], change = () => {};
const dress = o => {
  if ('active' in now) {
    const h = (o.toolheads || [])[now.active]; o.active_head = now.active; if (h) o.active_device = h.ace;
    for (const a of o.aces || []) a.feed_assist = h && a.idx === h.ace ? h.slot : -1;
  }
  if (now.heads) for (const a of o.aces || []) a.slots.forEach((x, i) => { x.color = COLORS[i]; });
  if (now.heads) for (const t of o.toolheads || []) {
    t.color = COLORS[t.idx];
    const s = now.heads[t.idx];
    if (s === 'e') Object.assign(t, { ace: null, slot: null, head_source_known: false, filament_detected: false, filament_at_extruder: false, channel_state: 'unload_finish', color: '', material: '', subtype: '', brand: '' });
    if (s === 'l') Object.assign(t, { channel_state: 'load_feeding', head_source_known: false, filament_at_extruder: false });
    if (s === 'u') t.channel_state = 'unload_doing';
  }
  if (now.heads) o.wiring = (o.wiring || []).filter(w => now.heads[w.toolhead] === 'f');
};
await page.routeWebSocket(/\/ws$/, ws => {
  const server = ws.connectToServer(); let last = null;
  const push = () => { if (!last) return; const m = JSON.parse(last); for (const o of [m, m.state, m.data]) if (o && typeof o === 'object' && o.toolheads) dress(o); ws.send(JSON.stringify(m)); };
  server.onMessage(m => { last = String(m); push(); }); ws.onMessage(m => server.send(m)); change = push;
});
await page.clock.install();
await page.goto((process.env.MOCK_URL || 'http://127.0.0.1:8765/') + '?' + query);
for (let i = 0; i < 40; i++) { await page.clock.runFor(100); await page.waitForTimeout(25); }
await page.addStyleTag({ content: `#film { position: fixed; z-index: 99999; left: 0; top: 0; width: 1080px; height: 1350px; margin: 0; border-radius: 0; font-family: Archivo, sans-serif; color: #f4f4f1; }
  #film .cam { position: absolute; left: 0; top: 0; width: 696px; transform-origin: 0 0; } #film .ma-stage-view { overflow: visible; }
  #film .cap { position: absolute; left: 0; right: 0; top: 0; padding: 58px 64px 0; } #film h1 { margin: 0; font-size: 66px; font-weight: 650; line-height: 1.08; letter-spacing: -.02em; color: inherit; } #film p { margin: 12px 0 0; font-size: 31px; line-height: 1.35; color: #c3c5c1; }
  #film .card { position: absolute; inset: 0; display: flex; flex-direction: column; justify-content: center; padding: 0 84px; background: #1c1d1e; } #film .card img { width: 132px; height: 132px; margin: 0 0 46px -14px; } #film .card h1 { font-size: 112px; } #film .card h2 { margin: 20px 0 0; font-size: 60px; font-weight: 600; color: #ffb428; }
  #film .card p { font-size: 38px; margin-top: 44px; } #film .card p + p { margin-top: 18px; } #film .card small { position: absolute; left: 84px; right: 84px; bottom: 72px; font-size: 27px; line-height: 1.45; color: #a5a7a3; }
  .toast, .ma-toast { display: none !important; }` });
await page.evaluate(card => {
  const film = document.createElement('div'); film.id = 'film'; film.className = 'ma-stage';
  film.innerHTML = '<div class="cam"></div><div class="cap"><h1></h1><p></p></div>'; document.body.append(film);
  film.firstChild.append(document.querySelector('.ma-stage-view'));
  if (card) film.insertAdjacentHTML('beforeend', '<div class="card"><img src="icon.svg" alt=""><h1>MultiAce Pro</h1><h2>Coming soon</h2><p>For the Snapmaker U1 with Anycubic ACE units</p><p>Free and open source, built on multiACE by decay71</p><small>Independent project, not made by Snapmaker or Anycubic. Recorded in the app with example spools.</small></div>');
}, card);
await page.waitForTimeout(400); await page.clock.runFor(200);
const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const camera = t => {
  let i = 0; while (view[i + 1] && t >= view[i + 1][0]) i++;
  const a = view[i], b = view[i + 1] || a, f = b === a ? 0 : ease((t - a[0]) / (b[0] - a[0])), m = n => a[n] + (b[n] - a[n]) * f;
  return `translate(${540 - 696 * m(2) * m(1)}px, ${m(3) - 14 * m(1)}px) scale(${m(1)})`;
};
let k = 0;
for (let n = 0; n < Math.min(+to, end) * FPS; n++) {
  const t = n / FPS;
  if (steps[k + 1] && t >= steps[k + 1][0]) { now = steps[++k][1]; change(); await page.waitForTimeout(60); }
  await page.clock.runFor(1000 / FPS);
  if (t < +from) continue;
  // CSS animations follow the same time as the picture
  const c = text.find(x => t >= x[0] && t < x[1]) || [0, 0, '', ''], o = Math.min(1, c[0] ? (t - c[0]) / .25 : 1, c[1] < 90 ? (c[1] - t) / .2 : 1);
  await page.evaluate(([ms, cam, c, o]) => {
    for (const a of document.getAnimations()) { a.pause(); a.currentTime = ms; }
    const f = document.getElementById('film'), cap = f.querySelector('.cap');
    f.firstChild.style.transform = cam; cap.children[0].textContent = c[2]; cap.children[1].textContent = c[3]; cap.style.opacity = o;
  }, [t * 1000, camera(t), c, Math.max(0, o)]);
  await page.screenshot({ path: `${out}/${scene}-${String(n).padStart(4, '0')}.png`, clip: { x: 0, y: 0, width: 1080, height: 1350 } });
}
await browser.close();
