async function loadObserveMemory() {
  const uid = (document.getElementById('obs-mem-uid').value || '').trim();
  const el  = document.getElementById('obs-memory-raw');
  if (!uid) { el.textContent = '请输入 uid（用户 QQ 号）'; return; }
  el.textContent = '加载中…';
  try {
    const d = await api('GET', `/memory/${encodeURIComponent(uid)}/short-term`);
    el.textContent = JSON.stringify(d, null, 2);
  } catch(e) {
    el.textContent = '加载失败：' + e.message;
  }
}

// ══════════════════════════════════════════════════════════
//  观测页：Memory Event 证据账本
// ══════════════════════════════════════════════════════════
function _memoryEventScope() {
  const uid = (document.getElementById('event-query-uid')?.value || '').trim();
  const charId = (document.getElementById('event-query-char-id')?.value || '').trim();
  if (!uid || !charId) throw new Error('请输入用户 ID 和角色 ID');
  return {uid, charId};
}

function _memoryEventId() {
  const eventId = (document.getElementById('event-query-event-id')?.value || '').trim();
  if (!eventId) throw new Error('请输入事件 ID');
  return eventId;
}

function _memoryEventResult() {
  return document.getElementById('event-query-result');
}

function _showMemoryEventResult(value) {
  const output = _memoryEventResult();
  if (output) output.textContent = JSON.stringify(value, null, 2);
}

function _memoryEventParams(scope) {
  return new URLSearchParams({uid: scope.uid, char_id: scope.charId, realm: 'reality'});
}

async function loadMemoryEventSearch() {
  const output = _memoryEventResult();
  if (output) output.textContent = '加载中…';
  try {
    const scope = _memoryEventScope();
    const params = _memoryEventParams(scope);
    const text = (document.getElementById('event-query-text')?.value || '').trim();
    if (text) params.set('q', text);
    _showMemoryEventResult(await api('GET', `/memory-events/search?${params}`));
  } catch (error) {
    if (output) output.textContent = `加载失败：${error.message}`;
  }
}

async function loadMemoryEvent() {
  const output = _memoryEventResult();
  if (output) output.textContent = '加载中…';
  try {
    const scope = _memoryEventScope();
    const eventId = _memoryEventId();
    _showMemoryEventResult(await api('GET', `/memory-events/${encodeURIComponent(eventId)}?${_memoryEventParams(scope)}`));
  } catch (error) {
    if (output) output.textContent = `加载失败：${error.message}`;
  }
}

async function loadMemoryEventWindow() {
  const output = _memoryEventResult();
  if (output) output.textContent = '加载中…';
  try {
    const scope = _memoryEventScope();
    const eventId = _memoryEventId();
    const params = _memoryEventParams(scope);
    params.set('before', document.getElementById('event-query-before')?.value || '10');
    params.set('after', document.getElementById('event-query-after')?.value || '10');
    _showMemoryEventResult(await api('GET', `/memory-events/${encodeURIComponent(eventId)}/window?${params}`));
  } catch (error) {
    if (output) output.textContent = `加载失败：${error.message}`;
  }
}

async function loadMemoryEventRelated() {
  const output = _memoryEventResult();
  if (output) output.textContent = '加载中…';
  try {
    const scope = _memoryEventScope();
    const eventId = _memoryEventId();
    _showMemoryEventResult(await api('GET', `/memory-events/${encodeURIComponent(eventId)}/related?${_memoryEventParams(scope)}`));
  } catch (error) {
    if (output) output.textContent = `加载失败：${error.message}`;
  }
}

async function loadMemoryEventQueryTrace() {
  const output = _memoryEventResult();
  if (output) output.textContent = '加载中…';
  try {
    const scope = _memoryEventScope();
    _showMemoryEventResult(await api('GET', `/memory-events/query-trace?${_memoryEventParams(scope)}`));
  } catch (error) {
    if (output) output.textContent = `加载失败：${error.message}`;
  }
}

async function tombstoneMemoryEvent() {
  const output = _memoryEventResult();
  if (output) output.textContent = t('common.loading', '处理中...');
  try {
    const scope = _memoryEventScope();
    const eventId = _memoryEventId();
    const confirmed = window.confirm(t(
      'memory_events.tombstone_confirm',
      '这会清空该事件的文本与媒体引用，并保留墓碑和关系边。物理删除当前不可用。继续？',
    ));
    if (!confirmed) return;
    _showMemoryEventResult(await api('DELETE', `/memory-events/${encodeURIComponent(eventId)}?${_memoryEventParams(scope)}`));
  } catch (error) {
    if (output) output.textContent = `${t('memory_events.operation_failed', '操作失败')}：${error.message}`;
  }
}

async function loadMemoryEventMigrationStatus() {
  const output = _memoryEventResult();
  if (output) output.textContent = t('common.loading', '加载中...');
  try {
    const scope = _memoryEventScope();
    const params = new URLSearchParams({uid: scope.uid, char_id: scope.charId});
    _showMemoryEventResult(await api('GET', `/observability/memory-event-migration?${params}`));
  } catch (error) {
    if (output) output.textContent = `${t('common.load_failed', '加载失败')}：${error.message}`;
  }
}


