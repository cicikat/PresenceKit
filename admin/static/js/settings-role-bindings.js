async function loadServiceCenter() {
  loadLifeRecords();
  loadFinance();
  const root=document.getElementById('service-center-list'); root.textContent=t('settings_center.loading',"读取中…");
  const specs=[
    [t('settings_center.text_model',"文本模型"),'/settings/prompt-assets','model-routing',d=>{const current=d.characters?.find(c=>c.id===d.active?.active_character);return [current?.chat_configured,current?.resolved_chat_model];}],
    [t('settings_center.embedding_search',"向量检索"),'/settings/setup-status','embedding-config',d=>[d.embedding?.configured,d.embedding?.model]],
    [t('settings_center.owner_profile',"所有者资料"),'/settings/setup-status','setup',d=>[d.owner?.configured,'']],
    [t('settings_center.image_recognition',"图片识别"),'/vision-params','model-routing',d=>[typeof d.model==='string'&&typeof d.base_url==='string'?Boolean(d.model&&d.base_url):undefined,d.model]],
    [t('settings_center.text_recognition_ocr',"文字识别（OCR）"),'/image-recognition','model-routing',d=>[d.ocr?.configured??d.configured, '生活记录账单固定使用 OCR；饮食与购物车使用视觉']],
    [t('nav.page.tts-config',"语音合成与声音（TTS、STT）"),'/tts-config','tts-config',d=>[d.provider_status?.ready,d.provider]],
    [t('settings_center.external_tool_services',"外部工具服务"),'/settings/mcp','mcp',d=>[Array.isArray(d.servers)?d.servers.length>0:undefined,Array.isArray(d.servers)?t('settings_center.server_count','{count} 个服务；连接状态见详情',{count:d.servers.length}):t('settings_center.service_status_not_returned',"服务状态未返回")]],
    [t('settings_center.mail',"邮件"),'/settings/mail','mail-config',d=>[d.configured,'']],
    [t('settings_center.diary_source',"日记数据源"),'/settings/diary','diary-config',d=>[d.configured,'']],
    [t('settings_center.proxy',"代理"),'/proxy','network-config',d=>[typeof d.enabled==='boolean'?(!d.enabled||Boolean(d.http||d.https)):undefined,d.enabled?t('settings_center.enabled',"已启用"):t('settings_center.disabled_direct_connection_available',"未启用（可直接连接）")]],
  ];
  const results=await Promise.allSettled(specs.map(s=>api('GET',s[1])));
  root.innerHTML=specs.map(([label,path,page,view],i)=>{const result=results[i]; const [ready,detail]=result.status==='fulfilled'?view(result.value):[undefined,t('settings_center.could_not_load',"读取失败")]; return `<section class="card"><h3>${label}</h3><p>${result.status==='rejected'?t('settings_center.could_not_load',"读取失败"):ready===true?t('settings_center.configured_connection_not_tested',"已配置 · 未执行连通性测试"):ready===false?t('settings_center.not_configured_or_incomplete',"未配置或配置不完整"):t('settings_center.unknown_configuration_status_not_returned',"未知：接口未返回配置状态")}${detail?' · '+escapeHtml(detail):''}</p>${centerLink(page,t('settings_center.view_configuration',"查看配置"))}</section>`;}).join('')+`<section class="card">${centerLink('role-bindings',t('settings_center.character_model_and_asset_bindings',"角色模型与资源绑定"))}${centerLink('auth-tokens',t('settings_center.message_channels_and_credentials',"消息通道与访问凭据"))}</section>`;
  bindPageActions(root);
}

