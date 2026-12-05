// Parser-blocking head script: restore appearance before CSS/content can paint.
(() => {
  let night = false;
  let serif = false;
  try {
    night = localStorage.getItem('presencekit_admin_theme') === 'night';
    serif = localStorage.getItem('presencekit_admin_font') === 'serif';
    // Migration: the deep-purple night palette was removed. Drop a stored
    // 'purple' value so night mode falls back to the default charcoal palette.
    if (localStorage.getItem('presencekit_admin_night_palette') === 'purple') {
      localStorage.removeItem('presencekit_admin_night_palette');
    }
  } catch (_) {}
  const root = document.documentElement;
  root.dataset.adminTheme = night ? 'night' : 'day';
  root.dataset.adminFont = serif ? 'serif' : 'sans';
  root.style.colorScheme = night ? 'dark' : 'light';
  if (night) root.style.backgroundColor = '#151923';
})();
