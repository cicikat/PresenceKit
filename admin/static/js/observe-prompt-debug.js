async function loadObservePromptUidList() {
  const listEl = document.getElementById('obs-prompt-uid-list');
  try {
    const d = await api('GET', '/observe/prompt-layers');
    const uids = d.uids || [];
    if (!uids.length) {
      listEl.textContent = '暂无快照（发送一条消息后刷新）';
    } else {
      renderUidQuickLinks(listEl, '有快照的 uid：', uids, 'obs-prompt-uid', loadObservePrompt);
    }
  } catch(e) {
    listEl.textContent = '加载失败：' + e.message;
  }
}

async function loadObservePrompt() {
  const uid = (document.getElementById('obs-prompt-uid').value || '').trim();
  const n   = parseInt(document.getElementById('obs-prompt-n').value || '0', 10);
  const summaryCard  = document.getElementById('obs-prompt-summary-card');
  const summaryEl    = document.getElementById('obs-prompt-summary');
  const layersListEl = document.getElementById('obs-prompt-layers-list');
  if (!uid) { layersListEl.innerHTML = '<div style="color:var(--muted)">请输入 uid 后点击「查看」</div>'; return; }
  layersListEl.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  summaryCard.style.display = 'none';
  try {
    const d = await api('GET', `/observe/prompt-layers/${encodeURIComponent(uid)}?n=${n}`);
    if (!d.snapshot) {
      layersListEl.innerHTML = `<div style="color:var(--muted)">uid ${escapeHtml(uid)} 暂无快照，发一条消息后刷新。</div>`;
      return;
    }
    const snap = d.snapshot;
    _obsPromptCurrent = { snap, uid };
    const {soft: SOFT, hard: HARD, target: TARGET} = snap.budget_tokens || {
      soft: 45000, hard: 50000, target: 48000,
    };
    const est = snap.estimated_tokens ?? Math.round((snap.char_estimate ?? snap.token_estimate ?? 0) / 1.7);

    // ── 总览卡 ──
    summaryCard.style.display = 'block';
    const origin = snap.origin || {};
    const isProactive = origin.origin === 'proactive';
    const isDesktop   = origin.origin === 'desktop';
    const isStage     = origin.origin === 'stage';
    const isPrivate   = origin.origin === 'private_exchange';
    const originBadge = isProactive
      ? `<span style="font-size:11px;background:#1a3a1a;color:#86efac;padding:2px 8px;border-radius:10px;margin-left:8px;font-weight:600">主动 · ${escapeHtml(origin.trigger_name||'')}</span>`
      : isDesktop
        ? `<span style="font-size:11px;background:#1e3a5f;color:#93c5fd;padding:2px 8px;border-radius:10px;margin-left:8px">桌宠</span>`
        : isStage
          ? `<span style="font-size:11px;background:#3b2257;color:#c4b5fd;padding:2px 8px;border-radius:10px;margin-left:8px">群聊 · ${escapeHtml(origin.speaker||'')}</span>`
          : isPrivate
            ? `<span style="font-size:11px;background:#422006;color:#fcd34d;padding:2px 8px;border-radius:10px;margin-left:8px">私下往来 · ${escapeHtml(origin.speaker||'')}</span>`
            : `<span style="font-size:11px;background:#2d2d2d;color:#9ca3af;padding:2px 8px;border-radius:10px;margin-left:8px">用户</span>`;
    document.getElementById('obs-prompt-ts').innerHTML =
      `${snap.captured_at ? snap.captured_at.slice(0,19).replace('T',' ') : ''}${originBadge} · 第 ${d.n+1}/${d.total_snapshots} 轮`;
    const statusColor = est > HARD ? '#ef4444' : est > SOFT ? '#f59e0b' : 'var(--accent)';
    // ── 全量总账（附带工单 C）：messages 只是账的一部分，工具 JSON 与总计必须同屏对得上 ──
    const totals = snap.totals || {};
    const toolsTok = totals.tools_est_tokens ?? snap.tools_est_tokens ?? 0;
    const totalTok = totals.total_est_tokens ?? ((snap.estimated_tokens || est) + toolsTok);
    let summaryHtml =
      `<div>消息输入估算（token，工具定义另计）：<strong style="color:${statusColor}">${est.toLocaleString()}</strong>` +
      ` &nbsp;软警戒 ${SOFT.toLocaleString()} &nbsp;触发裁剪 ${HARD.toLocaleString()} &nbsp;目标 ${TARGET.toLocaleString()}</div>` +
      `<div style="margin-top:4px">全量总账：messages ${(totals.messages_chars ?? snap.char_estimate ?? 0).toLocaleString()} 字 / ~${Math.round(totals.messages_est_tokens ?? snap.estimated_tokens ?? est).toLocaleString()} tok` +
      ` ＋ 工具 JSON ${(totals.tools_chars ?? snap.tools_chars ?? 0).toLocaleString()} 字 / ~${Math.round(toolsTok).toLocaleString()} tok` +
      ` ＝ <strong>~${Math.round(totalTok).toLocaleString()} tok</strong>（工具 JSON 按 ${snap.tools_chars_per_token || 2.5} 字/tok 估算）</div>` +
      `<div style="margin-top:4px">激活 tags：${(snap.active_tags||[]).map(t=>`<code style="font-size:11px;background:var(--bg-secondary);padding:1px 4px;border-radius:3px">${escapeHtml(t)}</code>`).join(' ') || '(无)'}</div>` +
      (snap.removed_layers && snap.removed_layers.length
        ? `<div style="margin-top:4px;color:#ef4444">被裁层：${snap.removed_layers.map(l=>`<code style="font-size:11px">${escapeHtml(l)}</code>`).join(' ')}</div>`
        : '<div style="margin-top:4px;color:var(--muted)">无裁剪</div>') +
      (snap.ablated_layers && snap.ablated_layers.length
        ? `<div style="margin-top:4px;color:#a78bfa">已消融层：${snap.ablated_layers.map(l=>`<code style="font-size:11px">${escapeHtml(l)}</code>`).join(' ')}</div>`
        : '');
    if (isProactive) {
      const sq = (origin.search_query||'').trim();
      const sp = (origin.seed_prompt||'').trim();
      summaryHtml += `<div style="margin-top:10px;padding:10px;background:#0f2410;border-radius:6px;border:1px solid #166534">
        <div style="font-size:12px;font-weight:600;color:#86efac;margin-bottom:6px">主动触发详情</div>
        <div style="font-size:12px;margin-bottom:4px"><span style="color:var(--muted)">触发器：</span><code style="background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(origin.trigger_name||'')}</code></div>
        <div style="font-size:12px;margin-bottom:4px"><span style="color:var(--muted)">召回锚点 (search_query)：</span><span style="color:#fde68a">${sq ? escapeHtml(sq.slice(0,200)) : '<em style="color:var(--muted)">（与 seed_prompt 相同）</em>'}</span></div>
        <div style="font-size:12px"><span style="color:var(--muted)">种子 prompt：</span><pre style="margin:4px 0 0;font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:6px;border-radius:4px;max-height:120px;overflow:auto">${escapeHtml(sp.slice(0,600))}${sp.length>600?'\n…':''}
</pre></div>
      </div>`;
    }
    summaryEl.innerHTML = summaryHtml;

    // token 进度条
    const pct = Math.min(100, est / HARD * 100);
    document.getElementById('obs-prompt-bar').style.width = pct + '%';
    document.getElementById('obs-prompt-bar-soft').style.left = Math.min(100, SOFT/HARD*100) + '%';
    document.getElementById('obs-prompt-bar-hard').style.left = '100%';

    // ── 层级列表 ──
    // One logical layer can consist of several message records (notably
    // mes_example/history). Show it once, preserving order and separating the
    // original records with newlines in the expanded view.
    const groupedLayers = new Map();
    (snap.layers || []).forEach(lyr => {
      const key = lyr.layer || '?';
      const group = groupedLayers.get(key);
      if (group) {
        group.position_end = lyr.position;
        group.chars += lyr.chars || 0;
        group.est_tokens += lyr.est_tokens || 0;
        group.pruned = group.pruned && !!lyr.pruned;
        group.content = [group.content, lyr.content].filter(Boolean).join('\n\n');
      } else {
        groupedLayers.set(key, {...lyr, position_end: lyr.position});
      }
    });
    const layers = [...groupedLayers.values()];
    const totalChars = layers.reduce((s,l) => s + (l.chars||0), 0) || 1;

    function _provBadge(prov) {
      if (!prov) return '<span style="font-size:10px;background:#374151;color:#9ca3af;padding:1px 5px;border-radius:8px;margin-left:5px">常驻</span>';
      const mode = prov.mode || 'always';
      if (mode === 'always')  return '<span style="font-size:10px;background:#374151;color:#9ca3af;padding:1px 5px;border-radius:8px;margin-left:5px">常驻</span>';
      if (mode === 'tagged')  return '<span style="font-size:10px;background:#1d3a6e;color:#93c5fd;padding:1px 5px;border-radius:8px;margin-left:5px">标签召回</span>';
      if (mode === 'scored')  return '<span style="font-size:10px;background:#3b2257;color:#c4b5fd;padding:1px 5px;border-radius:8px;margin-left:5px">打分召回</span>';
      return '';
    }
    function _provDetail(prov) {
      if (!prov || prov.mode === 'always') return '';
      if (prov.mode === 'tagged') {
        const matched = (prov.matched_tags || []).join(', ') || '(无命中)';
        const checked = (prov.triggers_checked || []).join(', ') || '';
        return `<div style="margin-top:6px;font-size:11px;color:#93c5fd">
          <span style="color:var(--muted)">命中 tags：</span>${escapeHtml(matched)}<br>
          <span style="color:var(--muted)">检查集：</span><span style="color:var(--muted)">${escapeHtml(checked)}</span>
        </div>`;
      }
      if (prov.mode === 'scored') {
        const q = prov.rag_query || '';
        let extra = '';
        if (prov.source) {
          extra += `<br><span style="color:var(--muted)">来源：</span>${escapeHtml(prov.source)}`;
        }
        const hits = prov.hits || [];
        if (hits.length) {
          const hitLines = hits.map(h => {
            const url = Array.isArray(h) ? h[0] : (h.url || '');
            const dist = Array.isArray(h) ? h[1] : (h.dist ?? h.distance);
            return `&nbsp;&nbsp;• ${escapeHtml(String(url))} (dist=${dist})`;
          }).join('<br>');
          extra += `<br><span style="color:var(--muted)">命中：</span><br>${hitLines}`;
        }
        return `<div style="margin-top:6px;font-size:11px;color:#c4b5fd">
          <span style="color:var(--muted)">RAG 查询：</span>${escapeHtml(q.slice(0,120))}${q.length>120?'…':''}${extra}
        </div>`;
      }
      return '';
    }

    const layersHtml = layers.map(lyr => {
      const prunedBadge = lyr.pruned
        ? '<span style="font-size:11px;background:#ef4444;color:#fff;padding:1px 6px;border-radius:10px;margin-left:6px">被裁</span>'
        : '';
      const pct2 = ((lyr.chars||0)/totalChars*100).toFixed(1);
      const barColor = lyr.pruned ? '#ef4444' : 'var(--accent)';
      const contentId = `obs-prompt-content-${lyr.position}`;
      const prov = lyr.provenance;
      return `
        <div class="card" style="margin-bottom:8px;opacity:${lyr.pruned?'0.5':'1'}">
          <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;cursor:pointer" data-action="togglePromptLayer" data-action-args='["${contentId}"]'>
            <span style="font-size:11px;color:var(--muted);width:34px;text-align:right">${lyr.position_end !== lyr.position ? `${lyr.position}–${lyr.position_end}` : lyr.position}</span>
            <span style="font-weight:600;font-size:13px;flex:1">${escapeHtml(lyr.layer||'?')}${prunedBadge}${_provBadge(prov)}</span>
            <span style="font-size:12px;color:var(--muted)">${(lyr.chars||0).toLocaleString()} 字 / ~${Math.round(lyr.est_tokens||0)} tok</span>
            <span style="font-size:12px;color:var(--muted);width:42px;text-align:right">${pct2}%</span>
            <span style="font-size:11px">▶</span>
          </div>
          <div style="padding:0 14px 2px">
            <div style="height:4px;background:var(--bg-secondary);border-radius:2px;overflow:hidden">
              <div style="height:100%;width:${pct2}%;background:${barColor}"></div>
            </div>
          </div>
          <div id="${contentId}" style="display:none;padding:0 14px 12px;margin-top:8px">
            ${_provDetail(prov)}
            <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:10px;border-radius:4px;max-height:300px;overflow:auto;color:var(--text);margin-top:6px">${escapeHtml(lyr.content||'')}</pre>
          </div>
        </div>`;
    }).join('');

    // ── 工具定义 JSON 全文（附带工单 C：与 messages 同属一次调用，必须全文可查） ──
    // 与层级列表拼成同一段 HTML 一次写入，不新增 innerHTML 赋值点（架构门禁台账）。
    const toolsJson = snap.tools || [];
    let toolsHtml = '';
    if (toolsJson.length) {
      const toolsText = JSON.stringify(toolsJson, null, 2);
      const toolsId = 'obs-prompt-tools-json';
      toolsHtml = `
        <div class="card" style="margin-top:16px">
          <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;cursor:pointer" data-action="togglePromptLayer" data-action-args='["${toolsId}"]'>
            <span style="font-weight:600;font-size:13px;flex:1">工具定义 JSON（全文 · ${toolsJson.length} 个）</span>
            <span style="font-size:12px;color:var(--muted)">${(snap.tools_chars||0).toLocaleString()} 字 / ~${Math.round(snap.tools_est_tokens||0).toLocaleString()} tok</span>
            <span style="font-size:11px">▶</span>
          </div>
          <div id="${toolsId}" style="display:none;padding:0 14px 12px">
            <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:10px;border-radius:4px;max-height:400px;overflow:auto;color:var(--text)">${escapeHtml(toolsText)}</pre>
          </div>
        </div>`;
    }

    // ── 调用步骤全文（工具循环每步 / 瘦执行器派单包与执行器 prompt） ──
    const callSteps = snap.call_steps || [];
    let stepsHtml = '';
    if (callSteps.length) {
      stepsHtml = callSteps.map((step, idx) => {
        const stepId = `obs-prompt-step-${idx}`;
        const stepText = JSON.stringify(step, null, 2);
        return `
        <div class="card" style="margin-top:8px">
          <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;cursor:pointer" data-action="togglePromptLayer" data-action-args='["${stepId}"]'>
            <span style="font-weight:600;font-size:13px;flex:1">调用步骤 ${idx + 1} · ${escapeHtml(step.kind || '?')}${step.status ? ' · ' + escapeHtml(step.status) : ''}</span>
            <span style="font-size:12px;color:var(--muted)">${stepText.length.toLocaleString()} 字</span>
            <span style="font-size:11px">▶</span>
          </div>
          <div id="${stepId}" style="display:none;padding:0 14px 12px">
            <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:10px;border-radius:4px;max-height:400px;overflow:auto;color:var(--text)">${escapeHtml(stepText)}</pre>
          </div>
        </div>`;
      }).join('');
    }
    layersListEl.innerHTML = layersHtml + toolsHtml + stepsHtml;

    // ── LLM 实际输出 ──
    if (snap.llm_output != null) {
      layersListEl.innerHTML += `
        <div class="card" style="margin-top:16px;border:1px solid var(--accent2)">
          <div style="padding:10px 14px;font-weight:600;font-size:13px;border-bottom:1px solid var(--border)">
            LLM 实际输出 <span style="font-size:11px;color:var(--muted);font-weight:400">（本轮生成原文，含 guard 清洗前）</span>
          </div>
          <div style="padding:10px 14px">
            <pre style="font-size:12px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:10px;border-radius:4px;max-height:400px;overflow:auto;color:var(--text)">${escapeHtml(snap.llm_output||'')}</pre>
          </div>
        </div>`;
    }
    bindPageActions(layersListEl);

  } catch(e) {
    layersListEl.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
    summaryCard.style.display = 'none';
  }
}


