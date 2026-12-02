let _visualBefore = null, _visualRequest = 0;
function visualSourceLabel(source) {
  const labels={chat_upload:'聊天图片',ocr:'图片文字识别',screen:'屏幕',camera:'摄像头',
    video_call:'视频通话',video_call_tool:'按需查看通话画面',life_bill:'生活账单',life_diet:'饮食记录',
    life_cart:'购物车',phone_control:'手机操作',coplay:'陪玩',xiaohongshu:'小红书图片',
    admin_image_test:'连接检查',image_reread:'图片重读',vision:'图像识别'};
  return labels[source] || source;
}
async function loadOlderVisual() { return loadObserveVisual(true); }
async function loadObserveVisual(older = false) {
  const el=document.getElementById('obs-visual-content'); if(!el)return;
  const input=document.getElementById('obs-visual-date'), select=document.getElementById('obs-visual-source');
  const more=document.getElementById('obs-visual-more');
  if (!input.value) input.value = new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10);
  const generation=++_visualRequest;
  if (!older) {el.innerHTML=observeEmpty('加载中…');_visualBefore=null;}
  if(more) more.disabled=true;
  const query=new URLSearchParams({date:input.value,limit:'100',source:select?.value || ''});
  if(older && _visualBefore) query.set('before',String(_visualBefore));
  try {
    const d=await api('GET','/perception/visual-trace?'+query);
    if(generation!==_visualRequest) return;
    const rows=d.entries||[];
    if(select && !older) {
      const selected=select.value;
      select.replaceChildren(new Option('全部来源',''),...(d.sources||[]).map(source=>new Option(visualSourceLabel(source),source)));
      if(selected && ![...select.options].some(o=>o.value===selected)) select.add(new Option(visualSourceLabel(selected),selected));
      select.value=selected;
    }
    _visualBefore=d.next_before || null;
    const html=rows.slice().reverse().map(r=>'<article class="card"><h4>'+escapeHtml(observeTime(r.ts))+' · '+escapeHtml(visualSourceLabel(r.source||'unknown'))+'</h4><p>'+escapeHtml(r.model||'')+' · '+escapeHtml(r.dropped || r.status || 'ok')+(r.cached?' · 缓存':'')+'</p><pre class="visual-result">'+escapeHtml(r.caption||'')+'</pre>'+(r.truncated?'<small>结果较长，记录已截断</small>':'')+'</article>').join('');
    el.className='';
    if(older) el.insertAdjacentHTML('beforeend',html);else el.innerHTML=html||observeEmpty('当日暂无图像识别记录');
    if(more) {more.hidden=!_visualBefore;more.disabled=false;}
  } catch(e) {if(generation!==_visualRequest)return;if(!older)el.innerHTML=observeEmpty('加载失败：'+e.message);else toast(e.message,'error');if(more)more.disabled=false;}
}

async function loadObserveSpend(){
  const el=document.getElementById('obs-spend-content'); if(!el)return; el.innerHTML='<div class="card empty">加载中…</div>';
  try{
    const [budget,ledger]=await Promise.all([api('GET','/spend/budget'),api('GET','/spend/ledger')]);
    const ledgerRows=ledger.entries||[];
    el.innerHTML=`<div class="card"><h3>额度用量</h3><div>今日：${budget.daily_used||0} / ${budget.daily_cap||'—'}</div>${observeBar(budget.daily_used,budget.daily_cap)}<div style="margin-top:12px">本月：${budget.monthly_used||0} / ${budget.monthly_cap||'—'}</div>${observeBar(budget.monthly_used,budget.monthly_cap)}</div><div class="card"><h3>台账流水</h3>${ledgerRows.length?ledgerRows.slice().reverse().map(r=>`<div style="padding:8px 0;border-bottom:1px solid var(--border)">${escapeHtml(observeTime(r.ts))} · ${escapeHtml(r.payee||r.action||'—')} · ${escapeHtml(String(r.amount||0))} ${escapeHtml(r.currency||'')} <span class="badge">${escapeHtml(r.status||'—')}</span></div>`).join(''):observeEmpty()}</div>`;
  }catch(e){el.innerHTML=`<div class="card">${observeEmpty('加载失败：'+e.message)}</div>`;}
}

