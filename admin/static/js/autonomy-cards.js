// Each edit belongs to one instance, owner and character; only field deltas survive a reload.
const autonomyFields = {
  control: {
    enabled: 'enabled', talk_enabled: 'talk', character_intents_enabled: 'intents',
    daily_evaluation_budget: 'daily', min_interval_seconds: 'min-interval',
    max_steps: 'max-steps', max_tools: 'max-tools', max_write_tools: 'max-write-tools',
    total_timeout_seconds: 'total-timeout', tool_timeout_seconds: 'tool-timeout',
    circuit_failure_threshold:'circuit-failures', circuit_cooldown_seconds:'circuit-wait',
  },
  interval: {enabled:'interval-enabled', seconds:'interval'},
  overflow: {enabled:'overflow-enabled', threshold:'overflow-threshold'},
  phone: {enabled:'phone-enabled', light:'phone-light', motion:'phone-motion', usage:'phone-usage'},
  schedule: {
    enabled:'schedule-enabled', time:'schedule-time', timezone:'schedule-timezone',
    weekdays:'schedule-weekdays', window:['window-start','window-end'], restart_miss_policy:'miss-policy',
  },
};
const autonomyPending = new Set();
let autonomyScope = null, autonomyRequest = 0, autonomyStateRequest = 0;

function autonomySection(card) { return card==='phone' ? 'phone_ambient' : card; }
function autonomyElement(name) { return document.getElementById('autonomy-'+name); }
function autonomyCard(card) { return document.querySelector('[data-autonomy-card="'+card+'"]'); }
function autonomyDraftKey(scope,card) { return 'p12:'+scope.tag+':'+card; }

function autonomyReadDraft(scope,card) {
  try { return JSON.parse(sessionStorage.getItem(autonomyDraftKey(scope,card))) || {}; }
  catch { return {}; }
}

function autonomySnapshot(card,config) {
  const data=card==='control'?config:config[autonomySection(card)];
  const values={};
  for(const [key,field] of Object.entries(autonomyFields[card])) {
    if(Array.isArray(field)) {
      field.forEach((name,i)=>{ values[name]=data[key]?.[i]??''; });
    } else {
      const value=data[key];
      values[field]=typeof value==='boolean'?value:Array.isArray(value)?value.join(','):String(value??'');
    }
  }
  return values;
}

function autonomyEdits(card,scope=autonomyScope) {
  const diff={};
  if(!scope) return diff;
  for(const [field,original] of Object.entries(scope.base[card])) {
    const input=autonomyElement(field);
    const value=input.type==='checkbox'?input.checked:input.value;
    if(original!==value) diff[field]=value;
  }
  return diff;
}

function autonomyRemember(card) {
  if(!autonomyScope) return;
  const changes=autonomyEdits(card);
  const dirty=Object.keys(changes).length>0;
  autonomyCard(card).querySelector('.autonomy-dirty').hidden=!dirty;
  try {
    const key=autonomyDraftKey(autonomyScope,card);
    if(dirty) sessionStorage.setItem(key,JSON.stringify(changes));
    else sessionStorage.removeItem(key);
  } catch { /* session storage can be unavailable in private mode */ }
  if(card==='control') _autonomyCheckLimits();
}

function autonomyChanged(event) {
  const card=event.target.closest?.('#page-autonomy-settings [data-autonomy-card]');
  if(card) autonomyRemember(card.dataset.autonomyCard);
}
document.addEventListener('input',autonomyChanged);
document.addEventListener('change',autonomyChanged);

function autonomyDelta(card,edits) {
  const changes={};
  for(const [key,field] of Object.entries(autonomyFields[card])) {
    if(Array.isArray(field)) {
      if(!field.some(name=>name in edits)) continue;
      const pair=field.map(name=>autonomyElement(name).value);
      if(Boolean(pair[0])!==Boolean(pair[1])) {
        const missing=autonomyElement(field[pair[0]?1:0]);
        missing.closest('details').open=true;
        missing.focus();
        throw new Error(t('autonomy.window_pair','请补全起止时间，或同时清空两项'));
      }
      changes[key]=pair[0]?pair:[];
      continue;
    }
    if(!(field in edits)) continue;
    const input=autonomyElement(field);
    if(input.type==='number' && (!input.value || !input.checkValidity())) {
      const details=input.closest('details');
      if(details) details.open=true;
      input.focus();
      throw new Error(t('p12.invalid','请检查数值'));
    }
    const value=edits[field];
    if(key==='weekdays') changes[key]=value.split(',').map(x=>x.trim()).filter(Boolean).map(Number);
    else if(key==='timezone') changes[key]=value.trim()||'local';
    else changes[key]=input.type==='number'?Number(value):value;
  }
  return card==='control'?changes:{[autonomySection(card)]:changes};
}

