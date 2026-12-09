/** Run locally with Playwright and its Chromium browser; see DESIGN.md. */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const assert = require('node:assert/strict');

async function run() {
  const check = process.argv.includes('--check');
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    for (const [file, suffix] of [['index.html', ''], ['en.html', '-en']]) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
      // Exported diagrams contain no remote assets. Keep regeneration offline.
      await page.route('https://**/*', route => route.abort());
      await page.goto(pathToFileURL(path.join(__dirname, file)).href);
      assert.equal(new URL(await page.locator('.brand img').getAttribute('src')).hostname, 'images.group.accor.com');
      for (const id of ['systeme', 'parcours', 'qualite']) {
        await page.locator('a[href="#' + id + '"]').click();
        const article = page.locator('#vue-' + id);
        await article.waitFor({ state: 'visible' });
        const nodes = article.locator('g.node');
        for (let i = 0; i < await nodes.count(); i++) {
          const node = nodes.nth(i);
          await node.click();
          assert.equal(await node.getAttribute('aria-pressed'), 'true');
          assert((await article.locator('.evidence').innerText()).trim());
        }
        await article.locator('.switch button').last().click();
        const output = await page.evaluate(id => {
          const { plate, svg } = readers.get(id);
          return exportedSvg(plate, svg) + '\n';
        }, id);
        const destination = path.join(__dirname, id + suffix + '.svg');
        if (check) assert.equal(await fs.readFile(destination, 'utf8') === output, true, 'Stale SVG: ' + destination);
        else await fs.writeFile(destination, output);
      }
      if (!check && !suffix) {
        await page.pdf({ path: path.join(__dirname, 'architecture-agent.pdf'), preferCSSPageSize: true, printBackground: true });
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
