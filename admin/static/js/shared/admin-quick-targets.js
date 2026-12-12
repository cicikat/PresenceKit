// Static IDs only. Never store labels, draft content, identity or credentials.
(function () {
  'use strict';
  const key = 'admin.favorites.v1';
  const text = (zh, en) => designText(zh, en);
  const current = () => document.getElementById('app')?.style.display === 'flex'
    && document.getElementById('auth-overlay')?.style.display === 'none';
  let generation = 0;
  function entries() {
    const data = window.AdminIA?.data;
    return Object.entries(data?.quickTargets || {}).flatMap(([id, values]) => {
      const [page, section, selector, zh, en, aliases] = values;
      if (!data.pages[page] || (section && !AdminIA.sectionMeta(page, section))) return [];
      return [{id, page, section, selector, label:text(zh, en), kind:'shortcut', aliases:[zh, en, ...aliases]}];
    });
  }

  function ids(choices) {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || '[]');
      const known = new Set(choices.map(e => e.id));
      return new Set(Array.isArray(saved) ? saved.filter(id => id && known.has(id)).slice(0, 40) : []);
    } catch { return new Set(); }
  }

  async function authorized() {
    if (!current()) return false;
    const session = _loginSequence;
    try {
      const identity = await api('GET', '/auth/whoami');
      return session === _loginSequence && current() && identity?.capabilities?.panel_admin === true;
    } catch { return false; }
  }

  function warning() {
    if (current()) toast(text('无法确认管理权限，请重新登录', 'Check your admin sign-in'), 'err');
  }

  async function toggle(entry, choices) {
    if (!await authorized()) { warning(); return false; }
    const saved = ids(choices);
    if (saved.has(entry.id)) saved.delete(entry.id);
    else {
      if (saved.size >= 40) { toast(text('最多收藏 40 个入口', 'Up to 40 favorites'), 'warn'); return false; }
      saved.add(entry.id);
    }
    try { localStorage.setItem(key, JSON.stringify([...saved])); }
    catch { toast(text('浏览器未能保存收藏', 'Unable to save favorites'), 'err'); return false; }
    return true;
  }

  function expose(target) {
    const row = target.closest('[data-feature-row]');
    if (row?.hidden) {
      const filter = document.querySelector('#page-feature-center input[type=search]');
      if (filter) { filter.value = ''; filterCenterFeatures(''); }
    }
    for (let n = target; n && !n.classList.contains('page'); n = n.parentElement) {
      if (n.tagName === 'DETAILS') n.open = true;
      if (n.dataset.pkCollapsed === 'true') n.querySelector(':scope > .cardhead > .pk-collapse, :scope > .card-header > .pk-collapse')?.click();
    }
  }

  async function open(id) {
    const entry = entries().find(row => row.id === id);
    if (!entry || !current()) return false;
    const epoch = ++generation;
    const session = _loginSequence;
    const live = () => epoch === generation && session === _loginSequence && current();
    const before = _navigationGeneration;
    if (!await authorized()) { if (live()) warning(); return false; }
    if (!live() || before !== _navigationGeneration) return false;
    const loading = goto(entry.page, {section: entry.section || null});
    const route = _navigationGeneration;
    await loading;
    const root = document.getElementById('page-' + entry.page);
    const active = () => live() && route === _navigationGeneration && root?.classList.contains('active');
    if (!active()) return false;
    if (id === 'deployment') {
      const tab = root.querySelector('[data-action="ownerTurnSelectTab"][data-action-args*=deployment]');
      tab?.click();
    }
    const deadline = Date.now() + 10500;
    while (active()) {
      let target = root.querySelector(entry.selector);
      // The overview above the receipts expands after a separate async read.
      const waiting = id === 'autonomy-records' && root.querySelector('#autonomy-overview[aria-busy=true], #autonomy-overview .loading');
      if (!waiting && target && (id !== 'proactive' || target.value !== '') &&
          (id !== 'routing' || target.options.length) && (id !== 'relay' || (target.textContent.trim() && root.querySelector('#mobile-wake-summary')?.textContent.trim()))) {
        if (id === 'tool-loop') {
          const advanced = root.querySelector('#tool-loop-advanced');
          if (advanced) advanced.open = true;
        }
        expose(target);
        if (target.matches(':disabled')) target = target.closest('[data-feature-row], label') || target;
        if (target.getClientRects().length) {
          if (target.tabIndex < 0) target.tabIndex = -1;
          await new Promise(resolve => requestAnimationFrame(resolve));
          if (!active()) return false;
          if (!target.isConnected || !target.getClientRects().length) continue;
          const heading = id === 'autonomy-records' && root.querySelector('#status-delivery-label');
          (heading || target).scrollIntoView({behavior:'instant',block:'center',inline:'nearest'});
          target.focus({preventScroll:true});
          const node = target.closest('label') || target;
          node.classList.add('command-target-flash');
          setTimeout(() => node.classList.remove('command-target-flash'), 1600);
          return document.activeElement === target;
        }
      }
      if (Date.now() >= deadline || root.querySelector('[data-page-load-error],[data-page-data-error]')) break;
      await new Promise(resolve => setTimeout(resolve, 75));
    }
    if (active()) toast(text('该入口未就绪，请刷新后再试', 'This control is unavailable. Refresh to retry.'), 'err');
    return false;
  }
  window.AdminQuickTargets = {entries, ids, current, authorized, toggle, warning, text, cancel: () => ++generation};
  window.openAdminTarget = open;
}());
