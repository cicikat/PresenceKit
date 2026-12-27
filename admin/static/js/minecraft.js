const MC_BOOLEAN_FIELDS = ['enabled', 'allow_pickup', 'allow_chest', 'allow_defend', 'allow_survival', 'allow_mining', 'allow_building', 'allow_placement', 'allow_storage', 'allow_giving', 'allow_farming', 'allow_cooking', 'allow_wood', 'allow_crafting', 'allow_smelting', 'allow_exploration', 'model_enabled', 'reaction_enabled', 'force_gamemode', 'generate_structures', 'pvp'];
const MC_NUMBER_FIELDS = ['port', 'model_calls_per_session', 'model_cooldown_seconds', 'reaction_calls_per_session', 'reaction_cooldown_seconds'];
const MC_TEXT_FIELDS = ['bridge_url', 'host', 'version', 'username', 'auth', 'owner_uuid', 'owner_name', 'world_id', 'game_mode', 'difficulty', 'level_type', 'seed'];
let mcRoutingProfile = '';
let mcSavedPreset = '';

function setupMinecraftWorlds(data) {
  const list = mcEl('world-list');
  const id = mcEl('world_id');
  const current = data.configured.world_id || 'world';
  const defaults = {game_mode:'survival', difficulty:'easy', level_type:'normal', seed:'',
    pvp:false, generate_structures:true, force_gamemode:false};
  const worlds = new Map(Object.entries(data.world_profiles || {}));
  worlds.set(current, data.configured);
  list.replaceChildren(...Array.from(worlds.keys(), name => new Option(name, name)), new Option(t('mc.world.new', '＋ 新建世界'), ''));
  function choose(name) {
    list.value = name;
    const values = worlds.get(name) || defaults;
    for (const [key, fallback] of Object.entries(defaults)) {
      mcEl(key)[typeof fallback === 'boolean' ? 'checked' : 'value'] = values[key] ?? fallback;
    }
  }
  list.onchange = () => {
    id.value = list.value;
    choose(id.value);
    if (!id.value) id.focus();
  };
  id.onchange = () => {
    const name = id.value.trim();
    if (worlds.has(name)) choose(name);
    else list.value = '';
  };
  id.value = current;
  choose(current);
  mcEl('world-status').textContent = t('mc.world.status', '已保存的代号为 {id}。', {id: current});
}

async function loadMinecraftPage() {
  try {
    const data = await api('GET', '/settings/minecraft');
    for (const key of MC_BOOLEAN_FIELDS) document.getElementById('mc-' + key).checked = Boolean(data.configured[key]);
    for (const key of [...MC_NUMBER_FIELDS, ...MC_TEXT_FIELDS]) document.getElementById('mc-' + key).value = data.configured[key];
    setupMinecraftWorlds(data);
    document.getElementById('minecraft-status').textContent = `配置状态：${data.effective_state}；身体：${data.runtime.connection_state}；共玩：${data.runtime.active ? '进行中' : '未开始'}`;
    watchMinecraftReaction(data.runtime, data.configured);
    void loadMinecraftWardrobe(data.runtime.appearance);
    mcEl('bridge-result').textContent = data.bridge_key_ready ? '已配置密钥，可检查连接' : '未配置桥接密钥';
    mcEl('progress').textContent = data.progress?.progress?.length ? '本存档 · ' + data.progress.progress.join('、') : '本存档还没有共玩进度';
    const routing = data.routing;
    mcRoutingProfile = routing.profile || '';
    const select = document.getElementById('mc-reaction-preset');
    select.replaceChildren();
    for (const name of ['', ...(routing.presets || [])]) {
      const option = document.createElement('option');
      option.value = name; option.textContent = name || '沿用 sensor_judge → intent → chat';
      select.append(option);
    }
    mcSavedPreset = routing.configured_preset || '';
    select.value = mcSavedPreset;
    document.getElementById('mc-reaction-route').textContent = `方案：${mcRoutingProfile || '未配置'}${routing.character_override ? '（角色覆盖全局）' : ''}；路由预设：${routing.effective?.effective_preset || '未配置'}；来源：${routing.effective?.source || '无'}`;
  } catch (error) { toast(`Minecraft 状态读取失败：${error.message || error}`, 'err'); }
}