async function runSpendCheck(){
  const button=document.querySelector('[data-action="runSpendCheck"]');
  if(button)button.disabled=true;
  try{
    await api('POST','/spend/check');
    toast(t('dynamic.observe.spend_check_ok','余额检查已完成'),'ok');
    await loadObserveSpend();
  }catch(e){
    toast(t('dynamic.observe.spend_check_failed','余额检查失败：{error}').replace('{error}',e.message),'err');
  }finally{
    if(button)button.disabled=false;
  }
}

let _observeGroupSummaries = {};

function _observeGroupCharacterLabel(groupId, charId) {
  const roster = _observeGroupSummaries[groupId]?.roster || [];
  const member = roster.find(item => item.char_id === charId);
  return member?.label || charId || '—';
}

function _isStagePromptForGroup(snapshot, groupId) {
  const origin = snapshot?.origin || {};
  return origin.origin === 'stage' && origin.group_id === groupId;
}

async function _loadRecentPromptSnapshots(uid, limit=10) {
  if (!uid) return [];
  const first = await api('GET', `/observe/prompt-layers/${encodeURIComponent(uid)}?n=0`);
  if (!first.snapshot) return [];
  const count = Math.min(limit, Number(first.total_snapshots || 1));
  const rest = await Promise.all(
    Array.from({length: Math.max(0, count - 1)}, (_, i) =>
      api('GET', `/observe/prompt-layers/${encodeURIComponent(uid)}?n=${i + 1}`)
    )
  );
  return [first, ...rest].map(item => item.snapshot).filter(Boolean);
}

async function _loadRecentDreamPromptSnapshots(uid, limit=5) {
  if (!uid) return [];
  const first = await api('GET', `/observe/dream-prompt/${encodeURIComponent(uid)}?n=0`);
  if (!first.snapshot) return [];
  const count = Math.min(limit, Number(first.total_snapshots || 1));
  const rest = await Promise.all(
    Array.from({length: Math.max(0, count - 1)}, (_, i) =>
      api('GET', `/observe/dream-prompt/${encodeURIComponent(uid)}?n=${i + 1}`)
    )
  );
  return [first, ...rest].map(item => item.snapshot).filter(Boolean);
}

