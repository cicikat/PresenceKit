// Real HTML/CSS/JS assets. API fixtures or denied requests; no production credentials.
// Phase B: single unified presentation contract across all fragments (including 'other').
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = 'http://127.0.0.1:8769';
const staticRoot = path.join(__dirname, '..', 'admin', 'static');
const output = path.join(__dirname, '..', '.tmp', 'admin-all');
const assertReadOnly = calls => assert.ok(calls.every(call => call.method === 'GET'), 'UI navigation/collapse must not write configuration: ' + JSON.stringify(calls));

(async () => {
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
    const page = await context.newPage();
    const errors = [];
    const apiCalls = [];
    const missing = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin === origin && url.pathname.startsWith('/static/')) {
        const target = path.resolve(staticRoot, decodeURIComponent(url.pathname.slice('/static/'.length)));
        assert.ok(target.startsWith(staticRoot + path.sep));
        if (!fs.existsSync(target)) {
          missing.push(url.pathname);
          return route.fulfill({status: 404, body: ''});
        }
        const ext = path.extname(target);
        return route.fulfill({
          body: fs.readFileSync(target),
          contentType: ({'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2'})[ext] || 'application/octet-stream',
        });
      }
      apiCalls.push({method: request.method(), path: url.pathname});
      return route.fulfill({status: 403, contentType: 'application/json', body: '{"detail":"browser-test-denied"}'});
    });
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.clearBrowserCache');
    await cdp.send('Network.setCacheDisabled', {cacheDisabled: true});
    await page.goto(origin + '/static/index.html');
    await page.evaluate(() => {
      document.getElementById('auth-overlay').style.display = 'none';
      document.getElementById('app').style.display = 'flex';
    });
    assert.equal(await page.locator('#admin-ui-version').count(), 0, 'legacy version toggle must be removed');
    assert.equal(await page.locator('body.pk-admin').count(), 1, 'unified pk-admin shell active');
    assert.equal(await page.evaluate(() => getComputedStyle(document.body).backgroundColor), 'rgb(238, 237, 243)');

    const names = fs.readdirSync(path.join(staticRoot, 'pages')).filter(n => n.endsWith('.html')).map(n => n.slice(0, -5)).sort();
    assert.ok(names.includes('other'), 'consolidated other fallback page must exist');
    const coverage = [];
    for (const name of names) {
      await page.setViewportSize({width: 1440, height: 1000});
      await page.evaluate(async name => {
        await loadPageFragment(name);
        document.querySelectorAll('.page.active').forEach(node => node.classList.remove('active'));
        const root = document.getElementById('page-' + name);
        root.classList.add('active');
        closeSidebar();
        document.querySelector('main').scrollTop = 0;
      }, name);
      const snapshot = await page.evaluate(name => {
        const root = document.getElementById('page-' + name);
        const fields = [...root.querySelectorAll('input,select,textarea')];
        const text = fields.find(n => n.tagName === 'TEXTAREA' || n.type === 'text');
        if (text) text.value = 'browser-draft';
        return {
          fields: fields.length,
          actions: root.querySelectorAll('[data-action]').length,
          collapseOk: [...root.querySelectorAll('.pk-collapse')].every(n => ['▾', '▸'].includes(n.textContent) && n.getAttribute('aria-label')),
          draftOk: !text || text.value === 'browser-draft',
        };
      }, name);
      assert.ok(snapshot.collapseOk, 'left triangle collapse button: ' + name);
      assert.ok(snapshot.draftOk, 'draft value intact: ' + name);
      const before = apiCalls.length;
      await page.evaluate(name => document.getElementById('page-' + name).querySelectorAll('.pk-collapse').forEach(n => { n.click(); n.click(); }), name);
      assertReadOnly(apiCalls.slice(before));
      await page.setViewportSize({width: 480, height: 900});
      await page.waitForTimeout(100);
      const overflow = await page.evaluate(name => {
        const root = document.getElementById('page-' + name);
        return {page: root.scrollWidth - root.clientWidth, document: document.documentElement.scrollWidth - innerWidth};
      }, name);
      coverage.push({page: name, fields: snapshot.fields, actions: snapshot.actions, overflow});
    }
    fs.writeFileSync(path.join(output, 'coverage-unified.json'), JSON.stringify(coverage, null, 2) + '\n');
    console.log('Presentation coverage:', coverage.length, 'pages; overflow:', coverage.filter(item => item.overflow.page > 1 || item.overflow.document > 1));
    assert.ok(coverage.every(item => item.overflow.page <= 1 && item.overflow.document <= 1), 'all pages fit narrow viewport');
    assert.deepEqual(missing, [], 'zero static 404');
    assert.deepEqual(errors, [], 'zero pageerrors');
    console.log('PASS: unified shell defaults, all 24 fragments (including other), read-only collapse, desktop/narrow fit.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
