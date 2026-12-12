const SC_TRIGGER_LABELS = {
  morning_greeting: 'dynamic.scheduler.morning',
  night_reminder: 'dynamic.scheduler.bedtime',
  random_message: 'dynamic.scheduler.daytime',
  hr_high: 'dynamic.scheduler.heart_high',
  hr_critical: 'dynamic.scheduler.heart_critical',
  sleep_end: 'dynamic.scheduler.sleep_ended',
  weather_alert: 'dynamic.scheduler.weather',
  period_reminder: 'dynamic.scheduler.period',
  diary_inject: 'dynamic.scheduler.diary_injection',
  daily_journal: 'p12.daily',
  diary_share_reminder: 'dynamic.scheduler.diary_share',
};

const SC_FIELD_LABELS = {
  enabled: 'scheduler.field.enabled', morning_greeting: 'dynamic.scheduler.morning', night_reminder: 'scheduler.field.bedtime',
  random_message: 'dynamic.scheduler.daytime', daily_journal: 'p12.daily', period_reminder: 'dynamic.scheduler.period',
  presence_nag: 'scheduler.field.presence_nag',
  timenode:'p12.timenode', festival:'p12.festival', holiday_boost:'p12.holiday_boost',
  overflow_trigger:'p12.overflow_trigger', sensor_aware:'p12.sensor_aware',
};

function _scText(key, fallback, params) { return t(key, fallback, params); }
function _scTriggerLabel(key) {
  const translationKey = SC_TRIGGER_LABELS[key];
  return translationKey ? _scText(translationKey, key) : key;
}

const SC_BOOL_FIELDS = [
  'enabled', 'morning_greeting', 'night_reminder', 'random_message',
  'daily_journal', 'period_reminder',
  'presence_nag','timenode','festival','holiday_boost','overflow_trigger','sensor_aware',
];

async function loadProactiveLedger() {
  const el = document.getElementById('sc-ledger-body');
  if (!el) return;
  try {
    const d = await api('GET', '/scheduler/proactive-ledger');
    const gapH = (d.effective_gap_seconds / 3600).toFixed(2);
    const nextIn = d.next_allowed_in_seconds > 0 ? _fmtSec(d.next_allowed_in_seconds) : _scText('dynamic.scheduler.can_send', '现在可发');
    const budgetPct = d.daily_budget ? Math.round(100 * d.daily_count / d.daily_budget) : 0;
    const recentRows = (d.recent || []).slice().reverse().map(r => {
      const ts = r.ts ? new Date(r.ts * 1000).toLocaleTimeString() : '';
      return `<tr>
        <td style="color:var(--muted);font-size:12px">${ts}</td>
        <td>${escapeHtml(r.trigger_name || '')}</td>
        <td style="color:var(--muted)">${escapeHtml(r.gist || '')}</td>
      </tr>`;
    }).join('');
    el.innerHTML = `
      <table style="width:100%;font-size:13px;border-collapse:collapse;margin-bottom:8px">
        <tr>
          <td style="padding:6px 0;color:var(--muted);width:140px">生效全局间隔</td>
          <td style="font-weight:600">${gapH} 小时</td>
        </tr>
        <tr>
          <td style="padding:6px 0;color:var(--muted)">下次可发</td>
          <td style="font-weight:600">${nextIn}</td>
        </tr>
        <tr>
          <td style="padding:6px 0;color:var(--muted)">今日已发 / 预算</td>
          <td style="font-weight:600">${d.daily_count} / ${d.daily_budget}（${d.daily_logical_day || ''}）</td>
        </tr>
      </table>
      <div style="height:4px;background:var(--border);border-radius:2px;overflow:hidden;margin-bottom:12px">
        <div style="height:100%;background:var(--accent);border-radius:2px;width:${Math.max(0, Math.min(100, budgetPct))}%"></div>
      </div>
      <div class="tbl-wrap"><table>
        <tr><th>${_scText('scheduler.column.time', '时间')}</th><th>${_scText('scheduler.column.trigger', '触发器')}</th><th>${_scText('scheduler.column.summary', '内容摘要')}</th></tr>
        ${recentRows || `<tr><td colspan="3" class="empty">${_scText('dynamic.scheduler.no_records', '暂无记录')}</td></tr>`}
      </table></div>`;
  } catch (e) {
    el.innerHTML = `<div class="empty">${escapeHtml(_scText('dynamic.scheduler.load_failed', '加载失败: {error}', {error: e.message}))}</div>`;
  }
}

