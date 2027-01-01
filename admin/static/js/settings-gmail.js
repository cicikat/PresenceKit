function gmailError(error) {
  const code = _setupErrMsg(error);
  return t('gmail.error.' + code, code);
}

async function loadSetupGmailOAuth() {
  const field = id => document.getElementById('setup-gmail-' + id);
  const mounted = field('client-id');
  if (!mounted) return;
  const state = await api('GET', '/settings/gmail/oauth/config');
  if (!mounted.isConnected) return;
  field('client-id').value = state.client_id || '';
  field('client-secret').value = '';
  field('redirect-uri').value = state.redirect_uri || '';
  field('secret-state').textContent = state.client_secret_set
    ? t('common.configured', '已配置') : t('common.not_configured', '未配置');
  field('oauth-status').textContent = state.configured
    ? t('common.configured', '已配置') : t('common.not_configured', '未配置');
  field('oauth-source').textContent = t('gmail.oauth.source', '当前来源：{source} · 版本：{revision}', {
    source: t('gmail.oauth.source.' + state.source, state.source), revision: state.credential_revision || '—',
  });
}

function setupGmailOAuthBody() {
  const field = id => document.getElementById('setup-gmail-' + id);
  if (!field('client-id').reportValidity() || !field('redirect-uri').reportValidity()) return null;
  return {client_id: field('client-id').value.trim(), client_secret: field('client-secret').value,
    redirect_uri: field('redirect-uri').value.trim()};
}

async function saveSetupGmailOAuth() {
  const body = setupGmailOAuthBody();
  if (!body) return;
  const button = document.getElementById('setup-gmail-oauth-save');
  button.disabled = true;
  button.textContent = t('gmail.oauth.saving', '正在保存…');
  try {
    await api('PUT', '/settings/gmail/oauth/config', body);
    document.getElementById('setup-gmail-client-secret').value = '';
    await loadSetupGmailOAuth();
    await loadSetupGmail();
    toast(t('gmail.oauth.saved', 'OAuth 配置已保存，请测试连接或授权'), 'ok');
  } catch (e) {
    toast(t('gmail.oauth.failed', 'OAuth 配置操作失败：{error}', {error: gmailError(e)}), 'err');
  } finally {
    body.client_secret = '';
    button.disabled = false;
    button.textContent = t('common.save', '保存');
  }
}

async function validateSetupGmailOAuth() {
  const body = setupGmailOAuthBody();
  if (!body) return;
  try {
    await api('POST', '/settings/gmail/oauth/config/validate', body);
    toast(t('gmail.oauth.valid', '格式有效；尚未验证 Google 授权'), 'ok');
  } catch (e) {
    toast(t('gmail.oauth.failed', 'OAuth 配置操作失败：{error}', {error: gmailError(e)}), 'err');
  } finally {
    body.client_secret = '';
  }
}

async function copySetupGmailCallback() {
  try {
    const state = await api('GET', '/settings/gmail/oauth/config');
    if (!state.configured) throw new Error(t('gmail.state.not_configured', '配置未完成'));
    await navigator.clipboard.writeText(state.redirect_uri);
    toast(t('gmail.oauth.copied', '已复制当前有效回调地址'), 'ok');
  } catch (e) {
    toast(t('gmail.oauth.failed', 'OAuth 配置操作失败：{error}', {error: gmailError(e)}), 'err');
  }
}

const gmailViews = new WeakMap();

function setupGmailView() {
  const field = id => document.getElementById('setup-gmail-' + id);
  const mounted = field('status');
  if (!mounted) return null;
  if (!gmailViews.has(mounted)) {
    gmailViews.set(mounted, {field, mounted, request: 0, pendingRequest: 0, busy: false, state: null});
    field('email').addEventListener('input', () => renderSetupGmailActions(gmailViews.get(mounted)));
  }
  return gmailViews.get(mounted);
}

function renderSetupGmailActions(view) {
  const {field, state, busy} = view;
  const connected = !!state?.connected;
  const boundEmail = connected ? state.email : '';
  const editable = !!state?.configured && !state.bound_elsewhere;
  const replacing = connected && !!field('email').value.trim() &&
    field('email').value.trim().toLowerCase() !== boundEmail.toLowerCase();
  field('current').hidden = !connected;
  field('current-email').textContent = boundEmail;
  field('binding').hidden = !editable;
  field('connect').disabled = busy || !editable;
  field('connect').textContent = replacing ? t('gmail.replace', '更换 Gmail')
    : connected ? t('gmail.reauthorize', '重新授权') : t('gmail.connect_new', '连接 Gmail');
  field('email').disabled = busy;
  field('consent').disabled = busy;
  field('test').hidden = !connected;
  field('disconnect').hidden = !connected;
  field('sync-settings').hidden = !connected;
  for (const id of ['test', 'disconnect', 'save', 'refresh']) field(id).disabled = busy;
}

async function runSetupGmailAction(view, action) {
  if (!view || view.busy || !view.state) return;
  view.busy = true;
  view.request++;
  renderSetupGmailActions(view);
  try {
    return await action();
  } finally {
    view.busy = false;
    if (view.mounted.isConnected) renderSetupGmailActions(view);
  }
}