let _promptAblationKnownLayers = [];

async function loadPromptAblation() {
  const el = document.getElementById('obs-ablation-list');
  el.textContent = '加载中…';
  try {
    const d = await api('GET', '/prompt-ablation');
    _promptAblationKnownLayers = d.known_layers || [];
    const alwaysOn = new Set(d.always_on || []);
    const disabled = new Set(d.disabled_layers || []);
    const rows = _promptAblationKnownLayers.map(({layer, desc}) => {
      const isAlwaysOn = alwaysOn.has(layer);
      const isOff = disabled.has(layer);
      const warnHtml = layer === '9_history'
        ? '<span style="color:#ef4444;font-size:11px;margin-left:6px">关闭短期历史将严重改变行为</span>'
        : '';
      return `<label style="display:flex;align-items:center;gap:8px;padding:4px 0;${isAlwaysOn?'opacity:0.5':''}">
        <input type="checkbox" class="obs-ablation-toggle" data-layer="${escapeHtml(layer)}"
          ${isOff && !isAlwaysOn ? 'checked' : ''} ${isAlwaysOn ? 'disabled' : ''}>
        <code style="font-size:11px;background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(layer)}</code>
        <span style="font-size:12px;color:var(--muted)">${escapeHtml(desc||'')}</span>
        ${isAlwaysOn ? '<span style="font-size:11px;color:var(--muted)">（不可消融）</span>' : ''}
        ${warnHtml}
      </label>`;
    }).join('');
    const perceptionOff = !!d.perception_block_disabled;
    const perceptionRow = `<label style="display:flex;align-items:center;gap:8px;padding:8px 0;border-top:1px solid var(--border);margin-top:6px">
      <input type="checkbox" id="obs-ablation-perception" ${perceptionOff ? 'checked' : ''}>
      <code style="font-size:11px;background:var(--bg-secondary);padding:1px 5px;border-radius:3px">perception_block</code>
      <span style="font-size:12px;color:var(--muted)">感知槽位（嵌在 1_system_prompt 内，独立子开关）</span>
    </label>`;
    el.innerHTML = rows + perceptionRow;
  } catch(e) {
    el.textContent = '加载失败：' + e.message;
  }
}

