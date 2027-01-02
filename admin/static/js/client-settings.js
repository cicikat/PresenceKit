let _clientFlags = {};
let _clientWechatSettings = null;

async function loadClientWechatSettings() {
  const state = document.getElementById('wechat-state');
  if (!state) return;
  try {
    const s = await api('GET', '/settings/wechat');
    _clientWechatSettings = s;
    document.getElementById('wechat-enabled').checked = Boolean(s.enabled);
    document.getElementById('wechat-proactive').checked = Boolean(s.proactive_enabled);
    for (const key of ['base_url', 'account_id', 'owner_sender_id']) {
      document.getElementById('wechat-' + key).value = s[key] || '';
    }
    state.textContent = `${s.effective_state} · 桥密钥：${s.credential_configured ? '已配置' : '未配置'} · ${s.last_error || ''}`;
    document.getElementById('wechat-counters').textContent = JSON.stringify(s.counters || {}, null, 2);
  } catch (error) { state.textContent = error.message; }
}

async function saveClientWechatSettings() {
  if (!_clientWechatSettings) return toast('请先刷新连接设置', 'err');
  try {
    const body = {
      transport: _clientWechatSettings.transport,
      enabled: document.getElementById('wechat-enabled').checked,
      proactive_enabled: document.getElementById('wechat-proactive').checked,
    };
    for (const key of ['base_url', 'account_id', 'owner_sender_id']) {
      body[key] = document.getElementById('wechat-' + key).value.trim();
    }
    // Preserve transport-specific connection fields when using an older adapter.
    if (_clientWechatSettings.ws_url !== undefined) body.ws_url = _clientWechatSettings.ws_url;
    await api('PUT', '/settings/wechat', body);
    toast('已保存', 'ok');
    await loadClientSettings();
  } catch (error) { toast(error.message, 'err'); }
}

async function loadClientSettings() {
  const relay = loadMobileRelaySettings();
  void loadSocialReview(document.getElementById('social-review'));
  void loadExternalSocial(document.getElementById('telegram-social'), 'telegram');
  void loadExternalSocial(document.getElementById('qzone-social'), 'zone');
  void loadQQSubscriptions(document.getElementById('qq-subscriptions'), document.getElementById('social-review'));
  try {
    const [clients, features] = await Promise.all([
      api('GET', '/settings/clients'), api('GET', '/settings/feature-flags'),
    ]);
    _clientFlags = features.flags;
    renderQQSocialRooms(clients.qq_social);
    renderQQGuard(clients.qq_guard);
    showQQPolicy(clients);
    const realtime = clients.mobile_realtime;
    document.getElementById('client-mobile_realtime').checked = Boolean(realtime?.enabled);
    document.getElementById('client-mobile-realtime-state').textContent =
      realtime ? `当前：${realtime.effective ? '前台实时可用' : 'HTTP 补收'} · 安全模式：完整最终消息` : '后端尚未支持手机实时连接';
    for (const name of ['qq_group', 'qq_other_users']) {
      document.getElementById('client-' + name).disabled = !_clientFlags[name];
      document.getElementById('client-' + name).checked = Boolean(_clientFlags[name]?.enabled);
      document.getElementById('client-' + name + '-state').textContent = _clientFlags[name]?.effective_state || '需重启后端加载新开关';
    }
    for (const name of ['qq', 'wechat', 'desktop', 'mobile']) {
      document.getElementById('client-' + name).checked =
        Boolean(clients.clients[name]?.enabled ?? _clientFlags[name]?.enabled);
    }
    const field = key => document.getElementById('client-qq-' + key);
    field('expected').value = clients.qq_expected_account || '';
    field('bridge').value = clients.qq_bridge || 'napcat';
    field('scheme').value = clients.qq_scheme || 'ws';
    field('path').value = clients.qq_path || '/';
    field('token').value = '';
    const en = document.documentElement.lang.startsWith('en');
    field('token').placeholder = clients.qq_token_set
      ? (en ? 'Saved · leave blank to keep' : '已设置，留空保留') : (en ? 'Unset' : '未设置');
    field('clear').checked = false;
    document.getElementById('client-standalone').checked = Boolean(clients.standalone_mode);
    const qqState = clients.clients.qq;
    field('status').textContent = [qqState.effective_state, clients.qq_account && 'QQ ' + clients.qq_account,
      qqState.last_error, qqState.retry_delay && qqState.retry_delay + (en ? 's until retry' : 's 后重试')].filter(Boolean).join(' · ');
    document.getElementById('client-qq-host').value = clients.qq_host;
    document.getElementById('client-qq-port').value = clients.qq_port;
    document.getElementById('client-qq-outbound').value = clients.clients.qq.outbound_mode || 'reply_only';
    document.getElementById('client-state').textContent =
      `电脑：${clients.clients.desktop.effective_state} · 手机：${clients.clients.mobile.effective_state} · 微信：${_clientFlags.wechat?.effective_state} · QQ：${clients.clients.qq?.effective_state || _clientFlags.qq?.effective_state || '状态未知'}（开关及连接保存后热生效）`;
    document.getElementById('client-address').textContent = `当前管理面地址：${location.origin} · 端口 ${clients.admin_port}`;
    await Promise.all([loadClientWechatSettings(), relay, loadQzoneSettings()]);
  } catch (error) {
    document.getElementById('client-state').textContent = error.message;
  }
}