async function loadSetupGmail() {
  const view = setupGmailView();
  if (!view) return;
  const {field, mounted} = view;
  void loadExternalSocial(field('social'), 'gmail');
  const request = ++view.request;
  try {
    const state = await api('GET', '/settings/gmail');
    if (!mounted.isConnected || request !== view.request) return;
    const previous = view.state;
    const changed = !previous || state.char_id !== previous.char_id
      || state.email !== previous.email || state.connected !== previous.connected
      || state.bound_elsewhere !== previous.bound_elsewhere;
    view.state = state;
    view.pendingRequest++;
    if (changed) {
      field('email').value = state.connected ? state.email : '';
      field('consent').checked = false;
      field('pending-items').replaceChildren();
    }
    mounted.textContent = state.bound_elsewhere ? t('gmail.bound_elsewhere', '邮箱已绑定到其他角色')
      : t('gmail.state.' + state.token_state, state.token_state);
    renderSetupGmailActions(view);
    const oauth = document.getElementById('mail-oauth-card');
    if (!state.configured && !previous && oauth) oauth.open = true;
    field('sync').checked = !!state.sync_enabled;
    field('interval').value = state.sync_interval_seconds;
    const scopes = (state.scopes || []).map(scope => scope.split('/').pop()).join('、');
    const lastSync = state.last_sync_at ? new Date(state.last_sync_at * 1000).toLocaleString() : '—';
    const retry = state.sync_retry_at ? new Date(state.sync_retry_at * 1000).toLocaleString() : '';
    field('detail').textContent = [
      state.bound_elsewhere ? t('gmail.switch_role_to_disconnect', '此实例一次只绑定一个邮箱。请切换到原角色断开后再连接。') : '',
      scopes ? t('gmail.scopes', '授权范围 {value}', {value: scopes}) : '',
      state.connected ? t(state.sync_effective ? 'gmail.sync_on' : 'gmail.sync_off', state.sync_effective ? '同步已启用' : '同步未生效') : '',
      state.connected ? t('gmail.last_sync', '上次成功同步 {value}', {value: lastSync}) : '',
      state.error ? gmailError(state.error) : '',
      state.sync_error ? t('gmail.sync_error', '同步错误 {value}', {value: gmailError(state.sync_error)}) : '',
      retry ? t('gmail.retry', '下次尝试 {value}', {value: retry}) : '',
    ].filter(Boolean).join(' · ');
    field('pending-status').hidden = !state.mailbox_identity_valid;
    field('pending-status').textContent = state.pending_count == null ? '' : [
      t('gmail.pending.count', '待处理 {pending} · 近期已处理 {handled}', {
        pending: state.pending_count, handled: state.handled_count_recent,
      }),
      state.pending_sync_state === 'mailbox_unavailable' ? t('gmail.pending.unavailable', '邮箱暂不可用') : '',
      state.overflow ? t('gmail.pending.overflow', '待办已满，同步保留进度并等待可用容量') : '',
    ].filter(Boolean).join(' · ');
    const pending = field('pending');
    pending.hidden = !state.mailbox_identity_valid;
    pending.ontoggle = () => {
      if (pending.open && !pending.hidden) void loadSetupGmailPending();
    };
    if (pending.open && !pending.hidden) await loadSetupGmailPending();
    else field('pending-items').replaceChildren();
    if (!mounted.isConnected || request !== view.request) return;
    field('unknown').hidden = !state.unknown_delivery_count;
    field('unknown-ids').textContent = (state.unknown_deliveries || [])
      .map(row => row.message_id).join(' · ');
  } catch (e) {
    if (mounted.isConnected && request === view.request) mounted.textContent = t('gmail.load_failed', '读取 Gmail 状态失败 {error}', {error: gmailError(e)});
  }
}

