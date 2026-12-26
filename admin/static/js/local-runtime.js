// 本地模型运行页（工单 D2；工单 H 增加 sherpa-onnx 引擎）。只接本地 STT；远程连接在 tts-config 页。
let _lrPollTimer = null;

function _lrFill(select, values, labels = {}) {
  const previous = select.value;
  select.replaceChildren(...values.map(value => {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = labels[value] || value;
    return option;
  }));
  if (previous && values.includes(previous)) select.value = previous;
}

function _lrParagraphs(body, lines) {
  body.replaceChildren(...lines.map(text => {
    const p = document.createElement('p');
    p.textContent = text;
    return p;
  }));
}

function _lrMb(bytes) { return (Number(bytes || 0) / 1048576).toFixed(1); }

// 只显示当前引擎的参数组；另一组的值仍留在输入框里，保存时一并带上，来回切换不会丢。
function _lrApplyEngine() {
  const engine = document.getElementById('local-runtime-engine')?.value;
  const whisper = document.getElementById('local-runtime-whisper-group');
  const sherpa = document.getElementById('local-runtime-sherpa-group');
  if (whisper) whisper.hidden = engine === 'sherpa_onnx';
  if (sherpa) sherpa.hidden = engine !== 'sherpa_onnx';
}

function _lrRenderEffective(stt) {
  const body = document.getElementById('local-runtime-effective-body');
  const badge = document.getElementById('local-runtime-stt-status');
  if (!body) return;
  const lines = [];
  const effective = stt.effective;
  let state = 'idle';
  if (!effective) {
    lines.push(designText('尚未加载', 'Not loaded'));
  } else {
    lines.push(t('local_runtime.effective.loaded', '当前加载：{model} · {device} · {compute}', {
      model: effective.model_size, device: effective.device, compute: effective.compute_type}));
    state = 'ok';
    if (effective.backend === 'sherpa_onnx' && effective.hotwords) {
      lines.push(t('local_runtime.effective.hotwords', '热词偏置：{state}', {state: effective.hotwords}));
    }
    if (effective.fallback) {
      state = 'warn';
      lines.push(t('local_runtime.effective.fallback', '已回落到 CPU，原因：{reason}', {reason: effective.fallback.reason}));
    }
    if (!stt.matches_config) {
      lines.push(t('local_runtime.effective.pending', '已保存的配置与当前加载的不一致，下一次转写时会按配置重新加载。'));
    }
  }
  if (stt.blocking_reason) {
    state = 'err';
    lines.push(t('local_runtime.effective.blocked', '按当前配置无法运行：{reason}', {reason: stt.blocking_reason}));
  }
  _lrParagraphs(body, lines);
  if (badge) {
    badge.textContent = {ok: t('local_runtime.badge.ok', '已生效'), warn: t('local_runtime.badge.warn', '已回落'),
      err: t('local_runtime.badge.err', '不可用'), idle: t('local_runtime.badge.idle', '未加载')}[state];
    badge.dataset.state = state;
  }
}

function _lrRenderHardware(hardware) {
  const body = document.getElementById('local-runtime-hardware-body');
  if (!body) return;
  const lines = [];
  if (!hardware.faster_whisper) {
    lines.push(t('local_runtime.hardware.no_lib', '没有安装 faster-whisper：请在运行环境执行 pip install faster-whisper。'));
  } else {
    lines.push(t('local_runtime.hardware.devices', '可用设备：{devices}；检测到 {count} 块 CUDA 显卡', {
      devices: hardware.devices.join(' / '), count: hardware.cuda_devices}));
    if (hardware.missing_runtime) lines.push(hardware.missing_runtime);
  }
  const sherpa = hardware.sherpa_onnx;
  if (sherpa) {
    lines.push(sherpa.installed
      ? t('local_runtime.hardware.sherpa_installed', 'sherpa-onnx 已安装（{version}）', {version: sherpa.version})
      : t('local_runtime.hardware.sherpa_missing', '没有安装 sherpa-onnx：请在运行环境执行 pip install sherpa-onnx（支持 Python 3.10–3.12）。'));
  }
  _lrParagraphs(body, lines);
}

