// Settings pages reuse the existing scoped APIs; no second configuration store.
function creationAssetRow(item, key, enabledIds) {
  const checked = (enabledIds || []).includes(item.id) ? 'checked' : '';
  const subtitle = item.label && item.label !== item.id
    ? t('settings_center.asset_id_hint','提交 id：{id}',{id:item.id})
    : t('settings_center.asset_no_title_hint','无标题，回退文件名');
  return `<label class="admin-setting-row"><span><strong>${escapeHtml(item.label||item.id)}</strong><small>${escapeHtml(subtitle)}</small></span><input type="checkbox" data-creation-asset="${key}" value="${escapeHtml(item.id)}" ${checked}></label>`;
}
async function loadCreationAssets() {
  const root=document.getElementById('creation-assets'); root.textContent=t('settings_center.loading',"读取中…");
  try {
    const data=await api('GET','/settings/prompt-assets');
    const loreRows=(data.lorebooks||[]).map(item=>creationAssetRow(item,'enabled_lorebooks',data.active.enabled_lorebooks)).join('')
      || `<p class="admin-description">${escapeHtml(t('settings_center.no_lorebooks',"暂无现实世界书"))}</p>`;
    const jailbreakRows=(data.jailbreaks||[]).map(item=>creationAssetRow(item,'enabled_jailbreaks',data.active.enabled_jailbreaks)).join('')
      || `<p class="admin-description">${escapeHtml(t('settings_center.no_jailbreaks',"暂无现实提示词"))}</p>`;
    root.innerHTML=`<div class="admin-settings-list">
      <label class="admin-setting-row"><span><strong>${escapeHtml(t('settings_center.current_character',"当前角色"))}</strong><small>${escapeHtml(t('settings_center.current_character_hint',"决定现实对话使用哪张角色卡。"))}</small></span><select id="creation-character">${data.characters.map(c=>`<option value="${escapeHtml(c.id)}" ${c.id===data.active.active_character?'selected':''}>${escapeHtml(c.label||c.id)}</option>`).join('')}</select></label>
    </div>
    <h3>${escapeHtml(t('settings_center.enabled_reality_lorebooks',"启用的现实世界书"))}</h3>
    <p class="admin-description">${escapeHtml(t('settings_center.enabled_reality_lorebooks_hint',"显示标题或关键词；保存仍提交 id。"))}</p>
    <div class="admin-settings-list">${loreRows}</div>
    <h3>${escapeHtml(t('settings_center.enabled_reality_prompts',"启用的现实提示词"))}</h3>
    <p class="admin-description">${escapeHtml(t('settings_center.enabled_reality_prompts_hint',"破限文件优先显示条目标题。"))}</p>
    <div class="admin-settings-list">${jailbreakRows}</div>
    <div class="admin-action-group"><button class="btn btn-primary" data-action="saveCreationAssets">${t('settings_center.save_enabled_assets',"保存启用组合")}</button></div>
    <h3>${escapeHtml(t('settings_center.character_avatar',"角色头像"))}</h3>
    <p class="admin-description">${escapeHtml(t('settings_center.character_avatar_png_jpeg_webp_up_to_5_mb',"角色头像（PNG / JPEG / WebP，最大 5 MB）"))}</p>
    <div class="admin-settings-list">
      <label class="admin-setting-row"><span><strong>${escapeHtml(t('settings_center.character_avatar_file',"头像文件"))}</strong><small>${escapeHtml(t('settings_center.character_avatar_file_hint',"上传覆盖当前所选角色的运行时头像。"))}</small></span><input type="file" id="creation-avatar" accept="image/png,image/jpeg,image/webp"></label>
    </div>
    <div class="admin-action-group"><button class="btn btn-ghost" data-action="uploadCreationAvatar">${t('settings_center.upload_selected_character_avatar',"上传所选角色头像")}</button><button class="btn btn-ghost" data-action="clearCreationAvatar">${t('settings_center.restore_selected_character_default_avatar',"恢复所选角色默认头像")}</button></div>
    <p id="creation-result" role="status"></p>`;
    bindPageActions(root);
    document.getElementById('creation-character').addEventListener('change', event => {
      const char = event.target.value;
      const selection = data.active.by_character?.[char] || (char === data.active.active_character ? data.active : {});
      root.querySelectorAll('[data-creation-asset]').forEach(input => input.checked = (selection[input.dataset.creationAsset] || []).includes(input.value));
    });
  } catch(error){centerError(root,error);}
}
async function withCreationSave(write) {
  const save=async()=>{await write();ActiveCharacter.refresh(true);};
  const statusEl = document.getElementById('creation-result');
  if (typeof withFormSave === 'function') {
    try { await withFormSave('creation-assets', save, {statusEl, savedText: t('settings_center.saved', '已保存')}); }
    catch (error) { statusEl.textContent = t('settings_center.save_error', '保存失败：{error}', {error: error.message}); }
    return;
  }
  const root=document.getElementById('creation-assets'), controls=[...root.querySelectorAll('button,input,select')];
  controls.forEach(el=>el.disabled=true);
  try{await save();statusEl.textContent=t('settings_center.saved',"已保存");}
  catch(error){statusEl.textContent=t('settings_center.save_error','保存失败：{error}',{error:error.message});}
  finally{controls.forEach(el=>el.disabled=false);}
}
function frozenSwitch(label, checked, source, name, disabled=false, note='', charId='', extra='') {
  const [edit,observe]=centerDestination(source,name);
  return `<div class="admin-toolbar" data-feature-row><label class="checkbox-row"><input type="checkbox" class="switch" ${checked?'checked':''} ${disabled?'disabled':''} data-center-source="${source}" data-center-name="${escapeHtml(name)}" ${charId?`data-center-char="${escapeHtml(charId)}"`:''} data-change-action="saveCenterSwitch"><span>${escapeHtml(label)}</span></label><span class="admin-source-hint">${escapeHtml(note)}</span>${extra}${centerLink(edit,t('settings_center.detailed_settings',"细分设置"))}${centerLink(observe,t('settings_center.view_records',"查看记录"))}</div>`;
}
async function loadFrozenFeatures() {
  const root=document.getElementById('frozen-features-list');
  await Promise.allSettled([loadStateAuthoritySettings(),loadEventContextObserverSettings(),loadOutputSegmentEnforce(),loadBrowserRuntimePage()]);
  const results=await Promise.allSettled([api('GET','/settings/feature-flags'),api('GET','/settings/tools')]);
  let html='';
  if(results[0].status==='fulfilled') {
    html+=Object.entries(results[0].value.flags||{}).filter(([,item])=>item.frozen||item.experimental).map(([name,item])=>frozenSwitch(centerFeatureNames()[name]||t('flag.' + name, item.label),item.enabled,'flag',name,item.frozen,item.frozen?'当前冻结':centerFlagNote(item,name))).join('');
  } else html+='<p>功能状态读取失败，请刷新重试。</p>';
  if(results[1].status==='fulfilled') {
    html+=(results[1].value.tools||[]).filter(tool=>tool.frozen).map(tool=>frozenSwitch(t(`tools.description.${tool.name}`,tool.description||tool.name),tool.execution_enabled,'tool',tool.name,true,'当前冻结')).join('');
  } else html+='<p>工具状态读取失败，请刷新重试。</p>';
  root.innerHTML=html||'<p>暂无冻结或实验功能。</p>'; bindPageActions(root);
}
let characterDataRequest=0;
async function loadCharacterData() {
  const request=++characterDataRequest;
  const char=document.getElementById('character-data-char').value;
  const result=document.getElementById('character-data-result');
  const input=document.getElementById('character-data-traits');
  input.disabled=true; result.textContent='读取中…';
  try {
    const data=await api('GET',`/character-data/${encodeURIComponent(char)}`);
    if(request!==characterDataRequest)return;
    document.getElementById('character-data-inventory').innerHTML=`<p>${(data.entries||[]).map(item=>`${escapeHtml(item.id)}：${item.present?'已保存':'暂无数据'}`).join(' · ')}</p><p>用户档案：${(data.user_artifacts||[]).map(escapeHtml).join('、')}</p>`;
    input.value=JSON.stringify(data.traits??[],null,2);
    document.getElementById('character-data-inventory').insertAdjacentHTML('beforeend', `<p>提示词资产：${escapeHtml(JSON.stringify(data.prompt_bindings||{}))}</p>`);
    document.getElementById('character-data-inventory').insertAdjacentHTML('beforeend', `<p>角色数据库记录：${(data.row_stores||[]).map(item=>`${escapeHtml(item.id)}：${item.unavailable?'暂不可读取':item.count}`).join(' · ')}</p>`);
    input.disabled=false;
    result.textContent=data.traits_error?`Trait 读取失败：${data.traits_error}`:'';
  } catch(error) {if(request===characterDataRequest)result.textContent=`读取失败：${error.message}`;}
}
async function saveCharacterDataTraits(button) {
  const char=document.getElementById('character-data-char').value;
  const result=document.getElementById('character-data-result');
  const input=document.getElementById('character-data-traits');
  if(input.disabled)return;
  button.disabled=true;
  try {
    await api('PUT',`/character-data/${encodeURIComponent(char)}/traits`,{traits:JSON.parse(input.value)});
    if(document.getElementById('character-data-char').value===char)result.textContent='已保存';
  } catch(error) {result.textContent=`保存失败：${error.message}`;}
  finally {button.disabled=false;}
}
function saveCreationAssets() {
  const body={active_character:document.getElementById('creation-character').value};
  for(const key of ['enabled_lorebooks','enabled_jailbreaks'])body[key]=[...document.querySelectorAll(`[data-creation-asset="${key}"]:checked`)].map(el=>el.value);
  return withCreationSave(()=>api('PATCH','/settings/prompt-assets',body));
}
function uploadCreationAvatar() {
  const id=document.getElementById('creation-character').value, file=document.getElementById('creation-avatar').files[0];
  return withCreationSave(async()=>{
    if(!file||file.size>5*1024*1024||!['image/png','image/jpeg','image/webp'].includes(file.type))throw new Error(t('settings_center.choose_a_png_jpeg_or_webp_image_up_to_5_mb',"请选择不超过 5 MB 的 PNG、JPEG 或 WebP 图片"));
    const body=new FormData();body.append('file',file);
    const headers=authHeaders();delete headers['Content-Type'];
    const result=await fetch(BASE+`/settings/characters/${encodeURIComponent(id)}/avatar`,{method:'POST',headers,body});
    if(!result.ok)throw new Error(`HTTP ${result.status}`);
  });
}
function clearCreationAvatar(){const id=document.getElementById('creation-character').value;return withCreationSave(()=>api('DELETE',`/settings/characters/${encodeURIComponent(id)}/avatar`));}
function centerLink(page, label) {
  return `<button class="btn btn-ghost btn-sm" data-action="goto" data-action-args='${escapeHtml(JSON.stringify([page]))}'>${escapeHtml(label)}</button>`;
}
function centerError(root, error) {
  root.textContent = t('settings_center.load_error','读取失败：{error}',{error:error.message});
}
function centerFeatureNames() { return {
  affective_engine:t('flag.affective_engine','事件驱动的混合情绪与认知重评'),
  wechat:t('wechat.title', '个人微信'),
  qq:t('settings_center.qq_channel',"QQ 通道"), qq_group:t('flag.qq_group',"QQ 群聊回复"), qq_other_users:t('flag.qq_other_users',"QQ 其他用户私聊回复"),
  mail:t('settings_center.mail_channel',"邮件通道"), visual_perception:t('settings_center.screen_perception',"视觉感知"), spend:t('settings_center.spending_intentions',"支出意向"),
  action_trace:t('settings_center.action_trace',"行为记录"), self_management:centerText('自主管理','Self management'), mcp_servers:t('settings_center.external_tool_services',"外部工具服务"), fs_access:t('settings_center.read_only_file_access',"文件只读访问"),
  fs_backend_read:t('flag.fs_backend_read',"后端代码/配置/日志只读"), fs_external_read:t('flag.fs_external_read',"本机外部普通文件只读"),
  workspace_access:t('settings_center.workspace_files',"工作区文件"), anti_collapse:t('settings_center.output_stability',"输出稳定性"), coplay:t('settings_center.coplay',"陪玩"),
  web_autosearch:t('settings_center.autonomous_web_search',"自主联网搜索"), performance_mapping:t('settings_center.performance_annotations',"表演标注"), private_exchange:t('settings_center.private_character_exchanges',"角色私下往来"),
  event_edge_proposer:t('settings_center.memory_event_relations',"记忆事件关联"),
  screen_observation:t('settings_center.on_demand_screenshot',"按需截图"), ime_ingest:t('settings_center.ime_ingest',"IME 草稿接收"), ime_awareness:t('settings_center.ime_awareness',"IME 活动理解"),
  speech_analysis:t('flag.speech_analysis',"语音声学分析"), music_analysis:t('flag.music_analysis',"音乐声音分析"),
  music_control:t('flag.music_control',"共同听歌控制"), music_autonomy:t('flag.music_autonomy',"听歌主动性"),
  memory_consolidation:t('flag.memory_consolidation',"夜间记忆整理（记忆档案整合）"),
  memory_incremental_digest:t('flag.memory_incremental_digest',"增量对话摘要"),
  memory_rumination:t('flag.memory_rumination',"夜间反刍记忆联想"),
  memory_rumination_self_wake:t('flag.memory_rumination_self_wake',"反刍温和自唤醒"),
  agent_tasks:t('flag.agent_tasks',"后台 Agent 编码/检查任务"),
  pseudo_stream:t('flag.pseudo_stream',"伪流式打字机回放"),
  episodic_two_hop:t('flag.episodic_two_hop',"情景记忆二跳关联召回"),
  session_working_memory_anchor:t('flag.session_working_memory_anchor',"历史话题摘录"),
  embodiment_heart:t('flag.embodiment_heart',"回复爱意探针与设备画爱心"),
  character_doc_retain_raw:t('flag.character_doc_retain_raw',"角色文档库保留原始上传文件"),
  dream_impression_recall:t('flag.dream_impression_recall',"出梦后印象话题召回"),
  qzone:t('flag.qzone',"QQ 空间说说与互动"),
  minecraft:t('flag.minecraft',"Minecraft 共玩"),
  hds_local:t('flag.hds_local',"HDS 本地实时心率接收"),
  life_records:t('flag.life_records',"生活记录同步"),
  image_gen:t('flag.image_gen',"角色生图（generate_image）"),
  vision:t('flag.vision',"图片识别（Vision）"),
  stt_presets:t('flag.stt_presets',"云端语音识别（STT）"),
  mobile_realtime:t('flag.mobile_realtime',"手机前台实时 WS 连接"),
  desktop_channel:t('flag.desktop_channel',"电脑前端通道"),
  mobile_channel:t('flag.mobile_channel',"手机前端通道"),
  logging_console_quiet:t('flag.logging_console_quiet',"控制台精简日志模式"),
  notify:t('flag.notify',"启动上线 QQ 通知"),
  thinking:t('flag.thinking',"内部思考链（原生思考/前置独白）"),
}; }
const CENTER_GROUPED_FLAGS = {
  perception:['visual_perception','screen_observation'],
  output:['coplay','pseudo_stream','thinking'],
  external:['mcp_servers','fs_external_read'],
};
const CENTER_DESTINATIONS = {
  tool:['feature-center','observe-vector'], loop:['character-behavior','observe-vector'],
  scheduler:['autonomy-settings','status'], autonomy:['autonomy-settings','status'], tts:['model-routing','observe-vector'],
  screen_peek:['character-behavior','observe-vector'], meta:['character-behavior','status'],
  sticker:['character-behavior','observe-prompt'], browser:['frozen-features','observe-vector'],
};
const CENTER_FLAG_DESTINATIONS = {
  affective_engine:['feature-center','observe-dream'],
  wechat:['client-settings','status'],
  qq:['client-settings','status'], qq_group:['client-settings','status'], qq_other_users:['client-settings','status'],
  qzone:['client-settings','status'], mobile_realtime:['client-settings','status'],
  desktop_channel:['client-settings','status'], mobile_channel:['client-settings','status'],
  life_records:['client-settings','observe-vector'],
  mail:['character-behavior','observe-vector'], visual_perception:['character-behavior','observe-vector'],
  screen_observation:['character-behavior','observe-vector'],
  mcp_servers:['mcp','observe-vector'], self_management:['autonomy-settings','status'],
  fs_access:['feature-center','observe-vector'], fs_backend_read:['feature-center','observe-vector'], fs_external_read:['feature-center','observe-vector'],
  workspace_access:['feature-center','observe-vector'], coplay:['character-behavior','observe-vector'], action_trace:['feature-center','observe-vector'],
  anti_collapse:['character-behavior','observe-prompt'], performance_mapping:['character-behavior','observe-prompt'],
  speech_analysis:['model-routing','observe-dream'], music_analysis:['character-behavior','observe-dream'],
  music_control:['character-behavior','observe-dream'], music_autonomy:['autonomy-settings','status'],
  memory_consolidation:['data-management','observe-vector'], memory_incremental_digest:['data-management','observe-vector'],
  memory_rumination:['data-management','observe-vector'], memory_rumination_self_wake:['data-management','status'],
  agent_tasks:['sandbox-tasks','observe-vector'], pseudo_stream:['character-behavior','observe-prompt'],
  episodic_two_hop:['observe-vector','observe-vector'], session_working_memory_anchor:['observe-prompt','observe-prompt'],
  embodiment_heart:['character-behavior','observe-runtime'], character_doc_retain_raw:['data-management','observe-vector'],
  dream_impression_recall:['dream-settings','observe-dream'], minecraft:['character-behavior','observe-runtime'],
  hds_local:['character-behavior','observe-runtime'], image_gen:['model-routing','observe-vector'],
  vision:['model-routing','observe-vector'], stt_presets:['model-routing','observe-vector'],
  logging_console_quiet:['other','logs'], notify:['client-settings','status'], thinking:['model-routing','observe-prompt'],
};
function centerDestination(source,name) {
  return (source==='flag'?CENTER_FLAG_DESTINATIONS[name]:CENTER_DESTINATIONS[source]) || ['other','observe-runtime'];
}
function centerRestartRequired(value) { return value === true || (Array.isArray(value) && value.length > 0); }
function centerText(zh,en) { return typeof designText==='function'?designText(zh,en):zh; }
function centerSwitch(label, checked, source, name, disabled=false, note='', charId='', extra='', item={}, fields='') {
  const [edit,observe]=centerDestination(source,name);
  const links=(edit==='feature-center'||edit===observe?'':centerLink(edit,t('settings_center.detailed_settings','细分设置')))
    +centerLink(source==='autonomy'?'observe-autonomy':observe,t('settings_center.view_records','查看记录'));
  const bind=charId?`data-center-char="${escapeHtml(charId)}"`:'';
  const hint=source==='flag'&&charId?note:'';
  const details=source==='flag'&&charId?centerFlagNote(item,name):note;
  const code=name==='enabled'?source:name;
  return `<div class="center-row" data-feature-row>
    <label class="checkbox-row"><input type="checkbox" role="switch" ${checked?'checked':''} ${disabled?'disabled':''} data-center-source="${source}" data-center-name="${escapeHtml(name)}" ${bind} data-change-action="saveCenterSwitch"><span>${escapeHtml(label)}</span></label>
    <div class="center-status"><span data-center-state data-tone="${centerTone(checked,item)}" role="status">${escapeHtml(centerStateText(checked,item,source))}</span>
      <span class="admin-source-hint">${escapeHtml(hint)}</span>${extra}</div>
    <details class="center-more" ${source==='autonomy'?'open':''}><summary aria-label="${escapeHtml(label+' · '+centerText('详细设置','Details'))}"></summary>
      <div class="center-body">${fields}<div class="center-info"><code>${escapeHtml(code)}</code>
      <span data-center-timing>${escapeHtml(centerTiming(item,source))}</span>
      ${details?`<span>${escapeHtml(details)}</span>`:''}</div><div class="center-actions">${links}</div></div>
    </details>
  </div>`;
}
let featureFlagContextChar='';
let featureFlagContextRequest=0;
function centerContextHint(char) {
  return char?centerText('全局设置只读','Global settings are read-only'):'';
}
async function setFeatureFlagContext(select) {
  const char=select.value;
  const request=++featureFlagContextRequest;
  const editor={};
  const root=select.closest('#feature-center-list');
  const rows=[...root.querySelectorAll('[data-center-source="flag"]')].map(el=>el.closest('[data-feature-row]'));
  lockSharedControls(root, true);
  ++centerStateVersion;
  rows.forEach(row=>row.inert=true);
  try {
    const data=await api('GET','/settings/feature-flags'+(char?'?char_id='+encodeURIComponent(char):''),undefined,{editor});
    if (request!==featureFlagContextRequest || !select.isConnected) return;
    const names=rows.map(row=>row.querySelector('input').dataset.centerName);
    if (names.some(name=>!data.flags?.[name])) throw new Error(t('settings_center.could_not_load','读取失败'));
    const template=document.createElement('template');
    const visible=names.filter(name=>!data.flags[name].experimental);
    template.innerHTML=visible.map(name=>centerFlagRow(name,data.flags[name],char)).join('')+centerLegacyExperiments(data.flags,char);
    const replacements=[...template.content.children];
    rows.forEach((row,index)=>{
      if (index<visible.length) {
        replacements[index].querySelector('.center-more').open=row.querySelector('.center-more').open;
        row.replaceWith(replacements[index]);
        bindPageActions(replacements[index]);
      } else row.remove();
    });
    for (const row of replacements.slice(visible.length)) {
      root.querySelector('[data-legacy-flags]').append(row);
      bindPageActions(row);
    }
    featureFlagContextChar=char;
    bindCenterEditor(root,editor,data);
    queueCenterState();
    select.closest('.admin-toolbar').querySelector('.admin-source-hint').textContent=centerContextHint(char);
    const filter=root.closest('#page-feature-center').querySelector('input[type="search"]');
    filterCenterFeatures(filter?.value||'');
  } catch(error) {
    if (request!==featureFlagContextRequest || !select.isConnected) return;
    select.value=featureFlagContextChar;
    lockSharedControls(root,!!featureFlagContextChar);
    queueCenterState();
    rows.forEach(row=>row.inert=false);
    toast(error.message,'err');
  }
}
function centerLegacyExperiments(flags, char) {
  if (!char) return '';
  return Object.entries(flags).filter(([,item])=>item.experimental && item.scope==='character' && !item.consumer_wired && item.override_value!=null)
    .map(([name,item])=>centerFlagRow(name,item,char)).join('');
}
function centerCharacterNote(item) {
  if (item.consumer_wired===true) return item.override_value==null?centerText('继承全局','Inherited'):centerText('角色覆盖','Overridden');
  if (item.override_value==null) return t('editor.flag_global','仅支持全局设置');
  return item.override_value?t('editor.flag_old_on','仅支持全局设置 · 旧覆盖为开，未生效'):t('editor.flag_old_off','仅支持全局设置 · 旧覆盖为关，未生效');
}
function centerFlagRow(name, item, char=featureFlagContextChar) {
  const label=centerFeatureNames()[name]||t('flag.' + name, item.label);
  if(!char||item.scope!=='character') return centerSwitch(label,item.enabled,'flag',name,!!char,centerFlagNote(item,name),'','',item);
  const overridden=item.override_value!==null&&item.override_value!==undefined;
  const note=centerCharacterNote(item);
  const extra=overridden?`<button class="btn btn-ghost btn-sm" data-action="clearFlagOverride" data-action-args='${escapeHtml(JSON.stringify([name]))}'>${escapeHtml(t('editor.inherit','恢复继承'))}</button>`:'';
  return centerSwitch(label,item.enabled,'flag',name,item.consumer_wired!==true,note,char,extra,item);
}
let centerAutonomyTarget={};
function centerAutonomyControls(config) {
  const daily = Number(config.daily_evaluation_budget ?? 96);
  const interval = Number(config.min_interval_seconds ?? 900);
  const fields=`<div class="center-fields" data-autonomy-controls>
    <label class="field"><span>${escapeHtml(t('autonomy.daily_limit','每日评估上限'))}</span><input type="number" min="1" max="100" required value="${daily}" data-autonomy-field="daily_evaluation_budget"></label>
    <label class="field"><span>${escapeHtml(t('autonomy.min_interval','最小评估间隔（秒）'))}</span><input type="number" min="0" max="86400" required value="${interval}" data-autonomy-field="min_interval_seconds"></label>
    <button type="button" class="btn btn-primary" data-action="saveCenterAutonomy">${escapeHtml(t('settings_center.save','保存'))}</button>
  </div>`;
  return centerSwitch(t('settings_center.autonomous_activity','自主活动'),config.enabled,'autonomy','enabled',false,'','','',config,fields);
}
function centerFlagNote(item, name) {
  if(item.restart_required) return '';
  if(name==='self_management') return t('flag.self_management_hint','关闭后恢复全局工具和自主活动设置。').split(/[。.]/)[0];
  if(name==='unified_owner_auth') return centerText('开启后，手机、桌面与面板的所有者凭证共享管理权限。','Owner credentials for mobile, desktop and the panel share admin access when enabled.');
  return item.external_prerequisite?centerText('需要 ','Requires ')+item.external_prerequisite:'';
}
function centerFlagSwitch(flags, name, fallbackLabel) {
  if (flags.status!=='fulfilled') return t('settings_center.could_not_load',"读取失败");
  const item=(flags.value.flags||{})[name];
  if (!item) return t('settings_center.could_not_load',"读取失败");
  return centerFlagRow(name, item);
}
function centerSettledSwitch(result, label, source, enabled, note) {
  if (result.status!=='fulfilled') return label+t('settings_center.could_not_load',"：读取失败");
  return centerSwitch(label,enabled,source,'enabled',false,note||'','','',result.value);
}
async function loadFeatureCenter() {
  const root=document.getElementById('feature-center-list'); root.textContent=t('settings_center.loading',"读取中…");
  const editor={}, autonomyEditor={};
  const ctxChar=featureFlagContextChar;
  const request=++featureFlagContextRequest;
  const flagsPath='/settings/feature-flags'+(ctxChar?`?char_id=${encodeURIComponent(ctxChar)}`:'');
  const results=await Promise.allSettled([
    api('GET',flagsPath,undefined,{editor}),api('GET','/settings/tools'),api('GET','/settings/tool-loop'),
    api('GET','/scheduler/config'),api('GET','/admin/autonomy/config',undefined,{editor:autonomyEditor}),
    api('GET','/tts-config'),api('GET','/settings/screen-peek'),api('GET','/sticker-config'),
  ]);
  if(request!==featureFlagContextRequest) return;
  const section=(title,body)=>`<section class="card center-group"><h3>${title}</h3>${body}</section>`;
  const [flags,tools,loop,scheduler,autonomy,tts,peek,sticker]=results;
  if(tools.status==='fulfilled') refreshToolExecutionStates(tools.value.tools);
  const grouped=new Set(Object.values(CENTER_GROUPED_FLAGS).flat());
  const entries=Object.entries(flags.value?.flags||{}).filter(([name,item])=>!grouped.has(name)&&!item.frozen&&!item.experimental);
  const byScope=personal=>entries.filter(([,item])=>!!item.consumer_wired===personal).map(([name,item])=>centerFlagRow(name,item)).join('');
  const characters=flags.value?.characters||[];
  let html=`<div class="admin-toolbar center-context">
    <label><span>${centerText('编辑对象','Editing')}</span><select id="feature-flag-context" data-change-action="setFeatureFlagContext">
    <option value="" ${!ctxChar?'selected':''}>${centerText('全局默认','Global defaults')}</option>
    ${characters.map(c=>`<option value="${escapeHtml(c.id)}" ${c.id===ctxChar?'selected':''}>${escapeHtml(c.label||c.id)}</option>`).join('')}</select></label>
    <span class="admin-source-hint">${centerContextHint(ctxChar)}</span><span data-running-role></span>
    <button type="button" class="btn btn-ghost" data-action="editCenterGlobal" hidden>${escapeHtml(t('editor.global','编辑全局默认'))}</button></div>
    <p data-center-empty hidden>${centerText('没有匹配的功能或工具','No matching features or tools')}</p>`;
  const personal=byScope(true);
  if(personal) html+=section(centerText('可按角色设置','Per-character settings'),personal);
  html+=`<h2 data-center-global>${centerText('所有角色共用','Shared by all characters')}</h2>`;
  const live=[[t('settings_center.scheduler','调度器'),scheduler,'scheduler'],[t('settings_center.autonomous_activity','自主活动'),autonomy,'autonomy'],[t('settings_center.speech_synthesis','语音合成'),tts,'tts']];
  html+=section(t('settings_center.proactive_behavior_and_voice','主动行为与语音'),live.map(([label,result,source])=>source==='autonomy'&&result.status==='fulfilled'?centerAutonomyControls(result.value):centerSettledSwitch(result,label,source,result.value?.enabled)).join(''));
  html+=section(t('settings_center.multi_step_tool_calls','多步工具调用'),loop.status==='fulfilled'?centerLoopRow(loop.value):t('settings_center.could_not_load','读取失败'));
  html+=section(t('settings_center.perception_and_computer_actions',"感知与电脑操作"), [
    centerFlagSwitch(flags,'visual_perception',t('settings_center.screen_perception',"视觉感知")),
    centerFlagSwitch(flags,'screen_observation',t('settings_center.on_demand_screenshot',"按需截图")),
    centerSettledSwitch(peek,t('settings_center.screen_content',"屏幕内容查看"),'screen_peek',peek.status==='fulfilled'&&peek.value.enabled),
  ].join(''));
  html+=section(t('settings_center.output_and_interaction',"输出与互动"), [
    centerSettledSwitch(sticker,t('settings_center.sticker_output',"表情包输出"),'sticker',sticker.status==='fulfilled'&&sticker.value.enabled),
    centerFlagSwitch(flags,'coplay',t('settings_center.coplay',"陪玩")),
    centerFlagSwitch(flags,'pseudo_stream',t('flag.pseudo_stream',"伪流式打字机回放")),
    centerFlagSwitch(flags,'thinking',t('flag.thinking',"内部思考链（原生思考/前置独白）")),
  ].join(''));
  html+=section(t('settings_center.external_capabilities',"外部能力"), [
    centerFlagSwitch(flags,'mcp_servers',t('settings_center.external_tool_services',"外部工具服务")),
    centerFlagSwitch(flags,'fs_external_read',t('flag.fs_external_read',"本机外部普通文件只读")),
  ].join(''));
  const remainingFlags=flags.status==='fulfilled'?byScope(false):t('settings_center.could_not_load_refresh_to_retry','读取失败，请刷新重试');
  html+=section(t('settings_center.feature_switches','功能总开关'),remainingFlags+'<div data-legacy-flags>'+centerLegacyExperiments(flags.value?.flags||{},ctxChar)+'</div>');
  html+=section(t('settings_center.built_in_tool_permissions','内置工具执行开关'),tools.status==='fulfilled'?centerToolGroups(tools.value.tools):t('settings_center.could_not_load','读取失败'));
  html+=`<details class="pk-detail-support" data-center-overview><summary>${t('settings_center.effective_state','当前生效状态')}</summary><div id="center-effective-state">${t('settings_center.loading','读取中…')}</div></details>`;
  root.innerHTML=html; bindPageActions(root);
  centerAutonomyTarget=autonomyEditor;
  bindCenterEditor(root,editor,flags.value);
  const filter=root.closest?.('#page-feature-center')?.querySelector('input[type="search"]');
  if(filter) {
    filter.placeholder=centerText('搜索功能、工具名或类别','Search features, tools or categories');
    if(filter.value) filterCenterFeatures(filter.value);
  }
  queueCenterState();
  return tools.status==='fulfilled'?tools.value:null;
}
let imeObservationCursor = null;
let imeObservationDevice = '';
let imeObservationRequest = 0;
async function loadImeObservation(more = false) {
  const host = document.getElementById('ime-observation');
  if (!host) return;
  const device = document.getElementById('ime-device-filter').value.trim();
  const append = more === true && device === imeObservationDevice && imeObservationCursor !== null;
  const request = ++imeObservationRequest;
  const query = new URLSearchParams({device_id: device, limit: '50'});
  if (append) query.set('before', imeObservationCursor);
  document.getElementById('ime-more').hidden = true;
  if (!append) host.textContent = '正在读取接收状态…';
  try {
    const data = await api('GET', '/observability/ime-drafts?' + query);
    if (request !== imeObservationRequest) return;
    const rows = data.entries || [];
    const content = rows.map(row => `<article><p>${row.app_package === 'com.chacha.jadeime.sync_test' ? '测试上传' : '输入草稿'} · ${escapeHtml(row.device_id)} · ${escapeHtml(row.app_package)} · ${escapeHtml(row.source)} · 修订 ${escapeHtml(String(row.revision))} · ${escapeHtml(new Date(row.updated_at).toLocaleString())}</p><details><summary>查看草稿正文（敏感内容）</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${escapeHtml(row.content)}</pre><p>编辑事件（记录不等于已发送；requested 表示删除请求）</p><pre style="white-space:pre-wrap">${escapeHtml(JSON.stringify(row.edit_events || [], null, 2))}</pre></details></article>`).join('');
    const awareness = data.awareness || {};
    const awarenessHtml = `<section><h3>IME 活动理解与主动关心</h3><p>${awareness.effective ? '判定已生效' : '尚未生效：' + escapeHtml(awareness.blocking_reason || '未启用')} · 不按忙碌自动避让</p><p>模型路由：${escapeHtml(awareness.route?.effective_preset || '未配置')} · ${escapeHtml(awareness.route?.source || '')}</p><p>判定后仍由角色决定是否开口，queued 只表示进入主动候选。最终发送结果见主动性观测，source 为 ime。</p>${(data.analyses || []).map(r => `<details><summary>${escapeHtml(r.status)} · ${escapeHtml(r.result?.activity || 'unknown')} · 修订 ${escapeHtml(String(r.revision))}</summary><pre style="white-space:pre-wrap">${escapeHtml(JSON.stringify(r, null, 2))}</pre></details>`).join('')}</section>`;
    const summary = data.summary;
    const counts = summary ? `<p>IME 输入草稿 ${escapeHtml(String(summary.draft_count))} 条 · 测试上传 ${escapeHtml(String(summary.test_count))} 条${summary.latest_draft_updated_at ? ' · 最新草稿更新时间：' + escapeHtml(new Date(summary.latest_draft_updated_at).toLocaleString()) : ''}</p>` : '';
    if (append) host.insertAdjacentHTML('beforeend', content);
    else host.innerHTML = `<p>${data.effective ? '接收已开启' : '接收已关闭'} · 保留 ${escapeHtml(String(data.retention_hours))} 小时</p>` + awarenessHtml + counts + (content || '<p>三小时内暂无接收记录。请检查输入法草稿记录和自动回传两个开关；保存配置会关闭自动回传，需要重新开启。测试成功不代表自动上传已开启；空列表也可能是草稿已过期。</p>');
    imeObservationCursor = data.next_before;
    imeObservationDevice = device;
    document.getElementById('ime-more').hidden = data.next_before == null;
  } catch (error) {
    if (request !== imeObservationRequest) return;
    if (!append) host.textContent = '接收状态读取失败：' + (error.message || String(error));
    else { const message = document.createElement('p'); message.textContent = '更早记录读取失败，请刷新重试。'; host.append(message); }
  }
}


