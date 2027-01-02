function conversationFields() { return [
  [t('settings_center.chat_mode',"聊天模式"),'/chat-mode','PUT',[['mode',t('settings_center.mode',"模式"),['chat','roleplay'],[t('settings_center.everyday_companionship',"日常陪伴"),t('settings_center.roleplay',"角色扮演")]]]],
  [t('settings_center.conversation_style',"对话风格"),'/chat-style','PUT',[['style',t('settings_center.style',"风格"),['chat','roleplay'],[t('settings_center.dialogue_focused',"对白为主"),t('settings_center.first_person_immersion',"第一人称沉浸")]]]],
  [t('settings_center.split_replies',"分条发送"),'/chat-multi-message','PUT',[['enabled',t('settings_center.multiple_message_bubbles',"多消息气泡"),'boolean']]],
  [t('settings_center.multi_step_tool_calls',"多步工具调用"),'/settings/tool-loop','POST',[]],
]; }
function thinkingFieldSpecs() { return [
  ['enabled',t('settings_center.generate_reasoning',"生成思考"),'boolean'],
  ['character_voice',t('settings_center.character_voice',"角色心声文风（通用提示引导）"),'boolean'],
  ['mode',t('settings_center.method',"方式"),['auto','native','monologue'],[t('settings_center.automatic',"自动"),t('settings_center.native_reasoning',"原生思考"),t('settings_center.prefixed_monologue',"前置独白")]],
  ['apply_to_proactive',t('settings_center.apply_to_proactive_messages',"应用于主动消息"),'boolean'],
  ['display_prefer_monologue',t('settings_center.display_prefer_monologue',"气泡优先显示前置独白"),'boolean'],
  ['monologue_max_tokens',t('settings_center.monologue_token_budget',"独白预算"),'number',32,2000],
]; }
function thinkingFieldMarkup(data) {
  const specs = thinkingFieldSpecs();
  const switches = specs.filter(([, , type]) => type === 'boolean').map(([key, label]) =>
    `<div class="admin-toolbar"><label class="checkbox-row"><input data-field="${key}" type="checkbox" ${data[key] ? 'checked' : ''}><span>${label}</span></label></div>`
  ).join('');
  const options = specs.filter(([, , type]) => type !== 'boolean').map(([key, label, type, a, b]) =>
    `<label class="field">${label}${Array.isArray(type) ? `<select data-field="${key}">${type.map((value, j) => `<option value="${value}" ${data[key] === value ? 'selected' : ''}>${a[j]}</option>`).join('')}</select>` : `<input data-field="${key}" type="${type}" value="${escapeHtml(String(data[key] ?? ''))}" ${type === 'number' ? `min="${a}" max="${b}"` : ''}>`}</label>`
  ).join('');
  return switches + options;
}
async function loadConversationSettings(){
  const root=document.getElementById('conversation-settings-fields');root.textContent=t('settings_center.loading',"读取中…");
  const results=await Promise.allSettled(conversationFields().map(s=>api('GET',s[1])));
  const thinkingJump=`<section class="card" id="conversation-thinking-jump"><h3>${t('settings_center.reasoning',"思考")}</h3><p>${t('routing.thinking_moved',"思考总开关、方式和心声已移到「模型连接与分工」。桌面客户端只负责展开显示。")}</p><button class="btn btn-ghost btn-sm" data-action="goto" data-action-args='["model-routing"]'>${t('nav.page.model-routing',"模型连接与分工")}</button></section>`;
  root.innerHTML=conversationFields().map(([title,path,method,fields],i)=>{const result=results[i];if(result.status==='rejected')return `<section class="card"><h3>${title}</h3><p>${t('settings_center.could_not_load_refresh_to_retry',"读取失败，请刷新重试")}</p></section>`; const data=result.value;if(path==='/settings/tool-loop')return loopCard(title,data,i);if(path==='/chat-multi-message')data.enabled=data.multi_message;return `<section class="card" id="conversation-form-${i}"><h3>${title}</h3>${fields.map(([key,label,type,a,b])=>`<label class="field">${label}${Array.isArray(type)?`<select data-field="${key}">${type.map((value,j)=>`<option value="${value}" ${data[key]===value?'selected':''}>${a[j]}</option>`).join('')}</select>`:`<input data-field="${key}" type="${type==='boolean'?'checkbox':type}" ${type==='boolean'?(data[key]?'checked':''):`value="${escapeHtml(String(data[key]??''))}"`} ${type==='number'?`min="${a}" max="${b}"`:''}>`}</label>`).join('')}<button class="btn btn-primary" data-action="saveConversationSection" data-action-args='[${i}]'>${t('settings_center.save',"保存")}</button><p role="status" data-save-status></p></section>`;}).join('')+thinkingJump;setupLoopCard(root,results[3].value);bindPageActions(root);loadContextConfig();loadLlmParams();
}
function _lastMonologueStatusLabel(status) {
  const map = {
    disabled: ['routing.monologue.status.disabled', '未启用'],
    not_applicable: ['routing.monologue.status.not_applicable', '未适用'],
    success: ['routing.monologue.status.success', '成功'],
    fallback_success: ['routing.monologue.status.fallback_success', '兜底成功'],
    timeout: ['routing.monologue.status.timeout', '超时'],
    empty_or_format: ['routing.monologue.status.empty_or_format', '格式/空正文失败'],
    skipped: ['routing.monologue.status.skipped', '最终跳过'],
  };
  const pair = map[status] || ['routing.monologue.status.unknown', status || '未知'];
  return t(pair[0], pair[1]);
}
let _mrLastThinking = null;
function _jumpToMonologueCategory() {
  const profiles = document.getElementById('mr-profiles-body');
  if (profiles) profiles.scrollIntoView({behavior: 'smooth', block: 'start'});
  const route = (_mrLastThinking && _mrLastThinking.monologue_route) || {};
  const name = route.effective_profile || (_mrData && _mrData.active_routing);
  if (typeof openProfileModal === 'function' && name) openProfileModal(name);
  requestAnimationFrame(() => {
    const row = document.getElementById('mr-profile-cat-monologue');
    if (row) {
      row.scrollIntoView({behavior: 'smooth', block: 'center'});
      row.focus();
    }
  });
}
function showThinkingRouteStatus(data, root) {
  _mrLastThinking = data || {};
  const host = root || document.getElementById('mr-thinking-card');
  const box = document.getElementById('mr-thinking-route');
  if (!host || !box) return;
  const last = data?.last_monologue;
  const warning = ['timeout', 'empty_or_format', 'skipped', 'fallback_success'].includes(last?.status)
    ? `<span role="status">${escapeHtml(_lastMonologueStatusLabel(last.status))}</span> ` : '';
  box.innerHTML = warning +
    `<button type="button" class="btn btn-ghost btn-sm" data-action="jumpToMonologueCategory">${t('routing.thinking.jump_row', '定位到前置独白用途行')}</button>`;
  bindPageActions(box);
}
function showThinkingVoicePreview(data, root) {
  const host = root || document.getElementById('mr-thinking-card');
  if (!host) return;
  showThinkingRouteStatus(data, host);
  host.querySelector('[data-voice-preview]')?.remove();
  if (!data?.voice_preview) return;
  const voice = data.voice_preview;
  const box = document.createElement('div');
  box.dataset.voicePreview = 'true';
  const status = document.createElement('p');
  const stateLabel = voice.effective ? t('settings_center.enabled',"已启用") : t('settings_center.currently_unavailable',"未启用");
  const reasons = {
    thinking_disabled: designText('思考已关闭', 'Reasoning is off'),
    voice_disabled: designText('心声已关闭', 'Inner voice is off'),
  };
  const reason = reasons[voice.blocking_reason] || voice.blocking_reason || t('routing.thinking_with_main',"随主生成发送");
  status.textContent = t('routing.thinking_voice_status','心声引导：{state} · {reason}',{state: stateLabel, reason});
  const details = document.createElement('details');
  const heading = document.createElement('summary');
  heading.textContent = t('routing.thinking_preview',"查看当前拼接提示");
  const prompt = document.createElement('pre');
  prompt.style.whiteSpace = 'pre-wrap';
  prompt.textContent = voice.prompt || '';
  details.append(heading, prompt);
  box.append(status, details);
  if (voice.blocking_reason) {
    const code = document.createElement('code');
    code.textContent = voice.blocking_reason;
    details.append(code);
  }
  (host.querySelector(':scope > .cardbody') || host).append(box);
}
function jumpToMonologueCategory() {
  _jumpToMonologueCategory();
}
async function loadThinkingSettings(){
  const fields=document.getElementById('mr-thinking-fields');
  if(!fields)return;
  fields.textContent=t('settings_center.loading',"读取中…");
  try{
    const data=await api('GET','/settings/thinking');
    fields.innerHTML=thinkingFieldMarkup(data);
    showThinkingVoicePreview(data, document.getElementById('mr-thinking-card'));
    const status=document.getElementById('mr-thinking-status');
    if(status)status.textContent='';
  }catch(error){
    fields.innerHTML=`<p>${t('settings_center.could_not_load_refresh_to_retry',"读取失败，请刷新重试")}</p>`;
  }
}
async function saveThinkingSettings(){
  const root=document.getElementById('mr-thinking-card');
  if(!root)return;
  const body={};
  const inputs=[...root.querySelectorAll('[data-field]')];
  if(inputs.some(input=>!input.reportValidity()))return;
  inputs.forEach(input=>body[input.dataset.field]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value);
  const button=root.querySelector('[data-action="saveThinkingSettings"]');
  const status=document.getElementById('mr-thinking-status');
  if(button)button.disabled=true;
  try{
    await api('POST','/settings/thinking',body);
    showThinkingVoicePreview(await api('GET','/settings/thinking'), root);
    if(status)status.textContent=t('settings_center.saved_applies_to_future_requests',"已保存，后续请求生效");
  }catch(error){
    if(status)status.textContent=error.configSaved ? error.message : t('settings_center.save_error','保存失败：{error}',{error:error.message});
  }finally{
    if(button)button.disabled=false;
  }
}
async function saveConversationSection(i){
  const [,path,method]=conversationFields()[i],root=document.getElementById(`conversation-form-${i}`),body={};
  if(path==='/settings/tool-loop') return saveLoopCard(root,method,path);
  const inputs=[...root.querySelectorAll('[data-field]')];if(inputs.some(input=>!input.reportValidity()))return;
  inputs.forEach(input=>body[input.dataset.field]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value);
  const button=root.querySelector('button');button.disabled=true;
  try{await api(method,path,body);root.querySelector('[data-save-status]').textContent=t('settings_center.saved_applies_to_future_requests',"已保存，后续请求生效");}catch(error){root.querySelector('[data-save-status]').textContent=error.configSaved ? error.message : t('settings_center.save_error','保存失败：{error}',{error:error.message});}finally{button.disabled=false;}
}

