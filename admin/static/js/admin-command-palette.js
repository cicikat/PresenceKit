// V3.5 infra: Ctrl+K command palette + shared right-side drawer.
// DOM is built with createElement/textContent only (no innerHTML debt).
(function () {
  'use strict';

  function _commandEntries() {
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

  function _renderCommandResults(query) {
    const host = document.getElementById('admin-command-results');
    if (!host) return;
    const needle = (query || '').trim().toLowerCase();
    _commandItems = _commandEntries().filter(entry =>
      !needle || entry.label.toLowerCase().includes(needle) || entry.page.toLowerCase().includes(needle));
    _commandSelected = 0;
    host.replaceChildren();
    if (!_commandItems.length) {
      const empty = document.createElement('div');
      empty.className = 'command-empty';
      empty.textContent = t('search.empty', 'No matching pages');
      host.append(empty);
      return;
    }
    _commandItems.forEach((entry, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      if (index === _commandSelected) button.className = 'selected';
      const label = document.createElement('span');
      label.textContent = entry.label;
      const group = document.createElement('span');
      group.className = 'command-group';
      group.textContent = entry.group;
      button.append(label, group);
      button.addEventListener('click', () => {
        closeCommandPalette();
        goto(entry.page);
      });
      host.append(button);
    });
  }

  function openCommandPalette() {
    const modal = document.getElementById('admin-command-modal');
    if (!modal) return;
    modal.hidden = false;
    const input = document.getElementById('admin-command-input');
    if (input) {
      input.value = '';
      _renderCommandResults('');
      input.focus();
    }
  }

  function closeCommandPalette() {
    const modal = document.getElementById('admin-command-modal');
    if (modal) modal.hidden = true;
  }

  function _moveCommandSelection(delta) {
    const host = document.getElementById('admin-command-results');
    if (!host || !_commandItems.length) return;
    _commandSelected = (_commandSelected + delta + _commandItems.length) % _commandItems.length;
    [...host.querySelectorAll('button')].forEach((button, index) => {
      button.classList.toggle('selected', index === _commandSelected);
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
    if (event.key === 'ArrowDown') { event.preventDefault(); _moveCommandSelection(1); }
    if (event.key === 'ArrowUp') { event.preventDefault(); _moveCommandSelection(-1); }
    if (event.key === 'Enter' && document.activeElement?.id === 'admin-command-input') {
      const entry = _commandItems[_commandSelected];
      if (entry) { closeCommandPalette(); goto(entry.page); }
    }
  });

  document.addEventListener('DOMContentLoaded', () => {
    const modal = document.getElementById('admin-command-modal');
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