async function loadFinance() {
  const host = document.getElementById('finance-status');
  if (!host) return;
  try {
    const data = await api('GET', '/settings/finance');
    document.getElementById('finance-enabled').checked = data.enabled;
    document.getElementById('finance-readable').checked = data.character_readable;
    host.textContent = t('finance.status', '{state} · 待确认 {candidate} · 已确认 {confirmed} · 已保存操作 {operations}', {
      state: data.effective ? t('finance.enabled', '同步已开启') : t('finance.disabled', '同步已关闭'),
      candidate: Number(data.counts?.candidate || 0), confirmed: Number(data.counts?.confirmed || 0),
      operations: Number(data.operation_count || 0),
    });
  } catch (error) { host.textContent = t('finance.load_error', '记账状态读取失败：{error}', {error:error.message}); }
}
async function saveFinance() {
  try {
    await api('PUT', '/settings/finance', {enabled:document.getElementById('finance-enabled').checked, character_readable:document.getElementById('finance-readable').checked});
    await loadFinance();
  } catch (error) { document.getElementById('finance-status').textContent = t('settings_center.save_error', '保存失败：{error}', {error:error.message}); }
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
    host.innerHTML = `<p>${data.enabled ? '同步已开启' : '同步已关闭'} · 手填内容与图片描述分开保存</p>` +
      `<p>${data.character_readable ? '角色可读取生活记录' : '角色读取已关闭'}。上传识别完成后，未读资料会随下一次对话或主动机会提供；已读不代表已经回复。</p>` +
      `<p class="admin-description">${data.continuity && !data.continuity.unavailable ? `当前角色待评估资料 ${Number(data.continuity.pending_count || 0)} 条（单轮最多 3 条）；近期主动工具结果 ${Number(data.continuity.tool_results?.length || 0)} 条，保留 24 小时。` : '资料接续状态暂不可用。'}</p>` +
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
  await _loadTtsCharacters();
  select.value = document.getElementById('binding-character').value;
  await loadTtsConfig();
}
async function loadRoleBindings() {
  const select=document.getElementById('binding-character');
  try {const data=await api('GET','/characters'); roleBindingCharacters=data.characters||[]; select.innerHTML=`<option value="">${t('role_bindings.global_voice','全局默认声音')}</option>`+roleBindingCharacters.filter(c=>!c.hidden).map(c=>`<option value="${escapeHtml(c.id)}" ${c.id===data.active_id?'selected':''}>${escapeHtml(c.label||c.id)}</option>`).join(''); await loadRoleBindingDetail();}
  catch(error){centerError(document.getElementById('role-binding-fields'),error);}
}
async function loadRoleBindingDetail() {
  const voiceLoad = loadRoleBindingVoice();
  const id=document.getElementById('binding-character').value, generation=++roleBindingGeneration;
  const root=document.getElementById('role-binding-fields');root.textContent=t('settings_center.loading',"读取中…"); if(!id){root.textContent=t('settings_center.select_a_character',"请选择角色");return;}
  try {
    const [routing,profiles,assets]=await Promise.all([api('GET',`/character/${encodeURIComponent(id)}/model-routing`),api('GET','/model-presets/routing-profiles'),api('GET',`/character/${encodeURIComponent(id)}/asset-bindings`)]);
    if(generation!==roleBindingGeneration)return;
    const writable=/\.json$/i.test(roleBindingCharacters.find(c=>c.id===id)?.filename||'');
    root.innerHTML=`<section class="card"><div class="cardhead"><h3>${t('settings_center.character_model_binding',"角色模型绑定")}</h3></div><div class="cardbody"><p>${escapeHtml(t('settings_center.routing_summary','当前方案：{profile} · 模型连接：{preset} · 当前模型：{model}',{profile:routing.effective_profile||'—',preset:routing.resolved_chat_preset||'—',model:routing.resolved_chat_model||t('settings_center.not_configured',"未配置")}))}</p><p>${routing.model_routing?t('settings_center.character_binding',"使用角色绑定"):t('settings_center.follow_global',"跟随全局")} · ${routing.chat_configured?t('common.configured',"已配置"):t('settings_center.incomplete_configuration',"配置不完整")}</p><label class="field">${t('settings_center.model_profile',"模型方案")}<select id="binding-profile"><option value="">${t('settings_center.follow_global',"跟随全局")}</option>${(profiles.profiles||[]).map(p=>`<option value="${escapeHtml(p.name)}" ${p.name===routing.model_routing?'selected':''}>${escapeHtml(p.name)}</option>`).join('')}</select></label><div class="admin-action-group"><button class="btn btn-primary" data-action="saveRoleBinding">${t('settings_center.save_binding',"保存绑定")}</button><button class="btn btn-ghost" data-action="resetRoleBinding">${t('settings_center.reset_to_global',"重置为跟随全局")}</button></div><p id="binding-save-status" role="status"></p></div></section><section class="card"><div class="cardhead"><h3>${t('settings_center.voice_and_appearance_bindings',"声音与形象绑定")}</h3></div><div class="cardbody">${[['tts_preset',t('settings_center.voice_preset',"语音预设")],['sticker_pack',t('settings_center.sticker_pack',"表情包池")],['live2d_model',t('settings_center.live2d_model',"Live2D 形象")],['model_3d',t('settings_center.3d_model',"3D 形象")]].map(([key,label])=>`<label class="field">${label}<input type="text" data-binding-asset="${key}" value="${escapeHtml(assets[key]||'')}" placeholder="${t('settings_center.leave_empty_to_use_defaults','留空跟随默认配置')}"></label>`).join('')}<button class="btn btn-primary" data-action="saveRoleAssets">${t('settings_center.save_asset_bindings',"保存资源绑定")}</button></div></section>`;
    if(!writable){root.querySelectorAll('input,select,button').forEach(el=>el.disabled=true);root.insertAdjacentHTML('afterbegin',`<p role=\"status\">${t('settings_center.plain_text_character_cards_do_not_support_persistent_bindings_use_a_json_card_in_creation_first',"纯文本角色卡不支持持久绑定，请先在创作中使用 JSON 角色卡。")}</p>`);}
    bindPageActions(root);
    await voiceLoad;
  }catch(error){if(generation===roleBindingGeneration)centerError(root,error);}
}
async function persistRoleBinding(reset) {
  const select=document.getElementById('binding-character'),id=select.value; select.disabled=true;
  const root=document.getElementById('role-binding-fields'); const buttons=root.querySelectorAll('button');buttons.forEach(b=>b.disabled=true);
  try {await api('PATCH',`/character/${encodeURIComponent(id)}/model-routing`,{model_routing:reset?null:document.getElementById('binding-profile').value||null}); if(document.getElementById('binding-character').value===id)await loadRoleBindingDetail();toast(reset?t('settings_center.reset_future_calls_follow_the_global_profile',"已重置，后续跟随全局模型方案"):t('settings_center.character_model_binding_saved',"已保存角色模型绑定"),'ok');}
  catch(error){toast(t('settings_center.save_error','保存失败：{error}',{error:error.message}),'err');buttons.forEach(b=>b.disabled=false);}
  finally{select.disabled=false;}
}
function saveRoleBinding(){return persistRoleBinding(false);}
function resetRoleBinding(){return persistRoleBinding(true);}

async function saveRoleAssets(){
  const select=document.getElementById('binding-character'), id=select.value, generation=roleBindingGeneration;
  const root=document.getElementById('role-binding-fields'), body={};
  root.querySelectorAll('[data-binding-asset]').forEach(input=>body[input.dataset.bindingAsset]=input.value.trim()||null);
  const controls=[...root.querySelectorAll('button,input,select')]; controls.forEach(el=>el.disabled=true); select.disabled=true;
  try{await api('PATCH',`/character/${encodeURIComponent(id)}/asset-bindings`,body);if(generation===roleBindingGeneration&&select.value===id){toast(t('settings_center.asset_bindings_saved',"资源绑定已保存"),'ok');await loadRoleBindingDetail();}}
  catch(error){toast(t('settings_center.save_error','保存失败：{error}',{error:error.message}),'err');}
  finally{select.disabled=false;if(generation===roleBindingGeneration)controls.forEach(el=>el.disabled=false);}
}