async function toggleClientChannel(name) {
  const input = document.getElementById('client-' + name);
  input.disabled = true;
  try {
    const result = ['qq', 'wechat', 'qq_group', 'qq_other_users'].includes(name)
      ? await api('PUT', '/settings/feature-flags', {flags: {[name]: input.checked}})
      : await api('PUT', '/settings/clients', {[name]: input.checked});
    toast(result.restart_required?.length ? '已保存，重启后端后生效' : '已保存并生效', 'ok');
  } catch (error) { toast(error.message, error.configSaved ? 'warn' : 'err'); }
  finally { input.disabled = false; await loadClientSettings(); }
}

async function testClientQQConnection() {
  const status = document.getElementById('client-qq-status');
  const en = document.documentElement.lang.startsWith('en');
  status.textContent = en ? 'Checking login…' : '正在查询登录账号…';
  try {
    const result = await api('POST', '/settings/clients/qq-test', {});
    if (result.error === 'OneBotAccountMismatch') {
      status.textContent = (en ? 'Wrong bot account · signed in as ' : '登录账号与绑定不符，当前 QQ 为 ') + result.account;
      return;
    }
    status.textContent = result.ok ? (en ? 'Connected · QQ ' : '测试成功 · QQ ') + result.account
      : (en ? 'Test failed · ' : '测试失败 · ') + result.error;
  } catch (error) { status.textContent = error.message; }
}

async function saveClientConnection() {
  try {
    const result = await api('PUT', '/settings/clients', {
      qq_expected_account: document.getElementById('client-qq-expected').value.trim(),
      qq_bridge: document.getElementById('client-qq-bridge').value,
      qq_scheme: document.getElementById('client-qq-scheme').value,
      qq_path: document.getElementById('client-qq-path').value.trim() || '/',
      qq_access_token: document.getElementById('client-qq-clear').checked ? '' :
        (document.getElementById('client-qq-token').value.trim() || undefined),
      standalone_mode: document.getElementById('client-standalone').checked,
      qq_host: document.getElementById('client-qq-host').value.trim(),
      qq_port: Number(document.getElementById('client-qq-port').value),
      qq_outbound_mode: document.getElementById('client-qq-outbound').value,
    });
    toast(result.restart_required ? '已保存，重启后端后生效' : 'QQ 连接和发送模式已保存并热生效', 'ok');
    await loadClientSettings();
  } catch (error) { toast(error.message, 'err'); }
}

