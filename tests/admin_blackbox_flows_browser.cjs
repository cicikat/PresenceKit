// Pure black-box Playwright flows against synthetic HTTP responses.
// Relies only on visible navigation/controls, HTTP payloads, and rendered status/toasts
// (never binds to JS filenames, internal functions, or legacy/new toggle).
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.ADMIN_TEST_URL;

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.ADMIN_TEST_BROWSER || undefined});
  try {
    const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const errors = [];
    const writes = [];
    page.on('pageerror', error => errors.push(error.message));

    let state = {
      activeRouting: 'default',
      defaultPreset: 'fixture_chat',
      activeCharId: 'fixture_char',
      mcpEnabled: false,
      mcpServers: [],
      toolsWeatherProxy: false,
      xhsEnabled: false,
      baseModel: {
        configured: true,
        preset_name: 'fixture_chat',
        base_url: 'https://api.example.test/v1',
        model: 'fixture-model-1',
        api_key_set: true,
        api_key_masked: 'sk-***123',
      },
      owner: {configured: false, owner_id: '', owner_birthday: ''},
      charDoc: {
        type: 'json',
        filename: 'fixture_char.json',
        name: 'Fixture Companion',
        gender: 'female',
        scenario: 'Initial scenario',
        system_prompt: 'Initial system prompt',
        description: 'Initial description',
        personality: 'Warm and calm',
        mes_example: '',
        first_mes: '',
        post_history_instructions: '',
        post_history_extra: '',
        alternate_greetings: [],
        world_book: [],
        anniversaries: [],
        presence_ext: {},
      },
    };

    await page.route('**/*', async route => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.origin !== base) return route.abort('blockedbyclient');
      if (url.pathname.startsWith('/static/')) return route.continue();

      const method = req.method();
      let body = null;
      try { body = req.postDataJSON(); } catch (_) { body = null; }
      if (method !== 'GET') writes.push({method, path: url.pathname, body});

      const p = url.pathname;
      const json = (data, status = 200) =>
        route.fulfill({status, contentType: 'application/json', body: JSON.stringify(data)});

      if (p === '/auth/whoami') {
        return req.headers().authorization === 'Bearer fixture-admin'
          ? json({scopes: ['admin']})
          : json({detail: 'unauthorized'}, 401);
      }
      if (p === '/settings/setup-status') {
        return json({
          needs_setup: !state.owner.configured,
          owner: state.owner,
          embedding: {configured: true, provider: 'api', model: 'text-embedding-3-small'},
        });
      }
      if (p === '/settings/prompt-language') return json({effective_language: 'zh'});
      if (p === '/settings/base-model') {
        if (method === 'PUT') {
          state.baseModel = {...state.baseModel, configured: true, base_url: body.base_url, model: body.model};
          return json({ok: true, reload_status: 'reloaded'});
        }
        return json(state.baseModel);
      }
      if (p === '/settings/embedding') return json({configured: true, mode: 'api', model: 'text-embedding-3-small'});
      if (p === '/settings/optional-models') return json({models: []});
      if (p === '/scheduler/config') {
        if (method === 'PUT') {
          state.owner = {configured: true, owner_id: body.owner_id, owner_birthday: body.owner_birthday || ''};
          return json({ok: true});
        }
        return json({owner_id: state.owner.owner_id, owner_birthday: state.owner.owner_birthday});
      }
      if (p === '/proxy') return json({enabled: false, http: '', https: '', model_connection_mode: 'follow_global'});
      if (p === '/system/secrets-book') return json({available: false});

      // Characters
      if (p === '/characters') {
        return json({
          characters: [
            {id: 'fixture_char', label: 'Fixture Companion', filename: 'fixture_char.json'},
            {id: 'alt_char', label: 'Alt Companion', filename: 'alt_char.json'},
          ],
          active_id: state.activeCharId,
        });
      }
      if (p === '/characters/active-info') return json({id: state.activeCharId, name: state.charDoc.name});
      if (p === '/characters/active' && method === 'PUT') {
        state.activeCharId = body.id;
        return json({id: body.id, label: body.id === 'alt_char' ? 'Alt Companion' : 'Fixture Companion', message: '已切换当前角色'});
      }
      if (p === '/characters/fixture_char.json') {
        if (method === 'PUT') {
          state.charDoc = {...state.charDoc, ...body};
          return json({ok: true});
        }
        return json(state.charDoc);
      }
      if (p === '/characters/alt_char.json') {
        return json({...state.charDoc, filename: 'alt_char.json', name: 'Alt Companion'});
      }
      if (p === '/settings/user-pronoun') return json({pronoun: '你'});

      // Model routing + image + thinking
      if (p === '/model-presets') {
        return json({
          active_routing: state.activeRouting,
          default_preset: state.defaultPreset,
          presets: {
            fixture_chat: {provider_kind: 'openai', api_protocol: 'chat_completions', model: 'gpt-fixture', base_url: 'https://api.example.test/v1'},
            fixture_fast: {provider_kind: 'openai', api_protocol: 'chat_completions', model: 'gpt-fast', base_url: 'https://api.example.test/v1'},
          },
          routing_profiles: {
            default: {chat: 'fixture_chat', intent: 'fixture_fast'},
            alt_profile: {chat: 'fixture_fast', intent: 'fixture_fast'},
          },
          fallback_routes: {},
          routing_effective: {},
          active_character_routing: null,
        });
      }
      if (p === '/model-presets/active-routing' && method === 'PUT') {
        state.activeRouting = body.active_routing;
        return json({active_routing: state.activeRouting});
      }
      if (p === '/model-presets/default-preset' && method === 'PUT') {
        state.defaultPreset = body.default_preset;
        return json({default_preset: state.defaultPreset});
      }
      if (p === '/model-presets/presets/fixture_chat/test' && method === 'POST') {
        return json({ok: true, latency_ms: 42, api_protocol: 'chat_completions', request_path: '/v1/chat/completions', model: 'gpt-fixture'});
      }
      if (p === '/model-presets/routing-profiles') return json({profiles: []});
      if (p === '/observability/llm-failover') return json({attempts: {total: 10, failed: 0, failure_rate: 0}, logical: {total: 10, failed: 0, failure_rate: 0}, fallback: {issued: 0, succeeded: 0, success_rate: 0}, skip_top: []});
      if (p === '/thinking-settings' || p === '/settings/thinking') return json({mode: 'off', budget_tokens: 0});
      if (p === '/image-presets') return json({presets: {}, routes: {}, purposes: []});
      if (p === '/image-generation' || p === '/image-generation/config') return json({enabled: false, default_preset: '', presets: {}, routes: {}});
      if (p === '/inference-gpu-limits') return json({groups: {}});
      if (p === '/vision-params') return json({enabled: false, provider: 'custom', base_url: '', model: ''});
      if (p === '/image-recognition') return json({mode: 'vision', provider: 'glm', api_protocol: 'glm_layout_parsing', model: 'glm-ocr', endpoint_url: '', base_url: ''});
      if (p === '/tts-config') return json({enabled: false, provider: 'gsv', provider_params: {}, provider_params_by_provider: {}, resource_options: {}});
      if (p === '/stt-presets') return json({enabled: false, presets: {}, routes: {}});
      if (p === '/stt-vocabulary') return json({enabled: false, entries: []});
      if (p === '/local-model-runtime') return json({services: []});
      if (p.startsWith('/character/') && p.endsWith('/model-routing')) return json({});
      if (p.startsWith('/character/') && p.endsWith('/asset-bindings')) return json({});

      // MCP
      if (p === '/settings/mcp') {
        if (method === 'PATCH') {
          state.mcpEnabled = Boolean(body.enabled);
          return json({enabled: state.mcpEnabled, servers: state.mcpServers, reload_status: 'reloaded'});
        }
        return json({enabled: state.mcpEnabled, servers: state.mcpServers});
      }
      if (p === '/settings/mcp/test' && method === 'POST') {
        return json({tools: [{name: 'fixture_ping', description: 'Ping fixture tool', inputSchema: {type: 'object', properties: {}}}]});
      }
      if (p === '/settings/mcp/import' && method === 'POST') {
        state.mcpServers.push({name: body.name, url: body.url, enabled: body.enabled, allow_tools: body.allow_tools || [], connected: true, tool_count: (body.allow_tools || []).length});
        return json({reload_status: 'reloaded'});
      }

      // Feature center / tools / character-behavior
      if (p === '/settings/feature-flags') return json({flags: {self_management: true, affective_engine: true}});
      if (p === '/settings/tools') {
        if (method === 'PUT') {
          if (body.weather) state.toolsWeatherProxy = Boolean(body.weather.use_proxy);
          return json({ok: true, weather: {use_proxy: state.toolsWeatherProxy}, path_exposure: {path_a: {categories: ['info']}, path_c: {categories: ['info', 'self']}}, tools: []});
        }
        return json({
          weather: {use_proxy: state.toolsWeatherProxy},
          path_exposure: {path_a: {categories: ['info']}, path_c: {categories: ['info', 'self']}},
          tools: [{name: 'weather', category: 'info', description: 'Weather lookup', execution_enabled: true}],
        });
      }
      if (p === '/settings/xiaohongshu') {
        if (method === 'PUT') {
          state.xhsEnabled = Boolean(body.enabled);
          return json({enabled: state.xhsEnabled, local_service: false, reader_url: body.reader_url || 'http://127.0.0.1:18060', max_comments: body.max_comments || 10, max_images: body.max_images || 2});
        }
        return json({enabled: state.xhsEnabled, local_service: false, reader_url: 'http://127.0.0.1:18060', max_comments: 10, max_images: 2});
      }
      if (p === '/settings/diary') return json({char_id: 'fixture_char', obsidian_path: '', configured: false});
      if (p === '/settings/mail') return json({enabled: false, provider: 'imap'});
      if (p === '/settings/gmail/oauth/config') return json({configured: false, source: 'none', client_secret_set: false});
      if (p === '/settings/gmail') return json({token_state: 'waiting_authorization', scopes: [], poll: {enabled: false}});
      if (p === '/settings/coplay-games') return json({game_whitelist: []});
      if (p === '/coplay/state') return json({running: false});
      if (p === '/settings/anniversaries') return json({anniversaries: []});
      if (p === '/player/state') return json({music_control_enabled: false, session: {generation: 1, session_id: 's1', revision: 1, host_online: false}});
      if (p === '/player/library') return json({items: []});
      if (p === '/perception/screen/status') return json({enabled: false});
      if (p === '/hds/config' || p === '/settings/hds') return json({enabled: false});
      if (p === '/settings/video-call-presence') return json({enabled: false});

      // Observability
      if (p === '/memory/fixture-owner/short-term') {
        return json({uid: 'fixture-owner', count: 2, messages: [{role: 'user', content: 'Hello blackbox'}, {role: 'assistant', content: 'Hi there'}]});
      }
      if (p === '/observe/prompt-layers') return json({uids: ['fixture-owner']});
      if (p === '/observe/prompt-layers/fixture-owner') {
        return json({
          n: 0,
          total_snapshots: 1,
          snapshot: {
            captured_at: '2026-12-02T12:00:00',
            // Capture exposes legacy character counts and a separate token estimate.
            token_estimate: 2040, char_estimate: 2040, estimated_tokens: 1200,
            active_tags: ['chat'],
            removed_layers: [],
            origin: {origin: 'user'},
            layers: [{_layer: '1_persona', role: 'system', content: 'Fixture persona layer content'}],
          },
        });
      }
      if (p === '/observe/recall/fixture-owner') {
        return json({
          records: [{ts: '2026-12-02T12:00:00', query: 'coffee', hit_count: 1, hits: ['Likes iced latte'], layers: ['event_recall']}],
        });
      }
      if (p === '/admin/autonomy/status') return json({running: true, paused: false, enabled: true});
      if (p === '/admin/autonomy/effective-state') return json({effective_enabled: true, blocking_reason: ''});
      if (p === '/admin/autonomy/config') return json({enabled: true, interval_minutes: 30, daily_limit: 5});
      if (p === '/admin/autonomy/runs') return json({runs: [{id: 'run-1', trigger: 'interval', outcome: 'evaluated_silent', created_at: 1733140000}]});
      if (p === '/admin/autonomy/tools') return json({tools: [{name: 'weather', enabled: true}]});
      if (p === '/observability/autonomy-opportunities') return json({
        funnel: {
          '24h': {totals: {opportunity_created: 3, talk_sent: 1}, by_source: {}},
          '7d': {totals: {opportunity_created: 10, talk_sent: 4}, by_source: {}},
        },
      });
      if (p === '/observability/autonomy-deliveries') return json({receipts: []});
      if (p === '/observability/runtime-signals') return json({signals: [{name: 'fixture_signal', count: 2}]});
      if (p === '/observability/resource-completeness') return json({ok: true, missing: [], items: []});
      if (p === '/memory/rumination-cues') return json({items:[{kind:'followup',cue_id:'cue1',run_id:'run1'}]});
      if (p === '/settings/minecraft') return json({
        runtime:{active:false, current:{action:'craft',automatic:true}, survival:{enabled:true,mode:'eat',needs:['light'],activity:'mining',place:'home'}, reaction_receipt:{action:'breed',status:'succeeded',fed_ids:[7,8],offspring_seen:false}},
        routing:{profile:'default',presets:['fixture_fast']},
        world_profiles:{woods:{game_mode:'adventure',seed:'forest',level_type:'large_biomes'}},
        configured:{port:25565, model_cooldown_seconds:3, model_calls_per_session:120,
          reaction_cooldown_seconds:3, reaction_calls_per_session:120, owner_name:'Player', world_id:'fixture'},
      });
      if (p === '/settings/minecraft/wardrobe') return json({instances:[],choices:{},outfits:{}});
      if (p === '/observability/life-events') return json({recent_run_ids:['run2']});
      if (p === '/memory/rumination-cues/cue1/consume') return json({consumed:true});
      if (p === '/memory-consolidation/rumination/trigger') return json({status:'busy', cues_written:0});
      if (p === '/memory-consolidation/life-events/rollback') return json({rolled_back:3, run_id:body.run_id});
      if (p === '/memory-consolidation/rumination/rollback') return json({rolled_back:2, cues_rolled_back:4, run_id:body.run_id});
      if (p === '/observability/api-contract-check') return json({ok: true, issues: []});
      if (p === '/observability/system-diagnosis') return json({checks: []});
      if (p === '/observability/character-permissions') return json({tools: []});
      if (p === '/scheduler/config') return json({owner_id: state.owner.owner_id});

      return json({}, 200);
    });

    // 1. Login -> redirects to Setup because owner.configured=false
    async function revealControl(locator) {
      await locator.waitFor({state: 'attached'});
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      for (let attempt = 0; attempt < 5; attempt++) {
        await locator.evaluate(node => {
          let cur = node.parentElement;
          while (cur) {
            if (cur.dataset && cur.dataset.pkCollapsed === 'true') {
              cur.querySelector(':scope > .cardhead > .pk-collapse')?.click();
            }
            if (cur.tagName === 'DETAILS' && !cur.open) {
              cur.querySelector(':scope > summary')?.click();
            }
            cur = cur.parentElement;
          }
        });
        if (await locator.isVisible()) return;
        await page.waitForTimeout(50);
      }
    }

    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.clearBrowserCache');
    await cdp.send('Network.setCacheDisabled', {cacheDisabled:true});
    await page.goto(base + '/static/index.html');
    await page.reload({waitUntil:'load'});
    await page.locator('#key-input').fill('fixture-admin');
    await page.locator('[data-action="doLogin"]').click();
    await page.locator('#page-setup.active[data-page-loaded="true"]').waitFor();

    // 2. Setup page: save Base Chat Model + Owner ID
    await page.locator('#setup-base-url').fill('https://api.blackbox.test/v1');
    await page.locator('#setup-base-model-name').fill('blackbox-chat-v1');
    await page.locator('#setup-base-api-key').fill('sk-blackbox-secret');
    await page.locator('#page-setup [data-action="saveSetupBaseModel"]').click();
    await page.locator('#toast').filter({hasText: /已保存|Saved/}).waitFor();
    const baseSave = writes.find(w => w.path === '/settings/base-model' && w.method === 'PUT');
    assert.ok(baseSave);
    assert.equal(baseSave.body.base_url, 'https://api.blackbox.test/v1');
    assert.equal(baseSave.body.model, 'blackbox-chat-v1');

    // V3.5 IA: the owner form lives in its own section view.
    await page.evaluate(() => gotoSection('setup', 'setup-owner'));
    await page.locator('#setup-owner-id').fill('owner_blackbox');
    const birthday = page.locator('#setup-owner-birthday');
    const optionalOwner = page.locator('#page-setup details').filter({has: birthday});
    if (!(await birthday.isVisible())) await optionalOwner.locator(':scope > summary').click();
    await birthday.fill('05-20');
    await page.locator('#page-setup [data-action="saveSetupOwner"]').click();
    await page.locator('#toast').filter({hasText: /已保存|Saved/}).waitFor();
    const ownerSave = writes.find(w => w.path === '/scheduler/config' && w.method === 'PUT');
    assert.ok(ownerSave);
    assert.equal(ownerSave.body.owner_id, 'owner_blackbox');
    assert.equal(ownerSave.body.owner_birthday, '05-20');

    // 3. Model Routing page: switch active routing, save default preset, test preset
    // V3.5 IA: routing controls live in the model-text section view.
    await page.evaluate(() => gotoSection('model-routing', 'model-text'));
    await page.locator('#page-model-routing.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#mr-active-routing-select'));
    await page.locator('#mr-active-routing-select').selectOption('alt_profile');
    await page.locator('#page-model-routing [data-action="switchActiveRouting"]').click();
    await page.locator('#toast').filter({hasText: /alt_profile/}).waitFor();
    assert.equal(writes.at(-1).path, '/model-presets/active-routing');
    assert.equal(writes.at(-1).body.active_routing, 'alt_profile');

    await page.locator('#mr-default-preset-select').selectOption('fixture_fast');
    await page.locator('#page-model-routing [data-action="saveDefaultPreset"]').click();
    await page.locator('#toast').filter({hasText: /fixture_fast/}).waitFor();
    assert.equal(writes.at(-1).path, '/model-presets/default-preset');
    assert.equal(writes.at(-1).body.default_preset, 'fixture_fast');

    await revealControl(page.locator('#mr-presets-body button[data-preset-name="fixture_chat"]').first());
    await page.locator('#mr-presets-body button[data-preset-name="fixture_chat"]').filter({hasText: '测试'}).click();
    await page.locator('#mr-presets-body [data-preset-test-result]').first().filter({hasText: '连接成功'}).waitFor();

    // 4. Character page: switch active character & save edited fields
    await page.evaluate(() => goto('character'));
    await page.locator('#page-character.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#char-select'));
    await page.locator('#char-select').selectOption('alt_char');
    await page.locator('#page-character [data-action="setActiveCharacter"]').click();
    await page.locator('#char-active-badge').filter({hasText: 'Alt Companion'}).waitFor();
    const activeCharPut = writes.find(w => w.path === '/characters/active' && w.method === 'PUT');
    assert.deepEqual(activeCharPut.body, {id: 'alt_char'});

    await page.locator('#char-select').selectOption('fixture_char');
    await page.waitForFunction(() => document.getElementById('char-name')?.value === 'Fixture Companion');
    await revealControl(page.locator('#char-personality'));
    await page.locator('#char-personality').fill('Updated blackbox personality');
    await page.locator('#page-character [data-action="saveCharacter"]').first().click();
    await page.locator('#toast').filter({hasText: /已保存/}).waitFor();
    const charSave = writes.find(w => w.path === '/characters/fixture_char.json' && w.method === 'PUT');
    assert.ok(charSave);
    assert.equal(charSave.body.personality, 'Updated blackbox personality');

    // 5. MCP page: toggle enabled + test & import server via visible controls
    await page.evaluate(() => goto('mcp'));
    await page.locator('#page-mcp.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#mcp-enabled'));
    await page.locator('#mcp-enabled').check();
    await page.locator('#page-mcp [data-action="saveMcpEnabled"]').click();
    const mcpToggle = writes.find(w => w.path === '/settings/mcp' && w.method === 'PATCH');
    assert.deepEqual(mcpToggle.body, {enabled: true});

    await revealControl(page.locator('#mcp-import-name'));
    await page.locator('#mcp-import-name').fill('blackbox_mcp');
    await page.locator('#mcp-import-url').fill('https://mcp.blackbox.test/mcp');
    await page.locator('#page-mcp [data-action="testMcpImport"]').click();
    await page.locator('[data-mcp-import-tool="fixture_ping"]').waitFor();
    await page.locator('[data-mcp-import-tool="fixture_ping"]').check();
    await page.locator('#mcp-import-save').click();
    const mcpImport = writes.find(w => w.path === '/settings/mcp/import' && w.method === 'POST');
    assert.ok(mcpImport);
    assert.equal(mcpImport.body.name, 'blackbox_mcp');
    assert.deepEqual(mcpImport.body.allow_tools, ['fixture_ping']);

    // 6. Character Behavior & Feature Center (tools): toggle weather proxy & save XHS settings
    // V3.5 IA: weather and XHS cards live in the behavior-reading section view.
    await page.evaluate(() => gotoSection('character-behavior', 'behavior-reading'));
    await page.locator('#page-character-behavior.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#tools-weather-use-proxy'));
    await page.locator('#tools-weather-use-proxy').check();
    const weatherPut = writes.find(w => w.path === '/settings/tools' && w.method === 'PUT');
    assert.ok(weatherPut);
    assert.equal(weatherPut.body.weather.use_proxy, true);

    await revealControl(page.locator('#xhs-enabled'));
    await page.locator('#xhs-enabled').check();
    await page.locator('#page-character-behavior [data-action="saveXiaohongshuSettings"]').click();
    const xhsPut = writes.find(w => w.path === '/settings/xiaohongshu' && w.method === 'PUT');
    assert.ok(xhsPut);
    assert.equal(xhsPut.body.enabled, true);

    // The unified save must persist the reaction route without a second route-only write.
    await page.evaluate(() => gotoSection('character-behavior', 'minecraft'));
    await revealControl(page.locator('#mc-reaction-preset'));
    // Connection remains accessible without bringing the old remote controls back.
    assert.equal(await page.locator('[data-action="minecraftSession"]').count(), 2);
    assert.equal(await page.locator('[data-action="minecraftCommand"], #mc-chat, #mc-guide-query, #mc-build-material').count(), 0);
    // The grant must describe the scope actually available after the multi-chest upgrade.
    assert.match(await page.locator('label:has(#mc-allow_storage)').innerText(), /分箱/);
    assert.match(await page.locator('label:has(#mc-allow_farming)').innerText(), /配对喂食/);
    assert.match(await page.locator('#mc-fast-summary').innerText(), /已确认喂食 2 只.*观察期间未见新幼崽/);
    assert.match(await page.locator('#mc-fast-summary').innerText(), /自主生存：进食.*需要火把/);
    // Show the inferred activity separately from the companion's interrupted job.
    assert.match(await page.locator('#mc-fast-summary').innerText(), /推测玩家在挖矿.*像是家或工地.*自主选择合成/);
    assert.match(await page.locator('label:has(#mc-allow_survival)').innerText(), /自主挖放不限次数/);
    // Each separate grant must survive the unified save without silently enabling the others.
    for (const name of ['building','placement','storage','giving','farming','cooking','survival']) {
      const grant=page.locator('#mc-allow_'+name);
      assert.equal(await grant.isChecked(),false);
      if (name!=='giving') await grant.check();
    }
    await page.locator('#mc-reaction-preset').selectOption('fixture_fast');
    await page.locator('#mc-owner_name').fill('TestPlayer');
    await page.locator('#mc-world-list').selectOption('woods');
    assert.equal(await page.locator('#mc-world_id').inputValue(), 'woods');
    assert.equal(await page.locator('#mc-seed').inputValue(), 'forest');
    assert.equal(await page.locator('#mc-game_mode').inputValue(), 'adventure');
    await page.locator('#mc-world-list').selectOption('');
    assert.equal(await page.locator('#mc-seed').inputValue(), '');
    assert.equal(await page.locator('#mc-game_mode').inputValue(), 'survival');
    await page.locator('#mc-game_mode').selectOption('creative');
    await page.locator('#mc-level_type').selectOption('flat');
    await page.locator('#mc-seed').fill('-9223372036854775808');
    await page.locator('#mc-force_gamemode').check();
    await page.locator('#mc-world_id').fill('test_world');
    await page.locator('[data-action="saveMinecraftSettings"]').click();
    const mcWrites = writes.filter(w => w.path.startsWith('/settings/minecraft'));
    assert.equal(mcWrites.length, 1);
    assert.equal(mcWrites[0].method, 'PUT');
    assert.equal(mcWrites[0].path, '/settings/minecraft');
    assert.equal(mcWrites[0].body.owner_name, 'TestPlayer');
    assert.equal(mcWrites[0].body.game_mode, 'creative');
    assert.equal(mcWrites[0].body.level_type, 'flat');
    assert.equal(mcWrites[0].body.seed, '-9223372036854775808');
    assert.equal(mcWrites[0].body.force_gamemode, true);
    assert.equal(mcWrites[0].body.world_id, 'test_world');
    for (const name of ['building','placement','storage','giving','farming','cooking','survival']) {
      assert.equal(mcWrites[0].body['allow_'+name],name!=='giving');
    }
    assert.deepEqual(mcWrites[0].body.reaction_route, {profile:'default', preset:'fixture_fast'});

    // Scope, cancellation, distinct rollback endpoints and non-success receipts.
    await page.evaluate(() => gotoSection('data-management', 'memory-consolidation'));
    const panel = page.locator('#memory-maintenance');
    const receipt = page.locator('#memory-maintenance-result');
    const action = name => panel.locator(`[data-action-args*="${name}"]`);
    await revealControl(panel);
    await page.locator('#memory-consolidation-char').selectOption('fixture_char');
    const uid = page.locator('#memory-consolidation-uid');
    await uid.fill('');
    const before = writes.length;
    await action('trigger').click();
    await receipt.filter({hasText:'用户 ID'}).waitFor();
    await uid.fill('fixture-owner');
    await action('list').click();
    await receipt.filter({hasText:'2 个批次'}).waitFor();
    assert.equal(await panel.locator('#memory-cue-options option').first().getAttribute('value'), 'cue1');
    await action('rollback').click();
    await receipt.filter({hasText:'批次 ID'}).waitFor();
    await page.locator('#memory-run-id').fill('run1');
    page.once('dialog', dialog => dialog.dismiss());
    await action('rollback').click();
    assert.equal(writes.length, before);
    const scope = {uid:'fixture-owner',char_id:'fixture_char'};
    for (const [name, path, run, expected] of [
      ['trigger','/memory-consolidation/rumination/trigger',null,'busy'],
      ['consume','/memory/rumination-cues/cue1/consume',null,'处理完毕'],
      ['events','/memory-consolidation/life-events/rollback','run2','3 个生活事件、0 条线索'],
      ['rollback','/memory-consolidation/rumination/rollback','run1','2 个生活事件、4 条线索'],
    ]) {
      if (run) await page.locator('#memory-run-id').fill(run);
      if (name === 'consume') await page.locator('#memory-cue-id').fill('cue1');
      let confirmation;
      page.once('dialog', dialog => { confirmation = dialog.message(); return dialog.accept(); });
      await action(name).click();
      await receipt.filter({hasText:expected}).waitFor();
      assert.match(confirmation, /fixture-owner.*fixture_char/);
      assert.deepEqual(writes.at(-1), {method:'POST',path,body:run ? {...scope,run_id:run} : scope});
    }
    assert.equal(writes.length, before + 4);
    await uid.fill('other-owner');
    assert.equal(await receipt.textContent(), '');

    // 7. Observability flows via visible navigation: observe-prompt, observe-vector (memory), status (autonomy)
    await page.evaluate(() => goto('observe-prompt'));
    await page.locator('#page-observe-prompt.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#obs-prompt-uid'));
    await page.locator('#obs-prompt-uid').fill('fixture-owner');
    await page.locator('#page-observe-prompt [data-action="loadObservePrompt"]').click();
    await page.locator('#obs-prompt-summary').filter({hasText: '1,200'}).waitFor();
    await revealControl(page.locator('#page-observe-prompt [data-action="loadObserveRecallTrace"]'));
    await page.locator('#page-observe-prompt [data-action="loadObserveRecallTrace"]').click();
    await page.locator('#obs-recall-list').filter({hasText: 'coffee'}).waitFor();

    await page.evaluate(() => gotoSection('observe-vector', 'observe-memory'));
    await page.locator('#page-observe-vector.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#obs-mem-uid'));
    await page.locator('#obs-mem-uid').fill('fixture-owner');
    await page.locator('[data-action="loadObserveMemory"]').click();
    await page.locator('#obs-memory-raw').filter({hasText: 'Hello blackbox'}).waitFor();

    await page.evaluate(() => gotoSection('status', 'observe-autonomy'));
    await page.locator('#page-status.active[data-page-loaded="true"]').waitFor();
    await revealControl(page.locator('#autonomy-funnel'));
    await page.locator('#autonomy-funnel').filter({hasText: '机会创建'}).waitFor();

    assert.deepEqual(errors, []);
    console.log('PASS: black-box flows for setup, model-routing, character, mcp, tools/behavior, observe-prompt, observe-memory, observe-autonomy.');
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
