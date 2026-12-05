// ══════════════════════════════════════════════════════════
//  State
// ══════════════════════════════════════════════════════════
let TOKEN = '';
try { TOKEN = localStorage.getItem('qq_admin_key') || ''; } catch (_) {}
let BASE  = window.location.origin;
let _currentUser = null;
let _allUsers = [];
let _allUsersLoaded = false;
let _allUsersRequest = null;
let _allUsersRequestSeq = 0;

// Single owner of the /users/ list: unified cache, in-flight dedup and
// force-refresh semantics for every admin page (fe-hygiene-r2 S5).
// A failed request is never recorded as loaded, so the next call retries.
// _allUsers stays as the shared cache for compatibility.
async function ensureAdminUsersLoaded(options = {}) {
  if (_allUsersLoaded && !options.force) return _allUsers;
  if (_allUsersRequest && !options.force) return _allUsersRequest;
  const seq = ++_allUsersRequestSeq;
  const request = (async () => {
    const d = await api('GET', '/users/');
    if (seq === _allUsersRequestSeq) {
      _allUsers = d.users || [];
      _allUsersLoaded = true;
    }
    return _allUsers;
  })();
  _allUsersRequest = request;
  try {
    return await request;
  } finally {
    if (_allUsersRequest === request) _allUsersRequest = null;
  }
}
const ACTIVE_PAGE_SESSION_KEY = 'admin_active_page';
window._charName = '叶瑄';  // fallback; overwritten after login by _initCharName()

let _promptLanguageReady = false;
let _promptLanguageSaving = false;
window.saveAdminPromptLanguage = async (uiLanguage) => {
  // Before sign-in only the local UI language changes. Authenticated changes
  // persist first, so an error never advertises an unapplied prompt language.
  if (!_promptLanguageReady) return;
  if (_promptLanguageSaving) throw new Error('A language change is already being saved.');
  _promptLanguageSaving = true;
  try {
    const language = uiLanguage === 'en' ? 'en' : 'zh';
    const result = await api('POST', '/settings/prompt-language', {language});
    if (result.effective_language !== language) throw new Error('Prompt language was not applied.');
  } finally {
    _promptLanguageSaving = false;
  }
};

async function loadAdminPromptLanguage(options = {}) {
  _promptLanguageReady = false;
  const result = await api('GET', '/settings/prompt-language', undefined, options);
  if (options.signal?.aborted) return;
  await AdminI18n.setLanguage(result.effective_language === 'en' ? 'en' : 'zh-CN', {persistPrompt: false});
  _promptLanguageReady = true;
}

window.addEventListener('admin-language-changed', () => {
  const activePage = document.querySelector('.page.active');
  // #app is hidden by the is-hidden class until tryLogin sets inline
  // display:flex, so an inline-style check for 'none' passes pre-login and
  // would reload the active page's API loaders unauthenticated (V3.5 §3.3:
  // overview's five calls, fired twice at i18n boot, trip the auth rate
  // limit and lock the real login out with 429). Require the signed-in state.
  const appVisible = !!TOKEN && document.getElementById('app').style.display === 'flex';
  if (activePage && appVisible) {
    // Fragments contain their language-specific fallback markup. Reload the
    // active one so both static controls and API-backed views are rebuilt.
    goto(activePage.id.replace(/^page-/, ''), {reloadFragment: true});
  }
});


const _pageFragmentLoads = new Map();
const ADMIN_UI_FRAGMENT_VERSION = 'abcd-closure-20261206';

const ADMIN_PAGE_ALIASES = Object.freeze({
  'network-config': 'setup',
  users: 'character',
  'operations-center': 'status',
  'observe-resource-completeness': 'status',
  scheduler: 'status',
  'observe-char-permissions': 'status',
  'observe-autonomy': 'status',
  'observe-system-diagnosis': 'status',
  memory: 'observe-vector',
  'observe-provenance': 'observe-vector',
  'observe-memory-summary': 'observe-vector',
  'observe-memory-events': 'observe-vector',
  'observe-memory': 'observe-vector',
  'observe-tools': 'observe-vector',
  'call-records': 'observe-vector',
  'observe-visual': 'observe-vector',
  'creation-center': 'data-management',
  'relationship-facts': 'data-management',
  'user-data': 'data-management',
  'memory-consolidation': 'data-management',
  'observe-existence': 'observe-dream',
  'observe-dream-operations': 'observe-dream',
  'observe-listening': 'observe-dream',
  'observe-mood': 'observe-dream',
  'observe-hidden': 'observe-dream',
  'observe-dream-prompt': 'observe-prompt',
  'generation-debug': 'observe-prompt',
  'device-policy': 'character-behavior',
  'output-settings': 'character-behavior',
  'coplay-config': 'character-behavior',
  minecraft: 'character-behavior',
  'listening-player': 'character-behavior',
  'mail-config': 'character-behavior',
  'diary-config': 'character-behavior',
  'personal-settings': 'character-behavior',
  'conversation-settings': 'character-behavior',
  'observation-center': 'character-behavior',
  'role-bindings': 'model-routing',
  'tts-config': 'model-routing',
  'local-model-runtime': 'model-routing',
  'embedding-config': 'model-routing',
  tools: 'feature-center',
  'service-center': 'client-settings',
  'agent-runtime-browser': 'frozen-features',
  'observe-runtime-signals': 'auth-tokens',
  'observe-api-contract': 'auth-tokens',
  'runtime-config': 'other',
  'observe-group-arbiter': 'other',
  'observe-spend': 'other',
});

function getRememberedPage() {
  try {
    const page = sessionStorage.getItem(ACTIVE_PAGE_SESSION_KEY);
    if (page && document.getElementById('page-' + page)) return page;
    sessionStorage.removeItem(ACTIVE_PAGE_SESSION_KEY);
  } catch (_error) { /* Storage can be unavailable in restricted browser contexts. */ }
  return null;
}

function rememberPage(page) {
  try {
    sessionStorage.setItem(ACTIVE_PAGE_SESSION_KEY, page);
  } catch (_error) { /* Page navigation must still work without storage access. */ }
}

function clearRememberedPage() {
  resetPageHistory();
  try {
    sessionStorage.removeItem(ACTIVE_PAGE_SESSION_KEY);
  } catch (_error) { /* Best effort only. */ }
}

// Shared classic scripts provide the documented compatibility exports.
// Bootstrap runs after those services, before domain scripts initialize.
