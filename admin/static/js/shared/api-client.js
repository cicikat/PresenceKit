// AR-03 single owner; classic function exports preserve existing HTML/domain consumers.
async function withAdminDeadline(run, timeoutMs, parentSignal) {
  if (!timeoutMs) return run(parentSignal);
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (parentSignal?.aborted) abort();
  else parentSignal?.addEventListener('abort', abort, {once: true});
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  try { return await run(controller.signal); }
  catch (error) {
    if (timedOut) throw new Error(t('common.request_timeout', '请求超时，请重试。'));
    throw error;
  } finally {
    clearTimeout(timer);
    parentSignal?.removeEventListener('abort', abort);
  }
}

function escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function authHeaders(extra) {
  return { 'Authorization': `Bearer ${TOKEN}`, 'Content-Type': 'application/json', ...extra };
}

async function api(method, path, body, options = {}) {
  const opts = { method, headers: authHeaders(), ...(options.signal ? {signal: options.signal} : {}) };
  if (body !== undefined) opts.body = JSON.stringify(body);
  if (method !== 'GET' && options.editor) {
    if (options.editor.required && !options.editor.tag) throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
    if (options.editor.tag) opts.headers['If-Match'] = options.editor.tag;
    if (options.historyTag) opts.headers['X-Presence-History-Match'] = options.historyTag;
  }
  // Bound reads, including body consumption. Writes keep their existing result
  // semantics: a timeout must not imply that an uncertain save was rejected.
  return withAdminDeadline(async signal => {
    const r = await fetch(BASE + path, {...opts, ...(signal ? {signal} : {})});
    const text = await r.text();
    const contentType = r.headers.get('content-type') || '';
    // 网关误拦/路径未命中时返回的是整页 HTML，绝不能把源码塞进提示框。
    if (contentType.includes('text/html') || /^\s*<(!doctype|html)/i.test(text)) {
      throw new Error(`网关返回 HTML ${r.status}（疑似反代拦截或路径未命中，非后端 JSON 响应）`);
    }
    if (r.status === 503 && r.headers.get('X-Presence-Config-Status') === 'saved-reload-failed') {
      const error = new Error(t('settings_center.saved_reload_failed', '配置已保存，但重载未完成。请刷新核对生效状态。'));
      error.configSaved = true;
      throw error;
    }
    if (options.editor && [409, 412, 428].includes(r.status)) {
      const error = new Error(t('editor.conflict','未保存，已保留草稿。请重新打开设置核对最新值。'));
      error.editorConflict = true;
      throw error;
    }
    if (!r.ok) {
      throw new Error(`HTTP ${r.status}: ${text}`);
    }
    if (options.editor) options.editor.tag = r.headers.get('ETag');
    if (!text) return {};
    try { return JSON.parse(text); }
    catch { throw new Error(`网关返回非 JSON 响应 ${r.status}（疑似反代拦截或路径未命中，非后端 JSON 响应）`); }
  }, method === 'GET' ? (options.timeoutMs ?? 10000) : 0, options.signal);
}