async function saveMinecraftSettings() {
  if (!mcEl('world_id').reportValidity()) return;
  const body = {};
  for (const key of MC_BOOLEAN_FIELDS) body[key] = document.getElementById('mc-' + key).checked;
  for (const key of MC_NUMBER_FIELDS) {
    const input = mcEl(key);
    if (!input.reportValidity() || !Number.isInteger(input.valueAsNumber)) {
      input.focus();
      toast('请填写 ' + input.min + ' 到 ' + input.max + ' 之间的整数', 'err');
      return;
    }
    body[key] = input.valueAsNumber;
  }
  for (const key of MC_TEXT_FIELDS) body[key] = document.getElementById('mc-' + key).value.trim();
  const preset = mcEl('reaction-preset').value;
  if (preset !== mcSavedPreset) body.reaction_route = {profile: mcRoutingProfile, preset};
  try {
    const saved = await api('PUT', '/settings/minecraft', body);
    const status = saved.configured.reaction_enabled ? '快速判断已开启' : '快速判断已关闭';
    toast('配置已保存，' + status, 'ok');
    await loadMinecraftPage();
  }
  catch (error) { toast(`保存失败：${error.message || error}`, 'err'); }
}

async function minecraftSession(operation) {
  const paths = {start: '/activity/minecraft/start', close: '/activity/minecraft/close'};
  if (!paths[operation]) return;
  try { await api('POST', paths[operation]); await loadMinecraftPage(); }
  catch (error) { toast(`会话操作失败：${error.message || error}`, 'err'); }
}

let mcWardrobe;
const mcEl = id => document.getElementById('mc-' + id);
const mcAppearance = {
  waiting_for_client: '等待客户端接入', waiting_for_players: '等待两人进入彼此视野',
  waiting_for_distinct_players: '等待桥接器返回独立的角色 UUID', loading: '正在加载',
  loaded: '客户端已载入模型', load_failed: '加载失败，请检查 Figura 与模型',
  write_failed: '外观同步文件写入失败', wardrobe_unavailable: '衣柜暂不可用', idle: '保留原外观'
};

async function loadMinecraftWardrobe(status) {
  try {
    const data = await api('GET', '/settings/minecraft/wardrobe');
    renderMinecraftWardrobe(data);
    mcEl('wardrobe-result').textContent = mcAppearance[status] || '';
  } catch (error) {
    mcEl('wardrobe-status').textContent = '衣柜读取失败，请检查当前角色与共玩服务。';
    mcEl('save-wardrobe').disabled = true;
  }
}

function renderMinecraftWardrobe(data, selected) {
  mcWardrobe = data;
  const list = mcEl('instance');
  list.replaceChildren(...data.instances.map(item => new Option(item.name, item.id)));
  if (data.instances.some(item => item.id === (selected || data.selected))) list.value = selected || data.selected;
  showMinecraftOutfits();
}

function showMinecraftOutfits() {
  const instance = mcWardrobe.instances.find(item => item.id === mcEl('instance').value);
  const choice = mcWardrobe.choices[instance?.id] || {};
  const entries = Object.entries(mcWardrobe.outfits);
  mcEl('save-wardrobe').disabled = !instance;
  mcEl('wardrobe-status').textContent = !instance ? '未发现 Figura 实例。请检查启动器配置。' :
    '后端衣柜共 ' + entries.length + ' 套 · ' + (instance.installed ? '已安装适配模组' : '首次使用请运行 integrations/minecraft/client/install.cmd，随后重启游戏');
  mcEl('wardrobe-result').textContent = '';
  for (const role of ['owner', 'agent']) {
    const select = mcEl(role + '-outfit');
    select.replaceChildren(new Option('保留原外观', ''), ...entries.map(([id, name]) => new Option(name, id)));
    select.value = choice[role] || '';
  }
  const grants = mcEl('grants');
  grants.replaceChildren();
  for (const [id, name] of entries) {
    const label = document.createElement('label');
    label.className = 'checkbox-row';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = id;
    box.checked = Boolean(choice.allowed?.includes(id));
    box.addEventListener('change', reserveMinecraftOutfit);
    label.append(box, document.createTextNode(name));
    grants.append(label);
  }
  reserveMinecraftOutfit();
}

