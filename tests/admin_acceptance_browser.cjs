// Exercise the shipped UI against synthetic HTTP responses. No live backend,
// credentials, mailbox, model service or external request is accessible.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.ADMIN_TEST_URL;

(async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.ADMIN_TEST_BROWSER || undefined});
  try {
    const context = await browser.newContext({viewport:{width:1365,height:900}});
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const errors = [];
    const writes = [];
    let sticker = {enabled: true, trigger_prob: 0.06};
    const profile = {chat: 'main'};
    let policy = {qq_limits:{}, qq_profile:{character:'fixture_character'}};
    let subs = {character:'fixture_character', account:'11', profiles:['base'], routes:{},
      effective:{decision:{effective_profile:'base',effective_preset:'mini'}}, entries:[], states:[], revision:0};
    const socialRoom = {id:'a'.repeat(24),label:'abc123',title:'装帧社',platform:'onebot',managed:true,
      settings:{receiving:true,simulation:true,summaries:true,hours:null,memory:'cache',diary:false,share:false},
      state:'live',visibility:'text',configured:'text',live_send:true,summary:true,route:true,
      counts:{received:3,silent:1,reply_unavailable:1},unread:1,watched_unread:1,
      timeline:[],moments:[{source:4,mode:'summary',diary:true}],
      people:[{id:'b'.repeat(24),person:'person-a',names:['绿','蓝'],seen:1,exchange:0,following:0,observations:[]}]};
    const channels = {};
    let needsSetup = false;
    let oauth = {configured:false, source:'none', client_secret_set:false};
    let language = 'zh';
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== base) return route.abort('blockedbyclient');
      if (url.pathname.startsWith('/static/')) return route.continue();
      let data = {};
      let status = 200;
      const method = request.method();
      const body = request.postDataJSON();
      if (method !== 'GET') writes.push({path:url.pathname, method, body});
      if (url.pathname.startsWith('/settings/social/external/')) {
        const kind = url.pathname.split('/').pop();
        if (method === 'PUT') {
          const {token, ...settings} = body.settings;
          channels[kind] = {revision:body.revision+1,settings,state:'connected',token_configured:!!token,
            privacy:true,rooms:{'-33':{visibility:'mentions', state:'live', stops:[]}}};
        }
        data = {character:'fixture_character',revision:0,settings:{},state:'disabled',drafts:0,replied:0,
          watch:['67890'],account:12345,...channels[kind]};
      } else if (url.pathname === '/settings/social/qq') {
        if (method === 'PUT') subs = {...subs,...body,revision:body.revision+1,
          states:body.entries.map(e=>({state:e.delivery,summary:e.summary,initiate:false}))};
        data = subs;
      } else if (url.pathname === '/settings/social') {
        if (method === 'POST') {
          if (body.action === 'settings') socialRoom.settings = body.settings;
          data = {affected:1};
        } else data = {rooms:[socialRoom]};
      } else if (url.pathname === '/settings/clients') {
        if (method === 'PUT') policy = {...policy, ...body};
        data = {...policy, clients:{qq:{effective_state:'connected'}, desktop:{}, mobile:{}},
          qq_guard:{account:'11', denied:7, stops:[], outcomes:[{target:'g:33', reason:'format', at:100}]}};
      } else if (url.pathname === '/settings/feature-flags') {
        data = {flags:{}};
      } else if (url.pathname === '/settings/clients/qq-guard') {
        data = {account:'11', denied:7, stops:body.action === 'pause' ? [{target:'', reason:'manual', until:0}] : []};
      } else if (url.pathname === '/auth/whoami') {
        status = request.headers().authorization === 'Bearer fixture-admin' ? 200 : 401;
        data = {scopes:['admin']};
      } else if (url.pathname === '/settings/setup-status') {
        data = {needs_setup:needsSetup, owner:{configured:true}, embedding:{}};
      } else if (url.pathname === '/settings/prompt-language') {
        if (method === 'POST') language = body.language;
        data = {effective_language:language};
      } else if (url.pathname === '/settings/gmail/oauth/config') {
        if (method === 'PUT') oauth = {configured:true, source:'private_file',
          client_id:body.client_id, redirect_uri:body.redirect_uri, client_secret_set:true, credential_revision:'fixture'};
        data = oauth;
      } else if (url.pathname === '/settings/gmail') {
        data = {configured:oauth.configured, char_id:'fixture_character', connected:false,
          token_state:oauth.configured ? 'waiting_authorization' : 'not_configured', scopes:[],
          sync_enabled:false, sync_interval_seconds:300};
      } else if (url.pathname === '/sticker-config') {
        if (method === 'PUT') sticker = {...sticker, ...body};
        data = sticker;
      } else if (url.pathname === '/model-presets') {
        data = {active_routing: 'basic', presets: {main:{model:'large'}, mini:{model:'small'}},
                routing_profiles:{basic:profile}};
      } else if (url.pathname === '/model-presets/routing-profiles/basic' && method === 'PUT') {
        Object.assign(profile, body);
        data = {ok:true};
      } else if (url.pathname === '/settings/base-model') {
        data = {configured:true};
      } else if (url.pathname === '/settings/optional-models') {
        data = {models:[]};
      } else if (url.pathname === '/characters') {
        data = {characters:[], active_id:'fixture_character'};
      } else {
        // Unknown API calls cannot read private state or perform writes.
        status = 403;
      }
      await route.fulfill({status, contentType:'application/json', body:JSON.stringify(data)});
    });
    async function active(name) {
      await page.locator(`#page-${name}.active[data-page-loaded="true"]`).waitFor();
    }
    await page.goto(base + '/static/index.html');
    await page.locator('#key-input').fill('invalid-fixture');
    await page.locator('[data-action="doLogin"]').click();
    await page.locator('#auth-err').filter({hasText:'密钥错误'}).waitFor();
    assert.equal(await page.locator('#auth-overlay').isVisible(), true);
    assert.equal(await page.evaluate(() => localStorage.getItem('qq_admin_key')), null);
    assert.deepEqual(writes, []);
    await page.locator('#key-input').fill('fixture-admin');
    await page.locator('[data-action="doLogin"]').click();
    await active('overview');
    await page.evaluate(() => gotoSection('client-settings', 'client-qq-scope'));
    const guard = page.locator('#qq-guard');
    await guard.getByText(/g:33.*格式拒绝/).waitFor();
    await page.locator('#qq-limit-state').filter({hasText:'未设额外额度'}).waitFor();
    await page.locator('#qq-limit-group').fill('9');
    await page.locator('#qq-profile-interests').fill('装帧');
    await page.locator('[data-action="saveQQPolicy"]').click();
    await page.locator('#qq-limit-state').filter({hasText:'每个群 9'}).waitFor();
    assert.deepEqual(writes.find(w => w.path === '/settings/clients' && w.method === 'PUT').body, {
      qq_limits:{group:9}, qq_profile:{character:'fixture_character', traits:'', style:'', interests:'装帧', stance:''},
    });
    await page.reload({waitUntil:'networkidle'});
    await page.evaluate(() => gotoSection('client-settings', 'client-qq-scope'));
    await page.locator('#qq-limit-state').filter({hasText:'每个群 9'}).waitFor();
    assert.equal(await page.locator('#qq-profile-interests').inputValue(), '装帧');
    await page.locator('#qq-limit-group').fill('');
    await page.locator('[data-action="saveQQPolicy"]').click();
    await page.locator('#qq-limit-state').filter({hasText:'未设额外额度'}).waitFor();
    await page.locator('[data-layout-key="client-qq-scope"]').screenshot({path:'.tmp/admin-navigation/qq-scope.png'});
    const subscriptions = page.locator('#qq-subscriptions');
    const saveSubs = subscriptions.getByRole('button', {name:'保存会话与路由'});
    await subscriptions.getByRole('button', {name:'添加群'}).click();
    await subscriptions.locator('input[name=target]').fill('33');
    await subscriptions.locator('input[name=label]').fill('装帧社');
    await subscriptions.locator('select[name=delivery]').selectOption('live');
    await subscriptions.locator('select[name=participation]').selectOption('continue');
    await subscriptions.locator('input[name=watch]').fill('22，44');
    await subscriptions.locator('input[name=summary]').check();
    await subscriptions.locator('select[name=decision]').selectOption('base');
    await saveSubs.click();
    await subscriptions.locator('summary').filter({hasText:'正式发送'}).waitFor();
    assert.deepEqual(subs.entries[0].watch,['22','44']);
    assert.equal(subs.entries[0].account,'11');
    assert.equal(subs.entries[0].initiate,false);
    await page.reload({waitUntil:'networkidle'});
    await page.evaluate(() => gotoSection('client-settings', 'client-qq-scope'));
    await subscriptions.locator('summary').filter({hasText:'装帧社'}).click();
    assert.equal(await subscriptions.locator('select[name=participation]').inputValue(),'continue');
    assert.equal(await subscriptions.locator('select[name=decision]').inputValue(),'base');
    await subscriptions.screenshot({path:'.tmp/admin-navigation/qq-subscriptions.png'});
    await subscriptions.locator('select[name=delivery]').selectOption('simulation');
    await saveSubs.click();
    await subscriptions.locator('summary').filter({hasText:'模拟发送'}).click();
    await subscriptions.getByRole('button', {name:'移除'}).click();
    await Promise.all([page.waitForResponse(r => r.url().endsWith('/settings/social/qq') &&
      r.request().method() === 'PUT'), saveSubs.click()]);
    assert.equal(subs.entries.length,0);
    await guard.getByRole('button', {name:'立即停发'}).click();
    await guard.getByText('手动停发', {exact:false}).waitFor();
    page.once('dialog', dialog => dialog.accept());
    await guard.getByRole('button', {name:'核实后恢复'}).click();
    await guard.getByRole('button', {name:'立即停发'}).waitFor();
    assert.deepEqual(writes.filter(w => w.path.endsWith('/qq-guard')).map(w => w.body), [
      {account:'11', target:'', action:'pause', verified:false},
      {account:'11', target:'', action:'resume', verified:true},
    ]);
    await page.evaluate(() => gotoSection('client-settings','client-social'));
    const activity = page.locator('#social-review');
    await activity.locator('summary').filter({hasText:'装帧社'}).click();
    await activity.getByText('主动沉默 1',{exact:false}).waitFor();
    await activity.getByText('当前无回复资格 1',{exact:false}).waitFor();
    await activity.getByText('日记候选',{exact:false}).last().waitFor();
    await activity.locator('select').first().selectOption('durable');
    await activity.locator('input[type=number]').fill('720');
    await activity.getByLabel('允许角色选为本地日记候选').check();
    await activity.getByLabel('允许与已确认的发言人在私聊延续其公开话题').check();
    page.once('dialog', dialog => dialog.accept());
    await activity.getByRole('button',{name:'保存会话设置'}).click();
    await activity.getByText('已更新，影响数量',{exact:false}).waitFor();
    assert.equal(socialRoom.settings.share,true);
    assert.equal(socialRoom.settings.diary,true);
    await page.reload({waitUntil:'networkidle'});
    await page.evaluate(() => gotoSection('client-settings','client-social'));
    await activity.locator('summary').filter({hasText:'装帧社'}).click();
    assert.equal(await activity.locator('select').first().inputValue(),'durable');
    assert.equal(await activity.locator('input[type=number]').inputValue(),'720');
    await activity.locator('summary').filter({hasText:'person-a'}).click();
    await activity.getByRole('button',{name:'拒绝联系'}).waitFor();
    await activity.screenshot({path:'.tmp/admin-navigation/qq-memory.png'});
    const telegram = page.locator('#telegram-social');
    await telegram.locator('summary').click();
    await telegram.locator('[name=enabled]').check();
    await telegram.locator('[name=token]').fill('123:synthetic');
    await telegram.getByRole('button',{name:'添加 Telegram 群'}).click();
    await telegram.locator('[name=chat]').fill('-33');
    await telegram.locator('[name=topics]').fill('7,8');
    await telegram.locator('[name=reply]').check();
    await telegram.getByRole('button',{name:'保存渠道设置'}).click();
    await telegram.getByText(/隐私模式开启/).waitFor();
    assert.equal(await telegram.locator('[name=token]').inputValue(),'');
    assert.deepEqual(channels.telegram.settings.groups[0].topics,[7,8]);
    await telegram.screenshot({path:'.tmp/admin-navigation/telegram.png'});
    await page.evaluate(() => gotoSection('client-settings','client-qq-zone'));
    const zone = page.locator('#qzone-social');
    await zone.locator('summary').click();
    await zone.locator('[name=enabled]').check();
    await zone.locator('[name=like]').check();
    await zone.getByRole('button',{name:'保存渠道设置'}).click();
    await zone.locator('summary').filter({hasText:'已连接'}).waitFor();
    assert.deepEqual(channels.zone.settings,{enabled:true,like:true,memory:false,comment:false});
    await zone.screenshot({path:'.tmp/admin-navigation/space.png'});
    await page.evaluate(() => goto('guide'));
    await active('guide');
    await page.reload({waitUntil:'networkidle'});
    await active('guide');
    needsSetup = true;
    await page.reload({waitUntil:'networkidle'});
    await active('setup');
    needsSetup = false;
    await page.evaluate(() => gotoSection('model-routing', 'model-text'));
    await page.locator('#mr-profiles-body [data-action="openProfileModal"]').click();
    const helper = page.locator('#mr-profile-cat-select-role_helper');
    assert.equal(await helper.inputValue(), '');
    assert.equal(await page.locator('#mr-profile-fallback-role_helper').isDisabled(), true);
    await helper.selectOption('mini');
    await page.locator('#mr-profile-modal [data-action="submitProfileModal"]').click();
    await page.locator('#mr-profile-modal').waitFor({state:'hidden'});
    assert.equal(profile.role_helper, 'mini');
    assert.equal(profile.chat, 'main');
    assert.equal(profile.fallback.role_helper, '');
    await page.evaluate(() => gotoSection('character-behavior', 'output-settings'));
    const smart = page.locator('#sticker-smart');
    assert.equal(await smart.isChecked(), false);
    await smart.check();
    assert.equal(await page.locator('#sticker-trigger-prob').isDisabled(), true);
    await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/sticker-config') && r.request().method() === 'PUT'),
      page.locator('[data-action="saveStickerConfig"]').click(),
    ]);
    assert.deepEqual(sticker, {enabled:true, trigger_prob:0.06, smart:true});
    // V3.5 IA: subpages are reached via landings/drawers; the Gmail OAuth
    // form lives in the mail-config section view of character-behavior.
    await page.evaluate(() => gotoSection('character-behavior', 'mail-config'));
    await active('character-behavior');
    // First-time setup opens OAuth automatically; later visits keep it collapsed.
    await page.locator('#setup-gmail-client-id').waitFor();
    await page.locator('#setup-gmail-oauth-status').filter({hasText:'未配置'}).waitFor();
    assert.equal(await page.locator('#setup-gmail-client-secret').getAttribute('type'), 'password');
    const letters = page.locator('#setup-gmail-social');
    await letters.locator('summary').click();
    await letters.locator('[name=enabled]').check();
    await letters.locator('[name=contacts]').fill('peer@example.test');
    await letters.locator('[name=draft]').check();
    await letters.getByRole('button',{name:'保存渠道设置'}).click();
    await letters.locator('summary').filter({hasText:'已连接'}).waitFor();
    assert.deepEqual(channels.gmail.settings.contacts,['peer@example.test']);
    assert.equal(await letters.locator('[name=draft]').isChecked(),true);
    await letters.screenshot({path:'.tmp/admin-navigation/letters.png'});
    await page.locator('#setup-gmail-client-id').fill('123-fixture.apps.googleusercontent.com');
    await page.locator('#setup-gmail-client-secret').fill('fixture-browser-secret');
    await page.locator('#setup-gmail-redirect-uri').fill('https://example.test/settings/gmail/oauth/callback');
    await page.locator('#setup-gmail-oauth-save').click();
    await page.locator('#setup-gmail-oauth-status').filter({hasText:'已配置'}).waitFor();
    await page.waitForFunction(() => document.getElementById('setup-gmail-client-secret').value === '');
    const saved = writes.filter(write => write.path === '/settings/gmail/oauth/config');
    assert.equal(saved.length, 1);
    assert.equal(saved[0].method, 'PUT');
    assert.equal(saved[0].body.client_secret, 'fixture-browser-secret');
    assert.equal(saved[0].body.client_id, oauth.client_id);
    assert.equal(saved[0].body.redirect_uri, oauth.redirect_uri);
    assert.ok(!(await page.locator('body').innerText()).includes('fixture-browser-secret'));
    await page.selectOption('#admin-language-select', 'en');
    await active('character-behavior');
    await page.locator('#setup-gmail-oauth-status').filter({hasText:/^Configured$/}).waitFor();
    assert.equal(await page.locator('#setup-gmail-client-id').inputValue(), oauth.client_id);
    assert.equal(await page.locator('#setup-gmail-client-secret').inputValue(), '');
    const advanced = page.locator('#mail-oauth-card');
    if (!await advanced.evaluate(el => el.open)) await advanced.locator('summary').click();
    await page.getByRole('button', {name:'Save', exact:true}).and(page.locator('#setup-gmail-oauth-save')).waitFor();
    await page.locator('#setup-gmail-client-id').fill('draft.apps.googleusercontent.com');
    await page.locator('nav a[data-page="guide"]').click();
    await active('guide');
    await page.locator('#nav-back').click();
    await active('character-behavior');
    assert.equal(await page.locator('#setup-gmail-client-id').inputValue(), 'draft.apps.googleusercontent.com');
    // Discover actual save buttons in every loaded fragment, then execute i18n.
    await page.evaluate(async () => {
      for (const element of document.querySelectorAll('[data-page-fragment]')) {
        const response = await fetch(`/static/pages/${element.dataset.pageFragment}.html`);
        const host = document.createElement('div');
        host.hidden = true;
        host.dataset.testTranslations = 'true';
        const fragment = document.createElement('template');
        fragment.innerHTML = await response.text();
        for (const button of fragment.content.querySelectorAll('button')) {
          if (button.dataset.i18n === 'common.save' || button.dataset.i18n === 'settings_center.save'
              || /^(保存|Save\\b)/.test(button.textContent.trim())) {
            const copy = button.cloneNode(true);
            copy.removeAttribute('id');
            host.append(copy);
          }
        }
        document.body.append(host);
      }
    });
    for (const [lang, expected] of [['zh-CN','保存'], ['en','Save']]) {
      await page.selectOption('#admin-language-select', lang);
      // Language changes replace fragments; the control is briefly unmounted.
      await page.waitForFunction(value => document.getElementById('setup-gmail-oauth-save')?.textContent.trim() === value, expected);
      const buttons = await page.locator('button[data-i18n="common.save"], button[data-i18n="settings_center.save"]').allTextContents();
      assert.ok(buttons.length > 0);
      for (const text of buttons) assert.equal(text.trim(), expected);
      const missing = await page.locator('[data-test-translations] button').evaluateAll(buttons => buttons
        .filter(button => !button.dataset.i18n)
        .map(button => button.outerHTML));
      assert.deepEqual(missing, []);
      const localizedButtons = await page.locator('[data-test-translations] button').allTextContents();
      const saveLabel = lang === 'en' ? /^Save\b/i : /^保存/;
      for (const label of localizedButtons) assert.match(label.trim(), saveLabel);
    }
    // Wait for the translated sources to move back into the active consolidated
    // page; a matching button can still be in its hidden source during reload.
    await page.waitForFunction(() => document.querySelector('#page-character-behavior #setup-gmail-oauth-save'));
    await page.screenshot({path:'.tmp/admin-navigation/oauth-en.png'});
    assert.deepEqual(errors, []);
    console.log('PASS: login denial/success, refresh restore, setup redirect, config PUT, secret clearing, bilingual save buttons, draft/history/language persistence.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