let qzoneEventsSupported = false;
async function loadQzoneSettings() {
  const root = document.getElementById('qzone-state');
  if (!root) return;
  try {
    const s = await api('GET', '/settings/qzone');
    qzoneEventsSupported = typeof s.events_enabled === 'boolean';
    document.getElementById('qzone-enabled').checked = s.enabled;
    document.getElementById('qzone-write-enabled').checked = s.write_enabled;
    document.getElementById('qzone-events-enabled').checked = s.events_enabled;
    document.getElementById('qzone-replies-enabled').checked = s.replies_enabled;
    document.getElementById('qzone-autonomy-interactions').checked = s.autonomy_interactions_enabled;
    document.getElementById('qzone-watched-users').value = (s.watched_user_ids || []).join(', ');
    document.getElementById('qzone-poll-interval').value = s.poll_interval_seconds || 600;
    document.getElementById('qzone-request-interval').value = s.request_interval_seconds || 3;
    document.getElementById('qzone-write-interval').value = s.write_interval_seconds || 60;
    const e = s.events || {};
    const tr = designText;
    const states = {
      disabled: tr('已关闭', 'Disabled'), ready: tr('就绪', 'Ready'),
      binding_missing: tr('缺少账号或角色绑定', 'Account or character binding missing'),
      scope_unavailable: tr('未确定主用户或角色', 'Owner or character unavailable'),
      not_checked: tr('尚未检查', 'Not checked'), scanning: tr('扫描中', 'Scanning'),
      watch_binding_missing: tr('未绑定关注账号', 'No watched account'),
      autonomy_disabled: tr('主动活动已关闭', 'Autonomy disabled'),
      inbox_unavailable: tr('收件箱不可用', 'Inbox unavailable'),
      scan_failed: tr('扫描失败', 'Scan failed'), scan_interrupted: tr('扫描中断', 'Scan interrupted'),
      settings_changed: tr('设置已变更', 'Settings changed'),
      comments_partial: tr('仅获取部分评论', 'Partial comments'),
      comments_unavailable: tr('无法获取评论', 'Comments unavailable'),
    };
    const eventStatus = document.getElementById('qzone-events-state');
    const watched = (s.effective_watched_user_ids || []).join(', ') || tr('未绑定主用户 QQ', 'No owner QQ linked');
    eventStatus.textContent = qzoneEventsSupported
      ? [tr('事件：', 'Events: ') + (states[e.last_code] || e.last_code || tr('未扫描', 'Not scanned')),
         tr('有效关注 ', 'Watching ') + watched, e.partial ? tr('部分扫描或评论不可用', 'Some scans or comments unavailable') : ''].filter(Boolean).join(' · ')
      : tr('后端尚未加载空间事件模块，请正常重启后端后设置。', 'Restart the backend to load QZone events before configuring them.');
    document.getElementById('qzone-base-url').value = s.base_url;
    document.getElementById('qzone-account').value = s.account_id;
    document.getElementById('qzone-characters').value = s.allowed_char_ids.join(', ');
    document.getElementById('qzone-token').value = '';
    const pause = s.pacing?.backoff_remaining_seconds || 0;
    const cooldown = s.pacing?.write_remaining_seconds || 0;
    root.textContent = [tr('状态：', 'Status: ') + (states[s.effective_state] || s.effective_state),
      s.credential_configured ? tr('已配置 Token', 'Token configured') : tr('未配置 Token', 'Token not configured'),
      pause ? tr('退避剩余 ', 'Backoff remaining ') + pause + ' s' : '',
      cooldown ? tr('写冷却 ', 'Write cooldown ') + cooldown + ' s' : '',
      s.failures ? tr('失败 ', 'Failures ') + s.failures : '',
      s.pacing?.limited ? tr('限频拒绝 ', 'Rate limited ') + s.pacing.limited : '',
    ].filter(Boolean).join(' · ');
    const last = e.last_success_at ? new Date(e.last_success_at * 1000).toLocaleString() : tr('无', 'None');
    document.getElementById('qzone-diagnostics').textContent = [
      s.effective_state, e.last_code, tr('调用 ', 'Calls ') + s.calls, tr('失败 ', 'Failures ') + s.failures,
      tr('入队 ', 'Queued ') + (e.queued || 0), tr('重复 ', 'Duplicates ') + (e.duplicates || 0),
      e.partial ? '' : tr('有界扫描', 'Bounded scan'), tr('最近成功 ', 'Last success ') + last,
      tr('退避剩余 ', 'Backoff remaining ') + pause + ' s', tr('写冷却 ', 'Write cooldown ') + cooldown + ' s',
      tr('限频拒绝 ', 'Rate limited ') + (s.pacing?.limited || 0),
    ].filter(Boolean).join(' · ');
  } catch (error) { root.textContent = error.message; }
}

async function saveQzoneSettings() {
  if (!qzoneEventsSupported) { toast('请先正常重启后端加载空间事件模块，再保存设置', 'err'); return; }
  try {
    await api('PUT', '/settings/qzone', {
      enabled: document.getElementById('qzone-enabled').checked,
      write_enabled: document.getElementById('qzone-write-enabled').checked,
      events_enabled: document.getElementById('qzone-events-enabled').checked,
      replies_enabled: document.getElementById('qzone-replies-enabled').checked,
      autonomy_interactions_enabled: document.getElementById('qzone-autonomy-interactions').checked,
      watched_user_ids: document.getElementById('qzone-watched-users').value.split(/[,，]/).map(v => v.trim()).filter(Boolean),
      poll_interval_seconds: Number(document.getElementById('qzone-poll-interval').value),
      request_interval_seconds: Number(document.getElementById('qzone-request-interval').value),
      write_interval_seconds: Number(document.getElementById('qzone-write-interval').value),
      base_url: document.getElementById('qzone-base-url').value.trim(),
      access_token: document.getElementById('qzone-token').value.trim(),
      account_id: document.getElementById('qzone-account').value.trim(),
      allowed_char_ids: document.getElementById('qzone-characters').value.split(/[,，]/).map(v => v.trim()).filter(Boolean),
    });
    toast('空间设置已保存并热生效', 'ok');
    await loadQzoneSettings();
  } catch (error) { toast(error.message, 'err'); }
}