function reserveMinecraftOutfit() {
  const owner = mcEl('owner-outfit').value;
  const agent = mcEl('agent-outfit');
  if (owner && agent.value === owner) agent.value = '';
  for (const option of agent.options) option.disabled = Boolean(owner && option.value === owner);
  for (const box of mcEl('grants').querySelectorAll('input')) {
    box.disabled = box.value === owner;
    if (box.disabled) box.checked = false;
  }
  for (const role of ['owner', 'agent']) void previewMinecraftOutfit(role);
  const count = mcEl('grants').querySelectorAll('input:checked').length;
  mcEl('grant-count').textContent = '允许角色自行换装 · ' + (count ? count + ' 套可选' : '已关闭');
}

async function scanMinecraftWardrobe() {
  try {
    const result = await api('POST', '/settings/minecraft/wardrobe/scan');
    await loadMinecraftWardrobe();
    mcEl('wardrobe-result').textContent = '衣柜共 ' + result.imported + ' 套，跳过 ' + result.skipped + ' 个不支持的模型包。';
  } catch (error) { toast('导入失败，请检查本机衣柜与文件权限', 'err'); }
}

async function saveMinecraftWardrobe() {
  const body = {instance: mcEl('instance').value, owner: mcEl('owner-outfit').value,
    agent: mcEl('agent-outfit').value,
    allowed: Array.from(mcEl('grants').querySelectorAll('input:checked'), box => box.value)};
  if (body.allowed.length > 32) return toast('角色最多可自选 32 套衣服', 'err');
  try {
    renderMinecraftWardrobe(await api('PUT', '/settings/minecraft/wardrobe', body), body.instance);
    mcEl('wardrobe-result').textContent = '已保存，刷新可查看联机加载状态。';
  } catch (error) { toast('保存失败，请重新扫描衣柜并检查搭配', 'err'); }
}

function minecraftPrivatePreset() {
  mcEl('host').value = 'world';
  mcEl('version').value = '1.21.1';
  mcEl('port').value = 25565;
  if (mcEl('auth').value !== 'offline') mcEl('username').value = '';
  mcEl('auth').value = 'offline';
  mcEl('owner_uuid').value = '';
  mcEl('world_id').value ||= 'world';
  mcEl('username').value ||= 'Companion';
  mcEl('owner_name').focus();
  mcEl('bridge-result').textContent = '请填写你的玩家名，确认上方的角色名，勾选启用并保存配置。';
}

async function initializeMinecraftBridge() {
  try {
    const result = await api('POST', '/settings/minecraft/bridge-key');
    mcEl('bridge-result').textContent = result.created ? '已创建密钥，请在服务器启动游戏桥。' : '已有密钥，保持不变。';
  } catch (error) { mcEl('bridge-result').textContent = '创建失败，请检查管理员权限及密钥文件。'; }
}

async function checkMinecraftBridge() {
  try {
    const result = await api('GET', '/settings/minecraft/check');
    mcEl('bridge-result').textContent = ({verified:'桥接鉴权成功，尚需单独确认进服状态', missing_bridge_token:'请先生成密钥',
      bridge_rejected:'桥接拒绝请求，请检查密钥',bridge_unavailable:'桥接未连接，请检查容器和地址',
      incompatible_bridge:'桥接版本不兼容'})[result.status] || '未确认';
  } catch (error) { mcEl('bridge-result').textContent = '无法检查连接'; }
}

let mcStatusTimer;
function watchMinecraftReaction(state, cfg) {
  clearTimeout(mcStatusTimer);
  renderMinecraftReaction(state, cfg);
  if (!state.active) return;
  const timer = mcStatusTimer = setTimeout(async () => {
    if (!mcEl('fast-summary')?.getClientRects().length) return;
    try {
      const next = await api('GET', '/observability/minecraft');
      if (timer === mcStatusTimer) watchMinecraftReaction(next, cfg);
    } catch {
      if (timer === mcStatusTimer && mcEl('fast-summary')) mcEl('fast-summary').textContent += ' · 状态刷新失败';
    }
  }, 5000);
}

