const artEl = id => document.getElementById(id);
const svLabels = {Characters:'日常行走', Characters_Beach:'姜岛行走', Portraits:'日常头像', Portraits_Beach:'姜岛头像'};

async function gameArtRequest(path, files) {
  const options = {headers: {Authorization: 'Bearer ' + TOKEN}, cache: 'no-store'};
  if (files) {
    if (files.length > 64 || files.reduce((n, f) => n + f.size, 0) > 16 * 1024 * 1024)
      throw new Error('最多 64 个文件，合计不超过 16 MiB');
    options.method = 'POST';
    options.body = new FormData();
    for (const file of files) options.body.append('files', file, file.name);
  }
  const response = await fetch(BASE + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(response.status === 403 ? '需要管理员权限' :
      typeof error.detail === 'string' ? error.detail : '请检查上传内容和服务连接');
  }
  return response;
}

function renderStardewArt({images, changed = []}) {
  const nodes = Object.entries(svLabels).map(([key, label]) => {
    const box = document.createElement('div');
    const caption = document.createElement('p');
    caption.textContent = label + (!images[key] ? ' · 缺少' : changed.includes(key) ? ' · 待保存' : '');
    box.append(caption);
    if (images[key]) {
      const face = key.startsWith('Portraits');
      const canvas = document.createElement('canvas');
      canvas.width = 128;
      canvas.height = 128;
      canvas.setAttribute('aria-label', label);
      const img = new Image();
      img.onload = () => {
        const ctx = canvas.getContext('2d');
        ctx.imageSmoothingEnabled = false;
        if (face) ctx.drawImage(img, 0, 0, 64, 64, 0, 0, 128, 128);
        else for (let i=0; i<2; i++) ctx.drawImage(img, 0, i*32, 16, 32, i*64, 0, 64, 128);
      };
      img.src = 'data:image/png;base64,' + images[key];
      box.append(canvas);
    }
    return box;
  });
  artEl('sv-art-preview').replaceChildren(...nodes);
}

async function runStardewArt(mode) {
  const input = artEl('sv-art-files'), slot = artEl('sv-art-slot'), note = artEl('sv-art-note');
  const buttons = [input, slot, ...note.parentElement.querySelectorAll('button[data-action$="StardewArt"]')];
  const files = Array.from(input.files);
  const save = mode === 'save', preview = mode === 'preview';
  if (mode === 'read') input.value = '';
  if ((save || preview) && !files.length) return;
  buttons.forEach(el => el.disabled = true);
  let pending = false;
  note.textContent = '正在处理…';
  try {
    const path = '/settings/stardew/art';
    if (mode === 'export') {
      const response = await gameArtRequest(path + '/export');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(await response.blob());
      link.download = 'EmeraldCompanion-art.zip';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      note.textContent = '请把 ZIP 解压到游戏 Mods 目录，合并 EmeraldCompanion 文件夹后重启游戏。';
      return;
    }
    const result = await (await gameArtRequest(mode === 'read' ? path :
      path + '?save=' + save + '&slot=' + encodeURIComponent(slot.value), mode === 'read' ? null : files)).json();
    pending = preview;
    if (save) input.value = '';
    renderStardewArt(preview ? result : {images: result.images});
    note.textContent = preview ? '请核对标记的贴图，再点保存立绘。' :
      '已保存 ' + Object.keys(result.images).length + ' / 4 张。集齐后可下载外观包。';
  } catch (err) {
    note.textContent = err.message;
    if (mode !== 'export') artEl('sv-art-preview').replaceChildren();
  } finally {
    buttons.forEach(el => el.disabled = false);
    artEl('sv-art-save').disabled = !pending;
    artEl('sv-art-download').disabled = pending;
  }
}
function readStardewArt() { return runStardewArt('read'); }
function inspectStardewArt() { return runStardewArt('preview'); }
function saveStardewArt() { return runStardewArt('save'); }
function exportStardewArt() { return runStardewArt('export'); }

async function uploadMinecraftOutfit(input) {
  if (!input.files.length) return;
  const note = artEl('mc-art-note');
  const controls = [artEl('mc-art-file'), artEl('mc-art-folder')];
  controls.forEach(el => el.disabled = true);
  note.textContent = '正在解析模型…';
  try {
    const files = Array.from(input.files);
    if (files.some(f => f.webkitRelativePath && f.webkitRelativePath.split('/').length !== 2))
      throw new Error('请选择直接包含模型的单套形象文件夹');
    const response = await gameArtRequest('/settings/minecraft/wardrobe/upload', files);
    const result = await response.json();
    await loadMinecraftWardrobe();
    note.textContent = '已导入「' + result.name + '」。在下方选择我的形象或角色的形象进行试穿。';
  } catch (err) { note.textContent = err.message; }
  finally { input.value = ''; controls.forEach(el => el.disabled = false); }
}
