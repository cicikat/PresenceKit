// AR-03 single owner; classic function exports preserve existing HTML/domain consumers.
async function loadPageFragment(page, {reload = false} = {}) {
  const container = document.getElementById('page-' + page);
  if (!container) return container;
  const pending = _pageFragmentLoads.get(page);
  if (pending) {
    if (!reload) return pending;
    // Finish the in-flight fetch before replacing the fragment it owns.
    await pending.catch(() => {});
  }
  if (reload) {
    AdminActions.dispose(container);
    AdminPresentation.dispose(container);
    AdminPageData?.resetPageSections?.(page);
    delete container.dataset.pageLoaded;
    delete container.dataset.pageVisited;
    container.replaceChildren();
  }
  if (container.dataset.pageLoaded === 'true') return container;
  if (!_pageFragmentLoads.has(page)) {
    const fragmentVersion = page === "feature-center" ? "panel-feature-search-1213-v1"
      : page.startsWith("module-") ? "panel-clean-cards-1213-v1" : ADMIN_UI_FRAGMENT_VERSION;
    const request = withAdminDeadline(async signal => {
        const response = await fetch(`/static/pages/${encodeURIComponent(page)}.html?v=${fragmentVersion}`, {signal});
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.text();
      }, 8000)
      .then(html => {
        container.innerHTML = html;
        container.dataset.pageLoaded = 'true';
        decorateSettingsPanels(page, container);
        AdminPresentation.enhance(container);
        window.AdminI18n?.applyI18n(container);
        bindPageActions(container);
        return container;
      })
      .catch(error => {
        console.error(`[admin] failed to load page fragment ${page}`, error);
        throw error;
      }).finally(() => _pageFragmentLoads.delete(page));
    _pageFragmentLoads.set(page, request);
  }
  return _pageFragmentLoads.get(page);
}

const PAGE_HISTORY_KEY = 'admin_page_history';
let _pageHistory = [];
let _navigationGeneration = 0;
try {
  const saved = JSON.parse(sessionStorage.getItem(PAGE_HISTORY_KEY) || '[]');
  if (Array.isArray(saved)) _pageHistory = saved.filter(item =>
    item && typeof item.page === 'string' && document.getElementById('page-' + item.page)
    && Number.isFinite(item.scroll) && item.scroll >= 0).slice(-100);
} catch (_error) { /* Navigation also works with unavailable or corrupt storage. */ }

function updatePageHistory() {
  document.getElementById('nav-back').disabled = _pageHistory.length < 2;
  try { sessionStorage.setItem(PAGE_HISTORY_KEY, JSON.stringify(_pageHistory)); }
  catch (_error) { /* Best effort only; page history remains available in memory. */ }
}

function resetPageHistory() {
  _navigationGeneration += 1;
  _pageHistory = [];
  updatePageHistory();
}

function goBackPage() {
  if (_pageHistory.length < 2) return;
  _pageHistory.pop();
  const entry = _pageHistory[_pageHistory.length - 1];
  return goto(entry.page, {fromHistory: true, section: entry.section || null});
}

const _SECTION_FOCUS_MAP = Object.freeze({
  'network-config': 'setup-network',
  'role-bindings': 'model-role',
  'tts-config': 'model-tts',
  'local-model-runtime': 'model-stt',
  'embedding-config': 'model-embedding',
});

function _navLabel(page) {
  const link = document.querySelector(`nav a[data-page="${page}"]`);
  return link ? link.textContent.trim() : page;
}

// Fallback chrome when the IA module is unavailable: breadcrumb only.
// (V3.5 IA removed the module sibling tabs; subview headers replace them.)
function renderPageChrome(page, pageElement) {
  const crumb = document.getElementById('admin-crumb');
  if (crumb) crumb.textContent = _navLabel(page);
  pageElement.querySelector(':scope > .page-tabs')?.remove();
}

function _focusConsolidatedSection(pageElement, requestedPage) {
  const key = _SECTION_FOCUS_MAP[requestedPage] || requestedPage;
  const section = pageElement.querySelector(`[data-layout-key="${CSS.escape(key)}"]`);
  if (!section) return;
  if (section.dataset.pkCollapsed === 'true') section.querySelector(':scope > .card-header > .pk-collapse, :scope > .cardhead > .pk-collapse')?.click();
  section.scrollIntoView({block: 'start'});
}

