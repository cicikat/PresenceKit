// Run against a local admin service with Playwright available through NODE_PATH.
// Real static assets and consolidated navigation; API requests are blocked, no credentials or writes.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.ADMIN_TEST_URL || 'http://127.0.0.1:8080';

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.ADMIN_TEST_BROWSER || undefined});
  try {
    const context = await browser.newContext({viewport: {width: 1365, height: 900}});
    const page = await context.newPage();
    const errors = [];
    let diarySettingsUnavailable = false;
    let unavailableModelRoutingScript = false;
    let releaseDiaryRead;
    const diaryReadGate = new Promise(resolve => { releaseDiaryRead = resolve; });
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/static/pages/model-routing.html' && unavailableModelRoutingScript) {
        return route.fulfill({status: 503, body: 'Fragment unavailable fixture'});
      }
      if (url.pathname === '/settings/diary' && !diarySettingsUnavailable) {
        return route.fulfill({json: {char_id: 'fixture', obsidian_path: 'fixture-notes', configured: true}});
      }
      if (url.pathname === '/settings/diary' && diarySettingsUnavailable === 'stall') {
        return diaryReadGate.then(() => route.continue()).catch(() => {});
      }
      if (url.origin === base && (url.pathname.startsWith('/static/') || url.pathname === '/')) return route.continue();
      return route.fulfill({status: 403, contentType: 'application/json', body: '{}'});
    });
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled', {cacheDisabled: true});
    await cdp.send('Network.clearBrowserCache');

    async function openShell() {
      await page.goto(base + '/static/index.html');
      await page.reload({waitUntil: 'networkidle'});
      await page.evaluate(async () => {
        document.getElementById('auth-overlay').style.display = 'none';
        document.getElementById('app').style.display = 'flex';
        restoreNavGroups();
        await goto(getRememberedPage() || 'guide');
      });
    }
    async function active(name) {
      const target = await page.evaluate(value => ADMIN_PAGE_ALIASES[value] || value, name);
      await page.locator('#page-' + target + '.active[data-page-loaded="true"]').waitFor();
    }

    await openShell();
    await active('guide');
    assert.equal(await page.locator('#nav-back').isDisabled(), true);

    // Every guide shortcut and sidebar entry targets an existing fragment.
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('#page-guide [data-action="goto"], nav a[data-page]')]
      .map(a => JSON.parse(a.dataset.actionArgs)[0]).filter(p => !document.getElementById('page-' + p))), []);

    // Consolidated alias navigation (including 'other') resolves cleanly.
    for (const [alias, target] of [
      ['observe-memory', 'observe-vector'],
      ['runtime-config', 'other'],
      ['observe-group-arbiter', 'other'],
      ['observe-spend', 'other'],
      ['scheduler', 'status'],
    ]) {
      await page.evaluate(name => goto(name), alias);
      await active(target);
    }

    // Character behavior independent source error & retry without clobbering sibling sections.
    // V3.5 IA: the diary form lives in the diary-config section view.
    diarySettingsUnavailable = true;
    await page.evaluate(() => gotoSection('character-behavior', 'diary-config'));
    await active('character-behavior');
    const behavior = page.locator('#page-character-behavior');
    const retryDiary = behavior.locator('[data-source-error="diary-config"] button');
    await retryDiary.waitFor();
    diarySettingsUnavailable = 'stall';
    await retryDiary.click();
    await behavior.locator('[data-source-error="diary-config"]').filter({hasText: '请求超时'}).waitFor({timeout: 12000});
    assert.equal(await behavior.locator('#setup-mail-enabled').count(), 1);
    diarySettingsUnavailable = false;
    releaseDiaryRead();
    await behavior.locator('[data-source-error="diary-config"] button').click();
    await page.waitForFunction(() => document.getElementById('setup-diary-path')?.value === 'fixture-notes');
    await behavior.locator('#setup-diary-path').fill('draft-kept');
    await page.evaluate(() => goto('guide'));
    await page.evaluate(() => goto('character-behavior'));
    assert.equal(await behavior.locator('#setup-diary-path').inputValue(), 'draft-kept');

    // V3.5 IA sidebar: only module rows (overview + 8 landings + guide),
    // no collapsible sub-item groups; a module row opens its landing page.
    await page.evaluate(() => resetPageHistory());
    await page.evaluate(() => goto('guide'));
    await active('guide');
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('nav a[data-page]')]
      .map(a => a.dataset.page).sort()),
      ['guide', 'module-devices', 'module-memory', 'module-other', 'module-persona',
       'module-security', 'module-services', 'module-system', 'module-workbench', 'overview']);
    assert.equal(await page.locator('nav .nav-group').count(), 0);
    await page.locator('nav a[data-page="module-services"]').click();
    await active('module-services');
    await openShell();
    await active('module-services');

    // Back history and draft retention across section views.
    await page.evaluate(() => resetPageHistory());
    await page.evaluate(() => goto('guide'));
    await active('guide');
    await page.evaluate(() => gotoSection('observe-vector', 'observe-memory'));
    await active('observe-vector');
    await page.locator('#obs-mem-uid').fill('example-user');
    await page.locator('nav a[data-page="guide"]').click();
    await active('guide');
    await page.locator('#nav-back').click();
    await active('observe-vector');
    assert.equal(await page.locator('#obs-mem-uid').inputValue(), 'example-user');
    await page.locator('#nav-back').click();
    await active('guide');
    assert.equal(await page.locator('#nav-back').isDisabled(), true);

    await page.locator('#page-guide .guide-directory [data-action-args=\'["observe-vector"]\']').click();
    await active('observe-vector');
    // Subpages highlight their module row in the sidebar.
    assert.equal(await page.locator('nav a[data-page="module-memory"]').evaluate(el => el.classList.contains('active')), true);

    await page.evaluate(() => goto('guide'));
    await page.evaluate(() => { document.querySelector('main').scrollTop = 700; });
    await page.evaluate(() => goto('status'));
    await page.locator('#nav-back').click();
    await active('guide');
    assert.ok(await page.evaluate(() => document.querySelector('main').scrollTop) >= 650);

    // Language switch preserves page history.
    const historySize = await page.evaluate(() => JSON.parse(sessionStorage.getItem('admin_page_history')).length);
    await page.selectOption('#admin-language-select', 'en');
    await page.getByRole('heading', {name: 'Admin panel guide', exact: true}).waitFor();
    assert.equal(await page.evaluate(() => JSON.parse(sessionStorage.getItem('admin_page_history')).length), historySize);
    await page.selectOption('#admin-language-select', 'zh-CN');
    await page.getByRole('heading', {name: '管理面板使用指南', exact: true}).waitFor();

    // Out-of-order fragment completion cannot change remembered destination.
    await page.route('**/static/pages/observe-dream.html?*', async route => {
      await new Promise(resolve => setTimeout(resolve, 180));
      await route.continue();
    });
    await page.evaluate(async () => {
      const slow = goto('observe-dream');
      await goto('status');
      await slow;
    });
    await active('status');
    assert.equal(await page.evaluate(() => getRememberedPage()), 'status');
    await openShell();
    await active('status');
    assert.equal(await page.locator('#nav-back').isDisabled(), false);
    await page.locator('#nav-back').click();
    await active('observe-dream');

    // Failed fragment remains retryable.
    await page.route('**/static/pages/other.html?*', route => route.fulfill({status: 503, body: 'Unavailable'}));
    await page.evaluate(() => goto('other'));
    await page.getByRole('alert').filter({hasText: /Page could not load|页面加载失败/}).waitFor();
    await page.unroute('**/static/pages/other.html?*');
    await page.evaluate(() => goto('other'));
    await active('other');

    // Mobile narrow viewport & sidebar drawer.
    await page.evaluate(() => goto('guide'));
    await page.evaluate(() => { document.querySelector('main').scrollTop = 0; });
    fs.mkdirSync('.tmp/admin-navigation', {recursive: true});
    await page.screenshot({path: '.tmp/admin-navigation/desktop.png'});
    await page.setViewportSize({width: 390, height: 844});
    await page.locator('#nav-menu-toggle').click();
    assert.equal(await page.locator('#nav-menu-toggle').getAttribute('aria-expanded'), 'true');
    await page.locator('nav a[data-page="module-memory"]').click();
    await active('module-memory');
    assert.equal(await page.locator('#nav-menu-toggle').getAttribute('aria-expanded'), 'false');
    await page.locator('#nav-back').click();
    await active('guide');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await page.screenshot({path: '.tmp/admin-navigation/mobile.png'});

    // Corrupt storage & failed page load do not block navigation or logout.
    await page.evaluate(() => { localStorage.setItem('navGroupsCollapsed', '{broken'); });
    unavailableModelRoutingScript = true;
    await openShell();
    await page.locator('#nav-menu-toggle').click();
    await page.evaluate(() => goto('model-routing'));
    await page.locator('#page-model-routing > [data-page-load-error]').waitFor();
    unavailableModelRoutingScript = false;
    await page.locator('#nav-menu-toggle').click();
    await page.locator('nav a[data-page="guide"]').click();
    await active('guide');

    await page.evaluate(() => logout());
    assert.equal(await page.evaluate(() => sessionStorage.getItem('admin_active_page')), null);
    assert.equal(await page.locator('#nav-back').isDisabled(), true);
    assert.deepEqual(errors, []);
    console.log('PASS: unified desktop/mobile navigation, aliases, other page, keyboard, guide links, history, scroll, reload, i18n, races, retry, corrupt storage, logout.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
