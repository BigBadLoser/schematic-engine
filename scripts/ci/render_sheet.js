// Render a sheet's SVG to a PNG cropped to the drawing: node render_sheet.js in.svg out.png
// Needs Playwright (NODE_PATH=$(npm root -g)). Elements spanning more than half the page (the frame) are ignored.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

(async () => {
  const [input, output] = process.argv.slice(2);
  if (!input || !output) {
    console.error('usage: node render_sheet.js in.svg out.png');
    process.exit(2);
  }
  const svg = fs.readFileSync(path.resolve(input), 'utf8');
  const browser = await chromium.launch();
  const page = await browser.newPage({ deviceScaleFactor: 2 });
  await page.setContent(`<html><body style="margin:0;background:#fff">${svg}</body></html>`);
  const box = await page.evaluate(() => {
    const root = document.querySelector('svg');
    const frame = root.getBoundingClientRect();
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const element of root.querySelectorAll('path,line,polyline,polygon,rect,circle,ellipse,text,use')) {
      const r = element.getBoundingClientRect();
      if (!r.width && !r.height) continue;
      if (r.width > frame.width / 2 || r.height > frame.height / 2) continue;
      left = Math.min(left, r.left); top = Math.min(top, r.top);
      right = Math.max(right, r.right); bottom = Math.max(bottom, r.bottom);
    }
    if (left === Infinity) return { x: frame.left, y: frame.top, width: frame.width, height: frame.height };
    const margin = 12;
    const x = Math.max(frame.left, left - margin), y = Math.max(frame.top, top - margin);
    return { x, y, width: Math.min(frame.right, right + margin) - x, height: Math.min(frame.bottom, bottom + margin) - y };
  });
  await page.screenshot({ path: path.resolve(output), clip: box });
  await browser.close();
})();
