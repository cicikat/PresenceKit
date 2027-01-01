async function loadExternalSocial(root, kind) {
  if (!root) return;
  const en = document.documentElement.lang.startsWith('en');
  const tr = (zh, english) => en ? english : zh;
  const url = '/settings/social/external/' + kind;
  let data;
  try { data = await api('GET',url); }
  catch { root.textContent = tr('渠道状态不可用，请检查管理权限','Check admin access'); return; }
  const cfg = data.settings;
  if (!cfg) return;
  const open = root.querySelector('details')?.open;
  root.replaceChildren();
  function add(parent, tag, caption='', cls='') {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = caption;
    parent.append(el);
    return el;
  }
  function button(parent, caption, fn, primary=false) {
    const el = add(parent,'button',caption,primary ? 'btn btn-primary' : 'btn btn-ghost');
    el.type = 'button';
    el.addEventListener('click',fn);
    return el;
  }
  function field(parent, key, caption, value, type='checkbox') {
    const check = type==='checkbox';
    const label = add(parent,'label','',check?'checkbox-row':'field');
    if (!check) add(label,'span',caption);
    const el = add(label,'input');
    el.type = type;
    el.name = key;
    if (check) { el.checked = !!value; add(label,'span',caption); }
    else el.value = value ?? '';
    if (type==='password') el.autocomplete = 'new-password';
    return el;
  }
  const names = {gmail:tr('邮件阅读与回信','Mail reading and replies'),zone:tr('动态选择与互动','Feed choices'),telegram:tr('Telegram 群与话题','Telegram groups and topics')};
  const states = {inactive:'服务未启动',disabled:'未启用',ready:'就绪',connected:'已连接',connecting:'连接中',
    check_mailbox_sync:'请核对绑定邮箱及同步开关',check_space_binding:'请核对空间账号、授权角色和自动扫描',
    mail_unavailable:'邮件暂不可用',reply_unavailable:'缺少有效回信目标',outcome_unknown:'投递结果未知',
    thread_changed:'线程已有新消息',manual_review_required:'需核实发件人或线程',reply_revoked:'回信授权有变化',
    correspondence_paused:'已处理过相同来信',telegram_409:'更新接收冲突，请核对 Webhook 或其他轮询',telegram_401:'密钥无效',telegram_403:'群权限不足',
    telegram_429:'等待平台限流解除',read:'已阅读',draft:'草稿待定',sent:'已确认回信',confirmed:'已确认',failed:'失败'};
  const panel = add(root,'details','','pk-detail-support');
  panel.open = !!open;
  add(panel,'summary',[names[kind],data.character,en ? data.state : states[data.state] || data.state].join(' · '));
  const main = add(panel,'div','','form-row col-3');
  const flags = {};
  function check(key,zh,english) { flags[key]=field(main,key,tr(zh,english),cfg[key]); }
  check('enabled','启用自主阅读','Enable social reading');
  const yes = flag => flag ? tr('可用','On') : tr('未生效','Off');
  const split = input => input.value.trim().split(/[,，\s]+/).filter(Boolean);
  const payload = {};
  if (kind==='gmail') {
    check('summary','允许委托摘要','Allow summaries');
    check('memory','允许笔友记忆','Remember correspondents');
    check('draft','允许本地起草','Allow local drafts');
    check('reply','允许原线程回信','Reply in thread');
    const contacts = field(panel,'contacts',tr('已核实的人工发信地址（逗号分隔）','Verified human correspondents (comma separated)'),(cfg.contacts||[]).join(', '),'text');
    payload.contacts = () => split(contacts);
    add(panel,'p',tr('记忆和回信需要地址已确认、发件域通过 Gmail 的 DMARC 验证，且为直接人工来信。草稿仅保留在本次邮箱会话。关闭后恢复原有待办提醒，不改云端已读。','Memory and replies require verified direct human mail. Disabling restores reminders without changing cloud read state.'),'muted');
    add(panel,'p',[tr('读取 ','Read ')+yes(data.read),tr('回信 ','Reply ')+yes(data.send),tr('草稿 ','Drafts ')+data.drafts,tr('已回 ','Replied ')+data.replied].join(' · '));
  } else if (kind==='zone') {
    check('memory','记住选择的动态','Remember selected posts');
    check('like','允许自主点赞','Allow likes');
    check('comment','允许自主评论','Allow comments');
    add(panel,'p',tr('启用后从动态列表选择阅读，关闭后恢复原空间机会。先保存下方账号、扫描与互动权限。','Choose what to read from the feed. Disable to restore existing opportunities. Save bridge permissions below first.'),'muted');
    add(panel,'p',[data.account || tr('未绑定','Not bound'),data.bridge,tr('关注 ','Watching ')+(data.watch||[]).join(', '),
      tr('读取 ','Read ')+yes(data.read),tr('点赞 ','Like ')+yes(data.like),tr('评论 ','Comment ')+yes(data.comment)].join(' · '));
  } else {
    const token = field(main,'token',data.token_configured ? tr('密钥已保存，留空保留','Token saved, blank to keep') : 'Bot Token','','password');
    const owner = field(main,'owner',tr('已核实的主用户 Telegram ID','Verified owner Telegram ID'),cfg.owner,'text');
    check('clear_token','清除密钥（先停用）','Clear token when disabled');
    payload.token = () => token.value || null;
    payload.owner = () => owner.value.trim() ? Number(owner.value) : null;
    add(panel,'p',[data.account || tr('等待校验登录','Awaiting login'),data.privacy==null ? '' : data.privacy ?
      tr('隐私模式开启，普通消息可能不可见','Privacy mode on, ordinary messages may be missing') :
      tr('隐私模式关闭，仍按订阅收件','Privacy mode off, subscriptions apply')].filter(Boolean).join(' · '));
    const list = add(panel,'div');
    const rows = new Map();
    function group(g) {
      const box = add(list,'div','','form-row col-3');
      const chat = field(box,'chat',tr('群号（负数）','Negative chat ID'),g.chat,'text');
      const name = field(box,'label',tr('群名称','Group name'),g.label,'text');
      const topics = field(box,'topics',tr('话题编号，逗号分隔，空为全部','Topic IDs, blank for all'),(g.topics||[]).join(', '),'text');
      const ordinary = field(box,'ordinary',tr('接收普通文本','Ordinary text'),g.ordinary);
      const summary = field(box,'summary',tr('允许摘要','Summaries'),g.summary);
      const reply = field(box,'reply',tr('允许原话题正式回复','Live topic replies'),g.reply);
      const v = data.rooms?.[g.chat];
      add(box,'p',v ? [v.visibility,v.state,...v.stops].join(' · ') : tr('未确认群权限','Group rights unverified'),'muted');
      button(box,tr('移除群','Remove group'),()=>{ rows.delete(box); box.remove(); });
      rows.set(box,()=>({chat:Number(chat.value), label:name.value, topics:split(topics).map(Number),
        ordinary:ordinary.checked,summary:summary.checked,reply:reply.checked}));
    }
    (cfg.groups||[]).forEach(group);
    button(panel,tr('添加 Telegram 群','Add Telegram group'),()=>group({}));
    payload.groups = () => [...rows.values()].map(fn=>fn());
  }
  const actions = add(panel,'div','','pk-detail-actions');
  const save = button(actions,tr('保存渠道设置','Save channel settings'),async ()=>{
    save.disabled = true;
    const settings = Object.fromEntries(Object.entries(flags).map(([k,v])=>[k,v.checked]));
    for (const [k,read] of Object.entries(payload)) settings[k]=read();
    try {
      await api('PUT',url,{character:data.character,revision:data.revision,settings});
      await loadExternalSocial(root,kind);
      toast(tr('渠道设置已保存','Channel settings saved'),'ok');
    } catch(error) { toast(error.message,'err'); }
    finally { save.disabled=false; }
  },true);
  button(actions,tr('刷新生效状态','Refresh status'),()=>loadExternalSocial(root,kind));
}