function _renderGroupDreamPromptSnapshot(groupId, snapshot) {
  const origin = snapshot.origin || {};
  const speaker = _observeGroupCharacterLabel(groupId, origin.char_id);
  const sceneTags = (snapshot.scene_tags || []).map(tag => `<code style="font-size:10px;background:#1d3a6e;color:#93c5fd;padding:1px 4px;border-radius:3px;margin-right:3px">${escapeHtml(tag)}</code>`).join('') || '—';
  const infoLine = `<div style="font-size:12px;color:var(--muted);display:flex;gap:16px;flex-wrap:wrap;padding:2px 0 8px">
    <span>${escapeHtml(t('group.dream_prompt_world', '世界'))}：${escapeHtml(snapshot.world_id || '?')}</span>
    <span>${escapeHtml(t('group.dream_prompt_lucid', '模式'))}：${escapeHtml(snapshot.lucid_mode || '?')}</span>
    <span>token：${Number(snapshot.total_tokens || 0).toLocaleString()}</span>
    <span>scene_tags：${sceneTags}</span>
  </div>`;
  const layerHtml = (snapshot.layers || []).length ? snapshot.layers.map(layer => {
    const injected = !!layer.injected;
    const state = injected
      ? `<span class="badge">${escapeHtml(t('group.prompt_kept', '保留'))}</span>`
      : `<span class="badge badge-danger">${escapeHtml(t('group.dream_prompt_not_injected', '未注入'))}</span>`;
    const content = injected
      ? (layer.content || t('group.prompt_empty_layer', '（空层）'))
      : t('group.dream_prompt_layer_skipped', '本层未注入（禁用/无内容）');
    return `<details style="margin:6px 0;padding:7px 9px;background:var(--bg-secondary);border-radius:6px">
      <summary style="cursor:pointer">${escapeHtml(layer.label || '?')} · ${Number(layer.chars || 0).toLocaleString()} ${escapeHtml(t('group.prompt_chars', '字'))} ${state}</summary>
      <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:260px;overflow:auto;margin:8px 0 0">${escapeHtml(content)}</pre>
    </details>`;
  }).join('') : observeEmpty(t('group.prompt_no_layers', '本轮没有可展示的层'));
  const userMsgHtml = snapshot.user_message ? `<div style="margin-top:8px;padding:7px 9px;background:var(--bg-secondary);border-radius:6px;border-left:3px solid var(--success)">
    <div style="font-size:11px;color:var(--muted)">${escapeHtml(t('group.dream_prompt_instruction', '发言指令'))}</div>
    <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;margin:4px 0 0">${escapeHtml(snapshot.user_message)}</pre>
  </div>` : '';
  const replyHtml = snapshot.llm_output != null ? `<div style="margin-top:8px;padding:7px 9px;background:var(--bg-secondary);border-radius:6px;border-left:3px solid var(--accent)">
    <div style="font-size:11px;color:var(--muted)">${escapeHtml(t('group.dream_prompt_reply', '角色回复'))}</div>
    <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;margin:4px 0 0">${escapeHtml(snapshot.llm_output)}</pre>
  </div>` : '';
  return `<details style="padding:9px 0;border-bottom:1px solid var(--border)">
    <summary style="cursor:pointer"><strong>${escapeHtml(speaker)}</strong> · dream_id: ${escapeHtml(snapshot.dream_id || '—')} · ${escapeHtml(observeTime(snapshot.captured_at))}</summary>
    <div style="padding:8px 0 0 18px">${infoLine}${layerHtml}${userMsgHtml}${replyHtml}</div>
  </details>`;
}

function _renderPrivateExchangePair(groupId, relation, log) {
  const charA = relation.char_a;
  const charB = relation.char_b;
  const labelA = _observeGroupCharacterLabel(groupId, charA);
  const labelB = _observeGroupCharacterLabel(groupId, charB);
  const entries = log.entries || [];
  const latest = entries.length ? observeTime(entries[entries.length - 1].ts) : '—';
  const body = entries.length
    ? entries.map(entry => `<div style="padding:7px 0;border-bottom:1px solid var(--border)">
        <span style="color:var(--muted);font-size:11px">${escapeHtml(observeTime(entry.ts))}</span>
        <strong style="margin-left:8px">${escapeHtml(_observeGroupCharacterLabel(groupId, entry.speaker_id))}</strong>
        <div class="i18n-raw" style="margin-top:3px;white-space:pre-wrap;word-break:break-word">${escapeHtml(entry.content || '')}</div>
      </div>`).join('')
    : observeEmpty(t('group.private_none', '这两位还没私下聊过'));
  return `<details style="padding:9px 0;border-bottom:1px solid var(--border)">
    <summary style="cursor:pointer"><strong>${escapeHtml(labelA)} ↔ ${escapeHtml(labelB)}</strong> · ${escapeHtml(t('group.private_last', '最近往来 {time}', {time: latest}))}</summary>
    <div style="padding:8px 0 0 18px">${body}</div>
  </details>`;
}

