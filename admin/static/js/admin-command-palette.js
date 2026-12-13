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
    const pages = _commandEntries().map(entry => ({...entry, kind:'page', id:'page:' + entry.page}));
    const fields = _switchEntries.map(entry => entry.labelKey
      ? {...entry, label:t(entry.labelKey, entry.label)} : entry);
    return [...pages, ...quick.entries(), ...fields, ..._featureCenterEntries()];
  }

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

  function _fragmentFields(page, doc) {
    const entries = [];
    const controls = doc.querySelectorAll('input[id],select[id],textarea[id]');
    for (const input of controls) {
      if (input.matches('[type=hidden],[type=file],[type=password],[type=button],[type=submit]') ||
          input.closest('.modalback,[role=dialog],[hidden],.is-hidden,template')) continue;
      const owner = input.labels?.[0] || input.closest('label');
      const labelNode = owner?.querySelector('[data-i18n]:not(option,small,em)') || owner;
      const labelKey = labelNode?.dataset.i18n || input.dataset.i18nAriaLabel;
      const clone = labelNode?.cloneNode(true);
      clone?.querySelectorAll('select,textarea,small,em,button,.admin-source-hint').forEach(node => node.remove());
      const label = clone?.textContent.trim().replace(/\s+/g, ' ') || input.getAttribute('aria-label');
      if (!label) continue;
      const section = input.closest('[data-layout-key]')?.dataset.layoutKey;
      const aliases = [input.id, ..._i18nAliases(labelKey)];
      const card = input.closest('.card');
      if (card?.id) aliases.push(card.id);
      entries.push({
        id:'field:' + page + ':' + input.id, page, section, label, labelKey, aliases,
        kind:input.type === 'checkbox' ? 'switch' : 'field', selector:'#' + CSS.escape(input.id),
      });
    }
    return entries;
  }

  let centerIndex = [];
  let centerSession = -1;
  async function _loadCenterEntries() {
    if (centerSession === _loginSequence) return;
    const session = _loginSequence;
    const [flags, tools] = await Promise.allSettled([
      api('GET', '/settings/feature-flags'), api('GET', '/settings/tools'),
    ]);
    if (!quick.current() || session !== _loginSequence) return;
    centerSession = session;
    centerIndex = [
      ...Object.entries(flags.value?.flags || {}).map(([name, item]) => ({...item, name, source:'flag'})),
      ...(tools.value?.tools || []).map(item => ({...item, source:'tool'})),
    ].filter(item => !item.frozen && !item.experimental)
      .map(({name, source, description, label}) => ({name, source, label:label || description || name}));
  }

  function _featureCenterEntries() {
    const entries = [];
    const seen = new Set(['flag:unified_owner_auth']);
    function add(source, name, label, page = 'feature-center', section = 'feature-flags') {
      const id = source + ':' + name;
      if (!name || !label || seen.has(id)) return;
      seen.add(id);
      const key = (source === 'flag' ? 'flag.' : 'tools.description.') + name;
      entries.push({
        id:page === 'feature-center' ? id : undefined, kind:'switch', page, section,
        label:t(key, label), aliases:[name, ..._i18nAliases(key)],
        selector:'[data-center-source="' + CSS.escape(source) + '"][data-center-name="' + CSS.escape(name) + '"]',
      });
    }
    if (typeof centerFeatureNames === 'function') {
      for (const [name, label] of Object.entries(centerFeatureNames())) {
        add('flag', name, label);
      }
    }
    if (centerSession === _loginSequence) centerIndex.forEach(item => add(item.source, item.name, item.label));
    document.querySelectorAll('[data-center-source][data-center-name]').forEach(input => {
      const {centerSource:source, centerName:name} = input.dataset;
      const page = input.closest('.page')?.id.slice(5);
      if (!page || !['flag','tool'].includes(source)) return;
      add(source, name, input.closest('label')?.textContent.trim() || name, page, input.closest('[data-layout-key]')?.dataset.layoutKey);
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
        return _fragmentFields(page, doc);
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

  async function _activateCommandEntry(entry) {
    closeCommandPalette(false);
    if (entry.kind !== 'page') return quick.open(entry);
    const revision = _paletteRevision;
    const route = _navigationGeneration;
    if (!await quick.authorized()) { quick.warning(); return; }
    if (revision !== _paletteRevision || route !== _navigationGeneration) return;
    await goto(entry.page);
    const page = document.getElementById('page-' + entry.page);
    if (page?.classList.contains('active') && revision === _paletteRevision) {
      const heading = page.querySelector('.subview-header, h1, h2') || page;
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
    }
  }

  function _renderCommandResults(query) {
    const host = document.getElementById('admin-command-results');
    if (!host) return;
    const needle = (query || '').trim().toLowerCase();
    const choices = _choices();
    const saved = _favoritesAllowed ? quick.ids(choices) : new Set();
    const favorites = !needle ? [...saved].map(id => choices.find(entry => entry.id === id)) : [];
    const pages = choices.filter(entry => entry.kind === 'page' && (!needle || _entryMatches(entry,needle)));
    const links = needle ? choices.filter(entry => entry.kind === 'shortcut' &&
      [entry.label, ...entry.aliases].some(value => value.toLowerCase().includes(needle))) : [];
    const exact = links.filter(entry => entry.aliases.some(alias => alias.toLowerCase() === needle));
    const fields = needle ? choices.filter(entry => ['switch','field'].includes(entry.kind) && _entryMatches(entry,needle)) : [];
    const seenTargets = new Set();
    _commandItems = [...favorites, ...exact, ...pages, ...links, ...fields].filter(entry => {
      const key = entry.page + ':' + (entry.selector || '');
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
      const meta = entry.section && AdminIA.sectionMeta(entry.page, entry.section);
      group.textContent = entry.kind === 'page' ? entry.group
        : meta && !entry.sectionRoot ? t(meta[1], meta[2]) : pageLabels.get(entry.page);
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
      quick.renderPins();
      if (document.activeElement === input && _commandSelected === 0) _renderCommandResults(input.value);
    });
    // Build the switch index in the background; refresh results when it
    // lands if the palette is still open and the user already typed.
    Promise.all([_loadSwitchEntries(), _loadCenterEntries()]).then(() => {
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
    quick.mountPins(_choices, _activateCommandEntry, _loadSwitchEntries, _loadCenterEntries);
    if (app) new MutationObserver(() => {
      quick.syncPins();
      if (!quick.current()) { centerIndex = []; centerSession = -1; quick.cancel(); closeCommandPalette(false); }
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
