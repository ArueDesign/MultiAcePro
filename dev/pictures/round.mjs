// Rounded corners for screenshots: node dev/pictures/round.mjs <folder> <radius> <name ...>
// The name "mask:WxH" writes mask.png, a white rounded rectangle for the frames of the animation.
import { createRequire } from 'node:module';
import path from 'node:path';
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)('playwright');
const [dir, radius, ...names] = process.argv.slice(2);
const browser = await chromium.launch({ channel: 'chrome', args: ['--allow-file-access-from-files'] });
const page = await browser.newPage({ viewport: { width: 2400, height: 2400 } });
await page.goto('file://' + path.resolve(dir) + '/');
for (const name of names) {
  const mask = name.match(/^mask:(\d+)x(\d+)$/), file = path.resolve(dir, (mask ? 'mask' : name) + '.png');
  await page.setContent(`<style>html,body{margin:0;background:transparent}#x{display:block;border-radius:${radius}px}</style>`
    + (mask ? `<div id="x" style="background:#fff;width:${mask[1]}px;height:${mask[2]}px"></div>` : `<img id="x" src="file://${file}">`));
  await page.waitForFunction(() => { const x = document.getElementById('x'); return x.tagName !== 'IMG' || (x.complete && x.naturalWidth); });
  await page.locator('#x').screenshot({ path: file, omitBackground: true });
}
await browser.close();