function _lrRenderSherpaAssets(sherpa) {
  const body = document.getElementById('local-runtime-sherpa-assets-body');
  const button = document.getElementById('local-runtime-sherpa-download');
  if (!body || !sherpa) return;
  const selected = document.getElementById('local-runtime-sherpa-model')?.value;
  const model = (sherpa.models || {})[selected] || Object.values(sherpa.models || {})[0];
  const download = sherpa.download || {};
  const lines = [];
  lines.push(sherpa.installed
    ? t('local_runtime.hardware.sherpa_installed', 'sherpa-onnx 已安装（{version}）', {version: sherpa.version})
    : t('local_runtime.hardware.sherpa_missing', '没有安装 sherpa-onnx：请在运行环境执行 pip install sherpa-onnx（支持 Python 3.10–3.12）。'));
  if (model) {
    if (model.present) {
      lines.push(t('local_runtime.sherpa.assets.present', '模型文件已就位并通过校验：{model}（{mb} MB）', {model: model.model, mb: _lrMb(model.bytes)}));
    } else if (model.corrupt && model.corrupt.length) {
      lines.push(t('local_runtime.sherpa.assets.corrupt', '模型文件校验不通过：{files}。请重新下载。', {files: model.corrupt.join('、')}));
    } else {
      lines.push(t('local_runtime.sherpa.assets.missing', '模型文件还没下载或不完整：缺少 {files}（共约 {mb} MB）', {
        files: (model.missing || []).join('、'), mb: _lrMb(model.expected_bytes)}));
    }
  }
  if (download.state === 'running') {
    lines.push(t('local_runtime.sherpa.assets.downloading', '正在下载 {file}：{done} / {total} MB', {
      file: download.file || '…', done: _lrMb(download.bytes_done), total: _lrMb(download.bytes_total)}));
  } else if (download.state === 'error' && download.error) {
    lines.push(t('local_runtime.sherpa.assets.error', '下载失败：{error}', {error: download.error}));
  }
  _lrParagraphs(body, lines);
  if (button) button.disabled = download.state === 'running';
}

function _lrRenderRemoteNote(view) {
  const note = document.getElementById('local-runtime-remote-note');
  if (!note) return;
  note.hidden = !view.remote_stt_overrides_local;
  note.textContent = view.remote_stt_overrides_local
    ? designText('当前使用远程语音识别', 'Remote transcription active')
    : '';
}

function _lrStopPolling() {
  if (_lrPollTimer) { clearInterval(_lrPollTimer); _lrPollTimer = null; }
}

// 下载约 200 MB，不能挂在一次请求上：后台线程下载，这里轮询 GET 看进度。
function _lrPollDownload() {
  if (_lrPollTimer) return;
  _lrPollTimer = setInterval(async () => {
    try {
      const view = await api('GET', '/settings/local-runtime');
      _lrRenderSherpaAssets(view.sherpa);
      const state = view.sherpa?.download?.state;
      if (state !== 'running') {
        _lrStopPolling();
        if (state === 'done') toast(t('local_runtime.sherpa.assets.done', '模型下载并校验完成'), 'ok');
        else if (state === 'error') toast(t('local_runtime.sherpa.assets.error', '下载失败：{error}', {error: view.sherpa.download.error}), 'err');
      }
    } catch (error) {
      _lrStopPolling();
    }
  }, 1500);
}

async function loadLocalModelRuntime() {
  const [view, hardware] = await Promise.all([
    api('GET', '/settings/local-runtime'),
    api('GET', '/settings/local-runtime/hardware').catch(error => ({
      faster_whisper: false, devices: ['cpu'], cuda_devices: 0, missing_runtime: String(error), hint: ''})),
  ]);
  _lrFill(document.getElementById('local-runtime-engine'), view.options.engines, {faster_whisper: 'faster-whisper', sherpa_onnx: 'sherpa-onnx'});
  _lrFill(document.getElementById('local-runtime-model-size'), view.options.model_sizes);
  _lrFill(document.getElementById('local-runtime-device'), view.options.devices);
  _lrFill(document.getElementById('local-runtime-compute-type'), view.options.compute_types);
  _lrFill(document.getElementById('local-runtime-sherpa-model'), Object.keys(view.options.sherpa_models), view.options.sherpa_models);
  _lrFill(document.getElementById('local-runtime-sherpa-decoding'), view.options.sherpa_decoding_methods);
  const cfg = view.stt.configured;
  const sherpaCfg = cfg.sherpa_onnx || {};
  document.getElementById('local-runtime-engine').value = cfg.engine;
  document.getElementById('local-runtime-model-size').value = cfg.model_size;
  document.getElementById('local-runtime-device').value = cfg.device;
  document.getElementById('local-runtime-compute-type').value = cfg.compute_type;
  document.getElementById('local-runtime-beam-size').value = cfg.beam_size;
  document.getElementById('local-runtime-timeout').value = cfg.timeout_seconds;
  document.getElementById('local-runtime-sherpa-model').value = sherpaCfg.model;
  document.getElementById('local-runtime-sherpa-decoding').value = sherpaCfg.decoding_method;
  document.getElementById('local-runtime-sherpa-threads').value = sherpaCfg.num_threads;
  document.getElementById('local-runtime-sherpa-paths').value = sherpaCfg.max_active_paths;
  document.getElementById('local-runtime-sherpa-hotwords').value = sherpaCfg.hotwords_score;
  document.getElementById('local-runtime-sherpa-endpoint').value = sherpaCfg.endpoint_silence_seconds;
  document.getElementById('local-runtime-sherpa-repeat').value = sherpaCfg.repeat_collapse_min_run;
  document.getElementById('local-runtime-sherpa-base').value = sherpaCfg.download_base;
  const engineSelect = document.getElementById('local-runtime-engine');
  engineSelect.addEventListener('change', _lrApplyEngine);
  const sherpaModel = document.getElementById('local-runtime-sherpa-model');
  if (sherpaModel.dataset.noteBound !== 'true') {
    sherpaModel.addEventListener('change', () => _lrRenderSherpaAssets(window._lrSherpa));
    sherpaModel.dataset.noteBound = 'true';
  }
  window._lrSherpa = view.sherpa;
  _lrApplyEngine();
  _lrRenderRemoteNote(view);
  _lrRenderEffective(view.stt);
  _lrRenderHardware({...hardware, sherpa_onnx: view.sherpa});
  _lrRenderSherpaAssets(view.sherpa);
  if (view.sherpa?.download?.state === 'running') _lrPollDownload();
}

