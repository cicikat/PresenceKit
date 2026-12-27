const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const nodes = {};
const writes = [];
let respond = async () => ({});
const context = vm.createContext({
  document: {getElementById: id => nodes[id], querySelectorAll: () => []},
  Promise,
  t: (_key, fallback, args = {}) => Object.entries(args).reduce((s, [k, v]) => s.replace(`{${k}}`, v), fallback || _key),
  escapeHtml: value => String(value ?? '').replaceAll('<', '&lt;'),
  bindPageActions: () => {}, toast: () => {},
  refreshToolExecutionStates: () => {},
  ActiveCharacter: {refresh(){}},
  renderChainTable: () => 'chain',
  api: async (method, path, body) => { writes.push({method,path,body}); return respond(method,path,body); },
  loadOutputSegmentEnforce: () => {}, loadContextConfig: () => {}, loadLlmParams: () => {},
});
for (const file of [
  'admin/static/js/shared/form-editors.js',
  'admin/static/js/settings-voice-observation.js',
  'admin/static/js/settings-feature-center.js',
  'admin/static/js/settings-feature-save.js',
  'admin/static/js/settings-role-bindings.js',
  'admin/static/js/settings-conversation-thinking.js',
]) {
  vm.runInContext(fs.readFileSync(file, 'utf8'), context);
}
const run = expression => vm.runInContext(expression, context);
const plain = value => JSON.parse(JSON.stringify(value));
(async () => {
  assert.deepEqual(plain(run("centerDestination('scheduler','enabled')")), ['autonomy-settings','status']);
  assert.deepEqual(plain(run("centerDestination('autonomy','enabled')")), ['autonomy-settings','status']);
  assert.deepEqual(plain(run("centerDestination('tts','enabled')")), ['model-routing','observe-vector']);
  assert.deepEqual(plain(run("centerDestination('meta','enabled')")), ['character-behavior','status']);
  assert.deepEqual(plain(run("centerDestination('screen_peek','enabled')")), ['character-behavior','observe-vector']);
  assert.deepEqual(plain(run("centerDestination('sticker','enabled')")), ['character-behavior','observe-prompt']);
  assert.deepEqual(plain(run("centerDestination('browser','enabled')")), ['frozen-features','observe-vector']);
  assert.deepEqual(plain(run("centerDestination('flag','visual_perception')")), ['character-behavior','observe-vector']);
  assert.deepEqual(plain(run("centerDestination('flag','coplay')")), ['coplay-config','observe-vector']);
  assert.deepEqual(plain(run("centerDestination('flag','minecraft')")), ['minecraft','observe-runtime']);
  const aliases = vm.runInNewContext(fs.readFileSync('admin/static/js/core.js', 'utf8') + '\nADMIN_PAGE_ALIASES',
    {window: {location: {origin: 'http://localhost'}, addEventListener() {}}});
  const games = fs.readFileSync('admin/static/pages/game-hub.html', 'utf8');
  for (const key of ['coplay-config', 'minecraft', 'stardew']) {
    assert.equal(aliases[key], 'game-hub');
    assert.ok(games.includes(`data-layout-key="${key}"`));
  }
  assert.deepEqual(plain(run("centerDestination('flag','mcp_servers')")), ['mcp','observe-vector']);
  const pages = fs.readFileSync('admin/static/index.html','utf8');
  for (const mapping of [run('CENTER_DESTINATIONS'),run('CENTER_FLAG_DESTINATIONS')]) {
    for (const destinations of Object.values(mapping)) for (const page of destinations) {
      assert.ok(pages.includes(`data-page-fragment="${aliases[page] || page}"`), `missing destination ${page}`);
    }
  }
  for(const [value,expected] of [[true,true],[false,false],[[],false],[['qq'],true],[undefined,false]]) {
    assert.equal(context.centerRestartRequired(value),expected);
  }
  // A reload-only receipt still requires a visible warning on the actual save path.
  const notices = [];
  context.toast = text => notices.push(text);
  nodes['feature-center-list'] = {};
  respond = async method => method === 'PUT' ? {reload_status:'restart_required',flags:{qq:{enabled:true}}} : {};
  await context.saveCenterSwitch({dataset:{centerSource:'flag',centerName:'qq'},checked:true,closest:q=>q==='[data-feature-row]'?{querySelector:()=>null}:null});
  assert.match(notices[0], /重启/);
  assert.deepEqual(plain(writes[0]), {method:'PUT',path:'/settings/feature-flags',body:{flags:{qq:true}}});
  writes.length=0;
  assert.deepEqual(plain(context.centerRecordRows({tasks:{entries:[{status:'failed'}]}})),[{status:'failed'}]);
  const recordRoot = nodes['unified-records'] = {};
  nodes['record-source'] = {value:'/first'};
  nodes['record-filter'] = {value:''};
  let finishOld;
  respond = () => new Promise(resolve => {finishOld=resolve;});
  const old = context.loadUnifiedRecords();
  nodes['record-source'].value='/second';
  respond=async()=>({entries:[{caller:'fresh',ok:false,error_category:'timeout',ts:1}]});
  await context.loadUnifiedRecords();
  finishOld({entries:[{caller:'stale'}]});await old;
  assert.ok(recordRoot.innerHTML.includes('fresh'));
  assert.ok(!recordRoot.innerHTML.includes('stale'));
  assert.ok(recordRoot.innerHTML.includes('timeout'));
  const select=nodes['binding-character']={value:'first',disabled:false};
  const input={dataset:{bindingAsset:'tts_preset'},value:'',disabled:false};
  nodes['role-binding-fields']={querySelectorAll: selector => selector==='[data-binding-asset]'?[input]:[input]};
  let finishSave;
  respond=()=>new Promise(resolve=>{finishSave=resolve;});
  const save=context.saveRoleAssets();
  assert.equal(select.disabled,true);
  assert.equal(input.disabled,true);
  select.value='second';run('++roleBindingGeneration');
  finishSave({});await save;
  assert.equal(writes.at(-1).path,'/character/first/asset-bindings');
  assert.deepEqual(plain(writes.at(-1).body),{tts_preset:null});
  assert.equal(select.disabled,false);
  const checkbox={checked:true,disabled:false,dataset:{centerSource:'scheduler',centerName:'enabled'}};
  respond=async()=>{throw Error('offline');};
  await context.saveCenterSwitch(checkbox);
  assert.equal(checkbox.checked,false);
  assert.equal(checkbox.disabled,false);
  assert.equal(writes.at(-1).path,'/scheduler/config');
  const featureRoot = nodes['feature-center-list'] = {textContent:'', innerHTML:''};
  const payloads = {
    '/observability/decisions': {feedback:{set:13,cleared:4},voice:[]},
    '/settings/feature-flags': {flags:{
      voice_preference:{enabled:true,effective_state:'disabled'},
      visual_perception:{enabled:true,label:'视觉感知'},
      screen_observation:{enabled:true,label:'按需截图'},
      coplay:{enabled:false,label:'陪玩'},
      mcp_servers:{enabled:true,label:'外部工具服务'},
      qq:{enabled:true,label:'QQ 通道'},
    }},
    '/settings/tools': {tools:[]},
    '/settings/tool-loop': {enabled:true},
    '/admin/control-center/effective-state': {features:[]},
    '/scheduler/config': {enabled:true},
    '/admin/autonomy/config': {enabled:true,daily_evaluation_budget:12,min_interval_seconds:900},
    '/tts-config': {enabled:false},
    '/settings/screen-peek': {enabled:true},
    '/sticker-config': {enabled:true},
    '/settings/agent-runtime-browser': {enabled:false},
  };
  respond = async (_method, path) => payloads[path] || {};
  await context.loadFeatureCenter();
  assert.ok(featureRoot.innerHTML.includes('设置或替换 13'));
  assert.ok(featureRoot.innerHTML.includes('撤回 4'));
  assert.ok(featureRoot.innerHTML.includes('data-center-name="voice_preference"'));
  assert.ok(featureRoot.innerHTML.includes('感知与电脑操作'));
  assert.ok(featureRoot.innerHTML.includes('输出与互动'));
  assert.ok(featureRoot.innerHTML.includes('外部能力'));
  assert.ok(!featureRoot.innerHTML.includes('data-center-source="meta"'));
  assert.ok(featureRoot.innerHTML.includes('data-center-source="screen_peek"'));
  assert.ok(featureRoot.innerHTML.includes('data-center-source="sticker"'));
  assert.ok(!featureRoot.innerHTML.includes('data-center-source="browser"'));
  assert.ok(!featureRoot.innerHTML.includes('危险模式'));
  assert.equal((featureRoot.innerHTML.match(/data-center-source="flag"/g) || []).length, 6);
  const thinkingHtml = context.thinkingFieldMarkup({
    enabled:true, character_voice:false, mode:'auto', apply_to_proactive:true,
    display_prefer_monologue:true, monologue_max_tokens:256,
  });
  assert.ok(thinkingHtml.includes('class="admin-toolbar"'));
  assert.ok(thinkingHtml.includes('class="checkbox-row"'));
  assert.ok(thinkingHtml.includes('data-field="enabled"'));
  assert.ok(thinkingHtml.includes('data-field="character_voice"'));
  assert.ok(thinkingHtml.includes('data-field="apply_to_proactive"'));
  assert.ok(thinkingHtml.includes('data-field="display_prefer_monologue"'));
  assert.ok(thinkingHtml.includes('data-field="mode"'));
  assert.ok(thinkingHtml.includes('data-field="monologue_max_tokens"'));
  assert.ok(thinkingHtml.indexOf('data-field="apply_to_proactive"') < thinkingHtml.indexOf('data-field="mode"'));
  assert.ok(thinkingHtml.indexOf('data-field="display_prefer_monologue"') < thinkingHtml.indexOf('data-field="mode"'));
  assert.ok(thinkingHtml.indexOf('class="admin-toolbar"') < thinkingHtml.indexOf('class="field"'));
  const controlsHtml = context.centerAutonomyControls({enabled:true,daily_evaluation_budget:48,min_interval_seconds:900});
  assert.ok(controlsHtml.includes('data-autonomy-field="daily_evaluation_budget"'));
  assert.ok(controlsHtml.includes('value="48"'));
  assert.ok(controlsHtml.includes('data-autonomy-field="min_interval_seconds"'));
  assert.ok(controlsHtml.includes('value="900"'));
  const autonomyInputs = [
    {dataset:{autonomyField:'daily_evaluation_budget'},value:'24',reportValidity:()=>true},
    {dataset:{autonomyField:'min_interval_seconds'},value:'1800',reportValidity:()=>true},
  ];
  const autonomyRow={querySelectorAll:()=>autonomyInputs};
  const autonomyButton={disabled:false,closest:()=>autonomyRow};
  context.loadFeatureCenter=async()=>{};
  respond=async()=>({daily_evaluation_budget:24,min_interval_seconds:1800});
  await context.saveCenterAutonomy(autonomyButton);
  assert.equal(writes.at(-1).path,'/admin/autonomy/config');
  assert.deepEqual(plain(writes.at(-1).body),{daily_evaluation_budget:24,min_interval_seconds:1800});
  const creationControls = [{disabled:false},{disabled:false}];
  const creationRoot = nodes['creation-assets'] = {textContent:'', innerHTML:'', querySelectorAll:()=>creationControls};
  nodes['creation-result'] = {textContent:''};
  respond = async () => ({
    characters:[{id:'alice',label:'Alice'}],
    lorebooks:[{id:'base',label:'圣塞西尔 / 学院'}],
    jailbreaks:[{id:'base',label:'性张力'}],
    active:{active_character:'alice',enabled_lorebooks:['base'],enabled_jailbreaks:[]}
  });
  await context.loadCreationAssets();
  assert.ok(creationRoot.innerHTML.includes('admin-settings-list'));
  assert.ok(creationRoot.innerHTML.includes('<strong>圣塞西尔 / 学院</strong>'));
  assert.ok(creationRoot.innerHTML.includes('value="base"'));
  assert.ok(!creationRoot.innerHTML.includes('>base<'));
  assert.ok(creationRoot.innerHTML.includes('id="creation-avatar"'));
  assert.ok(creationRoot.innerHTML.includes('data-action="saveCreationAssets"'));
  assert.ok(creationRoot.innerHTML.includes('data-action="uploadCreationAvatar"'));
  const checked = {checked:true,value:'base'};
  context.document.querySelectorAll = selector => selector.includes('enabled_lorebooks') ? [checked] : [];
  nodes['creation-character'] = {value:'alice'};
  respond = async () => ({});
  await context.saveCreationAssets();
  assert.equal(writes.at(-1).path,'/settings/prompt-assets');
  assert.equal(writes.at(-1).method,'PATCH');
  assert.deepEqual(plain(writes.at(-1).body),{active_character:'alice',enabled_lorebooks:['base'],enabled_jailbreaks:[]});
})().catch(error=>{console.error(error);process.exitCode=1;});
