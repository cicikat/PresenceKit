// A write owns just its field. A concurrent response may contain stale siblings.
const centerRoutes = {
  flag:['PUT','/settings/feature-flags'], tool:['PUT','/settings/tools'],
  loop:['POST','/settings/tool-loop'], screen_peek:['POST','/settings/screen-peek'],
  sticker:['PUT','/sticker-config'], browser:['PUT','/settings/agent-runtime-browser'],
  scheduler:['PUT','/scheduler/config'], autonomy:['PATCH','/admin/autonomy/config'], tts:['PUT','/tts-config'],
};
const centerPending = new WeakMap();
let centerEditor = {};
function lockSharedControls(root, locked) {
  const controls = root.querySelectorAll?.('[data-center-source]:not([data-center-source="flag"]),[data-autonomy-field],[data-action="saveCenterAutonomy"],[data-center-loop],[data-action="saveCenterLoop"]') || [];
  for (const control of controls) {
    if (locked && !control.disabled) {
      control.disabled = true;
      control.dataset.sharedLock = '1';
    } else if (!locked && control.dataset.sharedLock) {
      control.disabled = false;
      delete control.dataset.sharedLock;
    }
  }
  const shared = document.getElementById('center-tools-global');
  if (shared) shared.disabled = locked;
}
function bindCenterEditor(root, editor, data) {
  centerEditor = editor;
  editor.required = !!data?.context;
  const context = data?.context;
  const char = featureFlagContextChar;
  const matched = char
    ? context?.mode === 'character' && context.char_id === char && data.characters?.some(c => c.id === char)
    : context?.mode === 'global_default' && context.char_id === null;
  editor.workbench = editor.tag && matched ? {
    session: _loginSequence, request: featureFlagContextRequest,
    target: char ? {mode:'character', char_id:char} : {mode:'global'},
  } : null;
  lockSharedControls(root, !!featureFlagContextChar);
  const running = data?.context?.running_char_id;
  const name = data?.characters?.find(c => c.id === running)?.label || running || '—';
  const label = root.querySelector?.('[data-running-role]');
  if (label) label.textContent = t('editor.running','运行角色：{name}',{name});
  for (const button of document.querySelectorAll('[data-action="editCenterGlobal"]')) {
    button.hidden = !featureFlagContextChar;
  }
}
function editCenterGlobal() {
  const picker = document.getElementById('feature-flag-context');
  picker.value = '';
  return setFeatureFlagContext(picker);
}
let centerStateVersion = 0;
let centerStateTimer;
function queueCenterState() {
  const host = document.getElementById('center-effective-state');
  if (!host) return;
  const version = ++centerStateVersion;
  const char = featureFlagContextChar;
  if (host.dataset && host.dataset.editRole !== char) {
    refreshCenterProjection(host, null, true);
    host.dataset.editRole = char;
    host.textContent = t('settings_center.loading','读取中…');
  }
  clearTimeout(centerStateTimer);
  centerStateTimer = setTimeout(async () => {
    try {
      const data = await api('GET','/admin/control-center/effective-state'+(char?'?char_id='+encodeURIComponent(char):''));
      if (!host.isConnected || version !== centerStateVersion) return;
      if ((char && data.char_id && data.char_id!==char) || !Array.isArray(data.features)) throw new Error('missing state');
      const scroll = host.querySelector('.tbl-wrap')?.scrollLeft || 0;
      host.innerHTML = renderChainTable(data.features);
      refreshCenterProjection(host, data.features);
      if (host.dataset) host.dataset.renderedRole = data.char_id || '';
      bindPageActions(host);
      const table = host.querySelector('.tbl-wrap');
      if (table) table.scrollLeft = scroll;
    } catch {
      if (host.isConnected && version === centerStateVersion) {
        host.textContent=t('settings_center.could_not_load','读取失败');
        refreshCenterProjection(host, null);
      }
    }
  }, 100);
}
function centerBusy(control, busy) {
  if (busy) control.setAttribute?.('aria-busy','true');
  else control.removeAttribute?.('aria-busy');
}
function centerSaved(result) {
  const restart = centerRestartRequired(result?.restart_required) || result?.reload_status === 'restart_required';
  toast(restart ? t('settings_center.saved_some_settings_require_a_restart','已保存，部分设置需重启') : t('settings_center.saved','已保存'),'ok');
}
function centerSaveError(error, saved) {
  if (error.configSaved) return toast(error.message,'warn');
  toast(saved ? t('settings_center.saved_unverified','已保存，状态核对失败，请刷新')
    : t('settings_center.save_error','保存失败：{error}',{error:error.message}),saved?'warn':'err');
}
function centerRowValue(data, source, name) {
  if (source==='flag') return data?.flags?.[name]?.enabled;
  if (source==='tool') return data?.tools?.find(row=>row.name===name)?.execution_enabled;
  return data?.enabled ?? data?.config?.enabled ?? data?.tool_loop?.enabled ?? data?.screen_peek?.enabled;
}
function syncCenterFlag(input, item) {
  const row=input.closest('[data-feature-row]');
  const note=row.querySelector('.admin-source-hint');
  if (!input.dataset.centerChar) {
    if (note) note.textContent='';
    return;
  }
  const overridden=item.override_value!=null;
  if (item.experimental && !overridden) {
    row.remove();
    return;
  }
  note.textContent=centerCharacterNote(item);
  const undo=row.querySelector('[data-action="clearFlagOverride"]');
  if (undo && !overridden) {
    if (document.activeElement===undo) input.focus({preventScroll:true});
    undo.remove();
  } else if (!undo && overridden) {
    const button=document.createElement('button');
    button.type='button'; button.className='btn btn-ghost btn-sm';
    button.dataset.action='clearFlagOverride';
    button.dataset.actionArgs=JSON.stringify([input.dataset.centerName]);
    button.textContent=t('editor.inherit','恢复继承');
    note.after(button);
    bindPageActions(button);
  }
}
function clearFlagOverride(name, button) {
  const input=button.closest('[data-feature-row]').querySelector('[data-center-char]');
  if (input && input.dataset.centerName===name) return saveCenterSwitch(input,button);
}
async function saveCenterSwitch(input, undo=null) {
  if (centerPending.has(input)) {input.checked=centerPending.get(input);return;}
  const {centerSource:source,centerName:name,centerChar:char}=input.dataset;
  const value=input.checked;
  const previous=undo?value:!value;
  if (input.closest?.('#feature-center-list') && ((input.disabled && !undo) || (featureFlagContextChar && char!==featureFlagContextChar))) {
    input.checked=previous;
    return;
  }
  const [method,path]=centerRoutes[source];
  let body={enabled:value};
  if (source==='flag') {
    body={flags:undo?{}:{[name]:value}};
    if (char) body.char_id=char;
    if (undo) body.clear_overrides=[name];
  } else if (source==='tool') body={execution_enabled:{[name]:value}};
  centerPending.set(input,value);
  centerBusy(input,true);
  if (undo) centerBusy(undo,true);
  let saved=false;
  try {
    const result=await api(method,path,body,source==='flag' && !input.closest?.('#frozen-features-list') ? {editor:centerEditor} : source==='autonomy'?{editor:{...centerAutonomyTarget,required:true}}:{});
    saved=true;
    if (input.isConnected===false) return;
    const frozen=input.closest('#frozen-features-list');
    if (!frozen) queueCenterState();
    let data=result;
    if (typeof centerRowValue(data,source,name)!=='boolean')
      data=await api('GET',path+(char?'?char_id='+encodeURIComponent(char):''));
    if (input.isConnected===false) return;
    const actual=centerRowValue(data,source,name);
    if (typeof actual!=='boolean') throw new Error('missing enabled');
    input.checked=actual;
    updateCenterState(input,source==='flag'?data.flags[name]:data);
    if (source==='flag') syncCenterFlag(input,data.flags[name]);
    if (source==='tool') {
      const affected=[{name,execution_enabled:actual}];
      if (name==='read_xiaohongshu') {
        for (const child of data.tools) {
          if (!['continue_xiaohongshu_comments','read_xiaohongshu_images','read_xiaohongshu_author_posts'].includes(child.name)) continue;
          const control=document.querySelector('[data-center-source="tool"][data-center-name="'+child.name+'"]');
          if (control && !centerPending.has(control)) {control.checked=child.execution_enabled;updateCenterState(control,child);affected.push(child);}
        }
      }
      refreshToolExecutionStates(affected);
    }
    if ((!undo && actual!==value) || (undo && data.flags[name].override_value!=null))
      toast(t('settings_center.server_value','状态与提交值不同，已显示服务器返回值'),'warn');
    else centerSaved(result);
  } catch(error) {
    if (!saved && !error.configSaved && !error.editorConflict) input.checked=previous;
    if (input.isConnected!==false) {
      if(saved||error.configSaved||error.editorConflict) updateCenterState(input,null);
      centerSaveError(error,saved);
    }
  } finally {
    centerPending.delete(input);
    centerBusy(input,false);
    if (undo) centerBusy(undo,false);
  }
}
async function saveCenterAutonomy(button) {
  if (centerPending.has(button) || button.disabled || featureFlagContextChar) return;
  const inputs=[...button.closest('[data-autonomy-controls]').querySelectorAll('[data-autonomy-field]')];
  if (inputs.some(input=>!input.reportValidity())) return;
  const submitted=Object.fromEntries(inputs.filter(input=>input.value!==input.defaultValue).map(input=>[input.dataset.autonomyField,Number(input.value)]));
  if(!Object.keys(submitted).length) return;
  centerPending.set(button,true);
  centerBusy(button,true);
  let saved=false;
  try {
    const result=await api('PATCH','/admin/autonomy/config',submitted,{editor:{...centerAutonomyTarget,required:true}});
    saved=true;
    if (button.isConnected===false) return;
    queueCenterState();
    const keys=Object.keys(submitted);
    const complete=data=>keys.every(key=>Number.isFinite(data?.[key]));
    const data=complete(result)?result:await api('GET','/admin/autonomy/config');
    if (!complete(data)) throw new Error('missing limits');
    if (button.isConnected===false) return;
    for (const input of inputs) {
      const key=input.dataset.autonomyField;
      if(!(key in submitted)) continue;
      if (Number(input.value)===submitted[key]) input.value=String(data[key]);
      input.defaultValue=String(data[key]);
    }
    centerSaved(result);
  } catch(error) {
    if (button.isConnected!==false) centerSaveError(error,saved);
  } finally {
    centerPending.delete(button);
    centerBusy(button,false);
  }
}
const centerReasons = {
  'standalone-blocked':['单机模式','Standalone mode'], 'qq-disabled':['QQ 已关闭','QQ is off'],
  'remote-blocked':['远程部署受限','Remote deployment restricted'],
  'no-active-device':['设备未连接','Device offline'], 'enabled-not-configured':['待配置','Setup needed'],
  'stt-not-effective':['语音识别不可用','Speech recognition unavailable'],
  'missing-dependency':['缺少音频组件','Audio dependency missing'],
  'music-control-off':['共同听歌控制已关闭','Music control is off'],
  'consolidation-disabled':['记忆整理已关闭','Consolidation is off'],
  'rumination-disabled':['反刍已关闭','Rumination is off'], 'self-wakeup-disabled':['自唤醒已关闭','Self-wake is off'],
  'swm-disabled':['会话工作记忆已关闭','Working memory is off'],
  'mobile-channel-disabled':['手机通道已关闭','Mobile channel is off'],
  'enabled-but-no-scope':['无可用范围','No eligible scope'], 'enabled-not-run':['等待首次运行','Awaiting first run'],
  'enabled-and-running':['运行中','Running'], 'expression-only':['仅保留表达余韵','Expression only'],
  'strict-scopes':['按权限分级','Strict scopes'],
  runtime_not_started:['服务未启动','Service stopped'], invalid_configuration:['配置无效','Invalid setup'],
  ready:['已就绪','Ready'], connected:['已连接','Connected'], connecting:['连接中','Connecting'], paused:['已暂停','Paused'],
  character_card_override:['角色卡已关闭','Off in character card'],
  owner_only_runtime_gate:['仅限所有者','Owner only'], scheduler_disabled:['调度已关闭','Scheduler is off'],
  autonomy_disabled:['自主活动已关闭','Autonomy is off'], tts_provider_unavailable:['语音服务不可用','Voice provider unavailable'],
};
function centerReason(reason) {
  if(centerReasons[reason]) return centerText(...centerReasons[reason]);
  return t('p12.'+reason,typeof chainReason==='function'?chainReason(reason):reason);
}
function centerTiming(item,source) {
  if(item.restart_required) return centerText('重启后应用','Applies after restart');
  if(source==='loop') return centerText('下轮对话应用','Next turn');
  if(source==='tool') return centerText('下次调用应用','Next call');
  if(source==='autonomy'||source==='scheduler') return centerText('下次调度应用','Next scheduler tick');
  return centerText('保存后应用','On save');
}
function centerStateText(checked,item,source) {
  if(source==='tool') return checked?centerText('允许执行','Allowed'):centerText('禁止执行','Blocked');
  if(item.restart_required) return checked?centerText('重启后开启','On after restart'):centerText('重启后关闭','Off after restart');
  const state=item.effective_state;
  if(state&&state!=='disabled'&&state!=='enabled') return centerReason(state);
  if(state==='disabled') return t('common.disabled','已关闭');
  if(item.blocking_reason) return centerReason(item.blocking_reason);
  if(state==='enabled') return t('common.enabled','已开启');
  return checked?centerText('已配置开启','Configured on'):centerText('已配置关闭','Configured off');
}
function centerTone(checked,item) {
  if(!item||item.restart_required||item.blocking_reason&&checked) return 'warn';
  if(!checked) return 'off';
  return item.effective_state&&!['enabled','ready','connected'].includes(item.effective_state)?'warn':'on';
}
function updateCenterState(input,item) {
  const status=input.closest?.('[data-feature-row]')?.querySelector('[data-center-state]');
  if(!status) return;
  const {centerSource:source}=input.dataset;
  status.textContent=item?centerStateText(input.checked,item,source):centerText('状态待核对','Unverified');
  status.dataset.tone=centerTone(input.checked,item);
}
function refreshCenterProjection(host,features,loading=false) {
  const root=host.closest?.('#feature-center-list');
  if(!root) return;
  const ids={loop:'tool_loop',scheduler:'scheduler',autonomy:'autonomy',tts:'tts',mcp_servers:'mcp',self_management:'self_capability'};
  for(const [name,id] of Object.entries(ids)) {
    const input=root.querySelector(`[data-center-source="${name}"],[data-center-name="${name}"][data-center-source="flag"]`);
    if(!input) continue;
    const status=input.closest('[data-feature-row]').querySelector('[data-center-state]');
    const state=features?.find(row=>row.id===id);
    if(!state) {
      status.textContent=loading?t('common.loading','加载中…'):centerText('运行状态未知','Runtime unknown');
      status.dataset.tone=loading?'off':'warn';
      continue;
    }
    const effective=state.effective_value===true;
    const blocked=['blocked','unavailable','error'].includes(state.runtime_status);
    const override=state.override_source==='character_card';
    const steps=input.closest('[data-feature-row]').querySelector('[data-center-loop="max_steps"]')?.defaultValue;
    let text=effective?t('common.enabled','已开启'):t('common.disabled','已关闭');
    if(effective&&steps) text=centerText(`下轮最多 ${steps} 步`,`Up to ${steps} steps next turn`);
    if(override) text=centerText('角色卡 · ','Character card · ')+text;
    if(blocked) text=state.blocking_reason?centerReason(state.blocking_reason):centerText('暂不可用','Unavailable');
    status.textContent=text;
    status.dataset.tone=blocked||(!effective&&input.checked)?'warn':effective?'on':'off';
  }
}
function centerLoopRow(data) {
  const number=(key,label,min,max)=>`<label class="field"><span>${escapeHtml(label)}</span>
    <input type="number" min="${min}" max="${max}" required data-center-loop="${key}" value="${Number(data[key])}"></label>`;
  const fields=`<div class="center-fields">
    ${number('max_steps',centerText('每轮步数','Steps per turn'),1,8)}
    ${number('total_timeout_s',t('settings_center.total_timeout_seconds','总超时（秒）'),5,720)}
    <button type="button" class="btn btn-primary" data-action="saveCenterLoop">${centerText('下轮应用','Apply next turn')}</button>
  </div>`;
  return centerSwitch(centerText('工具循环','Tool loop'),data.enabled,'loop','enabled',false,'','','',data,fields);
}
async function saveCenterLoop(button) {
  if(centerPending.has(button)||button.disabled||featureFlagContextChar) return;
  const inputs=[...button.closest('.center-fields').querySelectorAll('[data-center-loop]')];
  if(inputs.some(input=>!input.reportValidity())) return;
  const changed=inputs.filter(input=>input.value!==input.defaultValue);
  if(!changed.length) return;
  const submitted=Object.fromEntries(changed.map(input=>[input.dataset.centerLoop,input.valueAsNumber]));
  centerPending.set(button,true);
  centerBusy(button,true);
  let saved=false;
  try {
    const result=await api('POST','/settings/tool-loop',submitted);
    saved=true;
    if(!button.isConnected) return;
    for(const input of changed) {
      const key=input.dataset.centerLoop;
      const value=result.tool_loop?.[key];
      if(!Number.isFinite(value)) throw new Error('missing limits');
      if(input.valueAsNumber===submitted[key]) input.value=String(value);
      input.defaultValue=String(value);
    }
    queueCenterState();
    centerSaved(result);
  } catch(error) {
    if(button.isConnected) centerSaveError(error,saved);
  } finally {
    centerPending.delete(button);
    centerBusy(button,false);
  }
}
// Tool descriptions remain searchable without rendering them beside every switch.
const centerToolKeywords = new Map();
function centerToolGroups(tools=[]) {
  centerToolKeywords.clear();
  const groups=new Map();
  for(const tool of tools) {
    if(tool.frozen) continue;
    centerToolKeywords.set(tool.name, t('tools.description.' + tool.name, tool.description || ''));
    const category=tool.category||'other';
    if(!groups.has(category)) groups.set(category,[]);
    groups.get(category).push(tool);
  }
  return [...groups].map(([category,items])=>{
    const title=t('tools.category.'+category,category);
    const rows=items.map(tool=>centerSwitch(tool.label || tool.name,tool.execution_enabled,'tool',tool.name)).join('');
    return `<details data-tool-category="${escapeHtml(category)}" ${groups.size===1?'open':''}>
      <summary>${escapeHtml(title)} <span>${items.length}</span></summary>${rows}</details>`;
  }).join('')||t('tools.empty','没有已注册工具');
}
function filterCenterFeatures(value) {
  const root=document.getElementById('feature-center-list');
  const query=value.trim().toLowerCase().replace(/[？?\s]/g,'');
  let count=0;
  for(const group of root.querySelectorAll('.center-group')) {
    const title=group.querySelector('h3').textContent;
    const rows=group.querySelectorAll('[data-feature-row]');
    let found=0;
    for(const row of rows) {
      const category=row.closest('details[data-tool-category]');
      const {centerName, centerSource} = row.querySelector('[data-center-name]').dataset;
      const keywords = centerSource === 'tool' ? centerToolKeywords.get(centerName) : '';
      const labels=[title,category?.dataset.toolCategory,category?.querySelector('summary').textContent,row.textContent,centerName,keywords];
      row.hidden=!!query&&!labels.join(' ').toLowerCase().replace(/\s/g,'').includes(query);
      if(!row.hidden) found++;
    }
    group.hidden=!!query&&!found;
    count+=found;
  }
  for(const category of root.querySelectorAll('details[data-tool-category]')) {
    category.hidden=!category.querySelector('[data-feature-row]:not([hidden])');
    if(query) {
      if(!('priorOpen' in category.dataset)) category.dataset.priorOpen=String(category.open);
      category.open=!category.hidden;
    } else if('priorOpen' in category.dataset) {
      category.open=category.dataset.priorOpen==='true';
      delete category.dataset.priorOpen;
    }
  }
  const heading=root.querySelector('[data-center-global]');
  if(!heading) return;
  heading.hidden=!root.querySelector('[data-center-global] ~ .center-group:not([hidden])');
  root.querySelector('[data-center-empty]').hidden=!query||!!count;
  root.querySelector('[data-center-overview]').hidden=!!query;
}
