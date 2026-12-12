// Only a confirmed active character drives the two headers. Editing another card is a draft.
const ActiveCharacter = (() => {
  let current=null, photo=null, pending=null, sequence=0, controller;
  let writes=Promise.resolve(), latest=0, session=0;
  function render() {
    const name=current?.name || '—';
    applyActiveName(name);
    document.querySelectorAll('[data-active-name]').forEach(el=>{
      el.textContent=name;
      el.dataset.activeId=current?.id || '';
    });
    document.querySelectorAll('[data-active-avatar]').forEach(el=>{
      const previous=el.querySelector('img');
      if (previous?.src===photo) return;
      previous?.remove();
      if (!photo) return;
      const img=document.createElement('img');
      img.alt='';
      img.src=photo;
      img.dataset.activeId=current.id;
      el.append(img);
    });
    const badge=document.getElementById('char-active-badge');
    if (badge) {
      badge.classList.toggle('is-hidden',!current);
      const selected=current && _charList.find(c=>c.id===current.id);
      badge.textContent=current?'当前：'+(selected?.label||current.name):'';
    }
  }
  function clearPhoto() {
    if (photo) URL.revokeObjectURL(photo);
    photo=null;
  }
  function invalidate() {
    window.dispatchEvent(new Event('admin-active-scope-invalidated'));
  }
  function reset() {
    invalidate();
    ++session; ++sequence; ++latest;
    controller?.abort(); pending=null; current=null;
    clearPhoto(); render();
  }
  async function loadPhoto(id, version, signal) {
    const url=BASE+'/settings/character-avatar/'+encodeURIComponent(id);
    let candidate;
    try {
      const response=await fetch(url,{headers:authHeaders(),signal,cache:'no-store',redirect:'error'});
      if (!response.ok) throw new Error('no avatar');
      const blob=await response.blob();
      if (version!==sequence) return;
      if (!/^image\/(png|jpe?g|webp|gif)$/i.test(blob.type)) throw new Error('invalid avatar');
      candidate=URL.createObjectURL(blob);
      const check=new Image();
      check.src=candidate;
      await check.decode();
      if (version!==sequence) return;
      clearPhoto();
      photo=candidate;
      candidate=null;
      render();
    } catch {
      if (version===sequence) {clearPhoto(); render();}
    } finally {
      if (candidate) URL.revokeObjectURL(candidate);
    }
  }
  function refresh(force=false) {
    if (!force && pending) {render();return pending;}
    if (force) {invalidate();current=null;clearPhoto();render();}
    controller?.abort();
    controller=new AbortController();
    const signal=controller.signal;
    const version=++sequence;
    pending=(async()=>{
      try {
        const data=await api('GET','/characters/active-info',undefined,{signal});
        if (version!==sequence) return;
        const id=data.char_id ?? data.id;
        if (current && current.id!==id) invalidate();
        if (current?.id!==id || force) clearPhoto();
        current=id?{id,name:data.name||id}:null;
        render();
        // Avatar latency must not hold the identity read open across navigation.
        if (id) void withAdminDeadline(s=>loadPhoto(id,version,s),8000,signal);
      } catch {
        if (version!==sequence) return;
        current=null;
        clearPhoto(); render();
      } finally {
        if (version===sequence) pending=null;
      }
    })();
    return pending;
  }
  function select(id) {
    const tag=++latest, owner=session;
    writes=writes.then(async()=>{
      if (owner!==session || tag!==latest) return;
      let result;
      try {
        result=await api('PUT','/characters/active',{id});
      } catch(error) {
        if (owner===session && tag===latest) {
          toast('切换失败：'+error.message,'err');
          refresh(true);
        }
        return;
      }
      if (owner!==session || tag!==latest) return;
      toast(result.message,'ok');
      refresh(true);
    });
    return writes;
  }
  return Object.freeze({refresh,reset,select});
})();
