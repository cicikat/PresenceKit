// Real static server and Chromium rendering; API reads blocked, no production writes.
// Verifies static consolidated layout ownership without runtime DOM moving.
const {chromium} = require('playwright');
const fs = require('fs'), path = require('path'), http = require('http'), assert = require('node:assert/strict');
(async () => {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    if (!url.pathname.startsWith('/static/')) {
      res.writeHead(403, {'Content-Type': 'application/json'});
      return res.end('{}');
    }
    const file = path.join(process.cwd(), 'admin', url.pathname);
    try {
      res.setHeader('Content-Type', ({'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'})[path.extname(file)] || 'application/octet-stream');
      res.end(fs.readFileSync(file));
    } catch (e) {
      res.writeHead(404);
      res.end();
    }
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const browser = await chromium.launch({headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/static/index.html`);
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Network.clearBrowserCache');
    await cdp.send('Network.setCacheDisabled', {cacheDisabled: true});
    await page.reload();
    await page.evaluate(() => {
      document.getElementById('auth-overlay').style.display = 'none';
      document.getElementById('app').style.display = 'flex';
    });
    await page.evaluate(() => goto('character-behavior'));
    for (const id of ['tools-xhs-card', 'tools-weather-card', 'hds-config-card', 'video-call-presence-card', 'ime-reception-card']) {
      assert.equal(await page.locator('#' + id).count(), 1, id);
      assert.equal(await page.locator('#page-character-behavior #' + id).count(), 1, id);
      assert.equal(await page.locator('#' + id).evaluate(el => Boolean(el.closest('.behavior-section-body'))), true, id);
    }
    await page.evaluate(() => goto('observe-vector'));
    assert.equal(await page.locator('#page-observe-vector #food-module, #page-observe-vector #quote-notebook-module').count(), 0);
    assert.equal(await page.locator('[data-action="correctFoodRecord"],[data-action="retryFoodRecords"],[data-action="saveNotebookNote"],[data-action="deleteNotebookQuote"]').count(), 0);
    await page.evaluate(() => goto('client-settings'));
    assert.equal(await page.locator('#page-client-settings [data-layout-key="service-center"]').count(), 1);
    assert.equal(await page.locator('#page-client-settings > details.card').count(), 0);
    await page.evaluate(() => goto('autonomy-settings'));
    const autonomy = page.locator('#page-autonomy-settings [data-layout-key="autonomy-main"]');
    for (const id of ['self-management-panel', 'scheduler-config-card']) {
      assert.equal(await page.locator('#' + id).count(), 1);
      assert.equal(await autonomy.locator('#' + id).count(), 1);
    }
    assert.equal(await autonomy.locator('#self-management-panel #scheduler-config-card').count(), 0);
    assert.equal(await autonomy.locator('#scheduler-config-card [data-action="saveSchedulerConfig"]').count(), 1);
    assert.equal(await page.locator('#autonomy-daily').locator('..').textContent().then(s => s.includes('?')), false);
    await page.evaluate(() => goto('feature-center'));
    assert.equal(await page.locator('#page-feature-center [data-i18n="settings_center.other_detailed_settings"],#page-feature-center [data-i18n="tools.binding_title"]').count(), 0);
    await page.evaluate(() => goto('other'));
    for (const key of ['runtime-config', 'observe-group-arbiter', 'observe-spend']) {
      assert.equal(await page.locator(`#page-other [data-layout-key="${key}"]`).count(), 1, key);
    }
    assert.deepEqual(errors, []);
    console.log('PASS: static consolidated module ownership, readonly controls, nesting, other fallback page; real browser with blocked APIs.');
  } finally {
    await browser.close();
    await new Promise(r => server.close(r));
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
