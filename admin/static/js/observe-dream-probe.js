async function loadObserveProbe(el = document.getElementById('obs-probe-content'), uidOverride = '') {
  const uid = uidOverride || (document.getElementById('obs-probe-uid')?.value || '').trim();
  const n   = uidOverride ? 0 : parseInt(document.getElementById('obs-probe-n')?.value || '0', 10);
  if (!uid) { el.innerHTML = '<div style="color:var(--muted)">请输入 uid 后点击「查看」</div>'; return; }
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const d = await api('GET', `/observe/probe/${encodeURIComponent(uid)}?n=${n}`);
    if (!d.snapshot) {
      el.innerHTML = `<div style="color:var(--muted)">uid ${escapeHtml(uid)} 暂无快照，聊天后刷新。</div>`;
      return;
    }
    const s = d.snapshot;
    _obsProbeCurrent = { snap: s, uid };
    const ts = s.captured_at ? s.captured_at.slice(0,19).replace('T',' ') : '';
    const _chColor = s.channel === 'qq' ? '#2563eb' : s.channel === 'desktop' ? '#059669' : '#6b7280';
    const _chBadge = s.channel ? `<span style="font-size:10px;background:${_chColor};color:#fff;padding:1px 6px;border-radius:8px;margin-left:8px;vertical-align:middle">${escapeHtml(s.channel)}</span>` : '';

    let html = `<div style="font-size:12px;color:var(--muted);margin-bottom:12px">${ts} · 第 ${d.n+1}/${d.total_snapshots} 轮${_chBadge}</div>`;

    // ── 决策卡 ──
    if (s.is_fast_path) {
      html += `<div class="card" style="margin-bottom:12px;border-left:3px solid var(--warn)">
        <div style="padding:10px 14px">
          <div style="font-weight:600;margin-bottom:6px">Fast-Path（跳过探针 LLM）</div>
          <div style="font-size:13px">
            命中工具：<code style="background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(s.matched_tool||'')}</code>
            &nbsp; 关键词：<code style="background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(s.matched_keyword||'')}</code>
            &nbsp; 风险：<code style="background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(String(s.fast_path_risk??''))}</code>
          </div>
          <div style="font-size:12px;color:var(--muted);margin-top:6px">用户消息：${escapeHtml((s.user_message||'').slice(0,200))}</div>
        </div>
      </div>`;
    } else {
      // LLM probe 路径
      const toolCallsStr = (s.tool_calls && s.tool_calls.length)
        ? s.tool_calls.map(tc => `${escapeHtml(tc.name||'?')}(${escapeHtml(JSON.stringify(tc.arguments||{}))})`).join(', ')
        : '(无工具调用)';
      html += `<div class="card" style="margin-bottom:12px">
        <div style="padding:10px 14px;font-weight:600;border-bottom:1px solid var(--border)">LLM 探针决策</div>
        <div style="padding:10px 14px;font-size:13px">
          <div><span style="color:var(--muted)">解析出的 tool_calls：</span> <code style="background:var(--bg-secondary);padding:2px 6px;border-radius:3px">${toolCallsStr}</code></div>
          <div style="margin-top:6px"><span style="color:var(--muted)">暴露路径：</span><code style="background:var(--bg-secondary);padding:2px 6px;border-radius:3px">${escapeHtml(s.exposure_path || 'path_a')}</code> ${escapeHtml(s.exposure_source || 'unknown')}</div>
          <div style="margin-top:6px"><span style="color:var(--muted)">暴露类别：</span>${(s.exposure_categories||[]).map(c=>`<code style="font-size:11px;background:var(--bg-secondary);padding:1px 4px;margin-right:4px">${escapeHtml(c)}</code>`).join('')}</div>
          <div style="margin-top:6px"><span style="color:var(--muted)">可用工具：</span> ${(s.tools_available||[]).map(t=>`<code style="font-size:11px;background:var(--bg-secondary);padding:1px 4px;border-radius:3px;margin-right:4px">${escapeHtml(t)}</code>`).join('')}</div>
          <div style="margin-top:6px"><span style="color:var(--muted)">用户消息：</span>${escapeHtml((s.user_message||'').slice(0,300))}</div>
        </div>
      </div>`;

      // 探针 prompt 展开
      html += `<div class="card" style="margin-bottom:12px">
        <div style="padding:8px 14px;display:flex;align-items:center;justify-content:space-between;cursor:pointer;border-bottom:1px solid var(--border)" data-action="togglePromptLayer" data-action-args='["obs-probe-sys"]'>
          <span style="font-size:13px;font-weight:600">探针 System Prompt</span><span>▶</span>
        </div>
        <div id="obs-probe-sys" style="display:none;padding:10px 14px">
          <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:8px;border-radius:4px;max-height:250px;overflow:auto;color:var(--text)">${escapeHtml((s.probe_system||'').slice(0,3000))}</pre>
        </div>
      </div>`;

      // 上下文
      const ctx = s.probe_context || [];
      if (ctx.length) {
        html += `<div class="card" style="margin-bottom:12px">
          <div style="padding:8px 14px;display:flex;align-items:center;justify-content:space-between;cursor:pointer;border-bottom:1px solid var(--border)" data-action="togglePromptLayer" data-action-args='["obs-probe-ctx"]'>
            <span style="font-size:13px;font-weight:600">注入的对话上下文（${ctx.length} 条）</span><span>▶</span>
          </div>
          <div id="obs-probe-ctx" style="display:none;padding:10px 14px">
            ${ctx.map(m=>`<div style="margin-bottom:6px"><span style="font-size:11px;color:var(--muted)">[${escapeHtml(m.role||'')}]</span> <span style="font-size:12px">${escapeHtml((m.content||'').slice(0,300))}</span></div>`).join('')}
          </div>
        </div>`;
      }

      // 原始返回
      if (s.probe_response_raw) {
        html += `<div class="card" style="margin-bottom:12px">
          <div style="padding:8px 14px;display:flex;align-items:center;justify-content:space-between;cursor:pointer;border-bottom:1px solid var(--border)" data-action="togglePromptLayer" data-action-args='["obs-probe-raw"]'>
            <span style="font-size:13px;font-weight:600">探针原始返回</span><span>▶</span>
          </div>
          <div id="obs-probe-raw" style="display:none;padding:10px 14px">
            <pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:8px;border-radius:4px;max-height:200px;overflow:auto;color:var(--text)">${escapeHtml((s.probe_response_raw||'').slice(0,2000))}</pre>
          </div>
        </div>`;
      }
    }

    // ── 工具执行结果 ──
    const results = s.tool_results || [];
    if (results.length) {
      html += `<div class="card" style="margin-bottom:12px">
        <div style="padding:10px 14px;font-weight:600;border-bottom:1px solid var(--border)">工具执行结果</div>
        ${results.map(r => `
          <div style="padding:8px 14px;border-bottom:1px solid var(--border)">
            <div style="font-size:13px;font-weight:600">${escapeHtml(r.name||'?')}
              ${r.has_side_effect ? '<span style="font-size:10px;background:#7c3aed;color:#fff;padding:1px 5px;border-radius:8px;margin-left:4px">副作用</span>' : ''}
            </div>
            <div style="font-size:11px;color:var(--muted);margin-top:2px">参数：${escapeHtml(JSON.stringify(r.arguments||{}))}</div>
            <div style="font-size:12px;margin-top:4px;background:var(--bg-secondary);padding:6px 8px;border-radius:4px">${escapeHtml((r.result||'(无返回)').slice(0,500))}</div>
          </div>`
        ).join('')}
      </div>`;
    }

    el.innerHTML = html;
    bindPageActions(el);
  } catch(e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

// ══════════════════════════════════════════════════════════
//  梦境 Prompt 检视（observe-dream-prompt）
// ══════════════════════════════════════════════════════════

async function loadObserveDreamPromptUidList() {
  const listEl = document.getElementById('obs-dream-prompt-uid-list');
  loadDreamPromptAblation();
  try {
    const d = await api('GET', '/observe/dream-prompt');
    const uids = d.uids || [];
    if (!uids.length) {
      listEl.textContent = '暂无快照（进行一次梦境对话后刷新）';
    } else {
      renderUidQuickLinks(listEl, '有快照的 uid：', uids, 'obs-dream-prompt-uid', loadObserveDreamPrompt);
    }
  } catch(e) {
    listEl.textContent = '加载失败：' + e.message;
  }
}

async function loadObserveDreamPrompt() {
  const uid = (document.getElementById('obs-dream-prompt-uid').value || '').trim();
  const n   = parseInt(document.getElementById('obs-dream-prompt-n').value || '0', 10);
  const el  = document.getElementById('obs-dream-prompt-content');
  if (!uid) { el.innerHTML = '<div style="color:var(--muted)">请输入 uid 后点击「查看」</div>'; return; }
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const d = await api('GET', `/observe/dream-prompt/${encodeURIComponent(uid)}?n=${n}`);
    if (!d.snapshot) {
      el.innerHTML = `<div style="color:var(--muted)">uid ${escapeHtml(uid)} 暂无梦境快照，进行一次梦境对话后刷新。</div>`;
      return;
    }
    const s = d.snapshot;
    _obsDreamPromptCurrent = { snap: s, uid };
    const ts = s.captured_at ? s.captured_at.slice(0,19).replace('T',' ') : '';
    const scenarioExcluded = (s.layers || [])
      .filter(layer => !layer.injected && layer.note === 'scenario_profile')
      .map(layer => layer.label)
      .filter(Boolean);

    // ── 总览 ──
    const sceneTags = (s.scene_tags || []).map(t => `<code style="font-size:11px;background:#1d3a6e;color:#93c5fd;padding:1px 4px;border-radius:3px;margin-right:3px">${escapeHtml(t)}</code>`).join('') || '(无)';
    const ablated = (s.ablated_layers || []).map(layer => `<code style="font-size:11px">${escapeHtml(layer)}</code>`).join(' ');
    let html = `
      <div style="font-size:12px;color:var(--muted);margin-bottom:12px">${ts} · 第 ${d.n+1}/${d.total_snapshots} 轮 · dream_id: ${escapeHtml(s.dream_id||'?')}</div>
      <div class="card" style="margin-bottom:12px">
        <div style="padding:10px 14px;display:flex;gap:24px;font-size:13px;flex-wrap:wrap">
          <span><span style="color:var(--muted)">世界：</span><strong>${escapeHtml(s.world_id||'?')}</strong></span>
          <span><span style="color:var(--muted)">模式：</span><strong>${escapeHtml(s.lucid_mode||'?')}</strong></span>
          <span><span style="color:var(--muted)">dream_mode：</span><strong>${escapeHtml(s.dream_mode||'?')}</strong></span>
          <span><span style="color:var(--muted)">${escapeHtml(t('observe.dream_prompt.profile', 'Prompt profile'))}：</span><strong>${escapeHtml(s.prompt_profile||'?')} / ${escapeHtml(s.prompt_profile_version||'?')}</strong></span>
          <span><span style="color:var(--muted)">历史轮数：</span><strong>${s.history_turns||0}</strong></span>
          <span><span style="color:var(--muted)">token 合计：</span><strong>${(s.total_tokens||0).toLocaleString()}</strong></span>
        </div>
        <div style="padding:4px 14px 10px;font-size:13px"><span style="color:var(--muted)">scene_tags：</span>${sceneTags}</div>
        ${ablated ? `<div style="padding:0 14px 10px;color:#a78bfa;font-size:12px">已消融层：${ablated}</div>` : ''}
        ${scenarioExcluded.length ? `<div style="padding:0 14px 10px;color:var(--muted);font-size:12px">${escapeHtml(t('observe.dream_prompt.profile_excluded', 'Scenario excluded layers'))}：${scenarioExcluded.map(layer => `<code style="font-size:11px;margin-right:4px">${escapeHtml(layer)} · DISABLED/scenario_profile</code>`).join('')}</div>` : ''}
      </div>`;

    // ── 层列表 ──
    const layers = s.layers || [];
    const totalTok = layers.reduce((a,l)=>a+(l.tokens||0),0) || 1;
    html += layers.map((lyr, i) => {
      const injected = lyr.injected;
      const flags = (lyr.flags||[]).join(' ');
      const pct = injected ? ((lyr.tokens||0)/totalTok*100).toFixed(1) : '0.0';
      const barColor = !injected ? '#374151' : (lyr.label||'').includes('D4.5') ? '#7c3aed' : 'var(--accent)';
      const contentId = `obs-dp-layer-${i}`;
      const flagBadge = flags ? `<span style="font-size:10px;background:#374151;color:#9ca3af;padding:1px 5px;border-radius:8px;margin-left:4px">${escapeHtml(flags)}</span>` : '';
      const noteStr = lyr.note ? `<span style="font-size:11px;color:var(--muted);margin-left:6px">${escapeHtml(lyr.note)}</span>` : '';
      return `
        <div class="card" style="margin-bottom:6px;opacity:${injected?'1':'0.4'}">
          <div style="display:flex;align-items:center;gap:8px;padding:8px 14px;cursor:pointer" data-action="togglePromptLayer" data-action-args='["${contentId}"]'>
            <span style="font-size:12px;font-weight:700;width:60px;color:var(--accent)">${escapeHtml(lyr.label||'?')}</span>
            <span style="flex:1;font-size:12px">${injected ? '' : '<span style="color:var(--muted)">[未注入]</span> '}${flagBadge}${noteStr}</span>
            <span style="font-size:11px;color:var(--muted)">${injected?(lyr.chars||0).toLocaleString()+' 字 / '+((lyr.tokens||0))+' tok':''}</span>
            <span style="font-size:11px;color:var(--muted);width:36px;text-align:right">${injected?pct+'%':''}</span>
            <span style="font-size:11px">${injected?'▶':''}</span>
          </div>
          ${injected ? `<div style="padding:0 14px 2px"><div style="height:3px;background:var(--bg-secondary);border-radius:2px;overflow:hidden"><div style="height:100%;width:${pct}%;background:${barColor}"></div></div></div>` : ''}
          <div id="${contentId}" style="display:none;padding:0 14px 10px;margin-top:4px">
            ${lyr.content ? `<pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:10px;border-radius:4px;max-height:300px;overflow:auto;color:var(--text);margin-top:4px">${escapeHtml((lyr.content||'').slice(0,3000))}${(lyr.content||'').length>3000?'\n… (截断)':''}</pre>` : '<div style="font-size:11px;color:var(--muted);padding:4px 0">（本层无内容/禁用）</div>'}
          </div>
        </div>`;
    }).join('');

    // ── 用户消息 & LLM 输出 ──
    if (s.user_message) {
      html += `<div class="card" style="margin-top:12px;border-left:3px solid var(--success)">
        <div style="padding:10px 14px"><span style="font-size:12px;color:var(--muted)">用户消息：</span>
        <pre style="font-size:12px;white-space:pre-wrap;word-break:break-all;margin-top:4px;color:var(--text)">${escapeHtml(s.user_message.slice(0,500))}</pre></div>
      </div>`;
    }
    if (s.llm_output != null) {
      html += `<div class="card" style="margin-top:8px;border-left:3px solid var(--accent)">
        <div style="padding:10px 14px"><span style="font-size:12px;color:var(--muted)">梦境 LLM 回复：</span>
        <pre style="font-size:12px;white-space:pre-wrap;word-break:break-all;background:var(--bg-secondary);padding:8px;border-radius:4px;max-height:400px;overflow:auto;margin-top:4px;color:var(--text)">${escapeHtml((s.llm_output||'').slice(0,5000))}${(s.llm_output||'').length>5000?'\n…(截断)':''}</pre></div>
      </div>`;
    }

    el.innerHTML = html;
    bindPageActions(el);
  } catch(e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

let _dreamPromptAblationKnownLayers = [];

async function loadDreamPromptAblation() {
  const el = document.getElementById('obs-dream-ablation-list');
  if (!el) return;
  el.textContent = t('common.loading', '加载中…');
  try {
    const d = await api('GET', '/dream-prompt-ablation');
    _dreamPromptAblationKnownLayers = d.known_layers || [];
    const alwaysOn = new Set(d.always_on || []);
    const disabled = new Set(d.disabled_layers || []);
    el.innerHTML = _dreamPromptAblationKnownLayers.map(({layer, desc}) => {
      const protectedLayer = alwaysOn.has(layer);
      const enabled = protectedLayer || !disabled.has(layer);
      const localizedDesc = t(`observe.dream_prompt.layer.${layer}`, desc || layer);
      const status = protectedLayer
        ? t('observe.dream_prompt.layer_unablatable', '不可消融')
        : enabled
          ? t('observe.dream_prompt.layer_enabled', '已启用')
          : t('observe.dream_prompt.layer_disabled', '已关闭');
      const historyWarning = layer === 'D9_dream_history'
        ? `<span style="color:#ef4444;font-size:11px;margin-left:6px">${escapeHtml(t('observe.dream_prompt.history_warning', '关闭梦境历史将显著改变连续性；仅用于对照测试'))}</span>`
        : '';
      return `<label style="display:flex;align-items:center;gap:8px;padding:4px 0;${protectedLayer?'opacity:0.5':''}">
        <input type="checkbox" class="obs-dream-ablation-toggle" data-layer="${escapeHtml(layer)}" data-ablatable="${protectedLayer ? 'false' : 'true'}"
          ${enabled ? 'checked' : ''} ${protectedLayer ? 'disabled' : ''}
          aria-label="${escapeHtml(t('observe.dream_prompt.enable_layer', '启用此层：{layer}', {layer}))}"
          data-change-action="updateDreamPromptAblationState">
        <span style="font-size:11px;color:var(--text)">${escapeHtml(t('observe.dream_prompt.enable_label', '启用此层'))}</span>
        <code style="font-size:11px;background:var(--bg-secondary);padding:1px 5px;border-radius:3px">${escapeHtml(layer)}</code>
        <span style="flex:1;font-size:12px;color:var(--muted)">${escapeHtml(localizedDesc)}</span>
        <span data-ablation-status style="font-size:11px;color:${protectedLayer ? 'var(--muted)' : enabled ? 'var(--success)' : '#ef4444'}">${escapeHtml(status)}</span>
        ${historyWarning}
      </label>`;
    }).join('');
    bindPageActions(el);
  } catch (e) {
    el.textContent = t('common.load_failed', '加载失败：{error}').replace('{error}', e.message);
  }
}

function updateDreamPromptAblationState(input) {
  if (!input || input.disabled || input.dataset.ablatable === 'false') return;
  const status = input.closest('label')?.querySelector('[data-ablation-status]');
  if (!status) return;
  status.textContent = input.checked
    ? t('observe.dream_prompt.layer_enabled', '已启用')
    : t('observe.dream_prompt.layer_disabled', '已关闭');
  status.style.color = input.checked ? 'var(--success)' : '#ef4444';
}

async function saveDreamPromptAblation() {
  const disabled_layers = Array.from(document.querySelectorAll('.obs-dream-ablation-toggle'))
    .filter(item => !item.checked && item.dataset.ablatable !== 'false')
    .map(item => item.dataset.layer);
  try {
    await api('PUT', '/dream-prompt-ablation', {disabled_layers});
    toast(t('observe.dream_prompt.ablation_saved', '已生效，下一轮梦境对话起作用'), 'ok');
    loadDreamPromptAblation();
  } catch (e) {
    toast(t('common.save_failed', '保存失败：{error}').replace('{error}', e.message), 'err');
  }
}