const _loopBaseline = new WeakMap();

function loopCategoryLabel(category) {
  return t('tools.category.' + category, category);
}

function loopCard(title, data, index) {
  const state = data.effective;
  const id = `conversation-form-${index}`;
  if (!state) return `<section class="card" id="${id}"><h3>${title}</h3><p>${t('settings_center.could_not_load_refresh_to_retry','读取失败，请刷新重试')}</p></section>`;
  const slim = data.slim_executor;
  const selected = slim.categories;
  const choices = [...new Set([...state.read_categories, ...selected])];
  const toggle = (key, label, checked) => `<label class="checkbox-row"><input type="checkbox" data-field="${key}" ${checked ? 'checked' : ''}><span>${label}</span></label>`;
  const number = (key, label, min, max) => `<label class="field"><span>${label}</span><input type="number" data-field="${key}" min="${min}" max="${max}" required value="${escapeHtml(String(data[key]))}"></label>`;
  const cap = (kind, label) => `<div>
      ${toggle(kind + '_inherits', label + ' · ' + t('loop.inherit','跟随总步数'), state[kind + '_inherits'])}
      ${number(kind + '_max_steps', label, 1, 8)}
    </div>`;
  return `<section class="card" id="${id}" data-loop-card>
    <h3>${title}</h3>
    <div class="pk-detail-fields">
      ${toggle('enabled', t('settings_center.enabled_by_default','全局默认开启'), data.enabled)}
      <div data-loop-gates></div>
      ${toggle('nudge_enabled', t('loop.nudge','首步使用内置工具提示'), data.nudge_enabled)}
      <details class="pk-detail-support"><summary>${t('loop.preview','预览内置提示')}</summary>
        <p class="i18n-raw">${escapeHtml(data.nudge_preview)}</p>
      </details>
      <div class="form-row">
        ${number('max_steps', t('loop.total','总步数（读写共用）'), 1, 8)}
        ${number('total_timeout_s', t('settings_center.total_timeout_seconds','总超时（秒）'), 5, 720)}
      </div>
    </div>
    <details id="tool-loop-advanced" class="pk-detail-support">
      <summary>${t('loop.advanced','高级 · 预算与只读派单')}</summary>
      <p data-loop-budget></p>
      <div class="form-row">
        ${cap('read', t('loop.read','读上限'))}
        ${cap('write', t('loop.write','写上限'))}
      </div>
      <div class="form-row">
        ${number('retry_max_steps', t('loop.retry','纠错重试上限'), 0, 4)}
        ${number('closing_reserve_s', t('loop.reserve','收尾预留（秒）'), 0, 120)}
      </div>
      <div class="pk-detail-fields">
        ${toggle('stable_owner_prompt_prefix', t('loop.prefix','固定桌面私聊提示前缀'), data.stable_owner_prompt_prefix)}
        <div data-loop-entry></div>
        ${toggle('slim_executor_enabled', t('loop.executor','精简执行器 · 仅派已授权的只读查询'), slim.enabled)}
        <div data-loop-route></div>
        <button type="button" class="btn btn-ghost btn-sm" data-action="goto" data-action-args='["model-routing",{"section":"model-text","focusId":"mr-profiles-heading"}]'>${t('loop.route','设置工具执行器模型')}</button>
        ${toggle('limit_categories', t('loop.limit','仅限选中分类'), selected.length > 0)}
        <div class="pk-row-center-wrap-lg" data-loop-options>
          ${choices.map(category => `<label class="checkbox-row"><input type="checkbox" data-loop-category value="${escapeHtml(category)}" ${selected.includes(category) ? 'checked' : ''}><span class="i18n-raw">${escapeHtml(loopCategoryLabel(category))}</span></label>`).join('')}
        </div>
      </div>
    </details>
    <button class="btn btn-primary" data-action="saveConversationSection" data-action-args='[${index}]'>${t('settings_center.save','保存')}</button>
    <p role="status" data-save-status></p>
  </section>`;
}

