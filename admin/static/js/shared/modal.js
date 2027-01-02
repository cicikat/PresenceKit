// One keyboard/focus owner for existing modal DOM. Business close callbacks keep
// secret clearing, validation and permission semantics in their domain.
const AdminModal = (() => {
  const sessions = new WeakMap();
  const controls = root => [...root.querySelectorAll('button,input,select,textarea,a[href],[tabindex]')]
    .filter(node => !node.disabled && node.tabIndex >= 0 && node.getClientRects().length);
  function close(root) {
    if (!root) return;
    const session = sessions.get(root);
    root.classList.remove('open');
    if (!session) return;
    root.removeEventListener('keydown', session.keydown);
    if (session.dismiss) root.removeEventListener('click', session.dismiss);
    sessions.delete(root);
    if (session.previous?.isConnected) session.previous.focus({preventScroll:true});
  }
  function open(root, onClose) {
    if (!root) return;
    root.classList.add('open');
    if (sessions.has(root)) return;
    const previous = document.activeElement;
    const keydown = event => {
      if (event.key === 'Escape') {event.preventDefault(); onClose();}
      if (event.key !== 'Tab') return;
      const fields = controls(root);
      if (!fields.length) {event.preventDefault(); return;}
      const target = event.shiftKey ? fields.at(-1) : fields[0];
      if (!root.contains(document.activeElement) || document.activeElement === (event.shiftKey ? fields[0] : fields.at(-1))) {
        event.preventDefault(); target.focus();
      }
    };
    const dismiss = root.matches('.model-editor') ? event => {
      if (event.target === root) onClose();
    } : null;
    if (dismiss) root.addEventListener('click', dismiss);
    sessions.set(root, {previous, keydown, dismiss});
    root.addEventListener('keydown', keydown);
    controls(root)[0]?.focus({preventScroll:true});
  }
  return Object.freeze({open, close});
})();

const ModelEditor = (() => {
  const drafts = new WeakMap();
  function close(root, discard) {
    const draft = drafts.get(root);
    if (!draft) return;
    drafts.delete(root);
    root.querySelectorAll('input[type=password]').forEach(input => { input.value = ''; });
    AdminModal.close(root);
    if (discard) draft.restore?.();
  }
  function open(id, restore, presetName) {
    const root = document.getElementById(id);
    if (presetName !== undefined) {
      root.querySelector('h3').textContent = presetName
        ? t('dynamic.routing.edit_preset', '编辑 Preset: {name}', {name:presetName})
        : t('routing.preset.modal_new', '新建 Preset');
    }
    const draft = {restore};
    drafts.set(root, draft);
    root.querySelector('.modal').scrollTop = 0;
    AdminModal.open(root, () => close(root, true));
  }
  function onSaved(id) {
    const root = document.getElementById(id);
    const draft = drafts.get(root);
    return () => {
      if (draft && drafts.get(root) === draft) close(root, false);
    };
  }
  return {open, onSaved, cancel: root => close(root, true)};
})();

function cancelModelEditor(button) {
  ModelEditor.cancel(button.closest('.model-editor'));
}