async function savePromptAblation() {
  const checks = document.querySelectorAll('.obs-ablation-toggle:checked');
  const disabled_layers = Array.from(checks).map(c => c.dataset.layer);
  const perception_block_disabled = document.getElementById('obs-ablation-perception').checked;
  try {
    await api('PUT', '/prompt-ablation', { disabled_layers, perception_block_disabled });
    toast('已生效，下一轮对话起作用', 'ok');
    loadPromptAblation();
  } catch(e) {
    toast('保存失败：' + e.message, 'err');
  }
}

async function loadOutputSegmentEnforce() {
  try {
    const d = await api('GET', '/output-segment-enforce');
    document.getElementById('obs-segment-enforce-enabled').checked = !!d.enabled;
    document.getElementById('obs-segment-enforce-min-len').value = String(d.min_len || 40);
  } catch(e) {
    toast('读取生成后段落兜底失败：' + e.message, 'err');
  }
}

async function saveOutputSegmentEnforce() {
  const enabled = document.getElementById('obs-segment-enforce-enabled').checked;
  const min_len = parseInt(document.getElementById('obs-segment-enforce-min-len').value || '40', 10);
  try {
    await api('PUT', '/output-segment-enforce', { enabled, min_len });
    toast('生成后段落兜底已更新，下一轮对话起作用', 'ok');
    loadOutputSegmentEnforce();
  } catch(e) {
    toast('保存失败：' + e.message, 'err');
  }
}