function _renderPromptLayersHtml(snapshot) {
  const present = new Set((snapshot.layers || []).map(layer => layer.layer));
  const layers = [
    ...(snapshot.layers || []),
    ...(snapshot.removed_layers || [])
      .filter(layer => !present.has(layer))
      .map(layer => ({layer, chars: 0, content: '', pruned: true})),
  ];
  return layers.length ? layers.map(layer => {
    const pruned = !!layer.pruned;
    const state = pruned
      ? `<span class="badge badge-danger">${escapeHtml(t('group.prompt_pruned', '被裁'))}</span>`
      : `<span class="badge">${escapeHtml(t('group.prompt_kept', '保留'))}</span>`;
    const content = pruned && !layer.content
      ? t('group.prompt_content_pruned', '内容已在捕获前裁掉')
      : (layer.content || t('group.prompt_empty_layer', '（空层）'));
    return `<details style="margin:6px 0;padding:7px 9px;background:var(--bg-secondary);border-radius:6px">
      <summary style="cursor:pointer">${escapeHtml(layer.layer || '?')} · ${Number(layer.chars || 0).toLocaleString()} ${escapeHtml(t('group.prompt_chars', '字'))} ${state}</summary>
      <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:260px;overflow:auto;margin:8px 0 0">${escapeHtml(content)}</pre>
    </details>`;
  }).join('') : observeEmpty(t('group.prompt_no_layers', '本轮没有可展示的层'));
}

function _renderGroupPromptSnapshot(groupId, snapshot) {
  const origin = snapshot.origin || {};
  const speaker = _observeGroupCharacterLabel(groupId, origin.speaker);
  return `<details style="padding:9px 0;border-bottom:1px solid var(--border)">
    <summary style="cursor:pointer"><strong>${escapeHtml(speaker)}</strong> · ${escapeHtml(origin.round_id || '—')} · ${escapeHtml(observeTime(snapshot.captured_at))}</summary>
    <div style="padding:8px 0 0 18px">${_renderPromptLayersHtml(snapshot)}</div>
  </details>`;
}

function _isPrivatePromptForGroup(snapshot, groupId) {
  const origin = snapshot?.origin || {};
  if (origin.origin !== 'private_exchange') return false;
  const roster = new Set((_observeGroupSummaries[groupId]?.roster || []).map(item => item.char_id));
  const pair = origin.pair || [];
  return pair.length === 2 && pair.every(charId => roster.has(charId));
}

function _renderPrivatePromptSnapshot(groupId, snapshot) {
  const origin = snapshot.origin || {};
  const pairLabel = (origin.pair || []).map(charId => _observeGroupCharacterLabel(groupId, charId)).join(' ↔ ');
  const speaker = _observeGroupCharacterLabel(groupId, origin.speaker);
  return `<details style="padding:9px 0;border-bottom:1px solid var(--border)">
    <summary style="cursor:pointer"><strong>${escapeHtml(pairLabel)}</strong> · ${escapeHtml(t('group.private_prompt_speaker', '发言：{name}', {name: speaker}))} · ${escapeHtml(observeTime(snapshot.captured_at))}</summary>
    <div style="padding:8px 0 0 18px">${_renderPromptLayersHtml(snapshot)}</div>
  </details>`;
}

async function initObserveGroupArbiter(){
  const sel=document.getElementById('obs-arbiter-group');
  try{const groups=await api('GET','/group/list');_observeGroupSummaries=Object.fromEntries((groups||[]).map(g=>[g.group_id,g]));sel.innerHTML=(groups||[]).map(g=>`<option value="${escapeHtml(g.group_id)}">${escapeHtml(g.title||g.group_id)}</option>`).join('');await loadObserveGroupArbiter();}catch(e){document.getElementById('obs-arbiter-content').innerHTML=observeEmpty(t('group.load_failed','加载失败：{error}',{error:e.message}));}
}

