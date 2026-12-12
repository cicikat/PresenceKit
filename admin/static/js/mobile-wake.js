// Configuration describes this instance now; receipts describe a single past queue entry.
const MobileWake = (() => {
  const text = (zh,en) => designText(zh,en);
  const labels = {
    unknown:['未知','Unknown'], empty:['未配置','Not configured'], partial:['配置不全','Incomplete'],
    configured:['基础配置已填','Local fields set'], active:['租约有效','Valid lease'],
    revoked:['已撤销','Revoked'], invalid:['配置无效','Invalid'], expired:['已过期','Expired'],
    scope_required:['缺少实例或角色','Missing instance or role'], different_scope:['属于其他范围','Different scope'],
    legacy:['旧版全局中继','Legacy global relay'], panel:['托管中继','Managed relay'], operator:['运维托管','Operator relay'],
    missing:['无登记','Not registered'], registered:['登记有效','Registration valid'], inactive:['登记失效','Registration inactive'],
    enabled:['已开启','Enabled'], disabled:['未开启','Disabled'],
    connected:['有实时连接','Connected'], disconnected:['当前无实时连接','No live connection'],
    queued:['已入队','Queued'], fcm:['FCM','FCM'], relay:['中继','Relay'],
    mixed:['有接受和失败记录','Both accepted and failed attempts'],
    accepted:['服务已接受','Service accepted'], failed:['有发送失败记录','Send failure recorded'],
    skipped:['未配置，已跳过','Skipped: not configured'], device:['设备已回源取件','Device fetched'],
    poll:['已响应轮询','Poll answered'], acked:['已收到队列确认','Queue acknowledged'],
    minute:['近 1 分钟','Last minute'], hour:['近 1 小时','Last hour'], older:['1 小时以前','Over an hour ago'],
  };
  const label = key => text(...(Object.hasOwn(labels,key) ? labels[key] : labels.unknown));
  const delivery = d => [
    [text('队列','Queue'), d.queue], [text('唤醒通道','Wake route'),d.channel],
    [text('发送','Send'),d.service], [text('回源','Fetch'),d.fetch],
    ['ACK',d.ack], [text('系统展示','System display'),'unknown'],
  ];
  let refresh = 0;
  async function load() {
    const host = document.getElementById('mobile-wake-summary');
    if (!host) return;
    const id = ++refresh;
    try {
      const d = await api('GET','/settings/relay/diagnostics');
      if (id !== refresh || !host.isConnected) return;
      const rows = [
        [label(d.source), d.relay], ['FCM',d.fcm],
        [text('当前角色 · FCM 登记','Current role · FCM registration'),d.registration],
        [text('实例 · WebSocket','Instance · WebSocket'),d.connection],
      ];
      const section = document.createDocumentFragment();
      function append(items) {
        const grid = document.createElement('div');
        grid.className = 'status-summary-grid';
        section.append(grid);
        for (const [title, value] of items) {
          const row = document.createElement('div');
          row.className = 'status-summary-item';
          const heading = document.createElement('span');
          const state = document.createElement('strong');
          heading.textContent = title;
          state.textContent = label(value);
          row.append(heading, state);
          grid.append(row);
        }
      }
      append(rows);
      const heading = document.createElement('h4');
      const recent = d.recent || {};
      heading.textContent = text('本次运行最近入队 · 全部角色','Latest queue entry this run · All roles')
        + (recent.queue === 'queued' ? ' · ' + label(recent.age) : '');
      section.append(heading);
      append(delivery(recent));
      host.replaceChildren(section);
    } catch {
      if (id === refresh) host.textContent = text('通知诊断不可用','Notification diagnostics unavailable');
    }
  }
  let epoch = 0;
  async function status(valid = () => true) {
    const id = ++epoch;
    let data;
    try {data = await api('GET','/settings/relay/diagnostics');}
    catch {data = {};}
    if (id !== epoch || !valid()) return;
    const {describe, word} = StatusPanel;
    const recent = data.recent || {};
    describe(document.getElementById('s-relay-status'), label(data.source) + ' · ' + label(data.relay),
      'FCM · ' + label(data.fcm) + ' / ' + word('current') + ' · ' + label(data.registration));
    describe(document.getElementById('s-relay-result'), word('recent'),
      recent.queue === 'queued' ? delivery(recent).slice(1).map(([name,value]) =>
        name + '：' + label(value)).join(' · ') : data.recent ? word('noQueue') : word('unknown'));
  }

  return {load,status};
})();

const legacyForms = new WeakMap();
async function loadRelaySettings() {
  const form = document.getElementById('mr-legacy');
  if (!form || legacyForms.get(form)?.busy) return;
  const edit = {busy:true};
  legacyForms.set(form,edit);
  try {
    const data = await api('GET','/settings/relay');
    if (!form.isConnected || data.managed) {form.hidden = true; return;}
    edit.base = data.relay_base_url || '';
    edit.topic = data.relay_topic || '';
    edit.hasToken = !!data.relay_token;
    edit.ready = true;
    cancelRelaySettings();
  } catch {
    toast(designText('中继读取失败，请刷新','Could not read relay settings. Refresh.'),'err');
  } finally { edit.busy = false; }
}
function cancelRelaySettings() {
  const edit = legacyForms.get(document.getElementById('mr-legacy'));
  if (!edit?.ready) return;
  document.getElementById('relay-base-url').value = edit.base;
  document.getElementById('relay-topic').value = edit.topic;
  const token = document.getElementById('relay-token');
  token.value = '';
  token.placeholder = edit.hasToken ? designText('已设置','Set') : designText('未配置','Not configured');
}
async function clearRelaySettings() {
  if (window.confirm(designText('清除旧版全局中继的地址、主题和密钥？','Clear the legacy relay address, topic and key?')))
    await writeLegacyRelay(true);
}
async function saveRelaySettings() {return writeLegacyRelay(false);}
async function writeLegacyRelay(clear) {
  const form = document.getElementById('mr-legacy');
  const edit = legacyForms.get(form);
  if (!edit?.ready || edit.busy || form.hidden) return;
  const base = document.getElementById('relay-base-url');
  const topic = document.getElementById('relay-topic');
  const token = document.getElementById('relay-token');
  if (!clear && !base.reportValidity()) return;
  const body = {relay_base_url:clear?'':base.value.trim(), relay_topic:clear?'':topic.value.trim()};
  const changed = body.relay_base_url.replace(/\/+$/,'') !== edit.base.trim().replace(/\/+$/,'');
  if (clear || token.value.trim()) body.relay_token = clear ? '' : token.value.trim();
  else if (changed && edit.hasToken) {
    if (!window.confirm(designText('地址改变。清除旧密钥并保存？','Address changed. Clear the old key and save?'))) return;
    body.relay_token = '';
  }
  edit.busy = true;
  const controls = form.querySelectorAll('input,button');
  controls.forEach(el => el.disabled = true);
  try {
    const saved = await api('PUT','/settings/relay',body);
    if (!form.isConnected) return;
    Object.assign(edit,{base:saved.relay_base_url,topic:saved.relay_topic,hasToken:!!saved.relay_token});
    cancelRelaySettings();
    toast(t('status.relay.saved','中继配置已保存'),'ok');
    await MobileWake.load();
  } catch (error) {
    if (error.configSaved) edit.ready = false;
    toast(error.configSaved ? error.message : designText('未保存，请刷新核对中继设置','Not saved. Refresh the relay settings.'),error.configSaved?'warn':'err');
  } finally {
    token.value = '';
    edit.busy = false;
    controls.forEach(el => el.disabled = false);
  }
}
