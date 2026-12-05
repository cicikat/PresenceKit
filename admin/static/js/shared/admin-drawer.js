'use strict';
/* Admin V3.5 drawers (split from admin-ia.js for the architecture line cap):
   area drawers, the universal page drawer that landing/overview cards open,
   rich drawer rows (icon chip + title + subtitle + chevron) and the
   capture-phase interception that keeps landing cards from navigating
   directly. IA state and navigation stay in admin-ia.js (window.AdminIA). */
(function () {
  const IA = window.AdminIA;
  if (!IA || !IA.data) return;
  const DATA = IA.data;
  const label = (key, zh) => (typeof t === 'function' ? t(key, zh) : zh);
  const pageInfo = IA.pageInfo;
  const groupOf = IA.groupOf;
  const sectionList = IA.sectionList;
  const sectionMeta = IA.sectionMeta;
  const gotoSectionView = IA.gotoSectionView;
  const isLanding = IA.isLanding;
  function chevronSvg() {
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
    return chevron;
  }

  /* Icon for drawer rows: reuse the landing card icon registered for the
     target page (moduleentry/detailtile), falling back to the sidebar group
     icon. Nodes are cloned, never innerHTML (architecture gate). */
  let iconCache = null;
  function pageIconNode(page) {
    if (!iconCache) {
      iconCache = new Map();
      document.querySelectorAll('.moduleentry, .detailtile').forEach((card) => {
        const btn = card.querySelector('[data-action-args]');
        const icon = card.querySelector('.metricicon svg, .entryicon svg');
        if (!btn || !icon) return;
        try {
          const args = JSON.parse(btn.dataset.actionArgs || '[]');
          const target = args[0];
          if (target && !iconCache.has(target)) iconCache.set(target, icon);
        } catch (_error) { /* unparsable args: no icon */ }
      });
    }
    if (iconCache.has(page)) return iconCache.get(page);
    const group = groupOf(page);
    if (group) {
      const navIcon = document.querySelector(
        `#admin-navigation a[data-page="${DATA.groups[group][2]}"] .nav-module-icon svg`);
      if (navIcon) return navIcon;
    }
    return null;
  }

  function buildDrawerRow({ title, iconPage, focused, onClick }) {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'ia-drawer-row' + (focused ? ' ia-drawer-row-focus' : '');
    const chip = document.createElement('span');
    chip.className = 'ia-drawer-chip';
    chip.setAttribute('aria-hidden', 'true');
    const icon = iconPage ? pageIconNode(iconPage) : null;
    if (icon) {
      const clone = icon.cloneNode(true);
      clone.setAttribute('width', '18');
      clone.setAttribute('height', '18');
      chip.appendChild(clone);
    }
    row.appendChild(chip);
    const texts = document.createElement('span');
    texts.className = 'ia-drawer-texts';
    const titleEl = document.createElement('span');
    titleEl.className = 'ia-drawer-title';
    titleEl.textContent = title;
    texts.appendChild(titleEl);
    const subEl = document.createElement('span');
    subEl.className = 'ia-drawer-sub';
    texts.appendChild(subEl);
    row.appendChild(texts);
    row.appendChild(chevronSvg());
    row.addEventListener('click', onClick);
    return { row, subEl };
  }

  function drawerGroupLabel(text) {
    const el = document.createElement('div');
    el.className = 'ia-drawer-grouplabel';
    el.textContent = text;
    return el;
  }

  /* Subtitle for a drawer row: first description text inside the target
     section / focus card of the (possibly not yet loaded) host fragment. */
  function sectionSubtitle(page, sectionKey, focusId) {
    const container = document.getElementById(`page-${page}`);
    if (!container) return '';
    let scope = container;
    if (focusId && document.getElementById(focusId)) {
      scope = document.getElementById(focusId);
    } else if (sectionKey) {
      scope = container.querySelector(`[data-layout-key="${CSS.escape(sectionKey)}"]`) || container;
    }
    const el = scope.querySelector(
      '.admin-description, .sectionintro, .cardhead .note, .cardhead p, .cardbody > p')
      || scope.querySelector('p')
      || container.querySelector('.pagehead .sub, .pagehead-sub');
    const text = el ? el.textContent.trim().replace(/\s+/g, ' ') : '';
    return text.length > 90 ? `${text.slice(0, 90)}…` : text;
  }

  function fillSubtitles(page, pendingSubs) {
    if (typeof loadPageFragment !== 'function') return;
    loadPageFragment(page).then(() => {
      pendingSubs.forEach(({ subEl, section, focus }) => {
        if (subEl && !subEl.textContent) {
          subEl.textContent = sectionSubtitle(page, section, focus);
        }
      });
    }).catch(() => { /* subtitles are decorative */ });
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
    if (entries.length >= 6) list.appendChild(drawerGroupLabel(label(titleKey, areaKey)));
    const pendingSubs = [];
    entries.forEach(([labelKey, labelZh, page, section, focus]) => {
      const { row, subEl } = buildDrawerRow({
        title: label(labelKey, labelZh),
        iconPage: page,
        onClick: () => {
          if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
          gotoSectionView(page, section, focus || null);
        },
      });
      list.appendChild(row);
      pendingSubs.push({ subEl, section, focus: focus || null, page });
    });
    openAdminDrawer(title, list);
    const byPage = new Map();
    pendingSubs.forEach((item) => {
      if (!item.page) return;
      if (!byPage.has(item.page)) byPage.set(item.page, []);
      byPage.get(item.page).push(item);
    });
    byPage.forEach((items, page) => fillSubtitles(page, items));
  }

  /* Cardfix: every landing/overview card now opens this page drawer instead
     of navigating directly. Rows are the page's IA sections (the in-page
     directory section behaviour-index is skipped: the drawer replaces it),
     or, for section-less pages, the fragment's top-level cards as focus
     entries. Clicking a row is the only path into the detail view. */
  function harvestCards(container, page) {
    const out = [];
    container.querySelectorAll(':scope > .card, :scope > section, :scope > div > .card')
      .forEach((el, index) => {
        if (el.classList.contains('subview-header')) return;
        const titleEl = el.querySelector(
          ':scope > .cardhead h2, :scope > .cardhead h3, :scope > .card-header h2,'
          + ' :scope > .card-header h3, :scope > h2, :scope > h3');
        const text = titleEl ? titleEl.textContent.trim() : '';
        if (!text) return;
        if (!el.id) el.id = `ia-focus-${page}-${index}`;
        out.push({ title: text, focusId: el.id });
      });
    return out;
  }

  function openPageDrawer(page, opts = {}) {
    const info = pageInfo(page);
    if (typeof openAdminDrawer !== 'function' || !info) {
      if (typeof goto === 'function') goto(page);
      return;
    }
    const group = DATA.groups[info[0]];
    const title = group
      ? `${label(group[1], info[0])} · ${label(info[1], page)}`
      : label(info[1], page);
    const list = document.createElement('div');
    list.className = 'ia-drawer-list';
    const pendingSubs = [];
    const sections = sectionList(page);
    const addSectionRows = () => {
      const visible = sections.filter(([key]) => key !== 'behavior-index');
      if (visible.length >= 6) list.appendChild(drawerGroupLabel(label(info[1], page)));
      visible.forEach(([key, labelKey, labelZh]) => {
        const { row, subEl } = buildDrawerRow({
          title: label(labelKey, labelZh),
          iconPage: page,
          focused: Boolean(opts.focusSection) && opts.focusSection === key,
          onClick: () => {
            if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
            gotoSectionView(page, key);
          },
        });
        list.appendChild(row);
        pendingSubs.push({ subEl, section: key, focus: null });
      });
    };
    const addHarvestRows = (container) => {
      const harvested = container ? harvestCards(container, page) : [];
      if (!harvested.length) return false;
      harvested.forEach(({ title: cardTitle, focusId }) => {
        const { row, subEl } = buildDrawerRow({
          title: cardTitle,
          iconPage: page,
          onClick: () => {
            if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
            if (typeof goto === 'function') goto(page, { focusId });
          },
        });
        list.appendChild(row);
        pendingSubs.push({ subEl, section: null, focus: focusId });
      });
      return true;
    };
    if (sections && sections.length) {
      addSectionRows();
    } else {
      const container = document.getElementById(`page-${page}`);
      if (!addHarvestRows(container)) {
        const { row } = buildDrawerRow({
          title: label(info[1], page),
          iconPage: page,
          onClick: () => {
            if (typeof closeAdminDrawer === 'function') closeAdminDrawer();
            if (typeof goto === 'function') goto(page);
          },
        });
        row.dataset.iaFallbackRow = 'true';
        list.appendChild(row);
      }
    }
    openAdminDrawer(title, list);
    if (pendingSubs.length) fillSubtitles(page, pendingSubs);
    if ((!sections || !sections.length) && typeof loadPageFragment === 'function') {
      loadPageFragment(page).then((container) => {
        const fallback = list.querySelector('[data-ia-fallback-row]');
        if (fallback && container) {
          // Only drop the fallback row once real rows exist: removing it
          // before a harvest that finds nothing left an empty drawer
          // (owner-turn-api, whose cards are nested below harvest depth).
          if (addHarvestRows(container)) {
            fallback.remove();
            fillSubtitles(page, pendingSubs);
          }
        }
      }).catch(() => { /* fallback row still works */ });
    }
  }

  /* Landing/overview cards must never navigate directly: intercept their
     goto/gotoSection clicks in the capture phase (before the data-action
     dispatcher runs) and open the page drawer instead. Sidebar rows, the
     topbar and detail-page cross-links are outside landing .page hosts and
     keep their direct behaviour; Ctrl+K stays a direct jump. */
  document.addEventListener('click', (event) => {
    const el = event.target && event.target.closest
      ? event.target.closest('[data-action="goto"], [data-action="gotoSection"]')
      : null;
    if (!el) return;
    if (el.dataset.iaDirect === 'true') return;
    if (el.closest('#admin-drawer, #admin-command-modal, #admin-navigation, .admin-topbar')) return;
    const host = el.closest('.page');
    if (!host) return;
    const hostPage = host.id.replace(/^page-/, '');
    if (hostPage !== 'overview' && !isLanding(hostPage)) return;
    let args = [];
    try { args = JSON.parse(el.dataset.actionArgs || '[]'); } catch (_error) { args = []; }
    const target = args[0];
    if (!target) return;
    event.preventDefault();
    event.stopPropagation();
    if (el.dataset.action === 'gotoSection') {
      openPageDrawer(target, { focusSection: args[1] || null });
      return;
    }
    if (isLanding(target)) {
      const entry = Object.entries(DATA.groups).find(([, g]) => g[2] === target);
      if (entry && typeof goto === 'function') goto(target);
      return;
    }
    if (pageInfo(target)) { openPageDrawer(target); return; }
    const aliased = (typeof ADMIN_PAGE_ALIASES !== 'undefined' && ADMIN_PAGE_ALIASES[target])
      || target;
    if (pageInfo(aliased)) {
      openPageDrawer(aliased, { focusSection: sectionMeta(aliased, target) ? target : null });
      return;
    }
    for (const [p, list] of Object.entries(DATA.sections)) {
      if (list.some((e) => e[0] === target)) {
        openPageDrawer(p, { focusSection: target });
        return;
      }
    }
    if (typeof goto === 'function') goto(target);
  }, true);

  window.AdminDrawer = { openAreaDrawer, openPageDrawer };
  window.openAreaDrawer = openAreaDrawer;
  window.openPageDrawer = openPageDrawer;
})();
