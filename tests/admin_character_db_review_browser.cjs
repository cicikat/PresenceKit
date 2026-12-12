const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.ADMIN_TEST_URL;

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.ADMIN_TEST_BROWSER || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1200, height: 850}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const saved = new Map();
    let requests = 0;
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === base && url.pathname.startsWith('/static/')) return route.continue();
      if (url.origin !== base) return route.abort();
      if (url.pathname === '/characters') {
        return route.fulfill({json: {active_id: 'one', characters: [{id: 'one'}, {id: 'two'}]}});
      }
      const prefix = '/settings/character-db-review/';
      if (url.pathname.startsWith(prefix)) {
        const char = url.pathname.slice(prefix.length);
        if (route.request().method() === 'PUT') {
          requests++;
          saved.set(char, route.request().postDataJSON());
        }
        return route.fulfill({json: saved.get(char) || {enabled: false, interval_hours: 24}});
      }
      return route.fulfill({status: 503, json: {}});
    });

    await page.goto(base + '/static/index.html');
    await page.evaluate(async () => {
      document.getElementById('auth-overlay').style.display = 'none';
      document.getElementById('app').style.display = 'flex';
      await goto('autonomy-settings');
    });
    const role = page.locator('#db-review-role');
    const enabled = page.locator('#db-review-enabled');
    const interval = page.locator('#db-review-interval');
    const save = page.locator('#db-review-save');
    await page.waitForFunction(() => !document.getElementById('db-review-save').disabled);
    assert.equal(await enabled.isChecked(), false);
    assert.equal(await interval.inputValue(), '24');
    assert.equal(requests, 0);
    await enabled.check();
    await interval.fill('7');
    await save.click();
    assert.equal(requests, 0);
    await interval.fill('8');
    await save.click();
    await page.waitForFunction(() => !document.getElementById('db-review-save').disabled);
    assert.deepEqual(saved.get('one'), {enabled: true, interval_hours: 8});
    await role.selectOption('two');
    await page.waitForFunction(() => !document.getElementById('db-review-save').disabled);
    assert.equal(await enabled.isChecked(), false);
    assert.equal(await interval.inputValue(), '24');
    await role.selectOption('one');
    await page.waitForFunction(() => !document.getElementById('db-review-save').disabled);
    assert.equal(await enabled.isChecked(), true);
    assert.equal(await interval.inputValue(), '8');
    await enabled.uncheck();
    await save.click();
    await page.waitForFunction(() => !document.getElementById('db-review-save').disabled);
    assert.deepEqual(saved.get('one'), {enabled: false, interval_hours: 8});
    assert.deepEqual(errors, []);
    console.log('Character DB review: full admin fragment, client interval validation, role isolation and opt-out passed.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
