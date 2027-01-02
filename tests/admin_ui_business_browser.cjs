// Actual shared handlers and assets, synthetic API responses. Never reaches production.
// Single unified layout (no legacy/new switching).
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '..', 'admin', 'static');
const output = path.join(__dirname, '..', '.tmp', 'admin-all');
const origin = 'http://127.0.0.1:8769';

(async () => {
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({viewport: {width: 1440, height: 1100}});
    const page = await context.newPage();
    const errors = [], writes = [];
    let promptTokens = 50000;
    let denyProxy = false;
    let serverEnabled = false;
    const configuredFixture = 'fixture_configured';
    page.on('pageerror', e => errors.push(e.message));
    const presets = {};
    await page.route('**/*', route => {
      const req = route.request(), url = new URL(req.url()), endpoint = url.pathname;
      if (url.origin === origin && endpoint.startsWith('/static/')) {
        const file = path.resolve(root, decodeURIComponent(endpoint.slice(8)));
        assert.ok(file.startsWith(root + path.sep));
        return route.fulfill({
          body: fs.readFileSync(file),
          contentType: ({'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2'})[path.extname(file)] || 'application/octet-stream',
        });
      }
      if (req.method() === 'POST' && endpoint === '/user-data/assets') {
        writes.push({method: 'POST', path: endpoint, body: req.postDataBuffer().toString()});
        return route.fulfill({json: {status: 'available'}});
      }
      if (req.method() !== 'GET') writes.push({method: req.method(), path: endpoint, body: req.postDataJSON()});
      let data;
      if (endpoint === '/proxy') {
        if (denyProxy) return route.fulfill({status: 403, body: 'fixture-scope-denied'});
        data = {enabled: false, http: 'http://initial.proxy.test:8080', https: '', model_connection_mode: 'follow_global'};
      }
      if (endpoint === '/image-presets') data = {presets, routes: {}, purposes: []};
      if (endpoint.startsWith('/image-presets/presets/')) { presets[decodeURIComponent(endpoint.split('/').at(-1))] = req.postDataJSON(); data = {}; }
      if (endpoint === '/vision-params') data = {enabled: false, provider: 'custom', base_url: '', model: ''};
      if (endpoint === '/image-recognition') data = {mode: 'vision', provider: 'glm', api_protocol: 'glm_layout_parsing', model: 'fixture-ocr', endpoint_url: '', base_url: ''};
      if (endpoint === '/settings/mcp') data = {enabled: false, servers: [{
        name: configuredFixture, enabled: serverEnabled, transport: 'streamable_http',
        url: 'https://mcp.example.test/mcp', use_proxy: false, headers: {},
        allow_tools: ['stored_tool'], require_local_policy: true,
        tool_states: [], tool_presets: [], runtime: {connected: false, tools: []},
      }]};
      if (endpoint === '/settings/mcp/' + configuredFixture && req.method() === 'PATCH') {
        serverEnabled = req.postDataJSON().enabled;
        data = {reload_status: 'reloaded'};
      }
      if (endpoint === '/settings/mcp/test') data = {tools: [{name: 'fixture_read', description: 'Test fixture only', inputSchema: {type: 'object', properties: {}}}]};
      if (endpoint === '/settings/mcp/import') data = {reload_status: 'reloaded'};
      if (endpoint === '/user-data/assets') data = {categories: [{id: 'sticker', group: 'stickers', scope: 'global', upload_fields: ['logical_id', 'file', 'emotion'], emotions: {neutral: '通用', happy: '开心'}, extensions: ['.png', '.webp'], max_bytes: 10000}], assets: [], bindings: {}};
      if (endpoint === '/player/state') data = {music_control_enabled: false, session: {generation: 1, session_id: 'fixture-session', revision: 1, host_online: false}};
      if (endpoint === '/player/library') data = {items: []};
      if (endpoint === '/characters') data = {characters: [{id: 'fixture', label: 'Fixture', filename: 'fixture.json'}], active_id: 'fixture'};
      if (endpoint === '/model-presets/routing-profiles') data = {profiles: []};
      if (endpoint === '/character/fixture/model-routing' || endpoint === '/character/fixture/asset-bindings') data = {};
      if (endpoint.startsWith('/observe/prompt-layers/')) data = {n: 0, total_snapshots: 1, snapshot: {captured_at: '2026-01-01T12:00:00', estimated_tokens: promptTokens, origin: {origin: 'proactive', trigger_name: 'fixture', seed_prompt: 'Long fixture '.repeat(100)}, removed_layers: ['fixture'], layers: []}};
      if (data === undefined) return route.fulfill({status: 403, contentType: 'application/json', body: '{}'});
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(data)});
    });

    await page.goto(origin + '/static/index.html');
    await page.evaluate(() => {
      document.getElementById('auth-overlay').style.display = 'none';
      document.getElementById('app').style.display = 'flex';
    });

    async function openPage(name, section) {
      await page.evaluate(async ([name, section]) => {
        // V3.5 IA: settings live in section subviews; open the owning view.
        if (section) await gotoSection(name, section); else await goto(name);
        const el = document.querySelector('.page.active');
        el.querySelectorAll('[data-pk-collapsed="true"] > .cardhead > .pk-collapse').forEach(button => button.click());
        el.querySelectorAll('details').forEach(n => n.open = true);
      }, [name, section || null]);
    }

    // 1. setup (+ setup-network proxy)
    await openPage('setup', 'setup-network');
    await page.waitForFunction(() => document.getElementById('proxy-http')?.value === 'http://initial.proxy.test:8080');
    await page.locator('#proxy-http').fill('http://proxy.example.test:8080');
    await page.locator('#proxy-model-mode').selectOption('auto');
    await page.locator('[data-action="saveProxy"]').click();
    await page.waitForFunction(() => document.getElementById('toast').textContent.includes('已保存'));
    assert.equal(writes.filter(w => w.path === '/proxy').length, 1);
    assert.equal(writes.at(-1).body.model_connection_mode, 'auto');
    denyProxy = true;
    await page.locator('[data-action="saveProxy"]').click();
    await page.waitForFunction(() => document.getElementById('toast').textContent.includes('403'));
    denyProxy = false;

    // 2. model-routing (image preset + role-bindings alignment)
    await openPage('model-routing', 'model-vision');
    await page.locator('[data-action="openCreateImagePreset"]').click();
    await page.locator('#image-preset-name').fill('fixture_connection');
    await page.locator('#vision-model-select').fill('fixture/model:version');
    await page.locator('#vision-base-url').fill('https://api.example.test/v1');
    assert.equal(await page.locator('#image-ocr-fields').isVisible(), false);
    await page.locator('[data-action="saveImagePreset"]').click();
    await page.waitForFunction(() => document.getElementById('vision-connections-body').textContent.includes('fixture_connection'));
    assert.equal(writes.filter(w => w.path === '/image-presets/presets/fixture_connection').length, 1);
    await page.evaluate(() => gotoSection('model-routing', 'model-role'));
    await page.locator('[aria-controls="binding-assets-editor"]').click();
    const fields = page.locator('[data-binding-asset]');
    await fields.first().waitFor({state:'visible'});
    const boxes = await fields.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().left));
    assert.equal(boxes.length, 4);
    assert.ok(boxes.every(x => Math.abs(x - boxes[0]) < 1), 'all binding fields align');
    await page.keyboard.press('Escape');

    // 3. mcp
    await openPage('mcp');
    await page.locator('#mcp-import-name').fill('fixture_server');
    await page.locator('#mcp-import-url').fill('https://mcp.example.test/mcp');
    await page.locator('[data-action="testMcpImport"]').click();
    await page.waitForFunction(() => !document.getElementById('mcp-import-save').disabled);
    await page.locator('[data-mcp-import-tool="fixture_read"]').check();
    await page.locator('#mcp-import-save').click();
    await page.waitForFunction(() => document.getElementById('mcp-import-save').disabled);
    assert.equal(writes.filter(w => w.path === '/settings/mcp/import').length, 1);
    assert.deepEqual(writes.at(-1).body.allow_tools, ['fixture_read']);

    // 3b. configured connection, authorization and delete are distinct tasks.
    const configured = page.locator('[data-mcp-server-card="' + configuredFixture + '"]');
    await configured.waitFor({state: 'visible'});
    const manage = configured.getByRole('button', {name: '管理'});
    assert.equal(await manage.getAttribute('aria-expanded'), 'false');
    assert.equal(await configured.locator('[data-action="deleteMcpServer"]').isVisible(), false);
    await manage.click();
    assert.equal(await manage.getAttribute('aria-expanded'), 'true');
    const permissions = configured.locator('#mcp-permissions-' + configuredFixture);
    if (!await permissions.evaluate(el => el.open)) await permissions.locator('summary').click();
    assert.equal(await configured.locator('[data-mcp-server]').count(), 0);
    await configured.locator('#mcp-server-enabled-' + configuredFixture).check();
    const saved = page.waitForResponse(r => r.url().endsWith('/settings/mcp/' + configuredFixture) && r.request().method() === 'PATCH');
    await configured.locator('[data-action="saveMcpServer"]').click();
    assert.equal((await saved).status(), 200);
    await page.waitForFunction(() => document.querySelector('#mcp-server-enabled-fixture_configured').checked);
    const configuredWrites = writes.filter(w => w.path === '/settings/mcp/' + configuredFixture);
    assert.equal(configuredWrites.length, 1);
    assert.equal(configuredWrites[0].method, 'PATCH');
    assert.equal(configuredWrites[0].body.enabled, true);
    assert.equal(Object.hasOwn(configuredWrites[0].body, 'allow_tools'), false);
    const danger = configured.locator('#mcp-danger-' + configuredFixture);
    if (!await danger.evaluate(el => el.open)) await danger.locator('summary').click();
    page.once('dialog', dialog => dialog.dismiss());
    await danger.locator('[data-action="deleteMcpServer"]').click();
    assert.equal(writes.filter(w => w.path === '/settings/mcp/' + configuredFixture && w.method === 'DELETE').length, 0);

    // 4. data-management (user-data upload field style)
    await openPage('data-management', 'user-data');
    await page.locator('#user-data-upload-logical_id').fill('fixture-asset');
    const fieldBg = await page.locator('#user-data-upload-logical_id').evaluate(n => getComputedStyle(n).backgroundColor);
    assert.equal(fieldBg, 'rgb(241, 242, 247)');
    const emotion = page.locator('#user-data-upload-emotion');
    assert.equal(await emotion.inputValue(), 'neutral');
    assert.equal(await emotion.locator('option:checked').innerText(), '通用');
    await emotion.selectOption({label: '开心'});
    await page.locator('#user-data-upload-file').setInputFiles({
      name: 'wave.webp', mimeType: 'image/webp', buffer: Buffer.from('fixture-webp'),
    });
    await Promise.all([
      page.waitForResponse(res => res.url().endsWith('/user-data/assets') && res.request().method() === 'POST'),
      page.locator('[data-action="uploadUserDataAsset"]').click(),
    ]);
    const uploads = writes.filter(w => w.path === '/user-data/assets');
    assert.equal(uploads.length, 1);
    assert.match(uploads[0].body, /name="emotion"\r\n\r\nhappy\r\n/);
    assert.match(uploads[0].body, /filename="wave.webp"/);


    // 5. character-behavior (listening audio element identity + xhs spacing)
    await openPage('character-behavior', 'listening-player');
    const audio = await page.locator('#listening-audio').elementHandle();
    await page.evaluate(() => gotoSection('character-behavior', 'behavior-reading'));
    // Cardfix: the xhs settings card renders flat (no generated disclosure
    // fold); its fields are directly visible without expanding anything.
    await page.locator('#xhs-max-images').waitFor({state: 'visible'});
    assert.equal(await page.locator('#xhs-enabled').evaluate(n => n.closest('details')), null);
    const spacing = await page.locator('#xhs-max-images').evaluate(n => {
      const button = document.querySelector('[data-action="saveXiaohongshuSettings"]');
      return button.getBoundingClientRect().top - n.getBoundingClientRect().bottom;
    });
    assert.ok(spacing >= 16, 'visible field/save button gap: ' + spacing);
    assert.equal(await audio.evaluate(n => n === document.getElementById('listening-audio')), true);

    // 6. observe-prompt (summary tone, keyboard collapse, narrow viewport)
    await openPage('observe-prompt');
    await page.locator('#obs-prompt-uid').fill('fixture-owner');
    await page.locator('[data-action="loadObservePrompt"]').click();
    const estimate = page.locator('#obs-prompt-summary strong').first();
    await estimate.filter({hasText: '50,000'}).waitFor();
    assert.equal(await page.locator('#obs-prompt-summary-card').isVisible(), true);
    assert.equal(await estimate.evaluate(el => getComputedStyle(el).color), 'rgb(245, 158, 11)');
    promptTokens = 50001;
    await page.locator('[data-action="loadObservePrompt"]').click();
    await estimate.filter({hasText: '50,001'}).waitFor();
    const signal = page.locator('#obs-prompt-summary strong[data-pk-tone]');
    assert.equal(await signal.count(), 1);
    assert.equal(await page.locator('#obs-prompt-uid').evaluate(n => n.labels[0].textContent.trim()), '用户 ID');
    assert.equal(await page.locator('#obs-prompt-n').evaluate(n => n.labels[0].querySelector('span').textContent), '对话轮次');
    await page.evaluate(() => window.AdminDrawer.openAreaDrawer('memory-prompt'));
    assert.equal(await page.locator('#admin-drawer .ia-drawer-row').count(), 3);
    assert.equal(await page.locator('#admin-drawer .ia-drawer-sub').count(), 0);
    await page.keyboard.press('Escape');
    assert.equal(await signal.getAttribute('data-pk-tone'), 'error');
    // Cardfix: cards no longer carry a .pk-collapse fold; content stays
    // expanded and visible (there is no keyboard collapse to toggle).
    assert.equal(await page.locator('#obs-recall-card .pk-collapse').count(), 0);
    assert.equal(await page.locator('#obs-recall-card').isVisible(), true);
    await page.setViewportSize({width: 480, height: 900});
    await page.waitForTimeout(200);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));

    assert.deepEqual(errors, []);
    console.log('PASS: unified proxy/image/MCP payloads and single writes, scope-denied errors, dynamic assets, spacing, stable audio, narrow viewport.');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
