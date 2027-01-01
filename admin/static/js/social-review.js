// Operator-only metadata. No body preview or role actions.
let socialRequest = 0;
async function loadSocialReview(root, selected = '', notice = '') {
  if (!root) return;
  const request = ++socialRequest;
  const english = document.documentElement.lang.startsWith('en');
  const tr = (zh, en) => english ? en : zh;
  const labels = {metadata:'接触记录',contacts:'已核实的往来',private:'好友私聊',memory_saved:'已记录经历',memory_failed:'经历整理失败',
    result_cancelled:'发送前已拦截', cancelled:'已撤销', start_confirmed:'主动投递确认',start_failed:'主动投递失败',
    start_simulated:'模拟主动发起',start_unknown:'主动投递未确认',start_cancelled:'主动发起已取消',
    participated:'已参与',summary:'仅看摘要',received:'收件', shown:'已呈现选择', later:'稍后', clear:'清未读', clear_ordinary:'清普通未读',
    summary_requested:'委托摘要', summary_shown:'看过摘要', original:'展开原文', silent:'主动沉默',
    cancel:'取消', candidate:'候选', confirmed:'分段确认', failed:'分段失败', unknown:'结果未知',
    result_confirmed:'投递确认', result_failed:'投递失败', result_unknown:'投递未确认', skip:'略过',
    listen:'旁听', wait:'等待', reply:'回复意向', join:'接话意向', sent:'模拟发出', remember:'记住',
    leave:'离开', text:'普通文本', mentions:'仅点名', none:'不可见', disabled:'已关闭', simulation:'仅模拟', live:'正式发送', simulated:'模拟完成', result_simulated:'模拟完成', activity_failed:'活动执行失败', summary_failed:'摘要失败', draft_failed:'生成未完成', reply_unavailable:'当前无回复资格', decision_failed:'决策结果无效', context_changed:'上下文已更新', receive_only:'只收不发',
    disconnected:'未连接', unauthorized:'未授权', muted:'已暂停', unsubscribed:'缺少订阅', unbound:'未绑定'};
  const name = code => english ? code.replaceAll('_', ' ') : labels[code] || code;
  function add(parent, tag, text = '', cls = '') {
    const child = document.createElement(tag);
    child.textContent = text;
    child.className = cls;
    parent.append(child);
    return child;
  }
  function button(parent, label, action) {
    const b = add(parent, 'button', label, 'btn btn-ghost btn-sm');
    b.type = 'button';
    b.addEventListener('click', action);
  }
  root.replaceChildren();
  button(root, tr('刷新回放','Refresh activity'), () => loadSocialReview(root, selected));
  const status = add(root, 'p', tr('读取中…','Loading…'), 'muted');
  let data;
  try { data = await api('GET','/settings/social'); }
  catch { status.textContent = tr('无法读取，请检查管理权限。','Unavailable. Check admin access.'); return; }
  if (request !== socialRequest) return;
  const absent = tr('未接入','not connected');
  const mail = data.gmail;
  status.textContent = [notice, !data.rooms.some(r => r.platform.startsWith('qq') || r.platform === 'onebot') && 'QQ · '+absent,
    !data.rooms.some(r => r.platform === 'telegram') && 'Telegram · '+absent,
    'Gmail · '+(mail ? tr('待办 ','Pending ')+mail.pending+tr(' / 本地未读 ',' / local unread ')+mail.unread : absent),
    tr('空间写入配置 ','QZone write setting ')+(data.zone_write ? tr('开','on') : tr('关','off')),
    tr('论坛未排期','Forum unscheduled')].filter(Boolean).join('  ·  ');
  if (!data.rooms.length) add(root,'p',tr('请到「QQ · 回复范围 → 会话接入」核对当前角色、桥登录账号和订阅。连接成功后，这里会显示接收状态。','Open QQ scope → Subscriptions to check the character, bridge account and subscriptions. Connect to see activity.'));
  const linked = new Map();
  for (const r of data.rooms) for (const p of r.people) {
    if (!p.linked && !data.rooms.some(other => other !== r && other.people.some(peer => peer.person === p.person))) continue;
    if (!linked.has(p.person)) linked.set(p.person, []);
    linked.get(p.person).push(r.platform+' #'+r.label+tr(' 关注 / 往来 ',' Following / exchanges ')+p.following+' / '+p.exchange);
  }
  for (const [id, scopes] of linked) add(root,'p',id+' · '+scopes.join(' · '));
  for (const room of data.rooms) {
    const panel = add(root,'details','','pk-detail-support');
    panel.open = selected === room.label;
    const counts = room.counts;
    add(panel,'summary',[room.title || room.platform, '#'+room.label, name(room.state), name(room.visibility),
      tr('收件 ','Received ')+counts.received, tr('本地未读 ','Unread ')+room.unread, tr('关注未读 ','Watched unread ')+(room.watched_unread || 0)].join(' · '));
    if (room.configured === 'contacts') add(panel,'p',tr('这里只记录已核实的往来，读写权限在对应渠道设置中管理。','Verified contact history. Manage reading and delivery in channel settings.'),'muted');
    else add(panel,'p',tr('授权 ','Authorized ')+name(room.configured)+tr(' · 当前会话 · ',' · Current conversation · ')+
      (room.summary ? tr('允许专用文本摘要','Text summaries permitted') : tr('摘要停用或未授权','Summaries disabled or unavailable'))+
      (room.live_send ? tr(' · 正式发送已接入',' · Live delivery connected') : room.simulation ? tr(' · 允许模拟回复',' · Simulated replies permitted') : tr(' · 无回复权限',' · No reply grant')), 'muted');
    if (room.stops?.length) add(panel,'p',tr('暂停原因 ','Paused ')+room.stops.join(' · '));
    if (room.configured !== 'contacts' && room.visibility !== 'none') add(panel,'p',tr('可选择延后、略过、清未读、按来源读原文','Defer, skip, clear or open originals')+
      (room.summary && room.route ? tr('、委托文本摘要',' or request a text summary') : tr(' · 摘要不可用',' · Summaries unavailable')));
    const row = add(panel,'div','','form-row col-3');
    const managed = room.managed;
    const options = [['receiving',tr('收件','Receive')],['simulation',tr('允许模拟发送','Allow simulated delivery')],
      ['summaries',tr('允许摘要','Allow summaries')],['hours',tr('原文缓存小时，留空不定期清理','Cache hours, blank for no expiry')]];
    if (managed) {
      options.push(['diary',tr('允许角色选为本地日记候选','Allow local diary candidates')]);
      if (room.platform === 'onebot' && room.configured !== 'private') options.push(['share',tr('允许与已确认的发言人在私聊延续其公开话题','Continue approved public topics with the verified author in DMs')]);
    }
    const fields = {};
    for (const [key, label] of options) {
      const box = add(row,'label',label,key === 'hours' ? 'field' : 'checkbox-row');
      const input = fields[key] = add(box,'input');
      if (key === 'hours') Object.assign(input,{type:'number', min:1, value:room.settings.hours ?? ''});
      else Object.assign(input,{type:'checkbox', checked:room.settings[key]});
    }
    if (managed) {
      const label = add(row,'label',tr('角色选择记住的经历','Selected experiences'),'field');
      fields.memory = add(label,'select');
      for (const [value,text] of [['cache',tr('随原文缓存','Until source expiry')],['durable',tr('长期保留概述','Keep notes after expiry')],['off',tr('不保留经历','Do not retain')]]) add(fields.memory,'option',text).value = value;
      fields.memory.value = room.settings.memory;
      add(panel,'p',tr('仅长期概述可在原文到期后保留。关闭记忆会清除经历，关闭日记或话题延续会移除相应标记。私聊不会传回群里。','Only durable notes survive source expiry. Turning memory off clears notes. Disabling diary or sharing clears those flags. DMs stay private.'),'muted');
    }
    async function change(action, args, warning) {
      if (warning && !window.confirm(warning)) return;
      if (request !== socialRequest || panel.inert) return;
      panel.inert = true;
      try {
        const result = await api('POST','/settings/social',{room:room.id,action,...args});
        await loadSocialReview(root, room.label, tr('已更新，影响数量 ','Updated, affected ')+result.affected);
      } catch {
        await loadSocialReview(root, room.label, tr('操作未确认，请核对最新状态。','Change unconfirmed. Check current state.'));
      }
    }
    button(row,tr('保存会话设置','Save conversation settings'),() => {
      if (!fields.hours.reportValidity()) return;
      const settings = Object.fromEntries(Object.entries(fields).map(([k,v]) => [k,
        k === 'hours' ? (v.value ? v.valueAsNumber : null) : k === 'memory' ? v.value : v.checked]));
      const loss = (settings.hours && (!room.settings.hours || settings.hours < room.settings.hours)) ||
        (managed && ((settings.memory !== room.settings.memory && settings.memory !== 'durable') ||
          (room.settings.diary && !settings.diary) || (room.settings.share && !settings.share)));
      change('settings',{settings},loss && tr('将清除超期缓存或撤销对应的经历保留与使用权限，继续？','Clear expired cache or remove affected notes and permissions?'));
    });
    button(row,tr('清空本会话','Purge room'),() => change('purge',{},tr('删除本会话所有收件和关联记忆，保留防重放记录。继续？','Delete all room receipts and memories? Replay protection remains.')));
    add(panel,'p',Object.entries(counts).map(([k,v]) => name(k)+' '+v).join(' · '));
    const log = add(panel,'details');
    add(log,'summary',tr('最近决策与投递','Recent decisions and deliveries'));
    for (const e of room.timeline) {
      add(log,'div',[new Date(e.at*1000).toLocaleString(),'#'+e.seq,name(e.action),
        Math.round(e.duration*1000)+' ms',tr('调用 ','Calls ')+e.calls].join(' · '));
    }
    if (room.configured === 'contacts') row.remove();
    if (managed) {
      add(panel,'h4',tr('角色经历','Experiences'));
      if (!room.moments.length) add(panel,'p',tr('暂无保留经历。清未读不会写入记忆。','No notes yet. Clearing unread creates no memories.'),'muted');
      for (const m of room.moments) {
        const note = add(panel,'div','','pk-detail-actions');
        add(note,'span',['#'+m.source,m.person,name(m.mode),m.permanent ? tr('长期','Durable') : tr('随缓存','Cached'),
          m.diary && tr('日记候选','Diary candidate'),m.shared && tr('可与本人私聊延续','Available in author DM')].filter(Boolean).join(' · '));
        button(note,tr('撤销经历','Retract note'),()=>change('retract',{source:m.source},tr('撤销这条经历和关联判断？','Remove note and linked judgments?')));
      }
    }
    add(panel,'h4',tr('人物与纠错','People and corrections'));
    if (!room.people.length) add(panel,'p',tr('暂无可见人物。角色实际读到消息后才建立接触记录。','No contacts visible. Only actual reading counts as contact.'),'muted');
    for (const p of room.people) {
      const person = add(panel,'details');
      const actor = p.id;
      add(person,'summary',[p.person,...(p.names||[]),p.watched ? tr('特别关注','Watched') : '',p.blocked ? tr('已拒绝联系','Contact blocked') : '',p.linked ? tr('已确认关联','Linked') : tr('独立身份','Separate identity'),
        p.alias ? tr('有称呼记录','Alias recorded') : tr('别名待核实','Alias unverified'),
        tr('关注 ','Following ')+p.following,tr('接触 ','Seen ')+p.seen,tr('往来 ','Exchanges ')+p.exchange].filter(Boolean).join(' · '));
      const tools = add(person,'div','','form-row');
      if (!p.archived && room.configured !== 'contacts') {
        const alias = add(tools,'input');
        alias.placeholder = tr('本会话更正称呼','Correct local alias');
        button(tools,tr('更正称呼','Save alias'),() => alias.value.trim() && change('alias',{actor,alias:alias.value.trim()}));
      }
      if (p.refused) button(tools,tr('恢复联系','Resume contact'),()=>change('resume',{actor}));
      else if (p.blocked) add(tools,'span',tr('需从拒绝联系的关联账号恢复','Resume from the blocked linked identity'));
      else button(tools,tr('拒绝联系','Refuse contact'),()=>change('refuse',{actor},tr('停止与此人及其确认关联身份联系？','Stop contact with this person and verified linked identities?')));
      if (p.refusal_only) continue;
      if (p.linked) button(tools,tr('解除关联','Unlink'),() => change('split',{actor}));
      else {
        const peers = data.rooms.flatMap(r => r.people.filter(x => !x.refusal_only && x.id !== actor && x.person !== p.person)
          .map(x => [x.id,[r.platform,r.label,x.person].join(' · ')]));
        if (peers.length) {
          const select = add(tools,'select');
          for (const [id,label] of peers) add(select,'option',label).value = id;
          button(tools,tr('确认同一人','Link identities'),() => change('link',{actor,peer:select.value},tr('已核实为同一人？','Verified as the same person?')));
        }
      }
      for (const obs of p.observations) button(person,(obs.uncertain ? tr('待核实推测','Inference') : tr('角色印象','Impression'))+
        ' #'+obs.seq+tr(' · 撤销',' · Retract'),() => change('correct',{actor,source:obs.seq},tr('撤销该判断与相关经历？','Retract this judgment and linked events?')));
      button(person,tr('遗忘此人在本会话的记录','Forget in this room'),() => change('forget',{actor},tr('删除此人在本会话的收件及关联记忆，保留身份关联和拒绝联系设置。继续？','Delete room receipts and memories for this identity? Links and blocks remain.')));
    }
  }
}
