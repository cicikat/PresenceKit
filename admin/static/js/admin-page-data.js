// Aggregate section controller: independent reads and per-section retry inside consolidated pages.
const AdminPageData = (() => {
  const _loadedSections = new Set();

  function _sectionBody(pageId, key) {
    return document.querySelector(`#page-${pageId} [data-layout-key="${key}"] > .behavior-section-body`)
      || document.querySelector(`#page-${pageId} [data-layout-key="${key}"]`);
  }

  async function loadSources(pageId, loaders, {protectInputs = false} = {}) {
    await Promise.all(Object.entries(loaders).map(async ([source, loader]) => {
      const token = `${pageId}:${source}`;
      if (_loadedSections.has(token)) return;
      const host = _sectionBody(pageId, source);
      let fields;
      if (protectInputs && host) {
        fields = host.querySelector(':scope > [data-source-fields]');
        if (!fields) {
          fields = document.createElement('fieldset');
          fields.dataset.sourceFields = source;
          fields.style.cssText = 'border:0;margin:0;padding:0;min-width:0';
          fields.append(...host.childNodes);
          host.append(fields);
        }
        // Keep unloaded defaults from being edited/saved until initial read finishes.
        fields.disabled = true;
        fields.setAttribute('aria-busy', 'true');
      }
      try {
        await loader();
        _loadedSections.add(token);
        if (fields?.isConnected) fields.replaceWith(...fields.childNodes);
      } catch (error) {
        if (fields?.isConnected) fields.replaceWith(...fields.childNodes);
        if (!host) throw error;
        host.querySelector(`[data-source-error="${source}"]`)?.remove();
        const status = document.createElement('p');
        status.dataset.sourceError = source;
        status.setAttribute('role', 'alert');
        status.textContent = t('common.load_failed', '加载失败：{error}', {error: error.message});
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'btn btn-ghost btn-sm';
        retry.textContent = t('common.refresh', '刷新');
        retry.addEventListener('click', async () => {
          status.remove();
          await loadSources(pageId, {[source]: loader}, {protectInputs});
          const page = host.closest('.page');
          if (page) {
            decorateSettingsPanels(page.id.replace(/^page-/, ''), page);
            AdminPresentation.enhance(page);
          }
        });
        status.append(' ', retry);
        host.append(status);
      }
    }));
  }

  function resetPageSections(pageId) {
    for (const token of [..._loadedSections]) {
      if (token.startsWith(pageId + ':')) _loadedSections.delete(token);
    }
  }

  async function loadGames() {
    await loadSources('game-hub', {
      'coplay-config': () => _loadSetupCoplayGames({inline: true}),
      minecraft: () => loadMinecraftPage(),
    }, {protectInputs: true});
  }

  async function loadBehavior(sources = null) {
    const loaders = {
      'device-policy': () => loadScreenPeekSettings(),
      'output-settings': () => loadStickerConfig(),
      'listening-player': () => refreshListeningPlayer(),
      'mail-config': () => _loadSetupMail({inline: true}),
      'diary-config': () => _loadSetupDiary({inline: true}),
      'personal-settings': () => _loadSetupAnniversaries({inline: true}),
      'conversation-settings': () => loadConversationSettings(),
      'observation-center': () => loadImeObservation(),
      'behavior-reading': () => loadToolsPage(),
      'behavior-health': () => loadHdsLocalSettings(),
      'behavior-call': () => loadVideoCallPresence(),
    };
    const selected = sources
      ? Object.fromEntries(sources.filter(s => loaders[s]).map(s => [s, loaders[s]]))
      : loaders;
    await loadSources('character-behavior', selected, {protectInputs: true});
  }

  async function loadModels() {
    await loadSources('model-routing', {
      'model-role': loadRoleBindings,
      'model-stt': () => Promise.all([loadSttConfig(), loadSttVocabulary(), loadLocalModelRuntime()]),
      'model-embedding': loadSetupEmbedding,
    });
  }

  async function loadData() {
    await Promise.all([
      loadCreationAssets(),
      initObserveCharacters('character-data-char', loadCharacterData),
    ]);
    await loadSources('data-management', {
      'user-data': loadUserDataPage,
      'memory-consolidation': () => initObserveCharacters('memory-consolidation-char', () => {
        loadMemoryConsolidationStatus();
        loadMemoryHistoryReconciliation();
      }),
    });
  }

  async function loadNetwork() {
    await loadSources('setup', {
      'setup-network': async () => { _bindProxyControls(); await loadProxy(); },
    });
  }

  async function loadObservations(page) {
    if (page === 'status') {
      // A hidden status section can be slow and may belong to a previous character.
      const key = document.querySelector('#page-status > [data-layout-key]:not(.ia-hidden)')?.dataset.layoutKey;
      const read = {
        'status-base': loadStatus,
        'observe-resource-completeness': loadResourceCompleteness,
        scheduler: loadScheduler,
        'observe-char-permissions': () => initObserveCharacters('obs-charperm-char', loadCharPermissions),
        'observe-autonomy': loadObserveAutonomy,
        'observe-system-diagnosis': loadSystemDiagnosis,
      };
      return (read[key] || loadStatus)();
    }
    const primary = {
      'feature-center': loadFeatureCenter,
      'auth-tokens': loadAuthTokens,
      'observe-vector': loadVector,
      'observe-prompt': loadObservePromptUidList,
      'observe-dream': () => Promise.all([loadObserveDream(), loadObserveDrinking()]),
      other: loadRuntimeConfig,
    };
    const initial = primary[page] ? await primary[page]() : null;
    const subLoaders = {
      'feature-center': {
        tools: () => loadToolsPage(initial),
      },
      'auth-tokens': {
        'observe-runtime-signals': loadRuntimeSignals,
        'observe-api-contract': loadApiContractCheck,
      },
      'observe-prompt': {
        'observe-dream-prompt': loadObserveDreamPromptUidList,
        'generation-debug': () => Promise.all([loadPromptAblation(), loadMcpDebugRequests(), loadLatestAutonomyPrompt()]),
      },
      'observe-vector': {
        'observe-provenance': loadProvenance,
        'observe-memory-summary': () => initObserveCharacters('obs-memory-summary-char'),
        'observe-memory-events': () => {},
        'observe-memory': () => {},
        'observe-tools': loadObserveToolUidList,
        'call-records': loadUnifiedRecords,
      },
      'observe-dream': {
        'observe-dream-operations': () => AdminActions.invoke('loadObserveDreamOperations'),
        'observe-listening': loadObserveListening,
        'observe-mood': loadObserveMood,
        'observe-hidden': loadObserveHidden,
      },
      other: {
        'runtime-config': loadRuntimeConfig,
        'observe-group-arbiter': initObserveGroupArbiter,
        'observe-spend': loadObserveSpend,
      },
    };
    if (subLoaders[page]) await loadSources(page, subLoaders[page]);
  }

  return Object.freeze({loadGames, loadBehavior, loadModels, loadData, loadNetwork, loadObservations, resetPageSections});
})();