const SC_FIELD_HINTS = {
  enabled: '调度主循环总闸：同时控制例行候选、记忆维护、花园、日记与信号扫描；关闭会停止这些后台任务。',
  morning_greeting: '早间生成问候候选，由自主活动决定是否开口。',
  night_reminder: '晚间生成休息提醒候选，由自主活动决定是否开口。',
  random_message: '白天按节律生成联系候选，不直接发送随机消息。',
  daily_journal: '生成每日回顾候选；不等于静默内心日记写入。',
  period_reminder: '按已有生理期记录生成关心候选。',
  presence_nag: '用户长时间未互动时生成存在感候选，使用下方分钟阈值。',
};
const SC_NUMBERS = {
  presence_nag_minutes: 'sc-presence-minutes',
  global_proactive_min_gap_hours: 'sc-gap-hours',
  max_daily_proactive: 'sc-daily-proactive',
};
let _scConfig = null;
let _scRequest = 0;
let _scSaving = false;
let _scTarget = null;

function schedulerEdits() {
  const edits={};
  if(!_scConfig) return edits;
  for(const el of document.querySelectorAll('[data-sc-bool]')) {
    const key=el.dataset.scBool;
    if(_scConfig[key]!==el.checked) edits[key]=el.checked;
  }
  for(const [key,id] of Object.entries(SC_NUMBERS)) {
    const input=document.getElementById(id);
    if(input && input.value!==String(_scConfig[key]??'')) edits[key]=input.value;
  }
  return edits;
}

function rememberSchedulerDraft() {
  if(!_scTarget) return;
  const key=autonomyDraftKey(_scTarget,'scheduler');
  const changes=schedulerEdits();
  try {
    if(Object.keys(changes).length) sessionStorage.setItem(key,JSON.stringify(changes));
    else sessionStorage.removeItem(key);
  } catch { /* tab storage unavailable */ }
}
document.addEventListener('input',event=>{
  if(event.target.closest?.('#scheduler-config-card')) rememberSchedulerDraft();
});

async function loadSchedulerConfig() {
  const request=++_scRequest;
  const editor={};
  try {
    const cfg=await api('GET','/scheduler/config',undefined,{editor});
    if (request!==_scRequest) return;
    if (_scSaving) return;
    cfg.sensor_aware=cfg.sensor_aware?.enabled;
    const fields=SC_BOOL_FIELDS.filter(k=>typeof cfg[k]==='boolean');
    if(!editor.tag) throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
    const pending=autonomyReadDraft(editor,'scheduler');
    const hint=k=>k==='sensor_aware'?autonomyText('sensor_hint'):SC_FIELD_HINTS[k];
    document.getElementById('sc-config-switches').innerHTML=fields.map(k =>
      `<label class="admin-setting-row"><span><strong>${_scText(SC_FIELD_LABELS[k], k)}</strong>${hint(k)?`<small>${escapeHtml(hint(k))}</small>`:''}</span><input type="checkbox" data-sc-bool="${k}" ${(pending[k]??cfg[k])?'checked':''}></label>`).join('');
    for (const [k,id] of Object.entries(SC_NUMBERS)) {
      const input=document.getElementById(id);
      input.value=typeof pending[k]==='string'?pending[k]:cfg[k]??'';
    }
    _scConfig=cfg;
    _scTarget=editor;
    rememberSchedulerDraft();
  } catch(e) {
    if (request!==_scRequest) return;
    _scConfig=_scTarget=null;
    toast(_scText('dynamic.scheduler.read_failed','读取调度配置失败: {error}',{error:e.message}),'err');
  }
}