function renderMinecraftReaction(state, cfg) {
  const triggers = {owner_chat:'玩家消息', owner_in_sight:'看见玩家', distance_changed:'距离变化',
    motion_changed:'玩家开始走动或停下', water_changed:'入水或离水',
    health_changed:'生命值变化', threat_changed:'威胁变化', dimension_changed:'维度变化', idle_check:'等待后复查'};
  const actions = {ask_main:'交由主模型回答', none:'主动等待', approach:'靠近', follow:'短时跟随', accompany:'持续陪伴', protect:'保护', stop:'停止',
    return:'返回', defend:'防守', pickup:'拾取', collect_iron:'采铁', plan_home:'按图建造', redesign_home:'重新设计', craft:'合成',
    place_station:'摆放设施', inspect_chest:'检查储物箱', deposit:'存入', withdraw:'取出', give:'递送物品',
    plan_pen:'按图建围栏', redesign_pen:'重新设计围栏', lure:'引动物入栏', breed:'配对喂食', finish_plan:'结束共同计划',
    plant:'播种', till:'耕地', harvest:'采收', feed:'饲喂', cook:'烹饪', bake_bread:'做面包',
    chop_tree:'采木', smelt_iron:'冶炼', explore:'探索', find_tree:'找树', find_village:'寻找村庄'};
  const outcomes = {running:'执行中', succeeded:'成功', failed:'失败', canceled:'已取消', outcome_unknown:'结果未知'};
  const reasons = {owner_stop:'玩家叫停', path_unavailable:'寻路失败', bot_died:'角色死亡', low_health:'生命值过低',
    unsafe_or_owner_lost:'危险或玩家离开', build_unsafe:'施工危险', job_unsafe:'任务危险', collection_unsafe:'采集危险'};
  const receipt = state.reaction_receipt;
  const calls = state.reaction_calls || 0;
  const parts = [cfg.reaction_enabled ? '快速判断已启用' : '快速判断已关闭',
    '本次 ' + calls + '/' + cfg.reaction_calls_per_session + ' 次', '间隔 ' + cfg.reaction_cooldown_seconds + ' 秒'];
  const modes = {eat:'进食', armor:'穿戴护甲', shield:'举盾', fight:'近战防守', retreat:'撤退',
    shelter:'搭掩体', light:'插火把', escape:'前往水源', trail:'沿脚印追赶', door:'通过木门',
    digging:'挖路', pillaring:'垫脚', bridging:'搭桥', replanning:'重新寻路', recover:'恢复生命', sleep:'一起休息', extinguish:'用水灭火', rescue:'掩护玩家'};
  const needs = {food:'食物', light:'火把', pickaxe:'镐', space:'背包空间', blocks:'垫脚材料', weapon:'武器'};
  if (state.survival?.enabled) {
    parts.push('自主生存：' + (state.survival.paused ? '已暂停' : modes[state.survival.mode] || '观察中'));
    const activity = {building:'施工', mining:'挖矿', farming:'农活', logging:'伐木', combat:'战斗', travel:'赶路', idle:'休息'};
    const place = {home:'像是家或工地', settled:'附近有人造痕迹', wild:'野外'};
    const task = {give:'递物资', chop_tree:'备木材', craft:'合成', plant:'补种', harvest:'收获',
      collect_iron:'采铁', smelt_iron:'炼铁', explore:'探路', accompany:'会合', cook:'做饭', bake_bread:'做面包',
      deposit:'整理物资', withdraw:'取补给', pickup:'捡拾'};
    if (activity[state.survival.activity]) parts.push('推测玩家在' + activity[state.survival.activity]);
    if (place[state.survival.place]) parts.push(place[state.survival.place]);
    if (state.current?.automatic && task[state.current.action]) parts.push('自主选择' + task[state.current.action]);
    const missing = (state.survival.needs || []).map(key => needs[key]).filter(Boolean);
    if (missing.length) parts.push('需要' + missing.join('、'));
    if (state.survival.blocked) parts.push('没有安全路线，正在重试');
  }
  if (state.water?.in_water) parts.push((state.water.diving ? '任务下潜' : '正在上浮') + '，氧气 ' + (state.water.oxygen ?? '未知') + '/20');
  if (state.chat_error) {
    const reasons = {timeout:'请求超时', chat_invalid_response:'回复格式不符', upstream_auth_failed:'鉴权失败',
      upstream_rate_limited:'请求过于频繁', connection_error:'连接失败', upstream_quota_exhausted:'额度不足'};
    parts.push('聊天模型：' + (reasons[state.chat_error] || state.chat_error));
  }
  const objectives = {stay_together:'结伴同行', meet_up:'靠近后等候', wait_here:'原地等候'};
  if (cfg.reaction_enabled && objectives[state.movement_objective]) parts.push('目标：' + objectives[state.movement_objective]);
  if (calls >= cfg.reaction_calls_per_session) parts.push('预算已用完');
  if (state.reaction_trigger) parts.push(triggers[state.reaction_trigger] || '环境变化');
  if (state.reaction_busy) parts.push('判断中');
  else if (!calls) parts.push('尚未调用');
  else if (state.reaction_error) {
    const errors = {invalid_blueprint:'设计图未通过校验',design_budget_unavailable:'设计预算已用完',
      build_materials_insufficient:'已保存蓝图，材料不足',build_no_safe_site:'未找到合适的空地',stale_reaction:'现场已变，选择已作废', reaction_failed:'模型调用失败',
      reaction_invalid_response:'模型返回格式不符',
      upstream_auth_failed:'模型鉴权失败，请检查预设权限', upstream_rate_limited:'模型请求被限流',
      upstream_unavailable:'模型服务不可用', upstream_quota_exhausted:'模型额度不足',
      timeout:'快速判断超时', connection_error:'无法连接模型服务', breaker_open:'模型连续失败，暂缓调用',
      geo_blocked:'模型服务地区受限', budget_exhausted:'判断时间已用完', reaction_not_permitted:'动作未获授权'};
    const status = /^reaction_http_([45]\d\d)$/.exec(state.reaction_error);
    parts.push(errors[state.reaction_error] || reasons[state.reaction_error] ||
      (status ? '模型请求失败 HTTP ' + status[1] : '动作未执行'));
  }
  if (state.reaction_decision) parts.push('模型选择' + (actions[state.reaction_decision] || state.reaction_decision));
  if (state.reaction_latency_seconds != null) parts.push(state.reaction_latency_seconds + ' 秒');
  if (receipt) parts.push('最近动作回执：' + (actions[receipt.action] || '') + (reasons[receipt.error] || outcomes[receipt.status] || '未知'));
  if (receipt?.gate_open) parts.push('栅栏门可能仍开着，请检查');
  if (receipt?.action === 'breed') {
    if (receipt.fed_ids?.length) parts.push('已确认喂食 ' + receipt.fed_ids.length + ' 只');
    parts.push(receipt.offspring_seen ? '附近观察到新幼崽' :
      receipt.offspring_seen === false ? '观察期间未见新幼崽' : '尚未确认幼崽情况');
  }
  if (state.stop_unconfirmed) parts.push('叫停尚未确认');
  if (state.reaction_paused) parts.push('暂停原因：' + (reasons[state.reaction_pause_reason] || '暂停') + '，可说“继续跟我走”恢复');
  mcEl('fast-summary').textContent = parts.join(' · ');
}

