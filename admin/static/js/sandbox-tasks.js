// Cloud sandbox task board (agentpin PR-B). Read-only surface over
// GET /observability/sandbox-tasks(+/{task_id}); artifact bytes are always
// fetched with the admin auth header and rendered via blob URLs — no
// unauthenticated external artifact links are ever exposed.
let _sandboxTasksItems = [];
let _sandboxTasksSnapshot = null;
let _sandboxTasksDetail = null;
let _sandboxTasksExpandedId = '';
let _sandboxTasksTimer = null;
let _sandboxTasksBlobUrls = [];

function _sandboxTasksSetStatus(text) {
  const el = document.getElementById('sandbox-tasks-status');
  if (el) el.textContent = text || '';
}

function _sandboxTasksStatusLabel(status) {
  return t('sandbox_tasks.status.' + String(status || 'unknown'), String(status || 'unknown'));
}

function _sandboxTasksBadgeClass(status) {
  return {
    running: 'badge badge-accent',
    waiting_input: 'badge badge-warn',
    completed: 'badge badge-success',
    failed: 'badge badge-danger',
    cancelled: 'badge',
  }[status] || 'badge';
}

function _sandboxTasksShortId(taskId) {
  const value = String(taskId || '');
  return value.length > 12 ? value.slice(0, 8) + '…' + value.slice(-4) : value;
}

function _sandboxTasksFormatTime(ts) {
  const num = Number(ts || 0);
  if (!num) return '—';
  return new Date(num * 1000).toLocaleString();
}

function _sandboxTasksDuration(item) {
  const direct = Number(item && item.duration_s || 0);
  if (direct > 0) return direct;
  const created = Number(item && item.created_at || 0);
  const updated = Number(item && item.updated_at || 0);
  return updated > created ? Math.round((updated - created) * 1000) / 1000 : 0;
}

function _sandboxTasksPageVisible() {
  const page = document.getElementById('page-sandbox-tasks');
  return !!page && page.classList.contains('active') && !document.hidden;
}

function _sandboxTasksHasLiveTasks() {
  return _sandboxTasksItems.some(item => item.status === 'running' || item.status === 'waiting_input');
}

function _sandboxTasksSyncAutoRefresh() {
  const toggle = document.getElementById('sandbox-tasks-auto-refresh');
  const want = !!(toggle && toggle.checked);
  if (want && _sandboxTasksHasLiveTasks() && _sandboxTasksPageVisible()) {
    if (!_sandboxTasksTimer) {
      _sandboxTasksTimer = setInterval(() => {
        if (_sandboxTasksPageVisible() && _sandboxTasksHasLiveTasks()) {
          loadSandboxTasksPage({keepDetail: true});
        } else {
          _sandboxTasksSyncAutoRefresh();
        }
      }, 5000);
    }
  } else if (_sandboxTasksTimer) {
    clearInterval(_sandboxTasksTimer);
    _sandboxTasksTimer = null;
  }
}

function sandboxTasksAutoRefreshChanged() {
  _sandboxTasksSyncAutoRefresh();
}

function sandboxTasksFilterChanged() {
  loadSandboxTasksPage();
}

function _sandboxTasksRenderSummary() {
  const snap = _sandboxTasksSnapshot || {};
  const byStatus = snap.by_status || {};
  const setText = (id, value) => {
    const el = document.getElementById(id);
    if (el) el.textContent = String(value);
  };
  setText('sandbox-tasks-enabled', snap.enabled ? t('sandbox_tasks.value.yes', '是') : t('sandbox_tasks.value.no', '否'));
  setText('sandbox-tasks-configured', snap.configured ? t('sandbox_tasks.value.yes', '是') : t('sandbox_tasks.value.no', '否'));
  setText('sandbox-tasks-provider', snap.provider || '—');
  setText('sandbox-tasks-total', snap.total ?? _sandboxTasksItems.length);
  setText('sandbox-tasks-count-running', byStatus.running || 0);
  setText('sandbox-tasks-count-waiting', byStatus.waiting_input || 0);
  setText('sandbox-tasks-count-completed', byStatus.completed || 0);
  setText('sandbox-tasks-count-failed', byStatus.failed || 0);
  setText('sandbox-tasks-avg-steps', snap.avg_steps ?? 0);
  setText('sandbox-tasks-avg-duration', snap.avg_duration_s ?? 0);
  setText('sandbox-tasks-quota-hits', snap.quota_hits ?? 0);
  setText('st-metric-total', snap.total ?? _sandboxTasksItems.length);
  setText('st-metric-running', byStatus.running || 0);
  setText('st-metric-avg-steps', snap.avg_steps ?? 0);
  setText('st-metric-quota', snap.quota_hits ?? 0);
}