async function saveSchedulerConfig() {
  if (_scSaving) return;
  const before=_scConfig;
  if (!before) return toast(_scText('settings_center.could_not_load_refresh_to_retry','读取失败，请刷新重试'),'err');
  const body={};
  for (const el of document.querySelectorAll('[data-sc-bool]')) {
    const k=el.dataset.scBool;
    if (before[k]!==el.checked) body[k]=el.checked;
  }
  for (const [k,id] of Object.entries(SC_NUMBERS)) {
    const el=document.getElementById(id);
    if (before[k]==null && !el.value) continue;
    if (Number(el.value)===before[k] && el.value!=='') continue;
    if (!el.value || !el.reportValidity()) { el.focus(); return; }
    body[k]=Number(el.value);
  }
  if (!Object.keys(body).length) return;
  _scSaving=true;
  try {
    const patch={...body};
    if('sensor_aware' in patch) patch.sensor_aware={enabled:patch.sensor_aware};
    const result=await api('PUT','/scheduler/config',patch,{editor:{..._scTarget,required:true}});
    const actual=result?.config;
    const check={...patch};
    if('global_proactive_min_gap_hours' in check){
      check.global_proactive_min_gap_seconds=Math.round(3600*check.global_proactive_min_gap_hours);
      delete check.global_proactive_min_gap_hours;
    }
    if(!autonomyReceipt(actual,check)) throw new Error(autonomyText('unverified'));
    ++_scRequest;
    Object.assign(before,body);
    rememberSchedulerDraft();
    if(autonomyScope) await refreshAutonomyState(autonomyScope,true);
    else toast(autonomyText('read_failed'),'warn');
  } catch(e) {
    if (e.configSaved) return toast(e.message,'warn');
    toast(_scText('common.save_failed','保存失败: {error}',{error:e.message}),'err');
  } finally {
    _scSaving=false;
  }
}
async function loadRelaySettings(){try{const d=await api('GET','/settings/relay');document.getElementById('relay-base-url').value=d.relay_base_url||'';document.getElementById('relay-topic').value=d.relay_topic||'';document.getElementById('relay-token').value='';document.getElementById('relay-token').placeholder=d.relay_token?t('status.relay.configured','已配置（{value}），留空保留',{value:d.relay_token}):t('status.relay.unconfigured','未配置');}catch(e){toast(t('status.relay.load_error','读取中继失败: {error}',{error:e.message}),'err');}}
async function saveRelaySettings(){const body={relay_base_url:document.getElementById('relay-base-url').value.trim(),relay_topic:document.getElementById('relay-topic').value.trim()};const token=document.getElementById('relay-token').value.trim();if(token)body.relay_token=token;try{await api('PUT','/settings/relay',body);toast(t('status.relay.saved','中继配置已保存'),'ok');loadRelaySettings();}catch(e){if(e.configSaved)return toast(e.message,'warn');toast(t('common.save_failed','保存失败: {error}',{error:e.message}),'err');}}
async function loadScheduler() {
  loadProactiveLedger();
  try {
    const statusRes = await api('GET', '/scheduler/status');

    const triggers = statusRes.triggers || {};
    const rows = Object.entries(triggers).map(([key, v]) => {
      const pct = v.ready ? 100 : Math.round((1 - v.remaining_sec / (v.cooldown_sec || 1)) * 100);
      const badge = v.ready
        ? `<span class="badge badge-success">${_scText('dynamic.scheduler.ready', '就绪')}</span>`
        : `<span class="badge badge-warn">${escapeHtml(_scText('dynamic.scheduler.cooldown', '冷却中 {duration}', {duration: _fmtSec(v.remaining_sec)}))}</span>`;
      const enabledBadge = v.enabled === false
        ? `<span class="badge badge-danger" style="font-size:10px">${_scText('dynamic.scheduler.disabled', '已禁用')}</span>`
        : '';
      return `<tr>
        <td>${escapeHtml(_scTriggerLabel(key))}${key in SC_TRIGGER_LABELS ? `（${escapeHtml(key)}）` : ''} ${enabledBadge}</td>
        <td style="font-size:12px;color:var(--muted)">${escapeHtml(v.last_triggered || _scText('dynamic.scheduler.never', '从未'))}</td>
        <td>${badge}</td>
        <td style="min-width:120px">
          <div style="height:4px;background:var(--border);border-radius:2px;overflow:hidden">
            <div style="height:100%;background:var(--accent);border-radius:2px;width:${Math.max(0,Math.min(100,pct))}%"></div>
          </div>
        </td>
      </tr>`;
    }).join('');
    document.getElementById('sc-status-table').innerHTML =
      `<div class="tbl-wrap"><table>
        <tr><th>${_scText('scheduler.column.trigger', '触发器')}</th><th>${_scText('scheduler.column.last_trigger', '上次触发')}</th><th>${_scText('common.status', '状态')}</th><th>${_scText('scheduler.column.cooldown', '冷却进度')}</th></tr>
        ${rows || `<tr><td colspan="4" class="empty">${_scText('dynamic.scheduler.no_triggers', '暂无触发器数据')}</td></tr>`}
      </table></div>`;

  } catch(e) {
    toast(_scText('dynamic.scheduler.load_failed', '加载调度器数据失败: {error}', {error: e.message}), 'err');
  }
}