async function probeQzone() {
  try {
    const result = await api('POST', '/settings/qzone/probe', {});
    toast(result.code, result.ok ? 'ok' : 'err');
    await loadQzoneSettings();
  } catch (error) { toast(error.message, 'err'); }
}

async function loginQzoneCookie() {
  const input = document.getElementById('qzone-cookie');
  try {
    const result = await api('POST', '/settings/qzone/login-cookie', {cookie: input.value});
    toast(result.code, result.ok ? 'ok' : 'err');
    await loadQzoneSettings();
  } catch (error) { toast(error.message, 'err'); }
  finally { input.value = ''; }
}

async function syncQzoneNapcatCookie() {
  try {
    const result = await api('POST', '/settings/qzone/sync-napcat-cookie', {});
    toast(result.code, result.ok ? 'ok' : 'err');
    await loadQzoneSettings();
  } catch (error) { toast(error.message, 'err'); }
}

// This form never reads back credentials. Rotation is staged against a new topic.
function loadMobileRelaySettings() {
  const root = document.getElementById('mobile-relay');
  if (!root) return;
  if (root._relayRefresh) return root._relayRefresh();
  const field = name => document.getElementById('mr-' + name);
  const button = name => root.querySelector('[data-mr="' + name + '"]');
  const msg = name => t('mobile_relay.' + name);
  const clear = () => { field('read').value = ''; field('publish').value = ''; };
  const notice = text => { field('result').textContent = text; };
  let state, busy = false;
  function render(data) {
    state = data;
    clear();
    const draft = Boolean(data.editable && data.pending_topic);
    const current = Boolean(data.topic);
    const legacy = data.source === 'legacy';
    field('legacy').hidden = !legacy;
    field('state').textContent = [
      data.character, data.source === 'operator' ? msg('operator') : '', msg(data.state)
    ].filter(Boolean).join(' · ');
    field('current').hidden = !current;
    field('origin').value = data.base_url || '';
    field('topic').value = data.topic || '';
    field('draft').hidden = !draft;
    field('pending').value = data.pending_topic || '';
    field('base').value = data.base_url || '';
    field('time').hidden = !draft && !current;
    field('expiry').readOnly = !data.editable;
    const end = new Date(data.expires_at * 1000);
    field('expiry').value = current && !draft && Number.isFinite(+end)
      ? new Date(+end - end.getTimezoneOffset()*60000).toISOString().slice(0,19) : '';
    button('prepare').textContent = msg(current ? 'rotate' : 'prepare');
    button('prepare').hidden = !data.editable || draft;
    button('renew').hidden = !data.editable || draft || !current;
    button('revoke').hidden = !data.editable || !current;
    button('save').hidden = button('cancel').hidden = !draft;
    if (legacy) return loadRelaySettings();
  }
  async function update(data) {
    // Neither the bearer nor the write-only form may follow a redirect.
    const response = await fetch('/settings/relay/mobile', {
      method:'PUT', mode:'same-origin', redirect:'error', cache:'no-store',
      headers:authHeaders(), body:JSON.stringify(data)
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error('HTTP ' + response.status + (error.detail === 'invalid_expiry' ? ' invalid_expiry' : ''));
    }
    return response.json();
  }
  async function run(action) {
    if (busy) return;
    const refresh = action === 'refresh';
    if (!refresh && (!state?.editable || button(action).hidden)) return;
    notice('');
    if (location.protocol !== 'https:' || BASE !== location.origin) {
      if (BASE === location.origin) MobileWake.load();
      clear();
      field('state').textContent = msg('secure');
      if (refresh && BASE === location.origin) {
        try {
          const legacy = await api('GET', '/settings/relay');
          field('legacy').hidden = Boolean(legacy.managed);
          if (!legacy.managed) await loadRelaySettings();
        } catch (_) { field('legacy').hidden = true; }
      }
      return;
    }
    const data = {action, version:state?.version};
    if (action === 'save' || action === 'renew') {
      if (action === 'save') {
        for (const id of ['base','read','publish']) if (!field(id).reportValidity()) return;
        data.base_url = field('base').value.trim();
        data.read_token = field('read').value;
        data.publish_token = field('publish').value;
      }
      if (!field('expiry').reportValidity()) return;
      data.expires_at = Math.floor(new Date(field('expiry').value).getTime()/1000);
      if (!(data.expires_at > Date.now()/1000)) return notice(msg('date'));
      if (action === 'save' && state.topic && !window.confirm(msg('replacement'))) return;
    }
    if (action === 'revoke' && !window.confirm(msg('confirm'))) return;
    busy = true;
    clear();
    const controls = root.querySelectorAll('button,input');
    controls.forEach(el => { el.disabled = true; });
    if (refresh) field('state').textContent = msg('loading');
    try {
      const result = refresh ? await api('GET', '/settings/relay/mobile') : await update(data);
      await render(result);
      MobileWake.load();
      if (['save','renew','revoke'].includes(action)) notice(msg('saved'));
    } catch (err) {
      if (refresh) {await render({state:'error'}); MobileWake.load();}
      else if (err.message.startsWith('HTTP 409')) notice(msg('denied'));
      else if (err.message.startsWith('HTTP 422')) notice(msg(err.message.includes('invalid_expiry') ? 'date' : 'bad'));
      else notice(msg('failed'));
    } finally {
      busy = false;
      controls.forEach(el => { el.disabled = false; });
      if (!refresh) field(action === 'prepare' ? 'pending' : 'state').focus({preventScroll:true});
    }
  }
  root.addEventListener('click', event => {
    const control = event.target.closest('[data-mr]');
    if (control) run(control.dataset.mr);
  });
  root.addEventListener('focusin', event => {
    if (event.target.readOnly && event.target.type === 'text') event.target.select();
  });
  root._relayRefresh = () => run('refresh');
  return root._relayRefresh();
}

function renderQQSocialRooms(rows) {
  const root = document.getElementById('qq-social-rooms');
  if (!root) return;
  root.replaceChildren();
  if (!Array.isArray(rows) || !rows.some(row => row.configured !== 'private')) {
    root.textContent = t('social.qq.empty', '未接入 · 没有已授权的社交收件群');
    return;
  }
  const states = {simulation:'模拟', live:'正式发送', receive_only:t('social.qq.receive', '只收不发'), disabled:t('social.qq.off', '已关闭'), unbound:t('social.qq.unbound', '未绑定'), unauthorized:t('social.qq.denied', '未授权'),
    muted:t('social.qq.muted', '已停连'), disconnected:t('social.qq.lost', '连接不可用'), unsubscribed:t('social.qq.missing', '缺少事件订阅'), invalid:t('social.qq.invalid', '配置无效')};
  const modes = {mentions:t('social.qq.at', '仅点名'), text:t('social.qq.text', '普通文本'), off:t('social.qq.closed', '关闭')};
  for (const row of rows) {
    if (row.configured === "private") continue;
    const line = document.createElement('p');
    const source = row.platform === 'qq_official' ? t('social.qq.official', 'QQ 官方') : t('social.qq.bridge', 'OneBot 第三方桥');
    const visibility = row.visibility === 'mentions' ? t('social.qq.partial', '仅能看到送达的点名，普通消息不可见')
      : row.visibility === 'text' ? t('social.qq.full', '可收授权范围内的群文本') : t('social.qq.unavailable', '当前不可收件');
    const last = row.last == null ? t('social.qq.never', '暂无交付') : new Date(row.last * 1000).toLocaleString();
    line.textContent = [source, row.account, t('social.qq.group', '群 ') + row.group, modes[row.configured] || t('social.qq.unknown', '未知'),
      row.bound ? t('social.qq.bound', '已绑定') : t('social.qq.unbound', '未绑定'), states[row.state] || t('social.qq.unusable', '不可用'), visibility, t('social.qq.last', '最近交付 ') + last].join(' · ');
    root.append(line);
  }
}


const qqLimitFields = ['owner', 'guest', 'group', 'groups'];
const qqProfileFields = ['traits', 'style', 'interests', 'stance'];

function showQQPolicy(clients) {
  const profile = clients.qq_profile || {};
  const role = document.getElementById('qq-profile-role');
  role.dataset.character = profile.character || '';
  role.textContent = profile.character || t('social.qq.noRole', '未选择角色');
  for (const field of qqProfileFields) {
    const input = document.getElementById('qq-profile-' + field);
    input.value = profile[field] || '';
    input.disabled = !profile.character;
  }
  const limits = [];
  for (const field of qqLimitFields) {
    const value = clients.qq_limits?.[field];
    document.getElementById('qq-limit-' + field).value = value ?? '';
    if (value) limits.push(t('social.qq.limit.' + field, field) + ' ' + value);
  }
  document.getElementById('qq-limit-state').textContent =
    [t('social.qq.current', '已保存额度'), limits.join(' / ') || t('social.qq.unset', '未设额外额度'),
      clients.clients.qq.effective_state].filter(Boolean).join(' · ');
}

async function saveQQPolicy() {
  const body = {qq_limits: {}};
  for (const field of qqLimitFields) {
    const input = document.getElementById('qq-limit-' + field);
    if (!input.reportValidity()) return;
    if (input.value) body.qq_limits[field] = input.valueAsNumber;
  }
  const character = document.getElementById('qq-profile-role').dataset.character;
  if (character) {
    body.qq_profile = {character};
    for (const field of qqProfileFields) {
      body.qq_profile[field] = document.getElementById('qq-profile-' + field).value;
    }
  }
  try {
    const clients = await api('PUT', '/settings/clients', body);
    showQQPolicy(clients);
    renderQQGuard(clients.qq_guard);
    toast(t('social.qq.saved', '已保存，后续发送使用新设置'), 'ok');
  } catch (error) { toast(error.message, 'err'); }
}

function renderQQGuard(guard) {
  const root = document.getElementById('qq-guard');
  if (!root) return;
  root.replaceChildren();
  if (!guard) {
    root.textContent = t('social.qq.noAccount', '未核实桥接账号，禁止发送');
    return;
  }
  const reasons = {
    risk: t('social.qq.riskStop', '账号风险或验证'),
    manual: t('social.qq.manual', '手动停发'),
    group: t('social.qq.groupStop', '群禁言或已移出'),
    refused: t('social.qq.refused', '对方拒收'),
    rate: t('social.qq.rate', '平台限流'),
    unclassified: t('social.qq.unclassified', '未识别的平台拒绝'),
  };
  reasons.format = t('social.qq.format', '格式拒绝，仅本次失败');
  reasons.rate_pending = t('social.qq.rate_pending', '平台限流，未提供恢复时间，待核实');
  reasons.duplicate = t('social.qq.duplicate', '同一事件已处理');
  reasons.paused = t('social.qq.paused', '停发或旧请求已撤销');
  reasons.unknown = t('social.qq.deliveryUnknown', '结果未知，不自动重发');
  reasons.cancelled = t('social.qq.cancelled', '已撤销');
  reasons.failed = t('social.qq.failed', '投递失败');
  for (const field of qqLimitFields) {
    reasons['quota_' + field] = t('social.qq.quota', '已达自设分钟额度') + ' · ' + t('social.qq.limit.' + field, field);
  }
  function button(label, action, target = '') {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'btn btn-ghost';
    el.textContent = label;
    el.addEventListener('click', async () => {
      const verified = action === 'resume';
      if (verified && !window.confirm(t('social.qq.verify', '已人工核实限制解除？恢复不会重发旧消息。'))) return;
      el.disabled = true;
      try {
        renderQQGuard(await api('POST', '/settings/clients/qq-guard',
          {account: guard.account, action, target, verified}));
      } catch (error) { toast(error.message, 'err'); el.disabled = false; }
    });
    root.append(el);
  }
  root.append('OneBot ' + guard.account + ' · ' + t('social.qq.blockCount', '拦截次数') + ' ' + guard.denied + ' ');
  if (!guard.stops.some(s => !s.target)) button(t('social.qq.stop', '立即停发'), 'pause');
  for (const stop of guard.stops) {
    const line = document.createElement('div');
    line.textContent = [stop.target || guard.account, reasons[stop.reason] || stop.reason,
      stop.until ? new Date(stop.until * 1000).toLocaleString() : t('social.qq.verifyWait', '核实解除后恢复')].join(' · ');
    root.append(line);
    if (!stop.until) button(t('social.qq.resume', '核实后恢复'), 'resume', stop.target);
  }
  for (const event of guard.outcomes || []) {
    const line = document.createElement('div');
    line.textContent = [t('social.qq.lastIssue', '最近未送达记录'), event.target, reasons[event.reason] || event.reason,
      new Date(event.at * 1000).toLocaleString()].join(' · ');
    root.append(line);
  }
}