async function downloadSherpaModel() {
  const result = document.getElementById('local-runtime-result');
  const model = document.getElementById('local-runtime-sherpa-model').value;
  const downloadBase = document.getElementById('local-runtime-sherpa-base').value.trim();
  try {
    const response = await fetch(BASE + '/settings/local-runtime/stt/sherpa/download', {
      method: 'POST', headers: authHeaders(), body: JSON.stringify({model, download_base: downloadBase || undefined})});
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      const reason = typeof payload.detail === 'string' ? payload.detail : response.statusText;
      result.textContent = t('local_runtime.sherpa.assets.error', '下载失败：{error}', {error: reason});
      result.dataset.state = 'err';
      return;
    }
    result.textContent = t('local_runtime.sherpa.assets.started', '已开始下载，可以留在本页看进度。');
    result.dataset.state = 'busy';
    _lrRenderSherpaAssets({...window._lrSherpa, download: payload.download});
    _lrPollDownload();
  } catch (error) {
    result.textContent = t('common.save_failed', '保存失败: {error}', {error: String(error)});
    result.dataset.state = 'err';
  }
}

function _lrNumber(id, parser) {
  const value = parser(document.getElementById(id).value);
  return Number.isNaN(value) ? undefined : value;
}

async function saveLocalSttRuntime() {
  const button = document.getElementById('local-runtime-save');
  const result = document.getElementById('local-runtime-result');
  // 两个引擎的参数组都带上：后端只严格校验当前引擎那一组，另一组原样保留。
  const body = {
    engine: document.getElementById('local-runtime-engine').value,
    model_size: document.getElementById('local-runtime-model-size').value,
    device: document.getElementById('local-runtime-device').value,
    compute_type: document.getElementById('local-runtime-compute-type').value,
    beam_size: parseInt(document.getElementById('local-runtime-beam-size').value, 10),
    timeout_seconds: parseFloat(document.getElementById('local-runtime-timeout').value),
    sherpa_onnx: {
      model: document.getElementById('local-runtime-sherpa-model').value,
      decoding_method: document.getElementById('local-runtime-sherpa-decoding').value,
      num_threads: _lrNumber('local-runtime-sherpa-threads', v => parseInt(v, 10)),
      max_active_paths: _lrNumber('local-runtime-sherpa-paths', v => parseInt(v, 10)),
      hotwords_score: _lrNumber('local-runtime-sherpa-hotwords', parseFloat),
      endpoint_silence_seconds: _lrNumber('local-runtime-sherpa-endpoint', parseFloat),
      repeat_collapse_min_run: _lrNumber('local-runtime-sherpa-repeat', v => parseInt(v, 10)),
      download_base: document.getElementById('local-runtime-sherpa-base').value.trim(),
    },
  };
  if (button) button.disabled = true;
  result.textContent = t('local_runtime.switching', '正在切换，加载模型可能需要一会儿…');
  result.dataset.state = 'busy';
  try {
    const response = await fetch(BASE + '/settings/local-runtime/stt', {
      method: 'PUT', headers: authHeaders(), body: JSON.stringify(body)});
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = payload.detail;
      const reason = typeof detail === 'string' ? detail : (detail?.error || response.statusText);
      const kept = detail?.kept;
      result.textContent = t('local_runtime.failed', '切换失败，未保存：{reason}', {reason})
        + (kept ? ' ' + t('local_runtime.kept', '仍在使用：{model} · {device} · {compute}', {
          model: kept.model_size, device: kept.device, compute: kept.compute_type}) : '');
      result.dataset.state = 'err';
      toast(t('local_runtime.failed_toast', '本地语音识别切换失败'), 'err');
      return;
    }
    result.textContent = t('local_runtime.saved', '已保存并切换成功。');
    result.dataset.state = 'ok';
    toast(t('local_runtime.saved', '已保存并切换成功。'), 'ok');
    _lrRenderEffective(payload.stt);
    _lrRenderRemoteNote(payload);
    // Show what was actually stored (e.g. the trailing slash on the mirror address is stripped).
    document.getElementById('local-runtime-sherpa-base').value = payload.stt.configured.sherpa_onnx.download_base;
    window._lrSherpa = payload.sherpa;
    _lrRenderSherpaAssets(payload.sherpa);
  } catch (error) {
    result.textContent = t('common.save_failed', '保存失败: {error}', {error: String(error)});
    result.dataset.state = 'err';
  } finally {
    if (button) button.disabled = false;
  }
}