let _hdsInterfaces = [];
async function loadHdsLocalSettings() {
  const enabled = document.getElementById('hds-enabled');
  if (!enabled) return;
  try {
    const [settings, status] = await Promise.all([
      api('GET', '/settings/hds-local'), api('GET', '/watch/hds-local'),
    ]);
    _hdsInterfaces = settings.interfaces || [];
    enabled.checked = settings.enabled;
    document.getElementById('hds-character-read').checked = settings.character_read_enabled !== false;
    document.getElementById('hds-port').value = settings.port;
    const selection = document.getElementById('hds-interface');
    selection.innerHTML = `<option value="">${escapeHtml(_scText('scheduler.hds.all_interfaces', '全部本机网卡'))}</option>` +
      _hdsInterfaces.map(item => `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)} · ${escapeHtml(item.address)}</option>`).join('');
    selection.value = settings.interface || '';
    document.getElementById('hds-source-mode').value = settings.source_mode;
    document.getElementById('hds-subnets').value = (settings.allowed_subnets || []).join('\n');
    _showHdsMode();
    _showHdsAddress(settings.port);
    document.getElementById('hds-effective').textContent = settings.restart_required
      ? _scText('scheduler.hds.restart', '设置已保存；接收监听变更需要重启后端。')
      : settings.effective_listening
        ? _scText('scheduler.hds.listening', '接收服务正在监听。')
        : _scText('scheduler.hds.stopped', '接收服务未启动。');
    const latest = status.latest;
    document.getElementById('hds-latest').textContent = latest
      ? _scText('scheduler.hds.latest', '最近心率：{value} bpm，时间：{time}；已留存 {count} 条。', {value: latest.value, time: new Date(latest.received_at * 1000).toLocaleString(), count: status.sample_count_retained})
      : _scText('scheduler.hds.no_samples', '尚未收到 HDS 心率样本。');
    _renderHdsReads(status);
  } catch (e) { toast(_scText('scheduler.hds.load_failed', '读取 HDS 设置失败：{error}', {error: e.message}), 'err'); }
}

// 只有命中数能区分「工具没暴露」和「暴露了但角色没调用」。
function _renderHdsReads(status) {
  const target = document.getElementById('hds-reads');
  if (!target) return;
  const reads = status.character_reads || {};
  target.textContent = status.character_read_effective
    ? _scText('scheduler.hds.reads', '角色可读取；read_hds_heart_rate 近 24 小时 {day} 次、近 7 天 {week} 次{last}。',
        {day: reads.last_24h || 0, week: reads.last_7d || 0,
         last: reads.latest_time ? _scText('scheduler.hds.reads_last', '，最近一次 {time}', {time: new Date(reads.latest_time).toLocaleString()}) : ''})
    : _scText('scheduler.hds.reads_off', '角色当前不能读取心率，read_hds_heart_rate 不会下发给模型。');
}

function _showHdsMode() {
  const manual = document.getElementById('hds-source-mode')?.value === 'manual';
  document.getElementById('hds-subnets-row').hidden = !manual;
  document.getElementById('hds-interface').disabled = manual;
}