function autonomyReceipt(saved,patch) {
  return Object.entries(patch).every(([key,value])=>
    value && typeof value==='object' && !Array.isArray(value)
      ? autonomyReceipt(saved?.[key],value)
      : JSON.stringify(saved?.[key])===JSON.stringify(value));
}

async function saveAutonomyCard(card) {
  const scope=autonomyScope;
  if(!scope || !Object.hasOwn(autonomyFields,card)) return;
  const key=autonomyDraftKey(scope,card);
  if(autonomyPending.has(key)) return;
  if(card==='control' && !_autonomyCheckLimits()) {
    toast(t('autonomy.limits_error','写类工具次数不能超过每次最多工具次数'),'err'); return;
  }
  const edits=autonomyEdits(card);
  if(!Object.keys(edits).length) return;
  const button=autonomyCard(card).querySelector('[data-action=saveAutonomyCard]');
  autonomyPending.add(key);
  button.setAttribute('aria-busy','true');
  try {
    const patch=autonomyDelta(card,edits);
    const saved=await api('PATCH','/admin/autonomy/config',patch,{editor:{tag:scope.tag,required:true}});
    if(scope!==autonomyScope) return;
    if(!autonomyReceipt(saved,patch)) throw new Error(t('p12.unverified','回读不一致，请核对设置'));
    const confirmed=autonomySnapshot(card,saved);
    for(const field of Object.keys(edits)) scope.base[card][field]=confirmed[field];
    autonomyRemember(card);
    await refreshAutonomyState(scope,true);
  } catch(error) {
    if(scope===autonomyScope) toast(t('autonomy.save_failed','保存失败：')+error.message,'err');
  } finally {
    autonomyPending.delete(key);
    button.removeAttribute('aria-busy');
  }
}

function autonomyCircuitFields() {
  if(autonomyElement('circuit-failures')) return;
  const host=autonomyCard('control').querySelector('.autonomy-limits');
  for(const [name,min,max] of [['circuit-failures',1,20],['circuit-wait',60,86400]]) {
    const label=document.createElement('label');
    label.className='field';
    const text=document.createElement('span');
    text.textContent=autonomyText(name);
    const input=document.createElement('input');
    Object.assign(input,{id:'autonomy-'+name,type:'number',min,max,step:1});
    label.append(text,input);
    host.append(label);
  }
}

function showTalkBudget(view, speech) {
  const input=document.getElementById('sc-daily-proactive');
  if(!input) return;
  let line=document.getElementById('sc-speech-state');
  if(!line) {
    line=document.createElement('p');
    line.id='sc-speech-state';
    line.setAttribute('role','status');
    input.closest('.form-row').after(line);
  }
  const spent=view?.daily_talk_budget, gap=view?.global_talk_cooldown;
  if(!spent || !Number.isFinite(gap?.remaining_seconds)) {
    line.textContent=autonomyText('unknown');
    return;
  }
  const en=window.AdminI18n?.getLanguage()==='en';
  const seconds=gap.remaining_seconds;
  const next=new Date(Date.now()+1000*seconds).toLocaleString(undefined,{timeZoneName:'short'});
  const until=seconds>0 ? (en?'Gap ends ':'间隔结束 ')+next : (en?'Gap elapsed':'间隔已过');
  line.textContent=[
    (en?'Today · global ':'今日全局 ')+spent.used+'/'+spent.effective_value,
    spent.blocked?(en?'Daily limit reached':'已达今日上限'):until,
    (en?'Character · ':'当前角色 · ')+speech,
  ].join(' · ');
}

