// AR-03 single owner; classic function exports preserve existing HTML/domain consumers.
function _actionArgs(element) {
  const raw = element.dataset.actionArgs;
  if (!raw) return [];
  try {
    const args = JSON.parse(raw);
    return Array.isArray(args) ? args : [];
  } catch (error) {
    console.error('[admin] invalid data-action-args', raw, error);
    return [];
  }
}

function _runAction(event) {
  const element = event.currentTarget;
  if (element.matches('a[data-page]')) event.preventDefault();
  const action = element.dataset.action;
  const args = _actionArgs(element);
  if (action === 'focus-element') {
    document.getElementById(args[0])?.click();
    return;
  }
  const fn = AdminActions._lookup(action) || window[action];
  if (typeof fn !== 'function') {
    console.error('[admin] missing action handler', action);
    return;
  }
  fn(...args, element);
}

function _runChangeAction(event) {
  const element = event.currentTarget;
  const action = element.dataset.changeAction;
  const fn = AdminActions._lookup(action) || window[action];
  if (typeof fn !== 'function') {
    console.error('[admin] missing change action handler', action);
    return;
  }
  fn(element, ..._actionArgs(element));
}

const AdminActions = (() => {
  const bound = new WeakSet();
  const boundChange = new WeakSet();
  const registered = new Map();
  function targets(scope) {
    return [...(scope.matches?.('[data-action]') ? [scope] : []), ...scope.querySelectorAll('[data-action]')];
  }
  function changeTargets(scope) {
    return [...(scope.matches?.('[data-change-action]') ? [scope] : []), ...scope.querySelectorAll('[data-change-action]')];
  }
  return Object.freeze({
    _lookup(name) { return registered.get(name); },
    has(name) { return registered.has(name) || typeof window[name] === 'function'; },
    invoke(name, ...args) {
      const fn = registered.get(name) || window[name];
      if (typeof fn === 'function') return fn(...args);
      return undefined;
    },
    register(actions) {
      Object.entries(actions || {}).forEach(([name, fn]) => {
        if (typeof fn === 'function') registered.set(name, fn);
      });
    },
    enhance(scope) {
      if (!scope) return;
      targets(scope).forEach(element => {
        if (bound.has(element)) return;
        element.addEventListener('click', _runAction);
        bound.add(element);
        element.dataset.actionBound = 'true';
      });
      changeTargets(scope).forEach(element => {
        if (boundChange.has(element)) return;
        element.addEventListener('change', _runChangeAction);
        boundChange.add(element);
        element.dataset.changeBound = 'true';
      });
    },
    dispose(scope) {
      if (!scope) return;
      targets(scope).forEach(element => {
        element.removeEventListener('click', _runAction);
        bound.delete(element);
        delete element.dataset.actionBound;
      });
      changeTargets(scope).forEach(element => {
        element.removeEventListener('change', _runChangeAction);
        boundChange.delete(element);
        delete element.dataset.changeBound;
      });
    },
  });
})();

function bindPageActions(scope) {
  AdminActions.enhance(scope);
}
/* The bridge above is the only data-action/window lookup. Domain actions keep
   their current names while fragment consumers migrate; a copied data marker
   cannot suppress binding on a new node. */
