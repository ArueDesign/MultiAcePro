// Records loading, unloading and tool changes of the live picture, from dev/mock.py, frame by frame:
//   node dev/pictures/teaser.mjs <output folder> <scene> [first second] [last second] [frames per second]
// scene: read (four Bambu Lab spools are put in and read), one (one ACE unit loads and unloads), four (four units, tool changes while printing) or end (the last card)
// The pictures are 1080 x 1350; put them together with ffmpeg.
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)('playwright');
const [out = 'teaser', scene = 'one', from = 0, to = 1e9, rate = 30] = process.argv.slice(2);
const FPS = +rate;
mkdirSync(out, { recursive: true });

// steps: [second, what happens]; heads: e empty, l loading, f full, u unloading; slots: e empty, r tag is being read, f read
// view: [second, scale, middle of the picture from the left (0 to 1), its top edge in the film]; text: [from, to, title, line below]
const SPOOLS = [['PLA', 'Basic', '#f2b705'], ['PLA', 'Matte', '#2f7de1'], ['PLA', 'Glow', '#7fe08d'], ['PETG', 'HF', '#e0452f']];
const NAME = 'MultiAce Pro for the Snapmaker U1';
const SCENES = {
  read: { query: 'n=1', end: 11.4, list: true, view: [[0, 2.5, .5, 212]],
    steps: [[0, { heads: 'eeee', slots: 'eeee' }], ...[0, 1, 2, 3].flatMap(i => [[1.3 + i * 2, { heads: 'eeee', slots: 'f'.repeat(i) + 'r' + 'e'.repeat(3 - i) }], [2.6 + i * 2, { heads: 'eeee', slots: 'f'.repeat(i + 1) + 'e'.repeat(3 - i) }]])],
    text: [[0, 1.3, 'It reads Bambu Lab spools', 'Anycubic ACE 2 Pro on the Snapmaker U1'], [1.3, 8.8, 'It reads Bambu Lab spools', 'About 30 seconds per spool, shown faster here'], [8.8, 99, 'It reads Bambu Lab spools', 'Material, type, colour and brand fill in by themselves']] },
  one: { query: 'n=1', end: 14, view: [[0, 2.22, .5, 214]],
    steps: [[0, { heads: 'eeee' }], [.5, { heads: 'leee' }], [5.7, { heads: 'feee' }], [6.9, { heads: 'ueee' }], [13, { heads: 'eeee' }]],
    text: [[0, 6.5, 'Loading, shown live', NAME], [6.5, 99, 'Unloading, shown live', NAME]] },
  four: { query: 'n=4&print=1', end: 10.6, view: [[0, 1.6, .5, 200]], text: [[0, 99, 'Up to four ACE units', 'Tool changes during a print']],
    steps: [[0, { active: 0 }], [1.6, { active: 1 }], [4.6, { active: 2 }], [7.6, { active: 3 }]] },
  end: { query: 'n=1', end: .1, view: [[0, 0, .5, 3000]], steps: [[0, { heads: 'eeee' }]], text: [], card: true },
};
const { query, end, steps, view, text, card, list } = SCENES[scene];

const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ viewport: { width: 1440, height: 1350 }, deviceScaleFactor: 1 });
await context.addInitScript(() => {
  for (const [k, v] of Object.entries({ look: '3', tab: 'dashboard', uiTheme: 'dark', support: '*' })) localStorage.setItem('multiace.' + k, v);
});
const page = await context.newPage();
page.on('pageerror', e => { console.error('page error:', e.message); process.exit(1); });
let now = steps[0][1], change = () => {};
const dress = o => {
  if ('active' in now) {
    const h = (o.toolheads || [])[now.active]; o.active_head = now.active; if (h) o.active_device = h.ace;
    for (const a of o.aces || []) a.feed_assist = h && a.idx === h.ace ? h.slot : -1;
  }
  if (now.heads) for (const a of o.aces || []) a.slots.forEach((x, i) => {
    const s = (now.slots || 'ffff')[i], [material, subtype, color] = SPOOLS[i];
    Object.assign(x, s === 'f' ? { material, subtype, color, brand: 'Bambu Lab', source: 'rfid', rfid: 2 }
      : { material: '', subtype: '', color: '', brand: '', source: '', rfid: 0, state: s === 'e' ? 'empty' : 'unknown', raw: s === 'e' ? 0 : 1 });
  });
  if (now.slots) o.tag_op = { ...o.tag_op, busy: now.slots.includes('r'), kind: 'insert' };
  if (now.heads) for (const t of o.toolheads || []) {
    [t.material, t.subtype, t.color] = SPOOLS[t.idx];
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
  #film .card p { font-size: 38px; margin-top: 44px; } #film .card p + p { margin-top: 18px; } #film .card p.also { margin-top: 44px; padding-top: 36px; border-top: 1px solid #45484a; } #film .card .also b { color: #ffb428; font-weight: 600; } #film .card small { position: absolute; left: 84px; right: 84px; bottom: 72px; font-size: 27px; line-height: 1.45; color: #a5a7a3; }
  #film .list { position: absolute; left: 0; right: 0; top: 768px; bottom: 0; background: linear-gradient(#0000, #232526 34px); } html[data-theme="new"] #film .list > div { display: block; min-height: 0; padding: 0; margin: 0; position: absolute; left: 64px; top: 50px; width: 476px; transform: scale(2); transform-origin: 0 0; border-radius: 10px; overflow: hidden; background: var(--card); }
  #film .list .slot-row { display: block; } #film .list .slot-btns { display: none !important; } html[data-theme="new"] #film .list button.slot { height: 61px !important; min-height: 0 !important; padding: 0 !important; grid-template-rows: minmax(0, 1fr) 20px 17px minmax(0, 1fr) !important; } html[data-theme="new"] #film .list .slot-cell { height: 62px; min-height: 0; } #film .list .slot-cell:first-child { border-top: 0 !important; }
  .tag-op-bar { z-index: 100001 !important; position: fixed !important; inset: 752px 330px auto auto !important; left: 330px !important; width: 420px !important; margin: 0 !important; transform: none !important; font-size: 25px !important; }
  .toast, .ma-toast { display: none !important; }` });
await page.evaluate(([card, list]) => {
  const film = document.createElement('div'); film.id = 'film'; film.className = 'ma-stage';
  film.innerHTML = '<div class="cam"></div><div class="cap"><h1></h1><p></p></div>'; document.body.append(film);
  film.firstChild.append(document.querySelector('.ma-stage-view'));
  if (list) {
    film.insertAdjacentHTML('beforeend', '<div class="list"><div class="ma-dash"></div></div>');
    film.querySelector('.list > div').append(document.querySelector('.ace-card .slot-row'));
  }
  if (card) film.insertAdjacentHTML('beforeend', '<div class="card"><img src="multiace-pro.svg" alt=""><h1>MultiAce Pro</h1><h2>Coming soon</h2><p>Bambu Lab spools, read by the ACE 2 Pro on your Snapmaker U1</p><p>Free and open source, built on multiACE by decay71</p><p class="also"><b>Also coming soon</b><br>BambuStudio U1 for Mac, with full multiACE sync</p><small>Independent project, not made by Snapmaker, Anycubic or Bambu Lab. Recorded in the app with example spools. Reading a tag takes about 30 seconds and is shown faster.</small></div>');
}, [card, list]);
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
