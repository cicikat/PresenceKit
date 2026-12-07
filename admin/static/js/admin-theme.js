'use strict';
(() => {
  const key = 'presencekit_admin_theme';
  let theme = 'day';
  const fontKey = 'presencekit_admin_font';
  let font = 'sans';
  try { if (localStorage.getItem(key) === 'night') theme = 'night'; } catch (_) {}
  try { if (localStorage.getItem(fontKey) === 'serif') font = 'serif'; } catch (_) {}
  function apply() {
    const english = document.documentElement.lang.startsWith('en');
    document.documentElement.dataset.adminTheme = theme;
    document.documentElement.dataset.adminFont = font;
    document.documentElement.style.colorScheme = theme === 'night' ? 'dark' : 'light';
    document.documentElement.style.backgroundColor = theme === 'night' ? '#14171b' : '';
    document.body.dataset.adminTheme = theme;
    document.body.dataset.adminFont = font;
    const button = document.getElementById('admin-theme-toggle');
    if (button) {
      const label = english
        ? (theme === 'day' ? 'Switch to night mode' : 'Switch to day mode')
        : (theme === 'day' ? '切换夜间模式' : '切换日间模式');
      button.setAttribute('aria-label', label);
      button.title = label;
      button.firstElementChild.textContent = theme === 'day' ? '☾' : '☀';
    }
    const fontSelect = document.getElementById('admin-font-select');
    if (fontSelect) {
      fontSelect.value = font;
      fontSelect.setAttribute('aria-label', english ? 'Font' : '字体');
      fontSelect.options[0].textContent = english ? 'Sans' : '黑体';
      fontSelect.options[1].textContent = english ? 'Serif' : '衬线体';
    }
  }
  apply();
  const fontSelect = document.getElementById('admin-font-select');
  if (fontSelect) {
    fontSelect.addEventListener('change', event => {
      font = event.target.value === 'serif' ? 'serif' : 'sans';
      try { localStorage.setItem(fontKey, font); } catch (_) {}
      apply();
    });
  }
  const toggleButton = document.getElementById('admin-theme-toggle');
  if (toggleButton) {
    toggleButton.addEventListener('click', () => {
      theme = theme === 'day' ? 'night' : 'day';
      try { localStorage.setItem(key, theme); } catch (_) {}
      apply();
    });
  }
  window.addEventListener('admin-language-changed', apply);
})();
