// Records a short animation of the printer picture with tool changes, from dev/mock.py:
//   node dev/pictures/film.mjs <output folder>      then see the last line it prints
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)('playwright');
const out = process.argv[2] || 'film', FPS = 12, HEADS = [0, 1, 2, 3], EACH = 3400;
mkdirSync(out, { recursive: true });

const browser = await chromium.launch({ channel: 'chrome' });
const context = await browser.newContext({ viewport: { width: 1440, height: 1240 }, deviceScaleFactor: 1 });
await context.addInitScript(() => {
  for (const [k, v] of Object.entries({ look: '3', tab: 'dashboard', uiTheme: 'dark', support: '*' })) localStorage.setItem('multiace.' + k, v);
});
const page = await context.newPage();
let head = HEADS[0], change = () => {};
// The page gets the state through a WebSocket: only the active toolhead is changed on the way.
await page.routeWebSocket(/\/ws$/, ws => {
  const server = ws.connectToServer();
  let last = null;
  const push = () => {
    if (!last) return;
    const m = JSON.parse(last);
    for (const o of [m, m.state, m.data]) if (o && typeof o === 'object' && 'active_head' in o) o.active_head = head;
    ws.send(JSON.stringify(m));
  };
  server.onMessage(m => { last = String(m); push(); });
  ws.onMessage(m => server.send(m));
  change = push;
});
await page.goto((process.env.MOCK_URL || 'http://127.0.0.1:8765/') + '?n=4&print=1');
await page.waitForTimeout(4000);

const cdp = await context.newCDPSession(page), frames = [];
cdp.on('Page.screencastFrame', f => {
  frames.push([f.metadata.timestamp, f.data]);
  cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
});
await cdp.send('Page.startScreencast', { format: 'png', everyNthFrame: 2 });
for (const next of [...HEADS.slice(1), HEADS[0]]) { await page.waitForTimeout(EACH); head = next; change(); }
await page.waitForTimeout(EACH);
await cdp.send('Page.stopScreencast');
await browser.close();

// Constant frame rate: for every tick the newest frame that existed then.
const start = frames[0][0], end = frames.at(-1)[0];
let n = 0, i = 0;
for (let t = start; t <= end; t += 1 / FPS) {
  while (i + 1 < frames.length && frames[i + 1][0] <= t) i++;
  writeFileSync(`${out}/f${String(n++).padStart(4, '0')}.png`, Buffer.from(frames[i][1], 'base64'));
}
console.log(`${frames.length} frames recorded, ${n} written at ${FPS} per second`);
