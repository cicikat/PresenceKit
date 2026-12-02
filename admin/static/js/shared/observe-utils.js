// Shared observation formatting, character selector, and snapshot holders.
let _obsPromptCurrent = null;
let _obsDreamPromptCurrent = null;
let _obsProbeCurrent = null;

function togglePromptLayer(contentId) {
  const el = document.getElementById(contentId);
  if (!el) return;
  el.style.display = el.style.display === 'none' ? '' : 'none';
}

function renderUidQuickLinks(listEl, prefix, uids, inputId, onSelect) {
  if (!listEl) return;
  listEl.textContent = prefix;
  for (const uid of uids || []) {
    const link = document.createElement('a');
    link.href = '#';
    link.className = 'obs-uid-link';
    link.textContent = String(uid);
    link.addEventListener('click', event => {
      event.preventDefault();
      const input = document.getElementById(inputId);
      if (input) input.value = String(uid);
      if (typeof onSelect === 'function') void onSelect();
    });
    listEl.append(' ', link);
  }
}
async function initObserveCharacters(selectId, afterLoad) {
  const sel = document.getElementById(selectId);
  if (!sel) return;
  try {
    const d = await api('GET', '/characters');
    const characters = d.characters || d.items || [];
    const activeId = d.active_id || d.active || '';
    sel.innerHTML = characters.map(c => `<option value="${escapeHtml(c.id || '')}"${c.id === activeId ? ' selected' : ''}>${escapeHtml(c.label || c.id || '')}</option>`).join('');
    if (afterLoad) await afterLoad();
  } catch(e) {
    if (afterLoad) await afterLoad();
  }
}

function observeTime(value) {
  if (!value) return '—';
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function observeEmpty(label) {
  return `<div class="empty">${escapeHtml(label || t('common.no_data', '暂无数据'))}</div>`;
}
function observeBar(value, max) {
  const ratio = max > 0 ? Math.max(0, Math.min(1, Number(value || 0) / max)) : 0;
  return `<div style="height:6px;background:var(--border);border-radius:4px;overflow:hidden;margin-top:5px"><div style="width:${ratio*100}%;height:100%;background:var(--accent);border-radius:4px"></div></div>`;
}
