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
  const controls = root.querySelectorAll?.('[data-center-source]:not([data-center-source="flag"]),[data-autonomy-field],[data-action="saveCenterAutonomy"]') || [];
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
      if (host.dataset) host.dataset.renderedRole = data.char_id || '';
      bindPageActions(host);
      const table = host.querySelector('.tbl-wrap');
      if (table) table.scrollLeft = scroll;
    } catch {
      if (host.isConnected && version === centerStateVersion)
        host.textContent = t('settings_center.status_unavailable_this_does_not_mean_the_feature_is_disabled','状态读取失败；不代表功能关闭');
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
    if (note) note.textContent=centerFlagNote(item,input.dataset.centerName);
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
    if (source==='flag') syncCenterFlag(input,data.flags[name]);
    if (source==='tool') {
      const affected=[{name,execution_enabled:actual}];
      if (name==='read_xiaohongshu') {
        for (const child of data.tools) {
          if (!['continue_xiaohongshu_comments','read_xiaohongshu_images','read_xiaohongshu_author_posts'].includes(child.name)) continue;
          const control=document.querySelector('[data-center-source="tool"][data-center-name="'+child.name+'"]');
          if (control && !centerPending.has(control)) {control.checked=child.execution_enabled;affected.push(child);}
        }
      }
      refreshToolExecutionStates(affected);
    }
    if ((!undo && actual!==value) || (undo && data.flags[name].override_value!=null))
      toast(t('settings_center.server_value','状态与提交值不同，已显示服务器返回值'),'warn');
    else centerSaved(result);
  } catch(error) {
    if (!saved && !error.configSaved && !error.editorConflict) input.checked=previous;
    if (input.isConnected!==false) centerSaveError(error,saved);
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