function _sandboxTasksRenderTable() {
  const body = document.getElementById('sandbox-tasks-table-body');
  if (!body) return;
  if (!_sandboxTasksItems.length) {
    body.innerHTML = `<tr><td colspan="7">${escapeHtml(t('sandbox_tasks.list.empty', '暂无沙盒任务'))}</td></tr>`;
    return;
  }
  body.innerHTML = _sandboxTasksItems.map(item => `
    <tr>
      <td><button class="btn btn-ghost btn-sm i18n-raw" data-action="sandboxTasksToggleDetail" data-action-args='${escapeHtml(JSON.stringify([item.task_id]))}'>${escapeHtml(_sandboxTasksShortId(item.task_id))}</button></td>
      <td><span class="${_sandboxTasksBadgeClass(item.status)} i18n-raw">${escapeHtml(_sandboxTasksStatusLabel(item.status))}</span></td>
      <td class="i18n-raw">${escapeHtml(item.goal_preview || '')}</td>
      <td class="i18n-raw">${escapeHtml(String(item.steps_used ?? 0))} / ${escapeHtml(String(item.max_steps ?? 0))}</td>
      <td class="i18n-raw">${escapeHtml(String(_sandboxTasksDuration(item)))}s</td>
      <td class="i18n-raw">${escapeHtml(String(item.artifact_count ?? 0))}</td>
      <td class="i18n-raw">${escapeHtml(_sandboxTasksFormatTime(item.updated_at))}</td>
    </tr>`).join('');
  if (typeof AdminActions !== "undefined") AdminActions.enhance(body);
}

async function loadSandboxTasksPage(options = {}) {
  const filter = document.getElementById('sandbox-tasks-status-filter');
  const status = filter ? filter.value : '';
  try {
    const query = status ? '?status=' + encodeURIComponent(status) : '';
    const snap = await api('GET', '/observability/sandbox-tasks' + query);
    _sandboxTasksSnapshot = snap;
    _sandboxTasksItems = Array.isArray(snap.items) ? snap.items : [];
    _sandboxTasksRenderSummary();
    _sandboxTasksRenderTable();
    _sandboxTasksSetStatus('');
    if (options.keepDetail && _sandboxTasksExpandedId) {
      await _sandboxTasksLoadDetail(_sandboxTasksExpandedId);
    }
  } catch (error) {
    _sandboxTasksSetStatus(String(error && error.message || error));
  }
  _sandboxTasksSyncAutoRefresh();
}

async function sandboxTasksToggleDetail(taskId) {
  if (_sandboxTasksExpandedId === taskId) {
    sandboxTasksCloseDetail();
    return;
  }
  _sandboxTasksExpandedId = taskId;
  await _sandboxTasksLoadDetail(taskId);
}

function sandboxTasksCloseDetail() {
  _sandboxTasksExpandedId = '';
  _sandboxTasksDetail = null;
  _sandboxTasksRevokeBlobUrls();
  const card = document.getElementById('sandbox-tasks-detail-card');
  if (card) card.hidden = true;
  if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
}

function _sandboxTasksRevokeBlobUrls() {
  _sandboxTasksBlobUrls.forEach(url => { try { URL.revokeObjectURL(url); } catch (_e) {} });
  _sandboxTasksBlobUrls = [];
}

async function _sandboxTasksFetchAuthed(url) {
  const response = await fetch(BASE + url, {headers: authHeaders()});
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response;
}

async function _sandboxTasksLoadDetail(taskId) {
  const card = document.getElementById('sandbox-tasks-detail-card');
  const body = document.getElementById('sandbox-tasks-detail-body');
  if (!card || !body) return;
  try {
    const detail = await api('GET', '/observability/sandbox-tasks/' + encodeURIComponent(taskId));
    _sandboxTasksDetail = detail;
    _sandboxTasksRenderDetail(detail);
  } catch (error) {
    body.innerHTML = `<p class="i18n-raw">${escapeHtml(String(error && error.message || error))}</p>`;
  }
  if (typeof openAdminDrawer === 'function') {
    openAdminDrawer(t('sandbox_tasks.detail.title', '任务详情'), body);
  } else if (card) {
    card.hidden = false;
  }
}

