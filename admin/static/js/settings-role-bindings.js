async function loadServiceCenter() {
  loadLifeRecords();
  const root=document.getElementById('service-center-list'); root.textContent=t('settings_center.loading',"读取中…");
  const specs=[
    [t('settings_center.text_model',"文本模型"),'/settings/prompt-assets','model-routing',d=>{const current=d.characters?.find(c=>c.id===d.active?.active_character);return [current?.chat_configured,current?.resolved_chat_model];}],
    [t('settings_center.embedding_search',"向量检索"),'/settings/setup-status','embedding-config',d=>[d.embedding?.configured,d.embedding?.model]],
    [t('settings_center.owner_profile',"所有者资料"),'/settings/setup-status','setup',d=>[d.owner?.configured,'']],
    [t('settings_center.image_recognition',"图片识别"),'/vision-params','model-routing',d=>[typeof d.model==='string'&&typeof d.base_url==='string'?Boolean(d.model&&d.base_url):undefined,d.model]],
    [t('settings_center.text_recognition_ocr',"文字识别（OCR）"),'/image-recognition','model-routing',d=>[d.ocr?.configured??d.configured, '生活记录账单固定使用 OCR；饮食与购物车使用视觉']],
    [t('nav.page.tts-config',"语音合成与声音（TTS、STT）"),'/tts-config','tts-config',d=>[d.voice_decision?.available ?? (d.enabled && d.provider_status?.ready),d.provider]],
    [t('settings_center.external_tool_services',"外部工具服务"),'/settings/mcp','mcp',d=>[Array.isArray(d.servers)?d.servers.length>0:undefined,Array.isArray(d.servers)?t('settings_center.server_count','{count} 个服务；连接状态见详情',{count:d.servers.length}):t('settings_center.service_status_not_returned',"服务状态未返回")]],
    [t('settings_center.mail',"邮件"),'/settings/mail','mail-config',d=>[d.configured,'']],
    [t('settings_center.diary_source',"日记数据源"),'/settings/diary','diary-config',d=>[d.configured,'']],
    [t('settings_center.proxy',"代理"),'/proxy','network-config',d=>[typeof d.enabled==='boolean'?(!d.enabled||Boolean(d.http||d.https)):undefined,d.enabled?t('settings_center.enabled',"已启用"):t('settings_center.disabled_direct_connection_available',"未启用（可直接连接）")]],
  ];
  const results=await Promise.allSettled(specs.map(s=>api('GET',s[1])));
  root.innerHTML=specs.map(([label,path,page,view],i)=>{const result=results[i]; const [ready,detail]=result.status==='fulfilled'?view(result.value):[undefined,t('settings_center.could_not_load',"读取失败")]; return `<section class="card"><h3>${label}</h3><p>${result.status==='rejected'?t('settings_center.could_not_load',"读取失败"):ready===true?t('settings_center.configured_connection_not_tested',"已配置 · 未执行连通性测试"):ready===false?t('settings_center.not_configured_or_incomplete',"未配置或配置不完整"):t('settings_center.unknown_configuration_status_not_returned',"未知：接口未返回配置状态")}${detail?' · '+escapeHtml(detail):''}</p>${centerLink(page,t('settings_center.view_configuration',"查看配置"))}</section>`;}).join('')+`<section class="card">${centerLink('role-bindings',t('settings_center.character_model_and_asset_bindings',"角色模型与资源绑定"))}${centerLink('auth-tokens',t('settings_center.message_channels_and_credentials',"消息通道与访问凭据"))}</section>`;
  bindPageActions(root);
}