function loopControls(root) {
  const input = key => root.querySelector(`[data-field="${key}"]`);
  for (const kind of ['read','write']) {
    const inherit = input(kind + '_inherits').checked;
    const field = input(kind + '_max_steps');
    field.disabled = inherit;
    if (inherit) field.value = input('max_steps').value;
  }
  root.querySelector('[data-loop-options]').hidden = !input('limit_categories').checked;
}

function loopValues(root) {
  const values = {};
  root.querySelectorAll('[data-field]').forEach(input => {
    const key = input.dataset.field;
    if (key.endsWith('_inherits') || key === 'limit_categories') return;
    values[key] = input.type === 'checkbox' ? input.checked : input.disabled ? null : Number(input.value);
  });
  const limited = root.querySelector('[data-field="limit_categories"]').checked;
  values.slim_executor_categories = limited
    ? Array.from(root.querySelectorAll('[data-loop-category]:checked'), input => input.value).sort() : [];
  return values;
}

function loopStatus(root, data) {
  const state = data.effective;
  const cfg = data.tool_loop || data;
  const gate = !data.chat_preset_supports_fc ? t('loop.no_fc','聊天模型不支持原生工具调用')
    : state.character_override === 'on' ? t('loop.card_on','当前角色单独开启')
    : state.character_override === 'off' ? t('loop.card_off','当前角色单独关闭') : '';
  root.querySelector('[data-loop-gates]').textContent = gate;
  root.querySelector('[data-loop-budget]').textContent = t('loop.budget','已生效上限：读 {read} · 写 {write} · 纠错 {retry} · 收尾 {reserve} 秒',
    {read: state.read_steps, write: state.write_steps, retry: state.retry_steps, reserve: state.reserve_s});
  const sources = [];
  if (cfg.stable_owner_prompt_prefix) sources.push(t('loop.fixed','固定前缀'));
  if (state.orchestration_entry) sources.push(state.orchestration_character
    ? t('loop.orchestrated','提示编排（当前角色已选）') : t('loop.unselected','提示编排（当前角色未选）'));
  root.querySelector('[data-loop-entry]').textContent = t('loop.entry','桌面私聊布局入口：{sources}',
    {sources: sources.join(' + ') || t('loop.standard','默认')});
  const status = state.executor_configured ? t('loop.routed','独立模型已配置')
    : state.executor_route === 'unconfigured' ? t('loop.no_route','未单独配置模型，不派单')
    : t('loop.bad_route','模型路由不可用，不派单');
  const scope = state.category_filter.length ? state.category_filter.map(loopCategoryLabel).join(' / ') : t('loop.none','无匹配分类');
  root.querySelector('[data-loop-route]').textContent = cfg.slim_executor?.enabled
    ? t('loop.scope','{status} · 只读分类上限：{scope}', {status, scope}) : status;
}