function _sandboxTasksRenderDetail(detail) {
  const body = document.getElementById('sandbox-tasks-detail-body');
  if (!body) return;
  _sandboxTasksRevokeBlobUrls();
  const waiting = detail.waiting || null;
  const audit = Array.isArray(detail.audit) ? detail.audit : [];
  const artifacts = Array.isArray(detail.artifacts) ? detail.artifacts : [];
  const waitingHtml = waiting ? `
    <div class="card pk-border-warn">
      <p><strong data-i18n-skip>${escapeHtml(t('sandbox_tasks.detail.waiting_hint', '正在等待输入，可去主对话回复，或打开密码保险箱填写凭据。'))}</strong></p>
      <p class="i18n-raw">${escapeHtml(waiting.question || '')}</p>
      ${waiting.need_credential ? `<p class="i18n-raw">${escapeHtml(t('sandbox_tasks.detail.need_credential', '需要凭据'))}${waiting.credential_hint ? '：' + escapeHtml(waiting.credential_hint) : ''}</p>` : ''}
    </div>` : '';
  const stepsHtml = audit.length ? audit.map(step => `
    <div class="pk-row-center-wrap-lg">
      <strong class="i18n-raw">#${escapeHtml(String(step.step ?? ''))}</strong>
      <code class="i18n-raw">${escapeHtml(step.tool || '')}</code>
      <span class="i18n-raw">${escapeHtml(String(step.duration_s ?? 0))}s</span>
      <span class="i18n-raw">exit ${escapeHtml(String(step.exit_code ?? ''))}</span>
      <span class="${step.ok ? 'badge badge-success' : 'badge badge-danger'} i18n-raw">${step.ok ? '✓' : '✗'}</span>
      ${step.snippet ? `<details><summary>${escapeHtml(t('sandbox_tasks.detail.snippet', '输出摘要'))}</summary><pre class="i18n-raw">${escapeHtml(step.snippet)}</pre></details>` : ''}
    </div>`).join('')
    : `<p>${escapeHtml(t('sandbox_tasks.detail.no_steps', '暂无步骤记录'))}</p>`;
  const artifactsHtml = artifacts.length ? artifacts.map((artifact, index) => `
    <div class="pk-row-center-wrap-lg">
      <span class="i18n-raw">${escapeHtml(artifact.filename || '')}</span>
      <span class="pk-muted-sm i18n-raw">${escapeHtml(artifact.mime || '')} · ${escapeHtml(String(artifact.size ?? 0))} B</span>
      <span id="sandbox-artifact-thumb-${index}"></span>
      ${artifact.previewable || artifact.preview_url ? `<button class="btn btn-ghost btn-sm" data-action="sandboxTasksPreviewArtifact" data-action-args='[${index}]'>${escapeHtml(t('sandbox_tasks.detail.preview', '预览'))}</button>` : ''}
      ${artifact.download_url ? `<button class="btn btn-ghost btn-sm" data-action="sandboxTasksDownloadArtifact" data-action-args='[${index}]'>${escapeHtml(t('sandbox_tasks.detail.download', '下载'))}</button>` : ''}
    </div>`).join('')
    : `<p>${escapeHtml(t('sandbox_tasks.detail.no_artifacts', '暂无产物'))}</p>`;
  body.innerHTML = `
    <div class="pk-row-center-wrap-lg">
      <span class="${_sandboxTasksBadgeClass(detail.status)} i18n-raw">${escapeHtml(_sandboxTasksStatusLabel(detail.status))}</span>
      <code class="i18n-raw">${escapeHtml(detail.task_id || '')}</code>
      <span class="i18n-raw">${escapeHtml(String(detail.steps_used ?? 0))} / ${escapeHtml(String(detail.max_steps ?? 0))}</span>
      <span class="i18n-raw">${escapeHtml(String(detail.duration_s ?? 0))}s</span>
      ${detail.error_code ? `<span class="i18n-raw">${escapeHtml(t('sandbox_tasks.detail.error_code', '错误码'))}：${escapeHtml(detail.error_code)}</span>` : ''}
    </div>
    ${detail.goal_preview ? `<p class="i18n-raw">${escapeHtml(detail.goal_preview)}</p>` : ''}
    ${detail.summary ? `<p class="i18n-raw"><strong>${escapeHtml(t('sandbox_tasks.detail.summary', '结论摘要'))}：</strong>${escapeHtml(detail.summary)}</p>` : ''}
    ${detail.error_detail ? `<p class="i18n-raw"><strong>${escapeHtml(t('sandbox_tasks.detail.error_detail', '错误详情'))}：</strong>${escapeHtml(detail.error_detail)}</p>` : ''}
    ${waitingHtml}
    <h4>${escapeHtml(t('sandbox_tasks.detail.timeline', '步骤时间线'))}</h4>
    ${stepsHtml}
    <h4>${escapeHtml(t('sandbox_tasks.detail.artifacts', '产物'))}</h4>
    ${artifactsHtml}`;
  if (typeof AdminActions !== "undefined") AdminActions.enhance(body);
  artifacts.forEach((artifact, index) => {
    if (String(artifact.mime || '').startsWith('image/') && artifact.preview_url) {
      _sandboxTasksLoadThumb(artifact, index);
    }
  });
}