async function loadLifeRecords() {
  const host = document.getElementById('life-status');
  if (!host) return;
  host.textContent = '正在读取生活记录状态…';
  try {
    const data = await api('GET', '/settings/life-records');
    for (const [id, key] of [['enabled','enabled'],['readable','character_readable'],['background','background_sync'],['retain','retain_images']]) document.getElementById('life-' + id).checked = !!data[key];
    const labels = {diet:'饮食',bill:'账单',cart:'购物车'};
    const states = {pending:'等待识别',processing:'识别中',ready:'已保存描述',failed:'识别失败'};
    const errors = {ValidationError:'旧版字段校验失败，可重试',JSONDecodeError:'旧版 JSON 解析失败，可重试',EmptyRecognition:'没有识别到可读内容，请检查原图',TimeoutError:'识别超时，可重试',ValueError:'识别服务请求失败，请检查连接'};
    host.innerHTML = `<p>${data.enabled ? '同步已开启' : '同步已关闭'}</p>` +
      `<p>${data.character_readable ? '角色可读取生活记录' : '角色读取已关闭'}</p>` +
      `<p class="admin-description">${data.continuity && !data.continuity.unavailable ? `当前角色待评估资料 ${Number(data.continuity.pending_count || 0)} 条 · 近期主动工具结果 ${Number(data.continuity.tool_results?.length || 0)} 条` : '资料接续状态暂不可用。'}</p>` +
      `<div class="admin-settings-list">${Object.entries(data.recognition_routes || {}).map(([category,route])=>`<div class="admin-setting-row"><span><strong>${escapeHtml(labels[category] || category)}</strong><small>${route.route === 'ocr' ? '独立 OCR · 提取账单文字' : '通用视觉 · 自然语言描述'}</small></span><span class="admin-status-badge">${route.effective ? '已配置，待实际识别验证' : route.configured ? '同步关闭' : '未配置，任务等待'}</span></div>`).join('')}</div>` +
      `<div class="admin-toolbar">${Object.entries(states).map(([key,label])=>`<span class="admin-status-badge">${label} ${Number(data.tasks?.[key] || 0)}</span>`).join('')}</div>` +
      ((data.failures || []).length ? `<div class="admin-settings-list">${data.failures.map(row=>`<div class="admin-setting-row"><span><strong>${escapeHtml(errors[row.error] || '识别失败，请检查服务连接后重试')}</strong><small>记录 ${escapeHtml(row.id)}</small></span><button class="btn btn-ghost btn-sm" data-action="retryLifeRecord" data-action-args='${escapeHtml(JSON.stringify([row.id]))}'>重试识别</button></div>`).join('')}</div>` : '<p class="admin-description">没有失败任务。</p>') +
      `<details><summary>设备回执与技术详情</summary><pre>${escapeHtml(JSON.stringify({设备回执:data.devices,操作审计:data.audit,失败:data.failures,资料接续:data.continuity},null,2))}</pre></details>`;
    bindPageActions(host);
  } catch (error) { host.textContent = '生活记录状态读取失败：' + error.message; }
}
async function saveLifeRecords() {
  try {
    await api('PUT', '/settings/life-records', {enabled:document.getElementById('life-enabled').checked,character_readable:document.getElementById('life-readable').checked,background_sync:document.getElementById('life-background').checked,retain_images:document.getElementById('life-retain').checked});
    await loadLifeRecords();
  } catch (error) { document.getElementById('life-status').textContent = '保存失败：' + error.message; }
}
async function retryLifeRecord(recordId) {
  try {
    const id = String(recordId || '').trim();
    if (!id) return;
    await api('POST', '/settings/life-records/' + encodeURIComponent(id) + '/retry');
    await loadLifeRecords();
  } catch (error) { document.getElementById('life-status').textContent = '重试失败：' + error.message; }
}
let roleBindingGeneration=0;
let roleBindingCharacters=[];
async function loadRoleBindingVoice() {
  const select = document.getElementById('tts-char-select');
  if (!select) return;
  try { await _loadTtsCharacters(); }
  catch { return loadTtsConfig(); }
  const id = document.getElementById('binding-character').value;
  select.value = id;
  if (select.value !== id) {
    ++_ttsLoadGeneration;
    voiceBeginRead();
    select.dataset.loaded = '';
    select.options.length = 1;
    voiceEl('character-binding').textContent = voiceText('角色已变化，请刷新', 'Character changed. Refresh.');
    return;
  }
  await loadTtsConfig();
}
async function loadRoleBindings() {
  const select=document.getElementById('binding-character');
  try {const data=await api('GET','/characters'); roleBindingCharacters=data.characters||[]; select.innerHTML=`<option value="">${t('role_bindings.global_voice','全局默认声音')}</option>`+roleBindingCharacters.filter(c=>!c.hidden).map(c=>`<option value="${escapeHtml(c.id)}" ${c.id===data.active_id?'selected':''}>${escapeHtml(c.label||c.id)}</option>`).join(''); await loadRoleBindingDetail();}
  catch(error){centerError(document.getElementById('role-binding-fields'),error);}
}
function bindingEditorCard(key, title, summary, fields, actions) {
  const id = 'binding-' + key + '-editor';
  return `<section class="card">
    <div class="cardhead"><h3>${escapeHtml(title)}</h3>
      <button type="button" class="btn btn-ghost btn-sm" data-action="editRoleBinding" aria-controls="${id}">${t('common.edit', '编辑')}</button>
    </div>
    <div class="cardbody">${summary}</div>
    <div class="modal-backdrop model-editor" id="${id}">
      <div class="modal pk-detail-modal" role="dialog" aria-modal="true" aria-labelledby="${id}-title">
        <h3 id="${id}-title">${escapeHtml(title)}</h3>
        <div class="model-editor-fields">${fields}</div>
        <div class="modal-footer">
          <button class="btn btn-ghost" data-action="cancelModelEditor">${t('common.cancel', '取消')}</button>
          ${actions}
        </div>
      </div>
    </div>
  </section>`;
}

