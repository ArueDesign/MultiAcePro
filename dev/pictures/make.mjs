// Renders the drawings of the documentation: node dev/pictures/make.mjs <output folder> [name ...]. Needs Playwright and Chrome.
// "phone" puts phone-1.png to phone-3.png of page.mjs, which must be in the output folder, into frames.
import { createRequire } from "node:module"; import { fileURLToPath } from "node:url"; import path from "node:path";
const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)("playwright");
const here = path.dirname(fileURLToPath(import.meta.url)), out = process.argv[2] || ".", only = process.argv.slice(3);
const b = await chromium.launch({ channel: "chrome", args: ["--allow-file-access-from-files"] });
for (const [n, w, h, s] of [["connection", 880, 760, 2], ["tags", 880, 520, 2], ["social", 1280, 640, 1], ["phone", 880, 660, 2]]) {
  if (only.length && !only.includes(n)) continue;
  const p = await (await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: s })).newPage();
  p.on("console", m => console.log(n, m.text())); p.on("pageerror", e => console.log(n, String(e)));
  await p.goto("file://" + path.join(here, n + ".html") + "?shots=file://" + path.resolve(out)); await p.waitForLoadState("networkidle"); await p.waitForTimeout(400);
  await p.locator("#pic").screenshot({ path: path.join(out, n + ".png"), omitBackground: true });
}
await b.close();
