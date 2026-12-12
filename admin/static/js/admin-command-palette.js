// V3.5 infra: Ctrl+K command palette + shared right-side drawer.
// DOM is built with createElement/textContent only (no innerHTML debt).
(function () {
  'use strict';

  function _commandEntries() {
    // V3.5 IA: the sidebar only carries module rows now, so page entries
    // come from the IA data table (module landings + every settings page).
    const ia = window.AdminIA;
    if (ia && ia.data) {
      const label = (key, fallback) => (typeof t === 'function' ? t(key, fallback) : fallback);
      const navLabel = page => {
        const link = document.querySelector(`#admin-navigation a[data-page="${page}"]`);
        return link ? link.textContent.trim() : page;
      };
      const entries = [{page: 'overview', label: navLabel('overview'), group: label('nav.label.overview', '概览')}];
      Object.entries(ia.data.groups).forEach(([key, group]) => {
        entries.push({page: group[2], label: label(group[1], key), group: label(group[0], '')});
      });
      Object.entries(ia.data.pages).forEach(([page, info]) => {
        const group = ia.data.groups[info[0]];
        entries.push({
          page,
          label: label(info[1], page),
          group: group ? label(group[1], info[0]) : '',
        });
      });
      entries.push({page: 'guide', label: navLabel('guide'), group: ''});
      return entries.filter(entry => entry.page && entry.label);
    }
    return [...document.querySelectorAll('nav a[data-page]')].map(link => {
      const group = link.closest('.nav-group');
      const header = group ? group.previousElementSibling : null;
      return {
        page: link.dataset.page,
        label: (link.textContent || '').trim(),
        group: header ? header.textContent.replace(/[▾▸]/g, '').trim() : '',
      };
    }).filter(entry => entry.page && entry.label);
  }

  let _commandItems = [];
  let _commandSelected = 0;
  let _paletteRevision = 0;
  let _trigger;
  let _favoritesAllowed = false;
  const quick = window.AdminQuickTargets;

  function _choices() {
    return [..._commandEntries().map(entry => ({...entry, kind:'page', id:'page:' + entry.page})), ...quick.entries()];
  }

  // --- Switch index -------------------------------------------------------
  // Built at runtime from real sources only (no hand-maintained table):
  // 1. Each page fragment is fetched once (same versioned URL the shell
  //    itself loads, so it is normally already cached) and parsed for real
  //    checkbox switches: their DOM id, visible label and i18n key.
  // 2. Feature-center flag switches come from centerFeatureNames(), the
  //    same label source the feature-center page renders from; switches
  //    already present in the live DOM (e.g. tool switches after visiting
  //    feature-center) are picked up from their data-center-* attributes.
  // Any fragment that fails to load simply contributes no entries.
  let _switchEntries = [];
  let _switchEntriesPromise = null;

  function _i18nAliases(key) {
    const messages = window.AdminI18nMessages || {};
    const aliases = [];
    ['zh-CN', 'en'].forEach(lang => {
      const value = messages[lang] && messages[lang][key];
      if (typeof value === 'string' && value) aliases.push(value);
    });
    return aliases;
  }

  function _fragmentSwitchEntries(page, doc) {
    const entries = [];
    doc.querySelectorAll('input[type="checkbox"][id]').forEach(input => {
      const labelEl = input.closest('label')
        || doc.querySelector(`label[for="${input.id}"]`);
      let label = labelEl ? labelEl.textContent.trim().replace(/\s+/g, ' ') : '';
      const keyEl = (labelEl && labelEl.querySelector('[data-i18n]'))
        || input.closest('[data-i18n]');
      const i18nKey = keyEl ? keyEl.getAttribute('data-i18n') : '';
      const aliases = [input.id];
      const card = input.closest('.card');
      if (card && card.id) aliases.push(card.id);
      if (i18nKey) aliases.push(..._i18nAliases(i18nKey));
      if (!label && aliases.length > 1) label = aliases[1];
      if (!label) return;
      entries.push({kind: 'switch', page, label, targetId: input.id, aliases});
    });
    return entries;
  }

  function _featureCenterEntries() {
    const entries = [];
    const seen = new Set();
    if (typeof centerFeatureNames === 'function') {
      Object.entries(centerFeatureNames()).forEach(([name, label]) => {
        if (!label) return;
        seen.add(name);
        entries.push({
          kind: 'switch', page: 'feature-center', label,
          targetSelector: `[data-center-name="${name}"]`, aliases: [name],
        });
      });
    }
    document.querySelectorAll('[data-center-source][data-center-name]').forEach(input => {
      const name = input.getAttribute('data-center-name');
      if (!name || seen.has(name)) return;
      seen.add(name);
      const pageEl = input.closest('.page');
      const labelEl = input.closest('label');
      entries.push({
        kind: 'switch',
        page: pageEl ? pageEl.id.replace(/^page-/, '') : 'feature-center',
        label: labelEl ? labelEl.textContent.trim().replace(/\s+/g, ' ') : name,
        targetSelector: `[data-center-name="${name}"]`,
        aliases: [name],
      });
    });
    return entries;
  }

  function _loadSwitchEntries() {
    if (_switchEntriesPromise) return _switchEntriesPromise;
    const pages = [...new Set(_commandEntries().map(entry => entry.page))];
    const version = typeof ADMIN_UI_FRAGMENT_VERSION !== 'undefined'
      ? ADMIN_UI_FRAGMENT_VERSION : '';
    _switchEntriesPromise = Promise.all(pages.map(async page => {
      try {
        const response = await fetch(
          `/static/pages/${encodeURIComponent(page)}.html?v=${version}`);
        if (!response.ok) return [];
        const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
        return _fragmentSwitchEntries(page, doc);
      } catch (_error) {
        return [];
      }
    })).then(lists => {
      _switchEntries = lists.flat();
      return _switchEntries;
    });
    return _switchEntriesPromise;
  }

  function _entryMatches(entry, needle) {
    if (entry.label.toLowerCase().includes(needle)) return true;
    if (entry.page.toLowerCase().includes(needle)) return true;
    return (entry.aliases || []).some(alias => alias.toLowerCase().includes(needle));
  }

  function _scrollTargetIntoView(target) {
    target.scrollIntoView({block: 'center'});
    // scrollIntoView is a no-op for some nested scroller layouts in this
    // shell, so verify and fall back to scrolling the nearest scrollable
    // ancestor directly.
    let scroller = target.parentElement;
    while (scroller && !(scroller.scrollHeight > scroller.clientHeight
      && /(auto|scroll)/.test(getComputedStyle(scroller).overflowY))) {
      scroller = scroller.parentElement;
    }
    if (!scroller) return;
    const rect = target.getBoundingClientRect();
    const box = scroller.getBoundingClientRect();
    if (rect.top < box.top || rect.bottom > box.bottom) {
      scroller.scrollTop += rect.top - box.top
        - (scroller.clientHeight - rect.height) / 2;
    }
  }

  function _focusCommandTarget(entry) {
    const started = Date.now();
    const poll = () => {
      let target = null;
      if (entry.targetId) target = document.getElementById(entry.targetId);
      if (!target && entry.targetSelector) {
        const pageEl = document.getElementById('page-' + entry.page);
        target = (pageEl || document).querySelector(entry.targetSelector);
      }
      if (target) {
        // V3.5 IA: the target may live in a hidden section view; reveal the
        // owning section first, then continue with the focus treatment.
        if (window.AdminIA && !entry._iaRevealed) {
          entry._iaRevealed = true;
          window.AdminIA.revealForElement(target);
        }
        let collapsed = target.parentElement;
        while (collapsed && collapsed.dataset.pkCollapsed !== 'true') {
          collapsed = collapsed.parentElement;
        }
        if (collapsed) {
          collapsed.querySelector(':scope > .card-header > .pk-collapse, :scope > .cardhead > .pk-collapse')?.click();
        }
        const flashHost = target.closest('label, .card, .admin-toolbar') || target;
        _scrollTargetIntoView(flashHost);
        flashHost.classList.add('command-target-flash');
        setTimeout(() => flashHost.classList.remove('command-target-flash'), 1800);
        if (typeof target.focus === 'function') {
          try { target.focus({preventScroll: true}); } catch (_error) { /* not focusable */ }
        }
        return;
      }
      if (Date.now() - started < 3000) setTimeout(poll, 120);
    };
    poll();
  }

  async function _activateCommandEntry(entry) {
    closeCommandPalette(false);
    if (entry.kind === 'shortcut') return window.openAdminTarget(entry.id);
    if (entry.favorite || entry.favorited) {
      const revision = _paletteRevision;
      const route = _navigationGeneration;
      if (!await quick.authorized()) { quick.warning(); return; }
      if (revision !== _paletteRevision || route !== _navigationGeneration) return;
    }
    await goto(entry.page);
    if (entry.kind === 'switch') _focusCommandTarget(entry);
  }

  function _renderCommandResults(query) {
    const host = document.getElementById('admin-command-results');
    if (!host) return;
    const needle = (query || '').trim().toLowerCase();
    const choices = _choices();
    const saved = _favoritesAllowed ? quick.ids(choices) : new Set();
    const pageEntries = choices.filter(entry => entry.kind === 'page' && (!needle || _entryMatches(entry,needle)));
    const links = choices.filter(entry => entry.kind === 'shortcut' && needle &&
      [entry.label, ...entry.aliases].some(value => value.toLowerCase().includes(needle)));
    const exact = links.filter(entry => entry.aliases.some(alias => alias.toLowerCase() === needle));
    const favorites = needle ? [] : choices.filter(entry => saved.has(entry.id));
    const switchEntries = needle
      ? [..._switchEntries, ..._featureCenterEntries()]
        .filter(entry => _entryMatches(entry, needle))
      : [];
    const seenTargets = new Set();
    _commandItems = [...favorites, ...exact, ...pageEntries, ...links, ...switchEntries].filter(entry => {
      const key = entry.kind + ':' + entry.page + ':'
        + (entry.targetId || entry.targetSelector || entry.label);
      if (seenTargets.has(key)) return false;
      seenTargets.add(key);
      return true;
    }).slice(0, 40);
    _commandSelected = 0;
    host.replaceChildren();
    if (!_commandItems.length) {
      const empty = document.createElement('div');
      empty.className = 'command-empty';
      empty.textContent = t('search.empty', 'No matching pages or switches');
      host.append(empty);
      return;
    }
    const pageLabels = new Map(_commandEntries().map(entry => [entry.page, entry.label]));
    _commandItems.forEach((entry, index) => {
      const row = document.createElement('div');
      row.className = 'command-row';
      const button = document.createElement('button');
      button.type = 'button';
      if (entry.id) button.dataset.targetId = entry.id;
      entry.favorited = saved.has(entry.id);
      if (index === _commandSelected) button.className = 'selected';
      const label = document.createElement('span');
      label.textContent = entry.label;
      const group = document.createElement('span');
      group.className = 'command-group';
      group.textContent = entry.kind === 'switch'
        ? `${t('search.switch', 'Switch')} · ${pageLabels.get(entry.page) || entry.page}`
        : entry.kind === 'shortcut' ? pageLabels.get(entry.page) : entry.group;
      button.append(label, group);
      button.addEventListener('click', () => { _activateCommandEntry(entry); });
      row.append(button);
      if (entry.id) {
        const star = document.createElement('button');
        star.type = 'button';
        star.dataset.favorite = entry.id;
        const marked = entry.favorited;
        star.setAttribute('aria-pressed', String(marked));
        star.setAttribute('aria-label', (marked ? quick.text('取消收藏 ', 'Unpin ') : quick.text('收藏 ', 'Pin ')) + entry.label);
        star.textContent = marked ? '★' : '☆';
        star.addEventListener('click', async () => {
          const revision = _paletteRevision;
          star.disabled = true;
          const changed = await quick.toggle(entry, choices);
          star.disabled = false;
          if (!changed || revision !== _paletteRevision || !star.isConnected) return;
          _favoritesAllowed = true;
          _renderCommandResults(query);
          const next = [...host.querySelectorAll('[data-favorite]')].find(item => item.dataset.favorite === entry.id);
          (next || document.getElementById('admin-command-input'))?.focus();
        });
        row.append(star);
      }
      host.append(row);
    });
  }

  function openCommandPalette() {
    const modal = document.getElementById('admin-command-modal');
    if (!modal || !quick.current()) return;
    quick.cancel();
    const revision = ++_paletteRevision;
    _trigger = document.activeElement;
    _favoritesAllowed = false;
    modal.hidden = false;
    const input = document.getElementById('admin-command-input');
    if (input) {
      input.value = '';
      _renderCommandResults('');
      input.focus();
    }
    if (quick.ids(_choices()).size) quick.authorized().then(allowed => {
      if (revision !== _paletteRevision || !allowed || modal.hidden) return;
      _favoritesAllowed = true;
      if (document.activeElement === input && _commandSelected === 0) _renderCommandResults(input.value);
    });
    // Build the switch index in the background; refresh results when it
    // lands if the palette is still open and the user already typed.
    _loadSwitchEntries().then(() => {
      if (revision === _paletteRevision && !modal.hidden && document.activeElement === input && !_commandSelected && input?.value.trim()) {
        _renderCommandResults(input.value);
      }
    });
  }

  function closeCommandPalette(restore = true) {
    ++_paletteRevision;
    const modal = document.getElementById('admin-command-modal');
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    if (restore && _trigger?.isConnected) _trigger.focus({preventScroll:true});
    _trigger = null;
    _commandItems = [];
    _favoritesAllowed = false;
    document.getElementById('admin-command-results')?.replaceChildren();
    document.getElementById('admin-command-input').value = '';
  }

  function _moveCommandSelection(delta) {
    const host = document.getElementById('admin-command-results');
    if (!host || !_commandItems.length) return;
    _commandSelected = (_commandSelected + delta + _commandItems.length) % _commandItems.length;
    [...host.querySelectorAll('button:not([data-favorite])')].forEach((button, index) => {
      button.classList.toggle('selected', index === _commandSelected);
      if (index === _commandSelected) button.scrollIntoView({block:'nearest'});
    });
  }

  function openAdminDrawer(title, bodyNode) {
    const drawer = document.getElementById('admin-drawer');
    const backdrop = document.getElementById('admin-drawer-backdrop');
    const body = document.getElementById('admin-drawer-body');
    const heading = document.getElementById('admin-drawer-title');
    if (!drawer || !body || !heading) return;
    heading.textContent = title || '';
    body.replaceChildren();
    if (bodyNode) body.append(bodyNode);
    drawer.hidden = false;
    if (backdrop) backdrop.hidden = false;
  }

  function closeAdminDrawer() {
    const drawer = document.getElementById('admin-drawer');
    const backdrop = document.getElementById('admin-drawer-backdrop');
    if (drawer) drawer.hidden = true;
    if (backdrop) backdrop.hidden = true;
  }

  document.addEventListener('keydown', event => {
    const modal = document.getElementById('admin-command-modal');
    const paletteOpen = modal && !modal.hidden;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      if (paletteOpen) closeCommandPalette(); else openCommandPalette();
      return;
    }
    if (event.key === 'Escape') {
      if (paletteOpen) closeCommandPalette();
      closeAdminDrawer();
      return;
    }
    if (!paletteOpen) return;
    if (event.key === 'Tab') {
      const buttons = modal.querySelectorAll('input,button:enabled');
      const first = buttons[0], last = buttons[buttons.length - 1];
      if (document.activeElement === (event.shiftKey ? first : last)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    }
    if (event.isComposing) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); _moveCommandSelection(1); }
    if (event.key === 'ArrowUp') { event.preventDefault(); _moveCommandSelection(-1); }
    if (event.key === 'Enter' && document.activeElement?.id === 'admin-command-input') {
      const entry = _commandItems[_commandSelected];
      if (entry) _activateCommandEntry(entry);
    }
  });

  document.addEventListener('DOMContentLoaded', () => {
    const modal = document.getElementById('admin-command-modal');
    const app = document.getElementById('app');
    if (app) new MutationObserver(() => {
      if (!quick.current()) { quick.cancel(); closeCommandPalette(false); }
    }).observe(app, {attributes:true, attributeFilter:['style']});
    modal?.addEventListener('click', event => {
      if (event.target === modal) closeCommandPalette();
    });
    document.getElementById('admin-command-input')?.addEventListener('input', event => {
      _renderCommandResults(event.target.value);
    });
    document.getElementById('admin-drawer-backdrop')?.addEventListener('click', closeAdminDrawer);
  });

  window.openCommandPalette = openCommandPalette;
  window.closeCommandPalette = closeCommandPalette;
  window.openAdminDrawer = openAdminDrawer;
  window.closeAdminDrawer = closeAdminDrawer;
}());