function editRoleBinding(button) {
  const id = button.getAttribute('aria-controls');
  const editor = document.getElementById(id);
  const values = Array.from(editor.querySelectorAll('input,select'), node => [node, node.value]);
  ModelEditor.open(id, () => {
    for (const [node, value] of values) node.value = value;
    if (editor.querySelector('[data-binding-asset]')) refreshVoiceCardPreview();
  });
}

async function loadRoleBindingDetail() {
  const voiceLoad = loadRoleBindingVoice();
  const id=document.getElementById('binding-character').value, generation=++roleBindingGeneration;
  const root=document.getElementById('role-binding-fields');root.textContent=t('settings_center.loading',"读取中…"); if(!id){root.textContent=t('settings_center.select_a_character',"请选择角色");return;}
  try {
    const [routing,profiles,assets]=await Promise.all([api('GET',`/character/${encodeURIComponent(id)}/model-routing`),api('GET','/model-presets/routing-profiles'),api('GET',`/character/${encodeURIComponent(id)}/asset-bindings`)]);
    if(generation!==roleBindingGeneration)return;
    const writable=/\.json$/i.test(roleBindingCharacters.find(c=>c.id===id)?.filename||'');
    const assetFields = [['tts_preset',t('settings_center.voice_preset',"语音预设")],['sticker_pack',t('settings_center.sticker_pack',"表情包池")],['live2d_model',t('settings_center.live2d_model',"Live2D 形象")],['model_3d',t('settings_center.3d_model',"3D 形象")]];
    const profileTitle = t('settings_center.character_model_binding', '角色模型绑定');
    const assetTitle = t('settings_center.voice_and_appearance_bindings', '声音与形象绑定');
    root.innerHTML = bindingEditorCard('profile', profileTitle,
      `<p>${escapeHtml(t('settings_center.routing_summary','当前方案：{profile} · 模型连接：{preset} · 当前模型：{model}',{profile:routing.effective_profile||'—',preset:routing.resolved_chat_preset||'—',model:routing.resolved_chat_model||t('settings_center.not_configured',"未配置")}))}</p><p>${routing.model_routing?t('settings_center.character_binding',"使用角色绑定"):t('settings_center.follow_global',"跟随全局")} · ${routing.chat_configured?t('common.configured',"已配置"):t('settings_center.incomplete_configuration',"配置不完整")}</p>`,
      `<label class="field">${t('settings_center.model_profile',"模型方案")}<select id="binding-profile"><option value="">${t('settings_center.follow_global',"跟随全局")}</option>${(profiles.profiles||[]).map(p=>`<option value="${escapeHtml(p.name)}" ${p.name===routing.model_routing?'selected':''}>${escapeHtml(p.name)}</option>`).join('')}</select></label>`,
      `<button class="btn btn-primary" data-action="saveRoleBinding">${t('settings_center.save_binding',"保存绑定")}</button><button class="btn btn-ghost" data-action="resetRoleBinding">${t('settings_center.reset_to_global',"重置为跟随全局")}</button><p id="binding-save-status" role="status"></p>`) +
      bindingEditorCard('assets', assetTitle,
        assetFields.map(([key,label]) => `<div>${escapeHtml(label)} · <output data-binding-current="${key}">${escapeHtml(assets[key] || '—')}</output></div>`).join(''),
        assetFields.map(([key,label]) => `<label class="field">${escapeHtml(label)}<input type="text" data-binding-asset="${key}" value="${escapeHtml(assets[key] || '')}" placeholder="${escapeHtml(t('settings_center.leave_empty_to_use_defaults','留空跟随默认配置'))}"></label>`).join(''),
        `<button class="btn btn-primary" data-action="saveRoleAssets">${t('settings_center.save_asset_bindings','保存资源绑定')}</button>`);
    if(!writable){root.querySelectorAll('input,select,button').forEach(el=>el.disabled=true);root.insertAdjacentHTML('afterbegin',`<p role=\"status\">${t('settings_center.plain_text_character_cards_do_not_support_persistent_bindings_use_a_json_card_in_creation_first',"纯文本角色卡不支持持久绑定，请先在创作中使用 JSON 角色卡。")}</p>`);}
    bindPageActions(root);
    const preset = root.querySelector('[data-binding-asset="tts_preset"]');
    if (preset) {
      const preview = document.createElement('output');
      preview.id = 'voice-card-preview';
      preview.setAttribute('role', 'status');
      preset.after(preview);
      preset.addEventListener('input', refreshVoiceCardPreview);
      refreshVoiceCardPreview();
    }
    await voiceLoad;
  }catch(error){if(generation===roleBindingGeneration)centerError(root,error);}
}
async function persistRoleBinding(reset) {
  const saved = ModelEditor.onSaved('binding-profile-editor');
  const select=document.getElementById('binding-character'),id=select.value; select.disabled=true;
  const root=document.getElementById('role-binding-fields'); const buttons=root.querySelectorAll('button');buttons.forEach(b=>b.disabled=true);
  try {await api('PATCH',`/character/${encodeURIComponent(id)}/model-routing`,{model_routing:reset?null:document.getElementById('binding-profile').value||null}); saved(); if(document.getElementById('binding-character').value===id)await loadRoleBindingDetail();toast(reset?t('settings_center.reset_future_calls_follow_the_global_profile',"已重置，后续跟随全局模型方案"):t('settings_center.character_model_binding_saved',"已保存角色模型绑定"),'ok');}
  catch(error){toast(t('settings_center.save_error','保存失败：{error}',{error:error.message}),'err');buttons.forEach(b=>b.disabled=false);}
  finally{select.disabled=false;}
}
function saveRoleBinding(){return persistRoleBinding(false);}
function resetRoleBinding(){return persistRoleBinding(true);}