async function loadObserveGroupArbiter(){
  const el=document.getElementById('obs-arbiter-content'), id=document.getElementById('obs-arbiter-group')?.value||''; if(!el)return;
  if(!id){el.innerHTML=observeEmpty(t('group.no_groups','暂无群聊，创建群聊后可查看仲裁轨迹'));return;} el.innerHTML=observeEmpty(t('common.loading','加载中…'));
  try{
    const flagRequest = _featureFlags.private_exchange
      ? Promise.resolve(_featureFlags)
      : api('GET','/settings/feature-flags').then(data => (_featureFlags = data.flags || {}));
    const [trace,relations,scheduler,flags]=await Promise.all([
      api('GET',`/group/${encodeURIComponent(id)}/arbiter-trace`),
      api('GET',`/group/${encodeURIComponent(id)}/relations`),
      api('GET','/scheduler/config'),
      flagRequest,
    ]), rows=Array.isArray(trace)?trace:(trace.entries||[]), rels=relations.relations||[];
    const privateLogs = await Promise.all(rels.map(async relation => {
      const query = `char_a=${encodeURIComponent(relation.char_a)}&char_b=${encodeURIComponent(relation.char_b)}&limit=50`;
      try { return await api('GET', `/relations/private-log?${query}`); }
      catch (error) { return {entries: [], error: error.message}; }
    }));
    const snapshots = await _loadRecentPromptSnapshots(String(scheduler.owner_id || '').trim(), 10);
    const groupSnapshots = snapshots.filter(snapshot => _isStagePromptForGroup(snapshot, id));
    const privatePromptSnapshots = snapshots.filter(snapshot => _isPrivatePromptForGroup(snapshot, id));
    const dreamSnapshots = await _loadRecentDreamPromptSnapshots(String(scheduler.owner_id || '').trim(), 5);
    const groupDreamSnapshots = dreamSnapshots.filter(snapshot => _isStagePromptForGroup(snapshot, id));
    const privateEnabled = !!flags.private_exchange?.enabled;
    const privateBadge = `<span class="badge ${privateEnabled?'badge-success':'badge-danger'}" style="margin-left:7px">private_exchange: ${escapeHtml(privateEnabled?t('common.enabled','已启用'):t('common.disabled','未启用'))}</span>`;
    const privateHtml = rels.length
      ? rels.map((relation,index) => privateLogs[index]?.error
          ? observeEmpty(t('group.private_pair_failed','{pair} 加载失败：{error}',{pair:`${relation.char_a} ↔ ${relation.char_b}`,error:privateLogs[index].error}))
          : _renderPrivateExchangePair(id, relation, privateLogs[index])).join('')
      : observeEmpty(t('group.private_no_relations','当前群还没有可观测的角色关系 pair'));
    const promptHtml = groupSnapshots.length
      ? groupSnapshots.map(snapshot => _renderGroupPromptSnapshot(id, snapshot)).join('')
      : observeEmpty(t('group.prompt_none','最近 10 轮没有当前群的 Prompt 快照；群聊跑一轮后刷新'));
    const privatePromptHtml = privatePromptSnapshots.length
      ? privatePromptSnapshots.map(snapshot => _renderPrivatePromptSnapshot(id, snapshot)).join('')
      : observeEmpty(t('group.private_prompt_none','最近 10 轮没有当前群角色间的私下往来 Prompt 快照；触发一次私下往来后刷新'));
    const dreamPromptHtml = groupDreamSnapshots.length
      ? groupDreamSnapshots.map(snapshot => _renderGroupDreamPromptSnapshot(id, snapshot)).join('')
      : observeEmpty(t('group.dream_prompt_none','最近 5 轮没有当前群的梦境 Prompt 快照；群聊梦境跑一轮后刷新'));
    const echoCutBadge = `<span class="badge">${escapeHtml(t('group.echo_cut','回声截断'))}</span>`;
    const silentRoundBadge = `<span class="badge">${escapeHtml(t('group.silent_round','静默轮次'))}</span>`;
    el.className='';el.innerHTML=`<h4>${escapeHtml(t('group.trace','仲裁轨迹'))}</h4>${rows.length?rows.slice().reverse().map(r=>`<div style="padding:10px 0;border-bottom:1px solid var(--border)"><div>${escapeHtml(observeTime(r.ts))} · ${escapeHtml(t('group.phase','阶段'))} ${escapeHtml(r.phase||'—')} ${r.echo_cut?echoCutBadge:''} ${r.silent_round?silentRoundBadge:''}</div>${(r.candidates||[]).map(c=>`<div style="margin-top:6px">${escapeHtml(_observeGroupCharacterLabel(id,c.char_id))} · ${Number(c.total||0).toFixed(2)}${observeBar(Number(c.total||0),1.5)}</div>`).join('')}</div>`).join(''):observeEmpty(t('group.no_trace','暂无仲裁轨迹'))}<h4 style="margin-top:18px">${escapeHtml(t('group.impressions','角色双向印象'))}</h4>${rels.length?rels.map(r=>{const labelA=_observeGroupCharacterLabel(id,r.char_a),labelB=_observeGroupCharacterLabel(id,r.char_b);return `<div style="padding:9px 0;border-bottom:1px solid var(--border)"><strong>${escapeHtml(labelA)} ↔ ${escapeHtml(labelB)}</strong><div>${escapeHtml(labelA)} → ${escapeHtml(labelB)}：${escapeHtml(r.a_of_b?.summary||'—')} (${Number(r.a_of_b?.valence||0).toFixed(2)})</div><div>${escapeHtml(labelB)} → ${escapeHtml(labelA)}：${escapeHtml(r.b_of_a?.summary||'—')} (${Number(r.b_of_a?.valence||0).toFixed(2)})</div></div>`;}).join(''):observeEmpty(t('group.no_impressions','暂无角色双向印象'))}<h4 style="margin-top:18px">${escapeHtml(t('group.private','角色私下往来'))} ${privateBadge}</h4>${privateHtml}<h4 style="margin-top:18px">${escapeHtml(t('group.private_prompt','私下往来 Prompt 检视'))} <span style="font-size:12px;font-weight:400;color:var(--muted)">${escapeHtml(t('group.private_prompt_subtitle','最近 10 轮，仅显示当前群成员间的 pair'))}</span></h4>${privatePromptHtml}<h4 style="margin-top:18px">${escapeHtml(t('group.prompt','群聊 Prompt 检视'))} <span style="font-size:12px;font-weight:400;color:var(--muted)">${escapeHtml(t('group.prompt_subtitle','最近 10 轮，仅显示当前群'))}</span></h4>${promptHtml}<h4 style="margin-top:18px">${escapeHtml(t('group.dream_prompt','群聊梦境 Prompt 检视'))} <span style="font-size:12px;font-weight:400;color:var(--muted)">${escapeHtml(t('group.dream_prompt_subtitle','最近 5 轮，仅显示当前群 · 与现实 Prompt 相互独立'))}</span></h4>${dreamPromptHtml}`;
  }catch(e){el.innerHTML=observeEmpty(t('group.load_failed','加载失败：{error}',{error:e.message}));}
}