async function _sandboxTasksLoadThumb(artifact, index) {
  const slot = document.getElementById('sandbox-artifact-thumb-' + index);
  if (!slot) return;
  try {
    const response = await _sandboxTasksFetchAuthed(artifact.preview_url);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    _sandboxTasksBlobUrls.push(url);
    slot.innerHTML = `<img class="i18n-raw" alt="">`;
    const img = slot.querySelector('img');
    if (img) {
      img.src = url;
      img.addEventListener('click', () => sandboxTasksPreviewArtifact(index));
    }
  } catch (_error) { /* thumbnail is best-effort; preview button remains */ }
}

async function sandboxTasksPreviewArtifact(index) {
  const artifact = _sandboxTasksDetail && Array.isArray(_sandboxTasksDetail.artifacts)
    ? _sandboxTasksDetail.artifacts[index] : null;
  if (!artifact) return;
  const modal = document.getElementById('sandbox-tasks-preview-modal');
  const img = document.getElementById('sandbox-tasks-preview-image');
  const frame = document.getElementById('sandbox-tasks-preview-frame');
  const text = document.getElementById('sandbox-tasks-preview-text');
  const title = document.getElementById('sandbox-tasks-preview-title');
  if (!modal || !img || !frame || !text) return;
  if (title) title.textContent = artifact.filename || t('sandbox_tasks.preview.title', '产物预览');
  img.hidden = true; frame.hidden = true; text.hidden = true;
  const url = artifact.preview_url || artifact.download_url;
  if (!url) return;
  try {
    const response = await _sandboxTasksFetchAuthed(url);
    const mime = String(artifact.mime || '');
    if (mime.startsWith('image/')) {
      const blob = await response.blob();
      const blobUrl = URL.createObjectURL(blob);
      _sandboxTasksBlobUrls.push(blobUrl);
      img.src = blobUrl;
      img.hidden = false;
    } else if (mime.includes('html')) {
      frame.srcdoc = await response.text();
      frame.hidden = false;
    } else {
      text.textContent = await response.text();
      text.hidden = false;
    }
    if (window.AdminModal) AdminModal.open(modal, sandboxTasksClosePreview);
    else modal.classList.add('open');
  } catch (error) {
    _sandboxTasksSetStatus(String(error && error.message || error));
  }
}

function sandboxTasksClosePreview() {
  const modal = document.getElementById('sandbox-tasks-preview-modal');
  if (!modal) return;
  if (window.AdminModal) AdminModal.close(modal);
  else modal.classList.remove('open');
}

async function sandboxTasksDownloadArtifact(index) {
  const artifact = _sandboxTasksDetail && Array.isArray(_sandboxTasksDetail.artifacts)
    ? _sandboxTasksDetail.artifacts[index] : null;
  if (!artifact || !artifact.download_url) return;
  try {
    const response = await _sandboxTasksFetchAuthed(artifact.download_url);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    _sandboxTasksBlobUrls.push(url);
    const link = document.createElement('a');
    link.href = url;
    link.download = artifact.filename || 'artifact';
    link.click();
  } catch (error) {
    _sandboxTasksSetStatus(String(error && error.message || error));
  }
}
