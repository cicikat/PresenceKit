// Static orthographic renderer. Keep the texture and depth buffer local to each slot.
function minecraftRenderer(canvas, image, triangles) {
  const atlas = document.createElement('canvas');
  const tw = atlas.width = image.naturalWidth;
  const th = atlas.height = image.naturalHeight;
  const source = atlas.getContext('2d');
  source.drawImage(image, 0, 0);
  const texels = source.getImageData(0, 0, tw, th).data;
  const w = canvas.width = 320;
  const h = canvas.height = 416;
  const ctx = canvas.getContext('2d');
  const frame = ctx.createImageData(w, h);
  const depth = new Float32Array(w*h);
  let low = Infinity, high = -Infinity, radius = 0;
  for (const [, ...vertices] of triangles) for (const [x,y,z] of vertices) {
    low = Math.min(low, y);
    high = Math.max(high, y);
    radius = Math.max(radius, Math.hypot(x,z));
  }
  const scale = Math.min(h * .9 / (high-low), w * .46 / radius);
  if (!Number.isFinite(scale)) throw new Error('empty geometry');

  function raster([opacity, a, b, c]) {
    const dx = b[0]-a[0], dy = b[1]-a[1], ex = c[0]-a[0], ey = c[1]-a[1];
    const area = dx*ey - dy*ex;
    if (Math.abs(area) < .001) return;
    const left = Math.max(0, Math.floor(Math.min(a[0], b[0], c[0])));
    const top = Math.max(0, Math.floor(Math.min(a[1], b[1], c[1])));
    const right = Math.min(w, Math.ceil(Math.max(a[0], b[0], c[0])));
    const bottom = Math.min(h, Math.ceil(Math.max(a[1], b[1], c[1])));
    for (let y = top; y < bottom; y++) for (let x = left; x < right; x++) {
      const px = x+.5-a[0], py = y+.5-a[1];
      const s = (px*ey - py*ex)/area, t = (py*dx - px*dy)/area, r = 1-s-t;
      if (s < -1e-7 || t < -1e-7 || r < -1e-7) continue;
      const index = y*w+x, z = r*a[2]+s*b[2]+t*c[2];
      if (z < depth[index]-.00001) continue;
      const u = Math.max(0, Math.min(tw-1, Math.floor(tw*(r*a[3]+s*b[3]+t*c[3]))));
      const v = Math.max(0, Math.min(th-1, Math.floor(th*(r*a[4]+s*b[4]+t*c[4]))));
      const src = 4*(v*tw+u), dest = 4*index;
      const alpha = opacity*texels[src+3]/255;
      if (!alpha) continue;
      const remaining = (1-alpha)*frame.data[dest+3]/255;
      for (let k = 0; k < 3; k++)
        frame.data[dest+k] = (texels[src+k]*alpha + frame.data[dest+k]*remaining)/(alpha+remaining);
      frame.data[dest+3] = (alpha+remaining)*255;
      if (alpha === 1) depth[index] = z;
    }
  }

  return angle => {
    const sin = Math.sin(angle), cos = Math.cos(angle);
    const project = ([x,y,z,u,v]) => [w/2-scale*(x*cos+z*sin), h/2-scale*(y-(high+low)/2),
      x*sin-z*cos,u,v];
    depth.fill(-Infinity);
    frame.data.fill(0);
    const translucent = [];
    for (const [opacity,a,b,c] of triangles) {
      const face = [opacity,project(a),project(b),project(c)];
      if (opacity === 1) raster(face);
      else translucent.push(face);
    }
    const distance = f => f[1][2]+f[2][2]+f[3][2];
    translucent.sort((a,b) => distance(a)-distance(b)).forEach(raster);
    ctx.putImageData(frame, 0, 0);
  };
}

async function previewMinecraftOutfit(role) {
  const slot = mcEl(role+'-preview');
  const key = mcEl(role+'-outfit').value;
  const saved = mcWardrobe.choices[mcEl('instance').value]?.[role] || '';
  const name = mcWardrobe.outfits[key] || '保留原外观';
  const title = (role === 'owner' ? '玩家' : '角色') + ' · ' + name + (saved !== key ? '（未保存）' : '');
  if (slot.dataset.key === key) {
    slot.firstChild.textContent = title;
    return;
  }
  slot.dataset.key = key;
  slot.pending?.abort();
  const request = slot.pending = new AbortController();
  const heading = document.createElement('strong');
  const note = document.createElement('small');
  heading.textContent = title;
  slot.replaceChildren(heading, note);
  if (!key) {
    note.textContent = Object.keys(mcWardrobe.outfits).length ? '沿用游戏内外观，无本地模型可预览' : '衣柜为空，请先扫描导入';
    return;
  }
  note.textContent = '正在试穿…';
  try {
    const data = await api('GET', '/settings/minecraft/wardrobe/preview/'+encodeURIComponent(key),
      undefined, {signal:request.signal});
    if (request.signal.aborted) return;
    const image = new Image();
    if (!data.texture.startsWith('data:image/png;base64,')) throw new Error('invalid texture');
    image.src = data.texture;
    await image.decode();
    if (request.signal.aborted) return;
    const canvas = document.createElement('canvas');
    canvas.setAttribute('aria-label', title + '，左右拖动旋转');
    const draw = minecraftRenderer(canvas, image, data.triangles);
    let angle = 0, start, queued = false;
    function rotate(next) {
      angle = next;
      if (!queued) requestAnimationFrame(() => { queued = false; draw(angle); });
      queued = true;
    }
    canvas.addEventListener('pointerdown', event => {
      canvas.setPointerCapture(event.pointerId);
      start = angle - event.clientX*.025;
    });
    canvas.addEventListener('pointermove', event => {
      if (canvas.hasPointerCapture(event.pointerId)) rotate(start + event.clientX*.025);
    });
    draw(angle);
    slot.insertBefore(canvas, note);
    for (const [label, target] of [['正面', 0], ['背面', Math.PI]]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-ghost btn-sm';
      button.textContent = label;
      button.addEventListener('click', () => rotate(target));
      slot.insertBefore(button, note);
    }
    note.textContent = '左右拖动旋转 · 静态预览不含动画和光效';
  } catch (error) {
    if (request.signal.aborted) return;
    delete slot.dataset.key;
    note.textContent = error.message.includes('unsupported_model') ? '暂不支持该模型格式' : '预览加载失败，请重新选择或扫描';
  }
}
