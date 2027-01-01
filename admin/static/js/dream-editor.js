let dreamEditor = {};
async function bindDreamEditor(path) {
  const editor = dreamEditor = {path};
  const label = document.getElementById('dream-edit-role');
  const toggle = document.getElementById('dream-full-script-toggle');
  const save = document.querySelector('[data-action="saveStandaloneDreamPresetSelection"]');
  label.textContent = '…';
  toggle.disabled = save.disabled = true;
  try {
    const data = await api('GET', path, undefined, {editor});
    if (editor !== dreamEditor) return;
    if (!data.char_id || !editor.tag) throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
    editor.settings = data;
    label.textContent = t('editor.dream','编辑角色：{name} · 运行角色：{running} · 下一场梦生效',
                          {name:data.char_id, running:data.running_char_id || '—'});
    await Promise.all([loadStandaloneDreamPresets(editor), loadDreamScenarioInjectionMode(editor)]);
    if (editor === dreamEditor) toggle.disabled = save.disabled = false;
  } catch (error) {
    if (editor === dreamEditor) label.textContent = error.message;
  }
}

async function patchDreamEditor(fields) {
  const editor = dreamEditor;
  if (!editor.settings || !editor.tag) throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
  const char_id = editor.settings.char_id;
  const result = await api('PATCH', editor.path, {...fields, char_id}, {editor});
  editor.settings = {...result.settings, char_id};
}

async function loadDreamScenarioInjectionMode(editor) {
  const toggle = document.getElementById('dream-full-script-toggle');
  const status = document.getElementById('dream-scenario-injection-status');
  if (!toggle || !status) return;
  try {
    const settings = editor.settings;
    const state = await api('GET', '/dream/state?char_id='+encodeURIComponent(settings.char_id));
    if (editor !== dreamEditor) return;
    const previous = document.getElementById('dream-effective-session');
    previous?.remove();
    if (state.session_spec) {
      const details = document.createElement('details');
      details.id = 'dream-effective-session';
      const title = document.createElement('summary');
      title.textContent = '本场生效设置';
      details.append(title);
      for (const field of state.session_fields || []) {
        if (!field.modes.includes(state.dream_mode)) continue;
        const value = state.session_spec.effective[field.key];
        if (value == null) continue;
        const row = document.createElement('div');
        row.textContent = field.label + ' · ' + (field.options?.[value] ?? (field.flag ? (value ? '开' : '关') : value));
        details.append(row);
      }
      status.after(details);
    }
    const nextMode = settings.scenario_injection_mode === 'full_script' ? 'full_script' : 'strict_stage';
    toggle.checked = nextMode === 'full_script';
    const activeMode = state.dream_mode === 'scenario' ? (state.scenario_injection_mode || 'strict_stage') : null;
    status.textContent = activeMode
      ? t('dream.scenario_injection.active_frozen', '当前梦已冻结为 {mode}；设置只影响下一场梦。', {mode: activeMode})
      : t('dream.scenario_injection.next', '下一场 scenario 梦：{mode}。', {mode: nextMode});
  } catch (e) {
    if (editor !== dreamEditor) return;
    status.textContent = t('dream.scenario_injection.load_failed', '剧本注入模式读取失败：{error}', {error: e.message});
  }
}

async function saveDreamScenarioInjectionMode(checked) {
  const status = document.getElementById('dream-scenario-injection-status');
  const editor = dreamEditor;
  try {
    await patchDreamEditor({scenario_injection_mode: checked ? 'full_script' : 'strict_stage'});
    if (editor !== dreamEditor) return;
    if (status) status.textContent = t('dream.scenario_injection.saved', '已保存；只影响下一场 scenario 梦。');
  } catch (e) {
    if (editor !== dreamEditor) return;
    if (status) status.textContent = t('dream.scenario_injection.save_failed', '保存失败：{error}', {error: e.message});
    if (!e.editorConflict) document.getElementById('dream-full-script-toggle').checked = !checked;
    toast(e.message, 'err');
  }
}