async function loadAutonomySettings() {
  ++autonomyStateRequest;
  showTalkBudget();
  autonomyCircuitFields();
  const request=++autonomyRequest;
  const editor={};
  void loadSelfManagement();
  const prior=autonomyScope;
  try {
    const config=await api('GET','/admin/autonomy/config',undefined,{editor});
    if(request!==autonomyRequest) return;
    if(!editor.tag) throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
    const scope={tag:editor.tag,base:{}};
    for(const card of Object.keys(autonomyFields)) {
      const draft=prior?.tag===scope.tag?autonomyEdits(card,prior):autonomyReadDraft(scope,card);
      const values=scope.base[card]=autonomySnapshot(card,config);
      for(const [field,saved] of Object.entries(values)) {
        const input=autonomyElement(field);
        const value=typeof draft[field]===typeof saved?draft[field]:saved;
        if(input.type==='checkbox') input.checked=value;
        else input.value=value;
      }
    }
    autonomyScope=scope;
    for(const card of Object.keys(autonomyFields)) autonomyRemember(card);
    void refreshAutonomyState(scope);
    void loadCharacterIntentionStatus();
    const node=autonomyElement('phone-state');
    try {
      const data=await api('GET','/observability/phone-ambient');
      if(autonomyScope===scope && node) node.textContent=JSON.stringify(data,null,2);
    } catch {
      if(autonomyScope===scope && node) node.textContent=t('common.load_failed','读取失败');
    }
  } catch(error) {
    if(request!==autonomyRequest) return;
    autonomyScope=null;
    toast(t('common.load_failed','读取失败')+': '+error.message,'err');
  }
}

function autonomyText(key) { return t('p12.'+key,t('p12.waiting','待条件满足')); }

function autonomyMessage(id,card,text) {
  let node=autonomyElement(id);
  if(!node) {
    node=document.createElement('div');
    node.id='autonomy-'+id;
    node.className='autonomy-hint';
    node.style.overflowWrap='anywhere';
    node.setAttribute('role','status');
    autonomyCard(card).querySelector('.cardbody').prepend(node);
  }
  node.textContent=text;
}

async function refreshAutonomyState(scope=autonomyScope, saved=false) {
  if(!scope) return;
  const editor={};
  const request=++autonomyStateRequest;
  try {
    const view=await api('GET','/admin/autonomy/effective-state',undefined,{editor, timeoutMs: 25000});
    if(scope!==autonomyScope || request!==autonomyStateRequest) return;
    if(scope.tag!==editor.tag) throw new Error();
    const {scheduler,proactive,talk,trigger_sources:rows,schedule_preview:slot}=view;
    const reason=key=>autonomyText(key||'waiting');
    const active=scheduler.effective_value && scheduler.runtime.available;
    const sources=rows.filter(row=>row.config_path?.startsWith('scheduler.'));
    const count=sources.filter(row=>row.effective_value).length;
    const speech=talk.effective_value?reason('ready'):reason(talk.reason);
    const label=(key,value)=>reason(key)+'：'+value;
    const layers=[
      label('current',view.char_id),
      label('scheduler',active?reason('on'):reason(scheduler.effective_value?'scheduler_not_running':'off')),
      label('sources',count+'/'+sources.length),
      label('quiet',reason(active?'standby':'off')),
      label('evaluation',reason(proactive.can_evaluate?'ready':proactive.evaluation_reason)),
      label('talk',speech),
      label('channels',talk.delivery_observed===false?reason('unknown'):talk.delivery_channel_count),
    ];
    showTalkBudget(view,speech);
    autonomyMessage('live-status', 'control', '');
    const status = autonomyElement('live-status');
    for (const text of layers) {
      const item = document.createElement('span');
      item.textContent = text;
      status.append(item);
    }
    for (const card of Object.keys(autonomyFields)) {
      const footer = autonomyCard(card).querySelector('.autonomy-dirty');
      let target = footer.parentElement.querySelector('.au-target');
      if (!target) {
        target = document.createElement('span');
        target.className = 'au-target';
        footer.before(target);
      }
      target.textContent = view.char_id + designText(' · 保存后生效', ' · Applies on save');
    }
    const next=slot.next_at
      ? new Date(slot.next_at*1000).toLocaleString(undefined,{timeZoneName:'short'})
      : reason(slot.reason);
    autonomyMessage('next-slot','schedule',label('preview',next));
    if(saved) {
      const blocked=!proactive.can_evaluate||!talk.effective_value;
      toast(blocked?reason('blocked')+'：'+speech:reason('saved'),blocked?'warn':'ok');
    }
  } catch {
    if(scope!==autonomyScope || request!==autonomyStateRequest) return;
    showTalkBudget();
    for (const target of document.querySelectorAll('.au-target')) target.remove();
    autonomyMessage('live-status','control',autonomyText('unknown'));
    autonomyMessage('next-slot','schedule',autonomyText('unknown'));
    if(saved) toast(autonomyText('read_failed'),'warn');
  }
}