async function saveRoleAssets(){
  const closeEditor = ModelEditor.onSaved('binding-assets-editor');
  const select=document.getElementById('binding-character'), id=select.value, generation=roleBindingGeneration;
  const root=document.getElementById('role-binding-fields'), body={};
  root.querySelectorAll('[data-binding-asset]').forEach(input=>{
    if(input.defaultValue !== input.value) body[input.dataset.bindingAsset]=input.value.trim()||null;
  });
  if(!Object.keys(body).length)return closeEditor();
  const controls=[...root.querySelectorAll('button,input,select')]; controls.forEach(el=>el.disabled=true); select.disabled=true;
  try {
    const path = `/character/${encodeURIComponent(id)}/asset-bindings`;
    await api('PATCH', path, body);
    if(generation!==roleBindingGeneration || select.value!==id)return;
    const saved = await api('GET', path);
    if(generation!==roleBindingGeneration || select.value!==id)return;
    if(Object.keys(body).some(key => (saved[key] || null) !== body[key])) {
      throw Error(voiceText('资源绑定回读不一致，请刷新核对', 'Binding readback mismatch. Refresh to check.'));
    }
    root.querySelectorAll('[data-binding-asset]').forEach(input => {
      input.defaultValue = input.value;
      root.querySelector(`[data-binding-current="${input.dataset.bindingAsset}"]`).textContent = saved[input.dataset.bindingAsset] || '—';
    });
    closeEditor();
    if ('tts_preset' in body && voiceScope() === id) await loadTtsConfig();
    refreshVoiceCardPreview();
    toast(t('settings_center.asset_bindings_saved',"资源绑定已保存"),'ok');
  }
  catch(error){toast(t('settings_center.save_error','保存失败：{error}',{error:error.message}),'err');}
  finally{select.disabled=false;if(generation===roleBindingGeneration)controls.forEach(el=>el.disabled=false);}
}

