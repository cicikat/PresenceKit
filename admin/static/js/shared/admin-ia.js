'use strict';
/* Admin V3.5 information architecture: module landings, area drawers and
   section subviews. Data lives in js/admin-ia-data.js (ADMIN_IA_DATA).
   A "section view" shows exactly one [data-layout-key] block of a host page
   under a subview header (back to the module landing + section title);
   whole-page views show the full fragment under the same header. */
(function () {
  const DATA = typeof ADMIN_IA_DATA !== 'undefined' ? ADMIN_IA_DATA : null;
  if (!DATA) return;
  const LANDINGS = new Set(Object.values(DATA.groups).map((group) => group[2]));
  let pending = null; // {page, section, focus} requested before goto()
  let lastView = { page: null, section: null }; // survives same-page reloads

  /* Cardfix: real navigation stack. applyView records every applied view;
     the subview back button and each breadcrumb segment walk this stack
     instead of jumping straight to the module landing. Persisted in
     sessionStorage so refresh / language-switch reloads keep the levels. */
  const STACK_KEY = 'admin_ia_stack';
  let navStack = [];
  try {
    const saved = JSON.parse(sessionStorage.getItem(STACK_KEY) || '[]');
    if (Array.isArray(saved)) {
      navStack = saved.filter((e) => e && typeof e.page === 'string'
        && (isLanding(e.page) || pageInfo(e.page))).slice(-50);
    }
  } catch (_error) { /* stack is best-effort */ }
  let stackNavPending = false; // next applyView is a back/crumb walk: no push

  function persistStack() {
    try { sessionStorage.setItem(STACK_KEY, JSON.stringify(navStack.slice(-50))); }
    catch (_error) { /* in-memory stack still works */ }
  }
  const entryKey = (e) => `${e.page}::${e.section || ''}`;

  function recordView(page, section) {
    if (stackNavPending) { stackNavPending = false; persistStack(); return; }
    if (isLanding(page)) {
      const entry = { page, section: null };
      const top = navStack[navStack.length - 1];
      if (!top || entryKey(top) !== entryKey(entry)) navStack = [entry];
      persistStack();
      return;
    }
    const entry = { page, section: section || null };
    const existing = navStack.findIndex((e) => entryKey(e) === entryKey(entry));
    if (existing >= 0) { navStack = navStack.slice(0, existing + 1); persistStack(); return; }
    const group = groupOf(page);
    const landing = group ? DATA.groups[group][2] : null;
    if (!navStack.length || navStack[0].page !== landing) {
      navStack = landing ? [{ page: landing, section: null }] : [];
    }
    // Drop stale branches from other pages, keep the landing root.
    navStack = navStack.filter((e, i) => i === 0 || e.page === page);
    const def = defaultSection(page);
    if (section && def && section !== def) {
      const defKey = `${page}::${def}`;
      if (!navStack.some((e) => entryKey(e) === defKey)) {
        navStack.push({ page, section: def });
      }
    }
    navStack.push(entry);
    persistStack();
  }

  function applyStackTarget(target) {
    stackNavPending = true;
    if (!target) return;
    if (target.section) gotoSectionView(target.page, target.section);
    else if (typeof goto === 'function') goto(target.page);
  }

  function goBack() {
    if (navStack.length > 1) {
      navStack.pop();
      persistStack();
      applyStackTarget(navStack[navStack.length - 1]);
      return;
    }
    const group = groupOf(lastView.page);
    if (group && typeof goto === 'function') goto(DATA.groups[group][2]);
  }

  function goToLevel(index) {
    if (index < 0 || index >= navStack.length) return;
    if (index === navStack.length - 1) return;
    navStack = navStack.slice(0, index + 1);
    persistStack();
    applyStackTarget(navStack[navStack.length - 1]);
  }

  const label = (key, zh) => (typeof t === 'function' ? t(key, zh) : zh);
  const pageInfo = (page) => DATA.pages[page] || null;
  const groupOf = (page) => {
    const info = pageInfo(page);
    return info ? info[0] : null;
  };
  const sectionList = (page) => DATA.sections[page] || null;
  const sectionMeta = (page, key) => {
    const list = sectionList(page);
    if (!list) return null;
    return list.find((entry) => entry[0] === key) || null;
  };

  function isLanding(page) {
    return LANDINGS.has(page);
  }

  function defaultSection(page) {
    const list = sectionList(page);
    return list && list.length ? list[0][0] : null;
  }

  /* Resolve which section a navigation should show: an explicit pending
     request wins, then an alias that names a section, then (for same-page
     reloads such as a language switch) the section already on screen,
     then the page default. */
  function resolveSection(page, requestedPage, keepSection) {
    if (pending && pending.page === page) {
      const section = pending.section;
      pending = null;
      return section;
    }
    if (requestedPage && requestedPage !== page && sectionMeta(page, requestedPage)) {
      return requestedPage;
    }
    if (keepSection && lastView.page === page && lastView.section
      && sectionMeta(page, lastView.section)) {
      return lastView.section;
    }
    return defaultSection(page);
  }

  function expandCollapses(sectionEl) {
    if (!sectionEl || typeof sectionEl.querySelectorAll !== 'function') return;
    sectionEl.querySelectorAll('.pk-collapse').forEach((block) => {
      if (block.classList.contains('pk-open')) return;
      const head = block.querySelector('.pk-collapse-head');
      if (head) head.click();
    });
  }

  function focusTarget(root, focusId) {
    if (!focusId || !root) return;
    const target = document.getElementById(focusId);
    if (!target || !root.contains(target)) return;
    // Focused deep links may point into a native disclosure. Only open its ancestors.
    for (let node = target.parentElement; node && node !== root; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    const host = target.closest('.card, .pk-collapse, section') || target;
    requestAnimationFrame(() => {
      host.scrollIntoView({ block: 'start', behavior: 'smooth' });
      host.classList.add('consolidated-section-focus');
      setTimeout(() => host.classList.remove('consolidated-section-focus'), 1600);
    });
  }

  function areaLinks(container) {
    for (const card of container.querySelectorAll('.moduleentry, .detailtile')) {
      if (card.querySelector('.task-links')) continue;
      const action = card.querySelector('button[data-action-args]');
      if (!action) continue;
      const [key, section] = JSON.parse(action.dataset.actionArgs);
      let tasks;
      if (action.dataset.action === 'openAreaDrawer') {
        tasks = DATA.areas[key]?.[2];
      } else if (section || !pageInfo(key)) {
        action.dataset.iaDirect = 'true';
      } else {
        tasks = sectionList(key)?.filter(([id]) => id !== 'behavior-index')
          .map(([id, name, fallback]) => [name, fallback, key, id]);
        if (!tasks?.length) action.dataset.iaDirect = 'true';
      }
      if (!tasks?.length) continue;
      const links = document.createElement('div');
      links.className = 'task-links';
      for (const [name, fallback, page, part, focus] of tasks) {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.i18n = name;
        button.textContent = label(name, fallback);
        button.addEventListener('click', () => gotoSectionView(page, part, focus));
        links.append(button);
      }
      card.querySelector(':scope > p')?.remove();
      card.append(links);
    }
  }

  function jumpLinks(container, header) {
    const panels = container.querySelectorAll(
      ':scope > .card, :scope > .cardbody > .card, :scope > .behavior-section-body > .card');
    const links = document.createElement('div');
    links.className = 'task-links panel-links';
    for (const panel of panels) {
      if (panel.matches('.is-hidden, [hidden], .ia-hidden') || panel.closest('.modal-backdrop')) continue;
      const title = panel.querySelector(':scope > .cardhead :is(h2,h3), :scope > .card-header h3, :scope > summary');
      if (!title?.textContent.trim()) continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = title.textContent.trim();
      button.addEventListener('click', () => {
        if (panel.tagName === 'DETAILS') panel.open = true;
        panel.scrollIntoView({block:'start'});
        title.tabIndex = -1;
        title.focus({preventScroll:true});
      });
      links.append(button);
    }
    if (links.childElementCount >= 3) header.append(links);
  }

  function buildSubviewHeader(page, sectionKey) {
    const header = document.createElement('div');
    header.className = 'subview-header';
    const group = groupOf(page);
    const back = document.createElement('button');
    back.type = 'button';
    back.className = 'btn btn-ghost btn-sm subview-back';
    back.textContent = `← ${label('nav.back', '返回上一级')}`;
    back.addEventListener('click', () => goBack());
    header.appendChild(back);
    const heading = document.createElement('h2');
    heading.className = 'subview-title';
    if (sectionKey) {
      const meta = sectionMeta(page, sectionKey);
      heading.textContent = meta ? label(meta[1], meta[2]) : sectionKey;
    } else {
      const info = pageInfo(page);
      heading.textContent = info ? label(info[1], page) : page;
    }
    header.appendChild(heading);
    return header;
  }

  /* Apply the IA view for a freshly shown page. Returns the active section
     key (or null for whole-page / landing views). */
  function applyView(page, requestedPage, focusId, keepSection) {
    const container = document.getElementById(`page-${page}`);
    if (!container) return null;
    container.querySelectorAll(':scope > .subview-header').forEach((node) => node.remove());
    const sections = Array.from(container.querySelectorAll(':scope > [data-layout-key]'));
    if (isLanding(page) || !pageInfo(page)) {
      sections.forEach((el) => el.classList.remove('ia-hidden'));
      if (isLanding(page)) {
        areaLinks(container);
        recordView(page, null);
      }
      renderCrumb(page, null);
      return null;
    }
    let active = null;
    if (sections.length && sectionList(page)) {
      const pendingFocus = pending && pending.page === page ? pending.focus : null;
      active = resolveSection(page, requestedPage, keepSection);
      sections.forEach((el) => {
        el.classList.toggle('ia-hidden', el.dataset.layoutKey !== active);
      });
      const activeEl = sections.find((el) => el.dataset.layoutKey === active) || null;
      expandCollapses(activeEl);
      container.insertBefore(buildSubviewHeader(page, active), container.firstChild);
      focusTarget(activeEl, focusId || pendingFocus);
    } else {
      sections.forEach((el) => el.classList.remove('ia-hidden'));
      container.insertBefore(buildSubviewHeader(page, null), container.firstChild);
      if (focusId) focusTarget(container, focusId);
    }
    const scope = active ? sections.find(el => el.dataset.layoutKey === active) : container;
    if (scope) {
      const header = container.querySelector(':scope > .subview-header');
      const title = scope.querySelector(':scope > .cardhead > :is(h2,h3):only-child');
      if (title) title.parentElement.classList.toggle('subview-repeat',
        title.textContent.trim() === header.querySelector('.subview-title').textContent.trim());
      jumpLinks(scope, header);
    }
    recordView(page, active);
    renderCrumb(page, active);
    lastView = { page, section: active };
    return active;
  }

  /* Breadcrumb: every segment except the current one is a button that walks
     the nav stack back to that level. */
  function renderCrumb(page, sectionKey) {
    const crumb = document.getElementById('admin-crumb');
    if (!crumb) return;
    crumb.replaceChildren();
    const addSep = () => {
      const sep = document.createElement('span');
      sep.className = 'crumb-sep';
      sep.textContent = '/';
      sep.setAttribute('aria-hidden', 'true');
      crumb.appendChild(sep);
    };
    const addSeg = (text, stackIndex) => {
      if (crumb.children.length) addSep();
      if (stackIndex === null || stackIndex === undefined) {
        const span = document.createElement('span');
        span.className = 'crumb-seg crumb-seg-current';
        span.textContent = text;
        span.setAttribute('aria-current', 'page');
        crumb.appendChild(span);
        return;
      }
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'crumb-seg';
      btn.textContent = text;
      btn.addEventListener('click', () => goToLevel(stackIndex));
      crumb.appendChild(btn);
    };
    const info = pageInfo(page);
    if (isLanding(page)) {
      const entry = Object.entries(DATA.groups).find(([, group]) => group[2] === page);
      if (entry) {
        addSeg(label(entry[1][0], ''), null);
        addSeg(label(entry[1][1], page), null);
      }
      return;
    }
    if (!info) {
      const link = document.querySelector(`#admin-navigation a[data-page="${page}"]`);
      addSeg(link ? link.textContent.trim() : page, null);
      return;
    }
    const group = DATA.groups[info[0]];
    if (!group) return;
    // Stack indices: 0 = group landing, then this page's entries in order.
    const landingIndex = navStack.length && navStack[0].page === group[2] ? 0 : -1;
    addSeg(label(group[0], ''), null);
    addSeg(label(group[1], info[0]), landingIndex >= 0 ? landingIndex : null);
    if (sectionKey) {
      const pageEntryIndex = navStack.findIndex(
        (e) => e.page === page && (e.section || null) === (defaultSection(page) || null));
      addSeg(label(info[1], page), pageEntryIndex >= 0 ? pageEntryIndex : null);
      const meta = sectionMeta(page, sectionKey);
      addSeg(meta ? label(meta[1], meta[2]) : sectionKey, null);
    } else {
      addSeg(label(info[1], page), null);
    }
  }

  /* Reveal the section view that owns an element (command palette switches). */
  function revealForElement(element) {
    const pageEl = element ? element.closest('.page') : null;
    if (!pageEl) return;
    const page = pageEl.id.replace(/^page-/, '');
    const sectionEl = element.closest('[data-layout-key]');
    if (!sectionEl || !sectionList(page)) return;
    applyView(page, sectionEl.dataset.layoutKey);
  }

  function gotoSectionView(page, section, focus) {
    pending = { page, section: section || defaultSection(page), focus: focus || null };
    if (typeof goto === 'function') goto(page);
  }

  function gotoSection(page, section) {
    gotoSectionView(page, section, null);
  }

  window.AdminIA = {
    applyView,
    renderCrumb,
    revealForElement,
    gotoSectionView,
    // Drawer implementation lives in js/shared/admin-drawer.js (line cap);
    // these wrappers resolve it lazily at call time.
    openAreaDrawer: (...args) => window.AdminDrawer?.openAreaDrawer(...args),
    openPageDrawer: (...args) => window.AdminDrawer?.openPageDrawer(...args),
    goBack,
    isLanding,
    groupOf,
    pageInfo,
    sectionList,
    sectionMeta,
    defaultSection,
    data: DATA,
  };
  window.gotoSection = gotoSection;
})();