let centerRecordsGeneration=0;
async function openCenterRecords(source) {
  await goto('call-records');
  document.getElementById('record-source').value=source;
  return loadUnifiedRecords();
}
function centerRecordRows(data) {
  if (data.capabilities && typeof data.capabilities === 'object') {
    return Object.entries(data.capabilities).map(([name, state]) => ({
      ...(state || {}),
      _capability_name: name,
      _redaction_version: state?.redaction?.version || data.redaction?.version || '',
    }));
  }
  if (data.attempts && data.logical && data.fallback && !data.entries) {
    const rows = [{
      ok: Number(data.logical.failed || 0) === 0,
      caller: 'llm_failover',
      purpose: 'window',
      ts: data.until_ts,
      error_category: `attempts ${data.attempts.failed || 0}/${data.attempts.total || 0}; logical ${data.logical.failed || 0}/${data.logical.total || 0}; fallback ${data.fallback.succeeded || 0}/${data.fallback.issued || 0}`,
    }];
    for (const item of (data.skip_top || [])) {
      rows.push({
        ok: false,
        caller: 'llm_failover',
        purpose: item.reason,
        error_category: String(item.count),
      });
    }
    if (data.last_switch) {
      rows.push({
        ok: Boolean(data.last_switch.ok),
        caller: 'llm_failover',
        purpose: data.last_switch.purpose || 'switch',
        ts: data.last_switch.ts,
        error_category: data.last_switch.reason || '',
      });
    }
    return rows;
  }
  return data.entries || data.tasks?.entries || (Array.isArray(data.tasks)?data.tasks:undefined) || data.sessions || data.records || [];
}
function centerRecordStatus(row) {
  const status=typeof row.ok==='boolean'?(row.ok?'succeeded':'failed'):
    typeof row.effective==='boolean'?(row.effective?'enabled':row.configured===false?'disabled':'unavailable'):
    row.status||row.state||'unknown';
  return t('settings_center.record_status_'+status,status);
}
function centerRecordTime(row) {
  const value=row.ts??row.updated_at??row.created_at??row.started_at;
  if(!value)return '—';
  const date=new Date(typeof value==='number'?value*1000:value);
  return Number.isNaN(date.valueOf())?'—':date.toLocaleString();
}
async function loadUnifiedRecords(){
  const generation=++centerRecordsGeneration;
  const root=document.getElementById('unified-records'),path=document.getElementById('record-source').value;
  root.textContent=t('settings_center.loading',"读取中…");
  try{
    const data=await api('GET',path);if(generation!==centerRecordsGeneration)return;
    const query=(document.getElementById('record-filter')?.value||'').trim().toLowerCase();
    const rows=centerRecordRows(data).filter(row=>!query||JSON.stringify(row).toLowerCase().includes(query));
    const capability=data.capability||(typeof data.enabled==='boolean'?data:null);
    const summary=capability?`<p>${escapeHtml(centerRecordStatus(capability))} · ${t('settings_center.workspace_roots','授权目录数')}：${escapeHtml(String(capability.root_count??'—'))}</p>`:'';
    const capabilityRows=Boolean(data.capabilities);
    root.innerHTML=summary+`<p>${capabilityRows?t('settings_center.capabilities_count','显示 {count} 项能力',{count:rows.length}):t('settings_center.records_count','显示 {count} 条记录',{count:rows.length})}${data.truncated||data.tasks?.truncated?' · '+t('settings_center.records_truncated','仅显示最近记录'):''}</p>`+
      (rows.length?rows.map(row=>capabilityRows?centerCapabilityCard(row):`<section class="card"><h3>${escapeHtml(centerRecordStatus(row))} · ${escapeHtml(row.caller||row.capability||row.kind||'—')}</h3><p>${escapeHtml(centerRecordTime(row))} · ${escapeHtml(row.provider||row.scope?.char_id||'—')} · ${escapeHtml(row.model||row.purpose||row.source||'—')}</p><p>${escapeHtml(row.error_category||row.error_code||row.blocking_reason||'')}${row.duration_ms!==undefined?' · '+escapeHtml(String(row.duration_ms))+' ms':''}</p><details><summary>${t('settings_center.record_details',"详细记录")}</summary><pre>${escapeHtml(JSON.stringify(row,null,2))}</pre></details></section>`).join(''):t('settings_center.no_records',"暂无记录"))+
      `<details><summary>${t('settings_center.ledger_status',"台账状态")}</summary><pre>${escapeHtml(JSON.stringify(data,null,2))}</pre></details>`;
  }catch(error){if(generation===centerRecordsGeneration)centerError(root,error);}
}
function centerCapabilityCard(row){
  const key=`settings_center.capability_${row._capability_name}`;
  const label=t(key,String(row._capability_name||'').replaceAll('_',' '));
  const configured=row.configured??row.enabled??'—';
  const effective=row.effective??row.enabled??'—';
  const reason=row.blocking_reason||'—';
  const revisions=row.workspace_grants?.map(item=>`${item.workspace_id}@${item.revision}`).join(', ')||row.grant_revision||'—';
  const quota=row.quota||row.limits||{};
  return `<section class="card"><h3>${escapeHtml(label)} · ${escapeHtml(centerRecordStatus(row))}</h3>`+
    `<p>${t('settings_center.capability_configured','配置值')}：${escapeHtml(String(configured))} · ${t('settings_center.capability_effective','生效值')}：${escapeHtml(String(effective))}</p>`+
    `<p>${t('settings_center.capability_blocking_reason','阻断原因')}：${escapeHtml(String(reason))}</p>`+
    `<p>${t('settings_center.capability_grant_revisions','授权版本')}：${escapeHtml(String(revisions))} · ${t('settings_center.capability_redaction_version','脱敏版本')}：${escapeHtml(String(row._redaction_version||'—'))}</p>`+
    `<p>${t('settings_center.capability_quota','配额/限制')}：${escapeHtml(JSON.stringify(quota))}</p>`+
    `<details><summary>${t('settings_center.record_details','详细记录')}</summary><pre>${escapeHtml(JSON.stringify(row,null,2))}</pre></details></section>`;
}
