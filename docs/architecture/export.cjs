/** Regenerate or verify the architecture downloads locally. See DESIGN.md. */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');

const destination = name => path.join(__dirname, name);
const locales = ['fr', 'en'];
const ids = ['systeme', 'parcours', 'qualite'];
const printCss = `
  @page {size: A3 landscape; margin: 11mm}
  * {box-sizing:border-box}
  body {margin:0; color:#152032; font:11pt/1.45 Arial,sans-serif}
  article {break-after:page}
  article:last-child {break-after:auto}
  header {font-size:10pt; font-weight:bold; color:#214dac}
  svg {width:100%; height:auto; display:block}
  .notes {display:grid; grid-template-columns:repeat(3,1fr); gap:6mm}
  h3 {font-size:11pt; margin:0}
  p {margin:0 0 3mm}
`;

async function renderFrenchPdf(page, entries, check) {
  // Tie the downloadable PDF to both its localized plates and its print layout.
  const hash = createHash('sha256').update(JSON.stringify(entries)).update(printCss)
    .update(renderPrintPage.toString()).digest('hex');
  const title = 'Meeting-enquiry-architecture-' + hash;
  const file = destination('architecture-agent.pdf');
  if (!check) {
    await page.emulateMedia({media:'print'});
    await page.addStyleTag({content:printCss});
    await page.evaluate(renderPrintPage, {entries, title});
    await page.pdf({path:file, preferCSSPageSize:true, printBackground:true});
  }
  const pdf = (await fs.readFile(file)).toString('latin1');
  assert(pdf.includes(title), 'Stale French PDF: rerun the exporter');
  assert.equal((pdf.match(/\/Type\s*\/Page\b/g) || []).length, ids.length, 'Expected one page per diagram');
}

function renderPrintPage({entries, title}) {
  document.title = title;
  document.documentElement.lang = 'fr';
  for (const {plate, svg} of entries) {
    const article = document.createElement('article');
    const header = document.createElement('header');
    header.textContent = 'Architecture du tri des demandes de réunion · Prototype indépendant';
    const drawing = new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement;
    const summary = document.createElement('p');
    summary.textContent = plate.summary;
    const notes = document.createElement('div');
    notes.className = 'notes';
    for (const [label, text] of plate.notes) {
      const section = document.createElement('section');
      const heading = document.createElement('h3');
      const body = document.createElement('p');
      heading.textContent = label;
      body.textContent = text;
      section.append(heading, body);
      notes.append(section);
    }
    article.append(header, drawing, summary, notes);
    document.body.append(article);
  }
}

async function run() {
  const check = process.argv.includes('--check');
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    for (const lang of locales) {
      const page = await browser.newPage();
      await page.route('**/*', route => route.abort());
      await page.addScriptTag({path:destination('render.js')});
      const plates = JSON.parse(await fs.readFile(destination('plates.' + lang + '.json'), 'utf8'));
      const entries = [];
      for (const id of ids) {
        const plate = plates[id];
        const svg = await page.evaluate(({plate, lang}) => exportedSvg(plate, lang), {plate, lang}) + '\n';
        const file = destination(id + (lang === 'en' ? '-en' : '') + '.svg');
        if (check) assert.equal((await fs.readFile(file, 'utf8')) === svg, true, 'Stale SVG: ' + file);
        else await fs.writeFile(file, svg);
        entries.push({plate, svg});
      }
      if (lang === 'fr') await renderFrenchPdf(page, entries, check);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
run().catch(error => {console.error(error); process.exitCode = 1;});