async function downloadStardewPairing() {
  const input = document.getElementById('sv-url');
  const status = document.getElementById('sv-status');
  try {
    const url = new URL(input.value.trim() || location.origin);
    if (url.username || url.password || url.pathname !== '/' || url.search || url.hash ||
        !(url.protocol === 'https:' || (url.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)))) {
      status.textContent = '请填写本机 HTTP 或远程 HTTPS 后端地址。';
      return;
    }
    if (!confirm('将创建专用密钥，模组会连接到 ' + url.origin + '。确认这是你的后端？')) return;
    const key = await api('POST', '/auth/tokens', {label: 'stardew-' + Date.now(), profile: 'companion'});
    if (!key.token) throw new Error();
    const blob = new Blob([JSON.stringify({Endpoint: url.origin, Token: key.token})], {type: 'application/json'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'pairing.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    status.textContent = '已创建 ' + key.label + '，请将 pairing.json 放进模组目录。';
  } catch (error) {
    status.textContent = '配对失败，请检查地址和管理权限。';
  }
}

async function checkStardewEvents() {
  const status = document.getElementById('sv-status');
  try {
    const result = await api('GET', '/observability/companion-events');
    const last = result.receipts.latest_created_at;
    status.textContent = last ? '仅陪伴 · 最近事件 ' + new Date(last * 1000).toLocaleString() : '尚未收到星露谷事件';
  } catch (error) {
    status.textContent = '无法获取通信记录，请检查读取权限。';
  }
}