async function loadObserveMemorySummary(){
  const el=document.getElementById('obs-memory-summary-content'),uid=document.getElementById('obs-memory-summary-uid').value.trim(),charId=document.getElementById('obs-memory-summary-char')?.value||'';if(!uid){el.innerHTML=observeEmpty('请输入用户 UID');return;}el.innerHTML=observeEmpty('加载中…');
  try{const cq=charId?`?char_id=${encodeURIComponent(charId)}`:'',[digest,recall]=await Promise.all([api('GET',`/memory/digest/${encodeURIComponent(uid)}${cq}`),api('GET',`/observe/recall/${encodeURIComponent(uid)}${cq}`)]),rows=recall.records||[];
    el.className='';el.innerHTML=`<h4>${escapeHtml(t('dynamic.memory_summary.archive','时期摘要归档'))}</h4>${digest.content?`<pre style="white-space:pre-wrap;max-height:360px;overflow:auto">${escapeHtml(digest.content)}</pre>`:observeEmpty()}<h4 style="margin-top:18px">${escapeHtml(t('dynamic.memory_summary.recall_trace','召回轨迹'))}</h4>${rows.length?rows.slice().reverse().map(r=>{const counts=Object.entries(r).filter(([k,v])=>k.endsWith('_hits')&&Array.isArray(v)).map(([k,v])=>`<span class="badge" style="margin-right:5px">${escapeHtml(k)}: ${v.length}</span>`).join('');return `<div style="padding:9px 0;border-bottom:1px solid var(--border)"><div class="i18n-raw">${escapeHtml(observeTime(r.ts))} · ${escapeHtml(r.query||r.message_excerpt||r.mood||'—')}</div><div style="margin-top:5px">${counts}</div>${r.time_range||r.parsed_time_range?`<div style="color:var(--muted);margin-top:4px">${escapeHtml(t('dynamic.memory_summary.time_range','时间过滤范围：{range}',{range:JSON.stringify(r.time_range||r.parsed_time_range)}))}</div>`:''}</div>`;}).join(''):observeEmpty()}`;
  }catch(e){el.innerHTML=observeEmpty('加载失败：'+e.message);}
}


async function loadObserveRecallTrace() {
  const uid = (document.getElementById('obs-prompt-uid').value || '').trim();
  const date = document.getElementById('obs-recall-date').value || '';
  const n = parseInt(document.getElementById('obs-recall-n').value || '5', 10);
  const el = document.getElementById('obs-recall-list');
  if (!uid) { el.innerHTML = '<div style="color:var(--muted)">请先在上方输入 uid</div>'; return; }
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const qs = new URLSearchParams({ n: String(n) });
    if (date) qs.set('date', date);
    const d = await api('GET', `/observe/recall/${encodeURIComponent(uid)}?${qs.toString()}`);
    const records = d.records || [];
    if (!records.length) {
      el.innerHTML = `<div style="color:var(--muted)">${escapeHtml(d.date||'')} 暂无召回溯源记录</div>`;
      return;
    }
    el.innerHTML = records.slice().reverse().map((r, idx) => {
      const contentId = `obs-recall-content-${idx}`;
      const fmtHits = (hits) => (hits || []).map(h => Array.isArray(h) ? `${h[0]} (${h[1]})` : JSON.stringify(h)).join(', ') || '(无)';
      const mood = r.mood || {};
      return `<div class="card" style="margin-bottom:8px">
        <div style="display:flex;align-items:center;gap:8px;padding:8px 12px;cursor:pointer" data-action="togglePromptLayer" data-action-args='["${contentId}"]'>
          <span style="font-size:12px;color:var(--muted)">${escapeHtml((r.ts||'').replace('T',' '))}</span>
          <span style="font-size:12px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(r.query||'')}</span>
          <span style="font-size:11px">▶</span>
        </div>
        <div id="${contentId}" style="display:none;padding:0 12px 12px;font-size:12px;line-height:1.8">
          <div><span style="color:var(--muted)">episodic_hits：</span>${fmtHits(r.episodic_hits)}</div>
          <div><span style="color:var(--muted)">episodic_fallback（${r.episodic_fallback_used?'已用':'未用'}）：</span>${fmtHits(r.episodic_fallback_hits)}</div>
          <div><span style="color:var(--muted)">event_log_hits：</span>${fmtHits(r.event_log_hits)}</div>
          <div><span style="color:var(--muted)">lore_hits：</span>${escapeHtml(JSON.stringify(r.lore_hits||[]))}</div>
          <div><span style="color:var(--muted)">semantic_hits（X2 向量通道）：</span>${fmtHits(r.semantic_hits)}</div>
          <div><span style="color:var(--muted)">web_recall_hits（X3）：</span>${fmtHits(r.web_recall_hits)}</div>
          <div><span style="color:var(--muted)">mood：</span>${escapeHtml(mood.current||'')} (${mood.intensity ?? ''})</div>
        </div>
      </div>`;
    }).join('');
    bindPageActions(el);
  } catch(e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}