async function goto(page, {reloadFragment = false, fromHistory = false, section = null, focusId = null} = {}) {
  const requestedPage = page;
  page = ADMIN_PAGE_ALIASES[page] || page;
  const pageElement = document.getElementById('page-' + page);
  if (!pageElement) {
    console.error('[admin] unknown page', page);
    return;
  }
  const generation = ++_navigationGeneration;
  const main = document.querySelector('main');
  const previousScroll = main.scrollTop;
  const current = _pageHistory[_pageHistory.length - 1];
  const samePage = current?.page === page;
  if (!fromHistory) {
    if (current && document.getElementById('page-' + current.page)?.dataset.pageVisited === 'true') current.scroll = previousScroll;
    if (!samePage) _pageHistory.push({page, scroll: 0});
    _pageHistory = _pageHistory.slice(-100);
  }
  updatePageHistory();
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('nav a').forEach(a => {
    a.classList.remove('active');
    a.removeAttribute('aria-current');
  });
  pageElement.classList.add('active');
  const navLink = document.querySelector(`nav a[data-page="${page}"]`);
  navLink?.classList.add('active');
  navLink?.setAttribute('aria-current', 'page');
  if (!navLink && window.AdminIA) {
    // Subpages have no sidebar row of their own: highlight the module row.
    const groupKey = window.AdminIA.groupOf(page);
    const landing = groupKey ? window.AdminIA.data.groups[groupKey][2] : null;
    const landingLink = landing
      ? document.querySelector(`nav a[data-page="${landing}"]`)
      : null;
    landingLink?.classList.add('active');
  }
  const group = navLink?.closest('.nav-group');
  if (group) setNavGroupExpanded(group.id.slice('navgroup-'.length), true);
  closeSidebar();
  rememberPage(page);

  try {
    await loadPageFragment(page, {reload: reloadFragment});
    if (generation !== _navigationGeneration) return;
  } catch (_error) {
    if (generation !== _navigationGeneration) return;
    pageElement.querySelector(':scope > [data-page-load-error]')?.remove();
    const error = document.createElement('p');
    error.dataset.pageLoadError = '';
    error.setAttribute('role', 'alert');
    error.textContent = t('nav.load_failed', 'Page could not load. Select it again to retry, or go back.');
    pageElement.append(error);
    return;
  }
  // A slower fragment must never resume navigation after a newer click or logout.
  if (generation !== _navigationGeneration) return;
  pageElement.querySelector(':scope > [data-page-load-error]')?.remove();

  const loaders = AdminPageRegistry;
  // Returning to an already mounted page preserves its filters and form state.
  const resumePage = fromHistory && pageElement.dataset.pageVisited === 'true';
  pageElement.querySelector(':scope > [data-page-data-error]')?.remove();
  if (!resumePage && loaders[page]) {
    Promise.resolve().then(() => loaders[page]()).then(() => {
      if (generation !== _navigationGeneration) return;
      decorateSettingsPanels(page, pageElement);
      AdminPresentation.enhance(pageElement);
    }).catch(error => {
      console.error('[admin] page load failed', error);
      if (generation !== _navigationGeneration) return;
      const status = document.createElement('p');
      status.dataset.pageDataError = '';
      status.setAttribute('role', 'alert');
      status.textContent = t('common.load_failed', '加载失败：{error}', {error: error.message}) + ' ';
      const retry = document.createElement('button');
      retry.type = 'button'; retry.className = 'btn btn-ghost btn-sm';
      retry.textContent = t('common.refresh', '刷新');
      retry.addEventListener('click', () => goto(page));
      status.append(retry); pageElement.prepend(status);
    });
  }
  mountChainOverview(page, pageElement);
  pageElement.dataset.pageVisited = 'true';
  const changedSection = samePage && section && current.section !== section;
  const targetScroll = fromHistory || (samePage && !changedSection) ? (_pageHistory.at(-1)?.scroll || 0) : 0;
  // Avoid forcing synchronous layout of a newly mounted page just to set an
  // already-zero scroll position. Nonzero history restoration still runs.
  if (previousScroll || targetScroll) main.scrollTop = targetScroll;
  if (window.AdminIA) {
    const hint = section || _SECTION_FOCUS_MAP[requestedPage] || requestedPage;
    const activeSection = window.AdminIA.applyView(
      page, hint, focusId, reloadFragment || samePage);
    const top = _pageHistory.at(-1);
    if (top && top.page === page) {
      if (!fromHistory && samePage && top.section !== activeSection) main.scrollTop = 0;
      top.section = activeSection;
      updatePageHistory();
    }
  } else {
    renderPageChrome(page, pageElement);
    if (requestedPage !== page) _focusConsolidatedSection(pageElement, requestedPage);
  }
}

updatePageHistory();
window.addEventListener('pagehide', () => {
  if (_pageHistory.length) _pageHistory.at(-1).scroll = document.querySelector('main').scrollTop;
  updatePageHistory();
});



bindShellActions();
initMobileSidebar();
