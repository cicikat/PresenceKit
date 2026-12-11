// Public static shell with fully synthetic API fixtures. No backend or real secrets.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const staticRoot = path.resolve(__dirname, '..', 'admin', 'static');
const origin = 'http://127.0.0.1:8769';
const token = 'synthetic-browser-token';
const types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2'};

(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    const page = await browser.newPage();
    const writes = [];
    await page.route('**/*', async route => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.origin !== origin) return route.abort();
      const endpoint = url.pathname;
      if (endpoint.startsWith('/static/')) {
        const file = path.resolve(staticRoot, decodeURIComponent(endpoint.slice(8)));
        assert.ok(file.startsWith(staticRoot + path.sep));
        if (!fs.existsSync(file)) return route.fulfill({status: 404});
        return route.fulfill({
          body: fs.readFileSync(file),
          contentType: types[path.extname(file)] || 'application/octet-stream',
        });
      }
      const method = req.method();
      if (method !== 'GET') writes.push({method, endpoint, search: url.search, payload: req.postDataJSON()});
      let json;
      if (endpoint === '/auth/whoami') json = {label: 'fixture-admin', scopes: ['fixture.scope']};
      if (endpoint === '/auth/profiles') json = {profiles: {'fixture-profile': ['fixture.scope']}};
      if (endpoint === '/auth/tokens' && method === 'GET') json = {tokens: []};
      if (endpoint === '/auth/tokens' && method === 'POST') json = {label: 'fixture-device', token};
      if (endpoint === '/lorebook' && method === 'GET') json = {char_id: 'fixture-character', entries: []};
      if (endpoint === '/lorebook' && method === 'POST') json = {};
      if (endpoint === '/jailbreak-entries') json = {char_id: 'fixture-character', entries: []};
      return route.fulfill({status: json === undefined ? 403 : 200, json: json || {}});
    });
    await page.goto(origin + '/static/index.html');
    await page.evaluate(() => {
      document.getElementById('auth-overlay').style.display = 'none';
      document.getElementById('app').style.display = 'flex';
    });

    // Static modal roots are outside main; actual buttons must still dispatch.
    await page.evaluate(() => gotoSection('auth-tokens', 'auth-tokens-base'));
    await page.locator('#at-capability-summary strong').first().waitFor({state: 'attached'});
    const createTrigger = page.locator('#page-auth-tokens [data-action="openCreateTokenModal"]');
    await createTrigger.click();
    const label = page.locator('#at-create-label');
    assert.equal(await label.evaluate(el => document.activeElement === el), true);
    await label.fill('fixture-device');
    await page.locator('#at-create-modal [data-action="submitCreateToken"]').click();
    const success = page.locator('#at-success-modal');
    await success.waitFor();
    assert.equal(await success.locator('#at-success-token').textContent(), token);
    assert.deepEqual(writes, [{
      method: 'POST', endpoint: '/auth/tokens', search: '',
      payload: {label: 'fixture-device', profile: 'fixture-profile'},
    }]);

    // Cancelling the close confirmation preserves the one-time value; accepting clears it.
    const dismissClose = page.waitForEvent('dialog').then(dialog => dialog.dismiss());
    await Promise.all([dismissClose, page.keyboard.press('Escape')]);
    assert.equal(await success.isVisible(), true);
    assert.equal(await success.locator('#at-success-token').textContent(), token);
    const acceptClose = page.waitForEvent('dialog').then(dialog => dialog.accept());
    await Promise.all([acceptClose, success.locator('[data-action="closeAtSuccessModal"]').click()]);
    await success.waitFor({state: 'hidden'});
    assert.equal(await success.locator('#at-success-token').textContent(), '');

    await page.evaluate(() => goto('lorebook'));
    await page.locator('#lore-table-body .empty').waitFor();
    const loreTrigger = page.locator('#page-lorebook [data-action="openLoreModal"]');
    await loreTrigger.click();
    await page.locator('#lore-keywords').fill('fixture keyword');
    await page.locator('#lore-content').fill('fixture content');
    const lore = page.locator('#lore-modal');
    await lore.locator('[data-action="saveLoreEntry"]').click();
    await lore.waitFor({state: 'hidden'});
    assert.equal(await loreTrigger.evaluate(el => document.activeElement === el), true);
    assert.equal(writes.length, 2);
    assert.equal(writes[1].method, 'POST');
    assert.equal(writes[1].endpoint, '/lorebook');
    assert.equal(writes[1].search, '?char_id=fixture-character');
    assert.equal(writes[1].payload.content, 'fixture content');

    // Every registered drill-down must still open in the real shell after regrouping.
    // Iterate the registry instead of freezing the current list of feature pages.
    for (const width of [1440, 480]) {
      await page.setViewportSize({width, height: 900});
      const census = await page.evaluate(async () => {
        const registry = window.AdminIA.data;
        const faults = [];
        let checked = 0;
        for (const id of Object.keys(registry.pages)) {
          for (const section of [null, ...(registry.sections[id] || []).map(row => row[0])]) {
            await goto(id, {section});
            const n = document.getElementById('page-' + id);
            const shown = n.querySelector(':scope > [data-layout-key]:not(.ia-hidden)');
            if (!n.classList.contains('active') || n.querySelector('[data-page-load-error]')
                || (section && shown?.dataset.layoutKey !== section)
                || document.documentElement.scrollWidth > innerWidth + 1) {
              faults.push(id + (section ? '#' + section : ''));
            }
            checked++;
          }
        }
        let drawers = 0;
        for (const key of Object.keys(registry.areas)) {
          window.AdminDrawer.openAreaDrawer(key);
          const n = document.getElementById('admin-drawer');
          if (n.hidden || !n.querySelector('.ia-drawer-row') || n.querySelector('.ia-drawer-sub')) {
            faults.push('drawer:' + key);
          }
          closeAdminDrawer();
          drawers++;
        }
        return {checked, drawers, faults};
      });
      assert.deepEqual(census.faults, [], width + 'px: ' + census.faults.join(', '));
      console.log('Admin L2/L3: ' + census.checked + ' views and ' + census.drawers + ' drawers at ' + width + 'px');
    }

    console.log('Admin L2/L3 dialog actions, owner scope and one-time secret lifecycle passed');
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
