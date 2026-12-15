import { chromium } from 'playwright';
import fs from 'node:fs';

// The probe target is a workload checkout, not tracked material: the
// firing seat stamps it per fire from the untracked repos registry,
// the same resolution every consumer job uses. No target URL or host
// for a named workload appears in tracked code, in any form.
const url = process.env.SPECIMEN_URL;
if (!url) {
  throw new Error('SPECIMEN_URL unset: stamp the probe target per fire from the untracked repos registry');
}
const browser = await chromium.launch();
const page = await browser.newPage();
const resp = await page.goto(url, { waitUntil: 'networkidle', timeout: 60000 });
const title = await page.title();
const body = (await page.locator('body').innerText())
  .replace(/\s+/g, ' ')
  .slice(0, 400);
fs.writeFileSync(
  process.env.SPECIMEN_OUT,
  JSON.stringify({ url, status: resp.status(), title, body_head: body }, null, 1),
);
await browser.close();
console.log('SPECIMEN_WRITTEN');