/* G2/10: snapshot the rendered controls, not defaults inferred from the raw YAML. */
const voiceEl = name => document.getElementById('tts-' + name);
const voiceText = (zh, en) => designText(zh, en);
let voiceSnapshot = null, voiceSaving = false, voiceAudio = null;
const voiceScope = () => voiceEl('char-select')?.value || '';
const voiceEndpoint = id => '/tts-config' + (id ? '?char_id=' + encodeURIComponent(id) : '');

function voiceStatus(d) {
  return ({
    global_off: voiceText('全局合成已关闭', 'Synthesis off globally'),
    role_off: voiceText('角色合成已关闭', 'Off for this character'),
    provider_incomplete: voiceText('配置不完整', 'Incomplete setup'),
    character_unavailable: voiceText('角色不可用', 'Character unavailable'),
  })[d?.blocked_by] || (d?.available ? voiceText('合成配置就绪', 'Synthesis configured') : voiceText('状态未知', 'Unknown'));
}

function voiceSource(d) {
  if (!d) return '—';
  const source = d.source === 'role' ? voiceText('角色独立方案', 'Character override')
    : d.source === 'card' ? voiceText('角色卡', 'Character card') + ' · ' + d.card_preset
    : voiceText('全局默认', 'Global default');
  return d.missing_preset ? voiceText('未找到 ', 'Missing ') + d.missing_preset + ' → ' + source : source;
}

function voiceLock(loading) {
  const region = voiceEl('char-select')?.closest('[data-layout-key="model-tts"]');
  if (!region) return;
  const locked = loading || voiceSaving;
  region.setAttribute('aria-busy', String(locked));
  for (const control of region.querySelectorAll('input,select,button,textarea')) {
    if (control === voiceEl('char-select') || control.dataset.action === 'loadTtsConfig') {
      control.disabled = voiceSaving;
    } else if (control.dataset.action === 'testTtsConfig') {
      control.disabled = locked || !voiceSnapshot?.decision?.available;
    } else if (control === voiceEl('desktop-enabled')) {
      control.disabled = locked || !!voiceScope();
    } else if (locked && !control.disabled) {
      control.dataset.voiceLock = '1';
      control.disabled = true;
    } else if (!locked && control.dataset.voiceLock) {
      delete control.dataset.voiceLock;
      control.disabled = false;
    }
  }
}

function voiceBeginRead() {
  voiceAudio?.pause();
  voiceAudio = null;
  voiceSnapshot = null;
  voiceLock(true);
  voiceEl('character-binding').textContent = t('settings_center.loading', '读取中…');
  voiceEl('provider-status').textContent = '—';
  voiceEl('preset-current').textContent = '';
  voiceEl('provider-status').className = 'badge';
  voiceEl('inherit').hidden = true;
  voiceEl('card-route').hidden = true;
  voiceEl('go-global').hidden = true;
  voiceEl('provider-api-key').value = '';
  for (const control of ['enabled', 'desktop-enabled', 'emotion-enabled']) voiceEl(control).checked = false;
  for (const control of ['api-url', 'gsv-node-url', 'prompt-text']) voiceEl(control).value = '';
  for (const control of ['ref-audio', 'gpt-model-path', 'sovits-model-path', 'provider-params', 'emotion-tiers'])
    voiceEl(control).replaceChildren();
  voiceEl('inherit-preview').textContent = '';
  voiceEl('playback').textContent = '';
  voiceEl('save-status').textContent = '';
}

