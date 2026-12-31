async function loadQQSubscriptions(root, review) {
  if (!root) return;
  try {
    const data = await api('GET','/settings/social/qq');
    renderQQSubscriptions(root, data, review);
  } catch (err) { root.textContent = err.message; }
}

function renderQQSubscriptions(root, data, review) {
  const en = document.documentElement.lang.startsWith('en');
  const tr = (zh, english) => en ? english : zh;
  const add = (parent, tag, text = '', cls = '') => {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = cls;
    parent.append(el);
    return el;
  };
  const button = (parent, text, onclick, primary = false) => {
    const el = add(parent, 'button', text, primary ? 'btn btn-primary' : 'btn btn-ghost');
    el.type = 'button';
    el.addEventListener('click', onclick);
    return el;
  };
  function field(parent, key, caption, value, options) {
    const label = add(parent, 'label', '', 'field');
    add(label, 'span', caption);
    const el = add(label, options ? 'select' : 'input');
    el.name = key;
    if (options) {
      for (const [id, name] of options) el.add(new Option(name, id));
    }
    el.value = value || '';
    return el;
  }
  function check(parent, key, text, checked) {
    const label = add(parent, 'label', '', 'checkbox-row');
    const el = add(label, 'input');
    el.type = 'checkbox';
    el.checked = Boolean(checked);
    el.name = key;
    add(label, 'span', text);
    return el;
  }
  root.replaceChildren();
  add(root,'h4',tr('会话接入 · ','Subscriptions · ') + (data.character || tr('未选择角色','No character')));
  add(root,'p',tr('仅添加已获授权的群或已确认好友。移除并保存后恢复原 QQ 分流。未送达的消息无法补读。主动发起需发送模式为 all，保存不会自动更改。','Add authorized groups or confirmed friends only. Removing a row restores legacy routing. Undelivered events cannot be read. Starting a topic requires all mode, which stays unchanged.'),'muted');
  const routes = {};
  const grid = add(root,'div','','form-row col-3');
  for (const [key,label] of [['decision',tr('阅读决策','Reading decisions')],['summary',tr('文本摘要','Text summaries')],['reply',tr('发言','Replies')]]) {
    const effective = data.effective[key];
    const options = [['',tr('跟随角色路由','Character route')], ...data.profiles.map(v => [v,v])];
    routes[key] = field(grid,key,label,data.routes[key],options);
    add(routes[key].parentNode,'small', effective?.effective_preset
      ? [effective.effective_profile,effective.effective_preset,effective.model].filter(Boolean).join(' / ')
      : tr('文本路由不可用','Text route unavailable'));
  }
  const states = {paused:'已暂停发送', live:'正式发送', simulation:'模拟发送', receive_only:'只收不发', unbound:'登录账号不匹配',
    disabled:'已停用', muted:'已停连', disconnected:'未连接', group_off:'群聊开关关闭', private_off:'外部联系人开关关闭',
    inactive:'未接入当前角色', text_route_unavailable:'文本路由不可用', contact_unavailable:'联系人已停用',
    'standalone-blocked':'独立运行模式'};
  const rows = new Map();
  const list = add(root,'div');
  function entry(row, state) {
    const direct = row.kind === 'private';
    const panel = add(list,'details','','pk-detail-support');
    panel.open = !state;
    add(panel,'summary',[(direct ? tr('好友','Friend') : tr('群','Group')),row.label,row.target,
      state ? (en ? state.state : states[state.state] || state.state) : tr('未保存','Unsaved')].filter(Boolean).join(' · '));
    const fields = add(panel,'div','','form-row col-3');
    const account = field(fields,'account',tr('桥登录账号','Bridge account'),row.account || data.account);
    const target = field(fields,'target',direct ? tr('好友 QQ','Friend ID') : tr('群号','Group ID'),row.target);
    for (const el of [account,target]) { el.required = true; el.pattern = '[1-9][0-9]*'; el.inputMode = 'numeric'; }
    const name = field(fields,'label',tr('会话名称','Name'),row.label);
    const visibility = !direct && field(fields,'visibility',tr('收件范围','Receive'),row.visibility || 'text',
      [['text',tr('桥送达的普通群文本','Delivered group text')],['mentions',tr('仅点名','Mentions only')]]);
    const delivery = field(fields,'delivery',tr('发送权限','Delivery'),row.delivery || 'receive_only',
      [['receive_only',tr('只收不发','Receive only')],['simulation',tr('模拟','Simulate')],['live',tr('正式发送','Live delivery')]]);
    const mode = !direct && field(fields,'participation',tr('参与方式','Participation'),row.participation || 'join',
      [['mentions',tr('只回应点名','Mentions')],['continue',tr('延续对话','Continue conversations')],['join',tr('自然接话','Join freely')]]);
    const watch = !direct && field(fields,'watch',tr('特别关注 QQ（逗号分隔）','Watch IDs (comma-separated)'),(row.watch || []).join(', '));
    const summary = !direct && check(panel,'summary',tr('允许委托文本摘要','Allow text summaries'),row.summary);
    const start = check(panel,'initiate',direct ? tr('允许主动私聊此人','Allow starting DMs with this friend') : tr('允许在此群主动开话题','Allow starting topics in this group'),row.initiate);
    function sync() {
      start.disabled = delivery.value === 'receive_only';
      if (mode) mode.disabled = start.disabled;
    }
    delivery.addEventListener('change',sync);
    sync();
    if (state) {
      const info = [en ? state.state : states[state.state] || state.state];
      if (row.initiate) info.push(state.initiate ? tr('主动已授权','Initiative enabled') : tr('主动未生效，检查 all 模式和授权','Initiative unavailable, check all mode and permission'));
      if (row.summary) info.push(state.summary ? tr('摘要可用','Summary available') : tr('摘要不可用，检查路由和授权','Check summary route and permission'));
      if (state.last) info.push(new Date(state.last * 1000).toLocaleString());
      add(panel,'p',info.join(' · '),'muted');
    }
    button(panel,tr('移除','Remove'),() => { rows.delete(panel); panel.remove(); });
    rows.set(panel, () => ({kind:row.kind,account:account.value.trim(),target:target.value.trim(),label:name.value,
      delivery:delivery.value, participation:mode ? mode.value : 'join', visibility:visibility ? visibility.value : 'text',
      summary:Boolean(summary && summary.checked), initiate:!start.disabled && start.checked,
      watch:watch ? watch.value.split(/[,，\s]+/).filter(Boolean) : []}));
  }
  data.entries.forEach((e,i) => entry(e,data.states[i]));
  const actions = add(root,'div','','pk-detail-actions');
  button(actions,tr('添加群','Add group'),()=>entry({kind:'group'}));
  button(actions,tr('添加好友','Add friend'),()=>entry({kind:'private'}));
  const save = button(actions,tr('保存会话与路由','Save subscriptions and routes'),async () => {
    for (const input of list.querySelectorAll('input')) {
      if (!input.checkValidity()) {
        input.closest('details').open = true;
        input.reportValidity();
        return;
      }
    }
    save.disabled = true;
    try {
      const result = await api('PUT','/settings/social/qq',{character:data.character,revision:data.revision,
        entries:[...rows.values()].map(read => read()),
        routes:Object.fromEntries(Object.entries(routes).map(([k,el]) => [k,el.value]))});
      renderQQSubscriptions(root, result, review);
      await loadSocialReview(review);
      const clients = await api('GET','/settings/clients');
      renderQQSocialRooms(clients.qq_social);
      toast(tr('会话与路由已保存','Subscriptions saved'),'ok');
    } catch (error) { toast(error.message,'err'); }
    finally { save.disabled = false; }
  },true);
  save.disabled = !data.character;
  if (data.error) add(root,'p',data.error,'muted');
}
