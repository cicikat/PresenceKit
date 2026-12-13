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
    if (!data) return [];
    const targets = Object.entries(data.quickTargets).flatMap(([id, values]) => {
      const [page, section, selector, zh, en, aliases] = values;
      if (!data.pages[page] || (section && !AdminIA.sectionMeta(page, section))) return [];
      return [{id, page, section, selector, label:text(zh, en), kind:'shortcut', aliases:[zh, en, ...aliases]}];
    });
    for (const [page, sections] of Object.entries(data.sections)) {
      for (const [section, labelKey, zh] of sections) {
        targets.push({id:'section:' + section, page, section, kind:'shortcut', sectionRoot:true,
          label:t(labelKey, zh), aliases:[zh, section], selector:'[data-layout-key="' + section + '"]'});
      }
    }
    for (const [, , rows] of Object.values(data.areas)) {
      for (const [labelKey, zh, page, section, focus] of rows) {
        if (!focus) continue;
        targets.push({id:'card:' + focus, page, section, kind:'shortcut',
          label:t(labelKey, zh), aliases:[zh, focus], selector:'#' + CSS.escape(focus)});
      }
    }
    return targets;
  }

  function savedIds() {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || '[]');
      return Array.isArray(saved) ? saved.filter(id => typeof id === 'string').slice(0, 40) : [];
    } catch { return []; }
  }

  function ids(choices) {
    const known = new Set(choices.map(e => e.id));
    return new Set(savedIds().filter(id => known.has(id)));
  }

  async function authorized() {
    if (!current()) return false;
    const session = _loginSequence;
    let allowed = false;
    try {
      const identity = await api('GET', '/auth/whoami');
      allowed = identity?.capabilities?.panel_admin === true;
    } catch { allowed = false; }
    if (session !== _loginSequence || !current()) return false;
    if (!allowed) clearPins();
    return allowed;
  }

  function warning() {
    if (current()) toast(text('无法确认管理权限，请重新登录', 'Check your admin sign-in'), 'err');
  }

  async function toggle(entry, choices) {
    if (!await authorized()) { warning(); return false; }
    const saved = ids(getChoices ? getChoices() : choices);
    if (saved.has(entry.id)) saved.delete(entry.id);
    else {
      if (saved.size >= 40) { toast(text('最多收藏 40 个入口', 'Up to 40 favorites'), 'warn'); return false; }
      saved.add(entry.id);
    }
    try { localStorage.setItem(key, JSON.stringify([...saved])); }
    catch { toast(text('浏览器未能保存收藏', 'Unable to save favorites'), 'err'); return false; }
    renderPins();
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

  async function open(entry) {
    if (!entry || !current()) return false;
    const {id} = entry;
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
        if (target.matches(':disabled')) target = target.closest('[data-feature-row], label') || target.parentElement;
        if (target.getClientRects().length) {
          if (target.tabIndex < 0) target.tabIndex = -1;
          await new Promise(resolve => requestAnimationFrame(resolve));
          if (!active()) return false;
          if (!target.isConnected || !target.getClientRects().length) continue;
          const heading = id === 'autonomy-records' && root.querySelector('#status-delivery-label');
          const large = target.offsetHeight > window.innerHeight / 2;
          if (entry.sectionRoot) root.closest('main').scrollTop = 0;
          else (heading || target).scrollIntoView({behavior:'instant',block:large ? 'start' : 'center',inline:'nearest'});
          target.focus({preventScroll:true});
          if (entry.sectionRoot) return document.activeElement === target;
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
  let pinHost, getChoices, activate, loadFields, loadCenter;
  let pinSession = -1;
  let pinRevision = 0;

  function clearPins() {
    ++pinRevision;
    pinSession = -1;
    if (!pinHost) return;
    pinHost.hidden = true;
    pinHost.replaceChildren();
    document.querySelectorAll('[data-feature-row] > button[data-pin-toggle]').forEach(button => button.remove());
  }

  function pinButton(label, action) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.addEventListener('click', action);
    return button;
  }

  function renderPins() {
    if (!pinHost || !current()) return;
    pinSession = _loginSequence;
    const choices = getChoices();
    const saved = ids(choices);
    const active = document.querySelector('.page.active');
    const page = active?.id.slice(5);
    const section = active?.querySelector(':scope > [data-layout-key]:not(.ia-hidden)')?.dataset.layoutKey;
    const here = choices.find(e => e.id === 'section:' + section) || choices.find(e => e.id === 'page:' + page);
    const content = document.createDocumentFragment();
    function star(entry, marked, row) {
      const button = pinButton(marked ? '★' : '☆', async () => {
        button.disabled = true;
        const changed = await toggle(entry, choices);
        button.disabled = false;
        if (changed && document.activeElement === document.body) {
          const next = [...(row || pinHost).querySelectorAll('[data-pin-toggle]')].find(el => el.dataset.pinToggle === entry.id);
          (next || pinHost.querySelector('button'))?.focus({preventScroll:true});
        }
      });
      button.dataset.pinToggle = entry.id;
      button.setAttribute('aria-pressed', String(marked));
      button.title = (marked ? text('取消收藏 ', 'Unpin ') : text('收藏 ', 'Pin ')) + entry.label;
      button.setAttribute('aria-label', button.title);
      return button;
    }
    for (const id of saved) {
      const entry = choices.find(e => e.id === id);
      const item = document.createElement('span');
      const go = pinButton(entry.label, () => activate({...entry, favorite:true}));
      go.dataset.pinGo = id;
      if (here === entry) go.setAttribute('aria-current', 'page');
      item.append(star(entry, true), go);
      content.append(item);
    }
    if (here && !saved.has(here.id)) {
      const add = star(here, false);
      add.append(' ', text('收藏当前页', 'Pin this page'));
      content.append(add);
    }
    pinHost.replaceChildren(content);
    pinHost.hidden = !pinHost.childElementCount;
    const controls = new Map(choices.filter(entry => entry.page === 'feature-center' && entry.id && entry.selector)
      .map(entry => [entry.id, entry]));
    for (const input of document.querySelectorAll('#page-feature-center [data-center-source][data-center-name]')) {
      const {centerSource:source, centerName:name} = input.dataset;
      const entry = controls.get(source + ':' + name) || choices.find(item => item.page === 'feature-center'
        && item.kind === 'shortcut' && input.matches(item.selector));
      const row = input.closest('[data-feature-row]');
      if (!row || !entry) continue;
      const old = row.querySelector(':scope > [data-pin-toggle]');
      const marked = saved.has(entry.id);
      if (old?.dataset.pinToggle === entry.id && old.getAttribute('aria-pressed') === String(marked)) continue;
      old?.remove();
      row.prepend(star(entry, marked, row));
    }
  }

  async function syncPins() {
    clearPins();
    if (!current()) return;
    const revision = pinRevision;
    const saved = savedIds();
    if (saved.length && !await authorized()) return;
    if (saved.some(id => id.startsWith('field:'))) await loadFields();
    if (saved.some(id => /^(flag|tool):/.test(id))) await loadCenter();
    if (revision === pinRevision && current()) renderPins();
  }

  function mountPins(choices, select, indexFields, indexCenter) {
    pinHost = document.getElementById('admin-pin-strip');
    if (!pinHost) return;
    getChoices = choices;
    activate = select;
    loadFields = indexFields;
    loadCenter = indexCenter;
    const refresh = () => { if (pinSession === _loginSequence && current()) renderPins(); };
    new MutationObserver(refresh).observe(document.getElementById('admin-crumb'), {childList:true});
    new MutationObserver(records => {
      if (records.some(change => [...change.addedNodes].some(node =>
        node.nodeType === 1 && (node.matches('[data-feature-row]') || node.querySelector('[data-feature-row]'))))) refresh();
    }).observe(document.getElementById('page-feature-center'), {childList:true, subtree:true});
    window.addEventListener('admin-language-changed', refresh);
    window.addEventListener('storage', event => { if (!event.key || event.key === key) syncPins(); });
    syncPins();
  }

  window.AdminQuickTargets = {entries, ids, current, authorized, toggle, warning, text, open,
    mountPins, syncPins, renderPins, cancel: () => ++generation};
  window.openAdminTarget = id => open(entries().find(row => row.id === id));
}());
