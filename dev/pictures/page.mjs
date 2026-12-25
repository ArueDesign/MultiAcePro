// Screenshots of the page for README.md and docs/, taken from dev/mock.py.
//
//   python3 dev/mock.py 8765 &
//   node dev/pictures/page.mjs <output folder> [name ...]
//
// Needs Playwright and Chrome. PLAYWRIGHT_FROM names a file next to a
// node_modules folder with playwright, when it is not installed here.
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync } from 'node:fs';
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)('playwright');
const [out = 'shots', ...only] = process.argv.slice(2);
const base = process.env.MOCK_URL || 'http://127.0.0.1:8765/';
mkdirSync(out, { recursive: true });

// The next heading starts at the lower edge; leave it out instead of cutting it.
const end = p => p.evaluate(() => { for (const h of document.querySelectorAll('h2, h3'))
  if (h.getBoundingClientRect().bottom > innerHeight - 40) h.style.visibility = 'hidden'; });
const WIDE = [1440, 1000], PHONE = [390, 991];
const library = async p => {
  await p.getByRole('button', { name: 'Set up spool' }).first().click();
  await p.waitForTimeout(700);
  await p.locator('[role=dialog] input:not([type=checkbox])').first().fill('overture');
  await p.waitForTimeout(900);
  await p.locator('[role=dialog]').getByText(/Overture/).first().click();
  await p.waitForTimeout(500);
};
const format = async p => {
  // The example of docs/ADD-A-TAG.md, which the tag in slot 2 of the mock follows.
  const guide = readFileSync(new URL('../../docs/ADD-A-TAG.md', import.meta.url), 'utf8');
  await p.getByRole('button', { name: 'Add format' }).first().click();
  await p.fill('#mt-json', guide.match(/```json\n([\s\S]*?)```/)[1]);
  await p.getByRole('button', { name: 'Run test' }).click();
  await p.waitForTimeout(900);
};
const shots = {
  dashboard: ['n=1&print=1', 'dashboard', 'light', WIDE, end],
  'dashboard-dark': ['n=1&print=1', 'dashboard', 'dark', WIDE, end],
  'new-tag': ['n=1&newtag=decoded', 'dashboard', 'light', [1440, 900], null, [224, 0, 1216, 730]],
  'set-up-spool': ['n=1&newtag=1', 'dashboard', 'dark', [1440, 900], library],
  'tag-formats': ['n=1&newtag=1&spools=1', 'spools', 'light', [1440, 1240], null, [224, 0, 1216, 1206]],
  'format-test': ['n=1&newtag=1&spools=1', 'spools', 'light', [1440, 900], format],
  spools: ['n=1&spools=1', 'spools', 'light', [1440, 900]],
  'ace-firmware': ['n=4&old=2,3,4&idle=1', 'devices', 'light', [1440, 900]],
  'phone-1': ['n=1&print=1', 'dashboard', 'dark', PHONE],
  'phone-2': ['n=1&newtag=decoded', 'dashboard', 'dark', PHONE],
  'phone-3': ['n=1&newtag=1', 'dashboard', 'dark', PHONE, library],
};

const browser = await chromium.launch({ channel: 'chrome' });
for (const [name, [query, tab, theme, [width, height], act, crop]] of Object.entries(shots)) {
  if (only.length && !only.includes(name)) continue;
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: width < 600 ? 2 : 1.5, reducedMotion: 'reduce' });
  await context.addInitScript(([tab, theme]) => {
    for (const [k, v] of Object.entries({ look: '3', tab, uiTheme: theme, support: '*' })) localStorage.setItem('multiace.' + k, v);
  }, [tab, theme]);
  const page = await context.newPage();
  page.on('pageerror', e => console.log(name, 'page error:', e.message));
  await page.goto(base + '?' + query);
  await page.waitForTimeout(3500);
  if (act) await act(page);
  // A window is shown alone; "crop" is the part of the page to keep.
  const win = page.locator('.mt-win').first();
  if (width > 600 && await win.count()) await win.screenshot({ path: `${out}/${name}.png` });
  else await page.screenshot({ path: `${out}/${name}.png`, clip: crop && { x: crop[0], y: crop[1], width: crop[2], height: crop[3] } });
  console.log(name);
  await context.close();
}
await browser.close();
