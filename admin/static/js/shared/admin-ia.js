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
    if (!target) return;
    const host = target.closest('.card, .pk-collapse, section, div') || target;
    requestAnimationFrame(() => {
      host.scrollIntoView({ block: 'start', behavior: 'smooth' });
      host.classList.add('consolidated-section-focus');
      setTimeout(() => host.classList.remove('consolidated-section-focus'), 1600);
    });
  }

  function buildSubviewHeader(page, sectionKey) {
    const header = document.createElement('div');
    header.className = 'subview-header';
    const group = groupOf(page);
    const back = document.createElement('button');
    back.type = 'button';
    back.className = 'btn btn-ghost btn-sm subview-back';
    back.textContent = `← ${label('ia.back_module', '返回模块页')}`;
    back.addEventListener('click', () => {
      if (group && typeof goto === 'function') goto(DATA.groups[group][2]);
    });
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
    renderCrumb(page, active);
    lastView = { page, section: active };
    return active;
  }

  function renderCrumb(page, sectionKey) {
    const crumb = document.getElementById('admin-crumb');
    if (!crumb) return;
    const info = pageInfo(page);
    if (isLanding(page)) {
      const entry = Object.entries(DATA.groups).find(([, group]) => group[2] === page);
      if (entry) {
        crumb.textContent = `${label(entry[1][0], '')} / ${label(entry[1][1], page)}`;
      }
      return;
    }
    if (!info) {
      const link = document.querySelector(`#admin-navigation a[data-page="${page}"]`);
      crumb.textContent = link ? link.textContent.trim() : page;
      return;
    }
    const group = DATA.groups[info[0]];
    if (!group) return;
    let text = `${label(group[0], '')} / ${label(group[1], info[0])} / ${label(info[1], page)}`;
    if (sectionKey) {
      const meta = sectionMeta(page, sectionKey);
      if (meta) text += ` / ${label(meta[1], meta[2])}`;
    }
    crumb.textContent = text;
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

  function openAreaDrawer(areaKey) {
    const area = DATA.areas[areaKey];
    if (!area || typeof openAdminDrawer !== 'function') return;
    const [groupKey, titleKey, entries] = area;
    const group = DATA.groups[groupKey];
    const title = group
      ? `${label(group[1], groupKey)} · ${label(titleKey, areaKey)}`
      : label(titleKey, areaKey);
    const list = document.createElement('div');
    list.className = 'ia-drawer-list';
    entries.forEach(([labelKey, labelZh, page, section, focus]) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'ia-drawer-row';
      const text = document.createElement('span');
      text.textContent = label(labelKey, labelZh);
      row.appendChild(text);
      const chevron = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      chevron.setAttribute('viewBox', '0 0 24 24');
      chevron.setAttribute('width', '15');
      chevron.setAttribute('height', '15');
      chevron.setAttribute('fill', 'none');
      chevron.setAttribute('stroke', 'currentColor');
      chevron.setAttribute('stroke-width', '1.65');
      chevron.setAttribute('stroke-linecap', 'round');
      chevron.setAttribute('stroke-linejoin', 'round');
      chevron.setAttribute('aria-hidden', 'true');
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('d', 'm9 5 7 7-7 7');
      chevron.appendChild(path);
      row.appendChild(chevron);
      row.addEventListener('click', () => {
        if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
        gotoSectionView(page, section, focus || null);
      });
      list.appendChild(row);
    });
    openAdminDrawer(title, list);
  }

  function gotoSection(page, section) {
    gotoSectionView(page, section, null);
  }

  window.AdminIA = {
    applyView,
    renderCrumb,
    revealForElement,
    gotoSectionView,
    openAreaDrawer,
    isLanding,
    groupOf,
    sectionMeta,
    defaultSection,
    data: DATA,
  };
  window.openAreaDrawer = openAreaDrawer;
  window.gotoSection = gotoSection;
})();