async function loadObserveToolUidList() {
  const listEl = document.getElementById('obs-tools-uid-list');
  try {
    const category = document.getElementById('obs-tools-category').value;
    const d = await api('GET', category === 'probe' ? '/observe/probe' : '/observability/tool-traces');
    const uids = d.uids || [];
    if (uids.length) {
      renderUidQuickLinks(listEl, category === 'probe' ? '有探针快照的 uid：' : t('observe.tools.uid_list', '有执行痕迹的 uid：'), uids, 'obs-tools-uid', loadObserveTools);
    } else {
      listEl.textContent = t('observe.tools.empty_uid', '暂无工具执行痕迹。');
    }
  } catch (e) {
    listEl.textContent = t('observe.tools.load_failed', '加载失败：{error}', {error: e.message});
  }
}

async function _loadObserveToolMcpLedger(entries) {
  const callers = [...new Set((entries || [])
    .filter(entry => entry.category === 'mcp' && String(entry.tool || '').startsWith('mcp__'))
    .map(entry => entry.tool))];
  if (!callers.length) return '';
  const rows = await Promise.all(callers.map(async caller => {
    try {
      const data = await getMcpRecentCalls(caller, 3);
      return (data.entries || []).map(entry => ({ caller, entry }));
    } catch (_) {
      return [];
    }
  }));
  const flat = rows.flat();
  if (!flat.length) return `<div class="empty">${escapeHtml(t('observe.tools.mcp_ledger_empty', 'MCP 调用总账暂无对应记录。'))}</div>`;
  return `<div class="card" style="margin-top:12px"><div class="card-header"><h3>${escapeHtml(t('observe.tools.mcp_ledger', 'MCP 调用总账'))}</h3><span style="font-size:12px;color:var(--muted)">${escapeHtml(t('observe.tools.mcp_ledger_hint', '与 MCP 管理页复用同一只读总账'))}</span></div>${flat.map(({caller, entry}) => `<div style="padding:8px 14px;border-top:1px solid var(--border);font-size:12px"><code>${escapeHtml(caller)}</code> · ${escapeHtml(entry.ok ? t('observe.tools.ok', '成功') : t('observe.tools.failed', '失败'))} · ${escapeHtml(String(entry.duration_ms ?? '?'))}ms</div>`).join('')}</div>`;
}