function exportSnapshotMd(kind) {
  function fmtTs() {
    const n = new Date(), p = v => String(v).padStart(2,'0');
    return `${n.getFullYear()}${p(n.getMonth()+1)}${p(n.getDate())}-${p(n.getHours())}${p(n.getMinutes())}`;
  }
  function triggerDownload(filename, content) {
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename; a.click();
    URL.revokeObjectURL(url);
  }
  function safeSlug(s) { return (s||'').replace(/[^a-zA-Z0-9_\-]/g,'_'); }
  function blockquote(text) {
    return (text||'').split('\n').map(l => '> ' + l).join('\n');
  }

  if (kind === 'prompt') {
    if (!_obsPromptCurrent) { alert('请先加载一条快照'); return; }
    const { snap, uid } = _obsPromptCurrent;
    const origin = snap.origin || {};
    const originTag = origin.origin === 'proactive'
      ? `proactive-${origin.trigger_name||'unknown'}`
      : (origin.origin || 'user');
    const filename = `prompt_${safeSlug(uid)}_${safeSlug(originTag)}_${fmtTs()}.md`;

    const {soft: SOFT, hard: HARD, target: TARGET} = snap.budget_tokens || {
      soft: 45000, hard: 50000, target: 48000,
    };
    const est = snap.estimated_tokens ?? Math.round((snap.char_estimate ?? snap.token_estimate ?? 0) / 1.7);
    const layers = snap.layers || [];
    const totalChars = layers.reduce((s,l) => s + (l.chars||0), 0) || 1;

    let md = `# Prompt 快照 — ${originTag}\n`;
    md += `- uid: ${uid}\n`;
    md += `- 捕获时间: ${snap.captured_at || ''}\n`;
    md += `- 来源: ${origin.origin || ''}`;
    if (origin.origin === 'proactive') md += ` · trigger=${origin.trigger_name||''}`;
    md += '\n';
    if ((origin.seed_prompt||'').trim()) md += `- 种子 prompt: ${origin.seed_prompt}\n`;
    if ((origin.search_query||'').trim()) md += `- 召回锚 search_query: ${origin.search_query}\n`;
    md += `- token 估算: ${est}（软警戒 ${SOFT} / 触发裁剪 ${HARD} / 目标 ${TARGET}）\n`;
    md += `- 激活 tags: ${(snap.active_tags||[]).join(', ') || '(无)'}\n`;
    md += `- 被裁层: ${(snap.removed_layers||[]).join(', ') || '(无)'}\n`;
    md += '\n## 层级（按 position）\n\n';

    for (const lyr of layers) {
      const pct = ((lyr.chars||0)/totalChars*100).toFixed(1);
      const prov = lyr.provenance;
      const mode = prov ? (prov.mode || 'always') : 'always';
      const status = lyr.pruned ? '被裁' : '已注入';
      md += `### [${lyr.position}] ${lyr.layer || '?'}  · ${mode}  · ${lyr.chars||0}字/${Math.round(lyr.est_tokens||0)}tok (${pct}%)\n`;
      md += `- 状态: ${status}\n`;
      if (prov && mode !== 'always') {
        let provStr = `mode=${mode}`;
        if (prov.matched_tags && prov.matched_tags.length) provStr += ` 命中tag=${prov.matched_tags.join(',')}`;
        if (prov.rag_query) provStr += ` rag_query=${prov.rag_query}`;
        md += `- provenance: ${provStr}\n`;
      }
      md += '\n';
      if (lyr.content) md += blockquote(lyr.content) + '\n';
      md += '\n';
    }

    const totals = snap.totals || {};
    md += `## 全量总账\n`;
    md += `- messages: ${totals.messages_chars ?? snap.char_estimate ?? 0} 字 / ~${Math.round(totals.messages_est_tokens ?? snap.estimated_tokens ?? est)} tok\n`;
    md += `- 工具 JSON: ${totals.tools_chars ?? snap.tools_chars ?? 0} 字 / ~${Math.round(totals.tools_est_tokens ?? snap.tools_est_tokens ?? 0)} tok\n`;
    md += `- 合计: ~${Math.round(totals.total_est_tokens ?? ((snap.estimated_tokens ?? est) + (snap.tools_est_tokens ?? 0)))} tok\n\n`;

    if ((snap.tools || []).length) {
      md += `## 工具定义 JSON（全文）\n\n\`\`\`json\n${JSON.stringify(snap.tools, null, 2)}\n\`\`\`\n\n`;
    }
    const callSteps = snap.call_steps || [];
    if (callSteps.length) {
      md += `## 调用步骤（全文）\n\n`;
      callSteps.forEach((step, idx) => {
        md += `### 步骤 ${idx + 1} · ${step.kind || '?'}\n\n\`\`\`json\n${JSON.stringify(step, null, 2)}\n\`\`\`\n\n`;
      });
    }

    if (snap.user_message) md += `## 用户消息\n${snap.user_message}\n\n`;
    if (snap.llm_output != null) md += `## LLM 实际输出\n${snap.llm_output}\n`;

    triggerDownload(filename, md);

  } else if (kind === 'dream') {
    if (!_obsDreamPromptCurrent) { alert('请先加载一条快照'); return; }
    const { snap: s, uid } = _obsDreamPromptCurrent;
    const filename = `dream_${safeSlug(uid)}_${safeSlug(s.world_id||'unknown')}_${fmtTs()}.md`;

    const layers = s.layers || [];
    const totalTok = layers.reduce((a,l) => a + (l.tokens||0), 0) || 1;

    let md = `# 梦境 Prompt 快照 — ${s.dream_id || '?'}\n`;
    md += `- uid: ${uid}\n`;
    md += `- 捕获时间: ${s.captured_at || ''}\n`;
    md += `- dream_id: ${s.dream_id || ''}\n`;
    md += `- 世界: ${s.world_id || ''}\n`;
    md += `- 模式: ${s.lucid_mode || ''} / dream_mode: ${s.dream_mode || ''}\n`;
    md += `- scene_tags: ${(s.scene_tags || []).join(', ') || '(无)'}\n`;
    md += `- 历史轮数: ${s.history_turns || 0}\n`;
    md += `- token 合计: ${s.total_tokens || 0}\n`;
    md += '\n## 层级\n\n';

    for (const lyr of layers) {
      const pct = lyr.injected ? ((lyr.tokens||0)/totalTok*100).toFixed(1) : '0.0';
      const flags = (lyr.flags||[]).join(' ');
      const status = lyr.injected ? '已注入' : '未注入';
      md += `### ${lyr.label || '?'}  · ${lyr.chars||0}字/${lyr.tokens||0}tok (${pct}%)\n`;
      md += `- 状态: ${status}${flags ? ' ' + flags : ''}\n`;
      if (lyr.note) md += `- note: ${lyr.note}\n`;
      md += '\n';
      if (lyr.content && lyr.injected) md += blockquote(lyr.content) + '\n';
      md += '\n';
    }

    if (s.user_message) md += `## 用户消息\n${s.user_message}\n\n`;
    if (s.llm_output != null) md += `## 梦境 LLM 回复\n${s.llm_output}\n`;

    triggerDownload(filename, md);

  } else if (kind === 'probe') {
    if (!_obsProbeCurrent) { alert('请先加载一条快照'); return; }
    const { snap: s, uid } = _obsProbeCurrent;
    const pathKind = s.is_fast_path ? 'fast' : 'llm';
    const filename = `probe_${safeSlug(uid)}_${pathKind}_${fmtTs()}.md`;

    let md = `# 探针快照 — ${uid}\n`;
    md += `- 捕获时间: ${s.captured_at || ''}\n`;
    md += `- 路径: ${s.is_fast_path ? 'Fast-Path（跳过探针 LLM）' : 'LLM 探针'}\n`;
    md += `- 用户消息: ${s.user_message || ''}\n\n`;

    if (s.is_fast_path) {
      md += `## Fast-Path 决策\n`;
      md += `- 命中工具: ${s.matched_tool || ''}\n`;
      md += `- 命中关键词: ${s.matched_keyword || ''}\n`;
      md += `- 风险: ${s.fast_path_risk ?? ''}\n`;
    } else {
      md += `## LLM 探针决策\n`;
      md += `- 暴露路径: ${s.exposure_path || 'path_a'} (${s.exposure_source || 'unknown'})\n`;
      md += `- 暴露类别: ${(s.exposure_categories || []).join(', ')}\n`;
      md += `- 可用工具: ${(s.tools_available||[]).join(', ')}\n`;
      const tcs = (s.tool_calls && s.tool_calls.length)
        ? s.tool_calls.map(tc => `${tc.name||'?'}(${JSON.stringify(tc.arguments||{})})`).join(', ')
        : '(无工具调用)';
      md += `- 解析 tool_calls: ${tcs}\n\n`;

      if (s.probe_system) md += `## 探针 System Prompt\n${s.probe_system}\n\n`;

      const ctx = s.probe_context || [];
      if (ctx.length) {
        md += `## 注入上下文（${ctx.length} 条）\n\n`;
        for (const m of ctx) md += `**[${m.role||'?'}]** ${m.content||''}\n\n`;
      }

      if (s.probe_response_raw) md += `## 探针原始返回\n${s.probe_response_raw}\n\n`;
    }

    const results = s.tool_results || [];
    if (results.length) {
      md += `## 工具执行结果\n\n`;
      for (const r of results) {
        md += `### ${r.name||'?'}${r.has_side_effect ? ' (副作用)' : ''}\n`;
        md += `- 参数: ${JSON.stringify(r.arguments||{})}\n`;
        md += `- 结果: ${r.result||'(无返回)'}\n\n`;
      }
    }

    triggerDownload(filename, md);
  }
}