function setupLoopCard(container, data) {
  const root = container.querySelector('[data-loop-card]');
  if (!root) return;
  loopControls(root);
  loopStatus(root, data);
  _loopBaseline.set(root, loopValues(root));
  root.addEventListener('input', () => loopControls(root));
}

async function saveLoopCard(root, method, path) {
  const baseline = _loopBaseline.get(root);
  const button = root.querySelector('[data-action="saveConversationSection"]');
  const status = root.querySelector('[data-save-status]');
  if (!baseline || button.disabled) return;
  const values = loopValues(root);
  const changes = Object.fromEntries(Object.entries(values).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(baseline[key])));
  const advanced = root.querySelector('#tool-loop-advanced');
  const limited = root.querySelector('[data-field="limit_categories"]');
  if (limited.checked && !values.slim_executor_categories.length) {
    advanced.open = true;
    limited.focus();
    status.textContent = t('loop.select','请选至少一个分类，或取消分类限制。');
    return;
  }
  for (const key of Object.keys(changes)) {
    const field = root.querySelector(`[data-field="${key}"]`);
    if (field && !field.checkValidity()) {
      if (advanced.contains(field)) advanced.open = true;
      field.reportValidity();
      return;
    }
  }
  if (!Object.keys(changes).length) {
    status.textContent = t('loop.clean','没有改动');
    return;
  }
  const focused = document.activeElement === button;
  button.disabled = true;
  root.setAttribute('aria-busy','true');
  status.textContent = '';
  try {
    const saved = await api(method, path, changes);
    if (!root.isConnected) return;
    _loopBaseline.set(root, values);
    loopStatus(root, saved);
    status.textContent = JSON.stringify(loopValues(root)) === JSON.stringify(values)
      ? t('settings_center.saved_applies_to_future_requests','已保存，后续请求生效')
      : t('loop.new_draft','上一版已保存，新改动尚未保存。');
  } catch (error) {
    status.textContent = error.configSaved ? error.message : t('loop.failed','保存失败，请检查设置后重试。');
  } finally {
    root.removeAttribute('aria-busy');
    button.disabled = false;
    if (focused && document.activeElement === document.body && root.isConnected) button.focus({preventScroll:true});
  }
}