function voiceRender(d, id) {
  if ((Object.hasOwn(d, "char_id") && (d.char_id || "") !== id) || d.voice_decision?.blocked_by === 'character_unavailable')
    throw Error(voiceText('角色已变化，请刷新', 'Character changed. Refresh.'));
  const decision = d.voice_decision || {effective_enabled: d.enabled, available: d.enabled && d.provider_status?.ready};
  voiceEl('enabled').checked = decision.configured_enabled ?? !!d.enabled;
  voiceEl('enabled-label').textContent = id ? voiceText('角色合成', 'Character synthesis') : voiceText('全局合成', 'Global synthesis');
  voiceEl('desktop-enabled').closest('label').hidden = !!id;
  voiceEl('character-binding').textContent = voiceSource(decision);
  const card = voiceEl('card-preset');
  const selected = d.character_binding?.card_tts_preset || '';
  const choices = new Set(d.voice_presets || []);
  if (selected) choices.add(selected);
  card.replaceChildren(new Option(t('settings_center.follow_global', '跟随全局'), ''));
  for (const name of choices) card.add(new Option(name, name));
  card.value = selected;
  voiceEl('card-route').hidden = !id || !!decision.role_route || !choices.size;
  const status = voiceEl('provider-status');
  status.textContent = voiceStatus(decision);
  status.className = 'badge ' + (decision.available ? 'badge-success' : 'badge-danger');
  const goGlobal = voiceEl('go-global');
  goGlobal.hidden = !id || decision.blocked_by !== 'global_off';
  goGlobal.textContent = voiceText('前往全局合成开关', 'Go to global synthesis');
  goGlobal.onclick = async () => {
    voiceEl('char-select').value = '';
    await loadTtsConfig();
    voiceEl('enabled').focus();
  };
  const reset = voiceEl('inherit');
  reset.hidden = !decision.role_route;
  reset.textContent = voiceText('恢复继承', 'Use inherited voice');
  reset.onclick = () => persistVoice(true);
  voiceEl('inherit-preview').textContent = decision.role_route
    ? voiceText('恢复后：', 'After reset: ') + voiceSource(d.inheritance) + ' · ' + voiceStatus(d.inheritance) : '';
  const p = d.playback || {};
  const labels = {chat: voiceText('聊天', 'Chat'), desktop_pet: voiceText('桌宠', 'Pet'),
    dream: voiceText('梦境', 'Dream'), video_call: voiceText('通话', 'Call'), mobile: voiceText('手机（服务端）', 'Mobile (server)')};
  const scenes = Object.keys(labels).filter(key => p[key]).map(key => labels[key]);
  const bar = d.desktop_enabled ? voiceText('桌面语音条开', 'Voice bar on') : voiceText('桌面语音条关', 'Voice bar off');
  voiceEl('playback').textContent = (id ? bar + ' · ' : '') + voiceText('自动播放偏好：', 'Auto-play preferences: ')
    + (scenes.join(' / ') || voiceText('全关', 'None'));
  voiceSnapshot = {id, decision, inheritance: d.inheritance, form: structuredClone(readVoiceForm(id))};
  voiceLock(false);
}

function voiceDiff(form, previous) {
  return Object.fromEntries(Object.entries(form).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(previous[k])));
}

function voicePatch(id) {
  const current = readVoiceForm(id), previous = voiceSnapshot.form;
  const patch = voiceDiff(current, previous);
  if (patch.provider_params) {
    const params = voiceDiff(current.provider_params, previous.provider_params);
    if (Object.keys(params).length) patch.provider_params = params;
    else delete patch.provider_params;
  }
  if (id) delete patch.desktop_enabled;
  delete patch.char_id;
  return patch;
}

function voiceVerified(data, patch, id) {
  if (data.char_id !== (id || null)) return false;
  if (patch.inherit) {
    const saved = data.voice_decision, expected = voiceSnapshot.inheritance;
    return saved && expected && !saved.role_route && saved.card_preset === expected.card_preset
      && saved.source === expected.source && saved.available === expected.available;
  }
  if (id && !data.voice_decision?.role_route) return false;
  const result = {...data, enabled: data.voice_decision?.configured_enabled ?? data.enabled};
  const {provider_params: params, ...root} = patch;
  if (Object.keys(voiceDiff(root, result)).length) return false;
  if (!params) return true;
  const {api_key, ...plain} = params;
  if (api_key && !data.provider_status?.api_key_configured) return false;
  return !Object.keys(voiceDiff(plain, data.provider_params || {})).length;
}