function _showHdsAddress(port) {
  const selected = document.getElementById('hds-interface')?.value || '';
  const ips = _hdsInterfaces.filter(item => !selected || item.name === selected)
    .map(item => item.address);
  document.getElementById('hds-url').textContent = ips.length
    ? Number(port) === 3476
      ? _scText('scheduler.hds.address', '手表 HDS 的 Local Connection 只填 IP：{ips}（关闭 Advanced IP entry）', {ips: ips.join('  ·  ')})
      : _scText('scheduler.hds.nondefault_port', '当前端口 {port}；此版 HDS 普通 IP 输入使用默认端口 3476，请将接收端口改回 3476。', {port})
    : _scText('scheduler.hds.no_address', '未发现可用的局域网 IPv4 地址。');
}

async function copyHdsAddress() {
  const selected = document.getElementById('hds-interface')?.value || '';
  if (!selected) {
    toast(_scText('scheduler.hds.choose_interface', '先选择手表所在网卡'), 'warn');
    return;
  }
  const item = _hdsInterfaces.find(entry => entry.name === selected);
  if (!item) return;
  const address = item.address;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(address);
    } else {
      const field = document.createElement('textarea');
      field.value = address;
      document.body.appendChild(field);
      field.select();
      const copied = document.execCommand('copy');
      field.remove();
      if (!copied) throw new Error('copy unavailable');
    }
    toast(_scText('scheduler.hds.copied', '地址已复制'), 'ok');
  } catch (error) { toast(_scText('scheduler.hds.copy_failed', '无法复制地址，请手动选择文本'), 'warn'); }
}

async function saveHdsLocalSettings() {
  const body = {
    enabled: document.getElementById('hds-enabled').checked,
    port: Number(document.getElementById('hds-port').value),
    source_mode: document.getElementById('hds-source-mode').value,
    interface: document.getElementById('hds-interface').value,
    allowed_subnets: document.getElementById('hds-subnets').value.split(/\s+/).filter(Boolean),
    character_read_enabled: document.getElementById('hds-character-read').checked,
  };
  try {
    await api('PUT', '/settings/hds-local', body);
    toast(_scText('scheduler.hds.saved', 'HDS 设置已保存'), 'ok');
    await loadHdsLocalSettings();
  } catch (e) { toast(_scText('common.save_failed', '保存失败: {error}', {error:e.message}), 'err'); }
}

document.addEventListener('change', event => {
  if (event.target?.id === 'hds-source-mode') _showHdsMode();
  if (event.target?.id === 'hds-interface' || event.target?.id === 'hds-port') _showHdsAddress(document.getElementById('hds-port').value);
});

function _fmtSec(s) {
  if (s < 60)  return _scText('scheduler.duration.seconds', '{count} 秒', {count: s});
  if (s < 3600) return _scText('scheduler.duration.minutes', '{count} 分钟', {count: Math.round(s / 60)});
  return _scText('scheduler.duration.hours', '{count} 小时', {count: (s / 3600).toFixed(1)});
}

async function loadHdsLocalStatus() {
  const el = document.getElementById('hds-latest');
  if (!el) return;
  try {
    const status = await api('GET', '/watch/hds-local');
    const latest = status.latest;
    el.textContent = latest
      ? _scText('scheduler.hds.latest', '最近心率：{value} bpm，时间：{time}；已留存 {count} 条。', {value: latest.value, time: new Date(latest.received_at * 1000).toLocaleString(), count: status.sample_count_retained})
      : _scText('scheduler.hds.no_samples', '尚未收到 HDS 心率样本。');
    _renderHdsReads(status);
  } catch (e) { /* 状态轮询静默失败 */ }
}

// ══════════════════════════════════════════════════════════
//  群聊蒸馏
// ══════════════════════════════════════════════════════════
async function runGroupDistill() {
  const group_id = document.getElementById('distill-group-id').value.trim();
  if (!group_id) { toast('请输入群号', 'warn'); return; }
  const ta = document.getElementById('distill-result');
  ta.value = '蒸馏中，请稍候…';
  try {
    const d = await api('POST', '/group-distill', { group_id });
    ta.value = d.summary || '（无结果）';
    toast('蒸馏完成', 'ok');
  } catch(e) {
    ta.value = '失败：' + e.message;
    toast('蒸馏失败：' + e.message, 'err');
  }
}

// ══════════════════════════════════════════════════════════
//  观测页：情绪·花园
// ══════════════════════════════════════════════════════════
