// Page initialization ownership. One descriptor per active page fragment; no runtime DOM moving.
const AdminPageRegistry = (() => {
  const loaders = {
    guide: () => {},
    overview: () => loadOverviewV3(),
    setup: async () => { await loadSetupPage(); await AdminPageData.loadNetwork(); },
    'feature-center': () => AdminPageData.loadObservations('feature-center'),
    'character-behavior': () => AdminPageData.loadBehavior(),
    'autonomy-settings': async () => {
      await Promise.all([loadSchedulerConfig(), loadAutonomySettings(), loadAutonomyTools(), loadSelfWakeupSettings()]);
    },
    mcp: () => loadMcpPage(),
    'model-routing': async () => { await loadModelRouting(); await AdminPageData.loadModels(); },
    'client-settings': async () => { await loadClientSettings(); await loadServiceCenter(); },
    character: async () => { await loadCharacterPage(); await _ensurePronounUidOptions(); await loadUserPronoun(); },
    lorebook: () => { loadLorebook(); loadJbEntries(); },
    'dream-settings': () => loadDreamSettings(),
    'data-management': () => AdminPageData.loadData(),
    'observe-prompt': () => AdminPageData.loadObservations('observe-prompt'),
    status: () => AdminPageData.loadObservations('status'),
    'observe-vector': () => AdminPageData.loadObservations('observe-vector'),
    'observe-dream': () => AdminPageData.loadObservations('observe-dream'),
    'frozen-features': () => loadFrozenFeatures(),
    'character-cleanup': () => loadCharacterCleanup(),
    logs: () => { _runtimeWarningOffset = 0; loadLogs(); },
    'observe-runtime': () => loadObserveRuntime(),
    'auth-tokens': () => AdminPageData.loadObservations('auth-tokens'),
    vault: () => loadVaultPage(),
    'sandbox-tasks': () => loadSandboxTasksPage(),
    'owner-turn-api': () => loadOwnerTurnApiPage(),
    other: () => AdminPageData.loadObservations('other'),
  };
  const ownership = {
    guide: {fragment: 'pages/guide.html', owners: [], retention: 'keep-draft'},
    overview: {fragment: 'pages/overview.html', owners: ['js/overview-v3.js'], retention: 'keep-draft'},
    setup: {fragment: 'pages/setup.html', owners: ['js/setup.js', 'js/settings-auth-network.js'], retention: 'keep-draft'},
    'feature-center': {fragment: 'pages/feature-center.html', owners: ['js/settings-feature-center.js', 'js/tools.js'], retention: 'keep-draft'},
    'character-behavior': {fragment: 'pages/character-behavior.html', owners: ['js/admin-page-data.js', 'js/settings-conversation-thinking.js', 'js/settings-feature-center.js', 'js/settings-auth-network.js', 'js/character.js', 'js/listening-player.js', 'js/lorebook.js', 'js/minecraft.js', 'js/relationship.js', 'js/scheduler.js', 'js/setup.js', 'js/tools.js', 'js/video-call-presence.js'], retention: 'keep-draft'},
    'autonomy-settings': {fragment: 'pages/autonomy-settings.html', owners: ['js/observe-autonomy.js', 'js/scheduler.js'], retention: 'keep-draft'},
    mcp: {fragment: 'pages/mcp.html', owners: ['js/mcp.js'], retention: 'keep-draft'},
    'model-routing': {fragment: 'pages/model-routing.html', owners: ['js/settings-llm-routing.js', 'js/settings-llm-modals.js', 'js/settings-vision-image.js', 'js/settings-vision-ocr.js', 'js/settings-role-bindings.js', 'js/settings-conversation-thinking.js', 'js/memory-event-control.js', 'js/character.js', 'js/local-runtime.js', 'js/setup.js'], retention: 'keep-draft'},
    'client-settings': {fragment: 'pages/client-settings.html', owners: ['js/client-settings.js', 'js/settings-role-bindings.js', 'js/runtime-config.js', 'js/scheduler.js'], retention: 'keep-draft'},
    character: {fragment: 'pages/character.html', owners: ['js/character.js', 'js/core.js'], retention: 'keep-draft'},
    lorebook: {fragment: 'pages/lorebook.html', owners: ['js/lorebook.js'], retention: 'keep-draft'},
    'dream-settings': {fragment: 'pages/dream-settings.html', owners: ['js/dream-settings.js'], retention: 'keep-draft'},
    'data-management': {fragment: 'pages/data-management.html', owners: ['js/settings-feature-center.js', 'js/relationship.js', 'js/user-data.js', 'js/observe-memory-consolidation.js'], retention: 'keep-draft'},
    'observe-prompt': {fragment: 'pages/observe-prompt.html', owners: ['js/observe-prompt-debug.js', 'js/observe-dream-probe.js', 'js/observe-memory.js', 'js/observe-autonomy.js', 'js/mcp.js'], retention: 'keep-draft'},
    status: {fragment: 'pages/status.html', owners: ['js/status-users.js', 'js/overview.js', 'js/scheduler.js', 'js/observe-runtime.js', 'js/observe-autonomy.js'], retention: 'keep-draft'},
    'observe-vector': {fragment: 'pages/observe-vector.html', owners: ['js/provenance-vector.js', 'js/observe-memory.js', 'js/observe-traces.js', 'js/memory-event-control.js', 'js/settings-feature-center.js', 'js/tools.js'], retention: 'keep-draft'},
    'observe-dream': {fragment: 'pages/observe-dream.html', owners: ['js/observe-listening-mood.js', 'js/dream-operations.js'], retention: 'keep-draft'},
    'frozen-features': {fragment: 'pages/frozen-features.html', owners: ['js/settings-feature-center.js', 'js/runtime-config.js', 'js/agent-runtime-browser.js', 'js/memory-event-control.js', 'js/observe-prompt-debug.js'], retention: 'keep-draft'},
    'character-cleanup': {fragment: 'pages/character-cleanup.html', owners: ['js/character-cleanup.js'], retention: 'keep-draft'},
    logs: {fragment: 'pages/logs.html', owners: ['js/status-users.js'], retention: 'keep-draft'},
    'observe-runtime': {fragment: 'pages/observe-runtime.html', owners: ['js/observe-runtime.js'], retention: 'keep-draft'},
    'auth-tokens': {fragment: 'pages/auth-tokens.html', owners: ['js/settings-auth-network.js', 'js/observe-runtime.js'], retention: 'keep-draft'},
    vault: {fragment: 'pages/vault.html', owners: ['js/vault.js'], retention: 'keep-draft'},
    'sandbox-tasks': {fragment: 'pages/sandbox-tasks.html', owners: ['js/sandbox-tasks.js'], retention: 'keep-draft'},
    'owner-turn-api': {fragment: 'pages/owner-turn-api.html', owners: ['js/owner-turn-api.js', 'js/core.js'], retention: 'keep-draft'},
    other: {fragment: 'pages/other.html', owners: ['js/runtime-config.js', 'js/observe-traces.js'], retention: 'keep-draft'},
  };
  const descriptors = Object.freeze(Object.fromEntries(Object.entries(loaders).map(([id, load]) =>
    [id, Object.freeze({...ownership[id], id, load})])));
  Object.defineProperty(loaders, 'describe', {value: id => descriptors[id]});
  Object.defineProperty(loaders, 'descriptors', {value: descriptors});
  return Object.freeze(loaders);
})();