async function loadObserveTools() {
  const uid = (document.getElementById('obs-tools-uid').value || '').trim();
  const category = document.getElementById('obs-tools-category').value;
  const limit = document.getElementById('obs-tools-limit').value || '30';
  const el = document.getElementById('obs-tools-content');
  if (!uid) { el.innerHTML = `<div class="empty">${escapeHtml(t('observe.tools.need_uid', '请输入 uid 后查看。'))}</div>`; return; }
  el.innerHTML = `<div class="loading">${escapeHtml(t('common.loading', '加载中…'))}</div>`;
  if (category === 'probe') {
    await loadObserveProbe(el, uid);
    return;
  }
  try {
    const query = new URLSearchParams({ limit });
    if (category) query.set('category', category);
    const d = await api('GET', `/observability/tool-traces/${encodeURIComponent(uid)}?${query}`);
    const summary = Object.entries(d.categories || {}).map(([name, count]) => `<span class="badge" style="margin-right:6px">${escapeHtml(name)} ${escapeHtml(String(count))}</span>`).join('') || '—';
    const entries = d.entries || [];
    const rows = entries.length ? entries.map(entry => {
      const statusClass = entry.status === 'ok' ? 'badge-success' : entry.status === 'failed' ? 'badge-danger' : 'badge-warn';
      const ts = entry.ts ? new Date(entry.ts * 1000).toLocaleString() : '—';
      return `<div style="padding:10px 14px;border-top:1px solid var(--border);font-size:12px"><div><code>${escapeHtml(entry.tool || '?')}</code> <span class="badge">${escapeHtml(entry.category || 'unknown')}</span> <span class="badge">${escapeHtml(entry.provider || 'builtin')}</span> <span class="badge">${escapeHtml(entry.execution_path || 'other')}</span> <span class="badge ${statusClass}">${escapeHtml(entry.status || '?')}</span> <span style="color:var(--muted)">${escapeHtml(entry.origin || '?')} · ${escapeHtml(ts)}</span></div>${entry.args_digest ? `<div style="margin-top:4px;color:var(--muted)">${escapeHtml(t('observe.tools.args', '参数：'))}${escapeHtml(entry.args_digest)}</div>` : ''}${entry.result_digest ? `<div style="margin-top:3px">${escapeHtml(t('observe.tools.result', '结果摘要：'))}${escapeHtml(entry.result_digest)}</div>` : ''}</div>`;
    }).join('') : `<div class="empty">${escapeHtml(t('observe.tools.empty', '该筛选条件下暂无执行痕迹。'))}</div>`;
    el.innerHTML = `<div class="card"><div class="card-header"><h3>${escapeHtml(t('observe.tools.recent', '最近工具执行'))}</h3><span style="font-size:12px;color:var(--muted)">${escapeHtml(t('observe.tools.summary', '全部类目：'))}${summary}</span></div>${rows}</div>`;
    if (!category || category === 'mcp') el.innerHTML += await _loadObserveToolMcpLedger(entries);
  } catch (e) {
    el.innerHTML = `<div class="empty">${escapeHtml(t('observe.tools.load_failed', '加载失败：{error}', {error: e.message}))}</div>`;
  }
}