async function saveVoiceBinding() {
  const id = voiceScope();
  if (!id || voiceSaving || voiceSnapshot?.id !== id || voiceSnapshot.decision.role_route) return;
  if (Object.keys(voicePatch(id)).length) {
    toast(voiceText('请先保存或刷新音色修改', 'Save or refresh voice changes first'), 'err');
    return;
  }
  const preset = voiceEl('card-preset').value || null;
  voiceSaving = true;
  voiceLock(true);
  try {
    const path = `/character/${encodeURIComponent(id)}/asset-bindings`;
    await api('PATCH', path, {tts_preset: preset});
    const saved = await api('GET', path);
    if ((saved.tts_preset || null) !== preset) throw Error(voiceText('绑定回读不一致', 'Binding mismatch'));
    if (document.getElementById('binding-character').value === id) {
      const input = document.querySelector('[data-binding-asset="tts_preset"]');
      if (input && input.value === input.defaultValue) {
        input.value = input.defaultValue = preset || '';
        const current = document.querySelector('[data-binding-current="tts_preset"]');
        if (current) current.textContent = preset || '—';
        refreshVoiceCardPreview();
      }
    }
    if (voiceScope() === id) await loadTtsConfig();
    toast(voiceText('已保存绑定', 'Binding saved'), 'ok');
  } catch (error) { toast(error.message, 'err'); }
  finally {
    voiceSaving = false;
    voiceLock(!voiceSnapshot);
  }
}

async function persistVoice(inherit = false) {
  const id = voiceScope(), generation = _ttsLoadGeneration;
  if (voiceSaving || voiceSnapshot?.id !== id || (inherit && !id)) return;
  const current = () => generation === _ttsLoadGeneration && voiceScope() === id;
  const message = voiceEl('save-status');
  try {
    const patch = inherit ? {inherit: true} : voicePatch(id);
    if (!Object.keys(patch).length) {
      message.textContent = voiceText('没有改动', 'No changes');
      return true;
    }
    voiceSaving = true;
    voiceLock(true);
    message.textContent = voiceText('正在保存…', 'Saving…');
    await api('PUT', '/tts-config', id ? {char_id: id, ...patch} : patch);
    const verified = await api('GET', voiceEndpoint(id));
    if (!current()) return;
    if (!voiceVerified(verified, patch, id)) throw Error(voiceText('TTS 回读不一致，请刷新核对', 'TTS readback mismatch. Refresh to check.'));
    renderVoiceConfig(verified, id);
    message.textContent = t('status.tts.saved', 'TTS 配置已保存');
    toast(message.textContent, 'ok');
    refreshVoiceCardPreview();
    return true;
  } catch (error) {
    if (current()) {
      message.textContent = error.configSaved ? error.message
        : t('common.save_failed', '保存失败: {error}', {error: error.message});
      toast(message.textContent, 'err');
    }
  } finally {
    voiceSaving = false;
    voiceLock(!voiceSnapshot);
  }
}

let voiceCardRevision = 0, voiceCardTimer;
function refreshVoiceCardPreview() {
  const input = document.querySelector('[data-binding-asset="tts_preset"]');
  const result = document.getElementById('voice-card-preview');
  const id = document.getElementById('binding-character')?.value;
  if (!id || !input || !result) return;
  const revision = ++voiceCardRevision;
  clearTimeout(voiceCardTimer);
  result.textContent = t('settings_center.loading', '读取中…');
  voiceCardTimer = setTimeout(async () => {
    try {
      const data = await api('GET', voiceEndpoint(id) + '&preview_card=' + encodeURIComponent(input.value.trim()));
      if (revision !== voiceCardRevision || !result.isConnected) return;
      const override = data.voice_decision?.role_route;
      const next = data.inheritance;
      result.textContent = (override ? voiceText('独立方案优先。恢复继承后：', 'Override active. After reset: ')
        : voiceText('绑定预览：', 'Preview: ')) + voiceSource(next) + ' · ' + voiceStatus(next);
    } catch {
      if (revision === voiceCardRevision) result.textContent = voiceText('无法预览', 'Preview unavailable');
    }
  }, 200);
}