async function loadSetupGmailPending(cursor = '') {
  const view = setupGmailView();
  if (!view?.state?.mailbox_identity_valid) return;
  const request = ++view.pendingRequest;
  const list = view.field('pending-items');
  const next = view.field('pending-next');
  list.replaceChildren();
  next.hidden = true;
  try {
    const page = await api('GET', '/settings/gmail/pending?cursor=' + encodeURIComponent(cursor));
    if (!list.isConnected || request !== view.pendingRequest) return;
    for (const item of page.items) {
      const row = document.createElement('li');
      const status = t('gmail.pending.' + item.status, item.status);
      const timestamp = new Date(item.first_seen_at * 1000).toLocaleString();
      const unavailable = item.availability === 'unavailable'
        ? ' · ' + t('gmail.pending.message_unavailable', '邮件已移出收件箱或不可读取') : '';
      row.textContent = status + ' · ' + timestamp + unavailable + ' ';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-ghost btn-sm';
      button.textContent = item.status === 'pending'
        ? t('gmail.pending.mark', '标记已处理') : t('gmail.pending.reopen', '重新打开');
      button.onclick = async () => {
        if (!list.isConnected || request !== view.pendingRequest || view.busy) return;
        button.disabled = true;
        try {
          await api('PUT', '/settings/gmail/pending', {
            pending_id: item.pending_id, revision: item.revision, handled: item.status === 'pending',
            expected_char_id: view.state.char_id,
          });
          await loadSetupGmail();
        } catch (e) {
          toast(t('gmail.load_failed', '读取 Gmail 状态失败 {error}', {error: gmailError(e)}), 'err');
          await loadSetupGmailPending(cursor);
        }
      };
      row.append(button);
      list.append(row);
    }
    if (!page.items.length) {
      const row = document.createElement('li');
      row.textContent = t('gmail.pending.empty', '暂无本地待办记录');
      list.append(row);
    }
    next.hidden = !page.next_cursor;
    next.onclick = () => loadSetupGmailPending(page.next_cursor);
  } catch (e) {
    if (!list.isConnected || request !== view.pendingRequest) return;
    const row = document.createElement('li');
    row.textContent = t('gmail.load_failed', '读取 Gmail 状态失败 {error}', {error: gmailError(e)});
    list.append(row);
  }
}

async function connectSetupGmail() {
  const view = setupGmailView();
  if (!view?.state?.configured || view.state.bound_elsewhere || view.busy) return;
  const emailInput = view.field('email');
  const email = emailInput.value.trim();
  if (!email || !emailInput.reportValidity()) {
    toast(t('gmail.enter_email', '请填写角色的 Google 邮箱'), 'err');
    return;
  }
  if (!view.field('consent').checked) {
    toast(t('gmail.confirm_consent', '请确认模型服务处理说明'), 'err');
    return;
  }
  const replacing = view.state.connected && email.toLowerCase() !== view.state.email.toLowerCase();
  if (replacing && !window.confirm(t('gmail.replace_confirm',
    '新邮箱验证成功后才会换绑，并撤销旧邮箱授权。继续？'))) return;
  const popup = window.open('about:blank', '_blank');
  if (!popup) {
    toast(t('gmail.allow_popup', '请允许浏览器打开授权窗口'), 'err');
    return;
  }
  popup.opener = null;
  await runSetupGmailAction(view, async () => {
    try {
      const result = await api('POST', '/settings/gmail/oauth/start', {
        email, model_processing_consent: true, replace_existing: replacing,
        expected_char_id: view.state.char_id,
      });
      popup.location.replace(result.authorization_url);
      const until = Date.now() + 600000;
      const timer = window.setInterval(() => {
        if (!view.mounted.isConnected || popup.closed || Date.now() >= until) {
          window.clearInterval(timer);
          if (view.mounted.isConnected && !view.busy) void loadSetupGmail();
        }
      }, 750);
    } catch (e) {
      popup.close();
      toast(t('gmail.connect_failed', '无法启动授权 {error}', {error: gmailError(e)}), 'err');
      await loadSetupGmail();
    }
  });
}

async function testSetupGmail() {
  const view = setupGmailView();
  if (!view?.state?.connected) return;
  await runSetupGmailAction(view, async () => {
    try {
      await api('POST', '/settings/gmail/test', {expected_char_id: view.state.char_id});
      toast(t('gmail.test_ok', 'Google 邮箱授权有效'), 'ok');
    } catch (e) {
      toast(t('gmail.test_failed', '测试连接失败 {error}', {error: gmailError(e)}), 'err');
    }
    await loadSetupGmail();
  });
}

async function disconnectSetupGmail() {
  const view = setupGmailView();
  if (!view?.state?.connected || view.busy) return;
  if (!window.confirm(t('gmail.disconnect_confirm', '断开此角色的 Google 邮箱，并请求撤销 Google 授权？'))) return;
  await runSetupGmailAction(view, async () => {
    try {
      const result = await api('POST', '/settings/gmail/disconnect', {
        expected_char_id: view.state.char_id, expected_email: view.state.email,
      });
      toast(result.result === 'local_disconnect_upstream_unconfirmed'
        ? t('gmail.disconnect_local', '本地已断开，请在 Google 账号中手动撤销授权') : t('gmail.disconnected', '邮箱已断开'), 'ok');
    } catch (e) {
      toast(t('gmail.disconnect_failed', '断开失败 {error}', {error: gmailError(e)}), 'err');
    }
    await loadSetupGmail();
  });
}

async function saveSetupGmailSync() {
  const view = setupGmailView();
  if (!view?.state?.connected || !view.field('interval').reportValidity()) return;
  await runSetupGmailAction(view, async () => {
    try {
      await api('PUT', '/settings/gmail/sync', {
        enabled: view.field('sync').checked, interval_seconds: Number(view.field('interval').value),
        expected_char_id: view.state.char_id,
      });
      toast(t('gmail.sync_saved', '同步设置已保存'), 'ok');
    } catch (e) {
      toast(t('gmail.sync_failed', '保存同步设置失败 {error}', {error: gmailError(e)}), 'err');
    }
    await loadSetupGmail();
  });
}
