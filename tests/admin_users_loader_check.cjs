// Behaviour check for ensureAdminUsersLoaded (fe-hygiene-r2 S5).
// Extracts the real loader source from admin/static/js/core.js and runs
// it against a stubbed api(): cache, in-flight dedup, failure retry and
// force-refresh semantics. Run: node tests/admin_users_loader_check.cjs
'use strict';
const fs = require('fs');
const vm = require('vm');

const src = fs.readFileSync('admin/static/js/core.js', 'utf8');
const start = src.indexOf('let _allUsers = [];');
const endMarker = 'const ACTIVE_PAGE_SESSION_KEY';
const end = src.indexOf(endMarker);
if (start < 0 || end < 0 || end <= start) {
  console.error('FAIL: loader block not found in core.js');
  process.exit(1);
}
const block = src.slice(start, end);

let calls = 0;
let failNext = false;
const sandbox = {
  console,
  api: async (method, path) => {
    calls += 1;
    if (method !== 'GET' || path !== '/users/') throw new Error('unexpected request ' + method + ' ' + path);
    if (failNext) { failNext = false; throw new Error('boom'); }
    return { users: ['u1', 'u2'] };
  },
};
vm.createContext(sandbox);
vm.runInContext(block + '\nthis.__loader = ensureAdminUsersLoaded; this.__state = () => ({users: _allUsers, loaded: _allUsersLoaded});', sandbox);

(async () => {
  const loader = sandbox.__loader;
  const state = sandbox.__state;
  const assert = (cond, msg) => { if (!cond) { console.error('FAIL: ' + msg); process.exit(1); } };

  // Concurrent entry: exactly one request, both callers get the list.
  const [a, b] = await Promise.all([loader(), loader()]);
  assert(calls === 1, 'concurrent calls must share one request, got ' + calls);
  assert(a === b && a.length === 2, 'both callers receive the shared list');
  assert(state().loaded === true && state().users.length === 2, 'cache recorded after success');

  // Cached: no further request.
  await loader();
  assert(calls === 1, 'cached call must not re-request, got ' + calls);

  // Force refresh: exactly one new request.
  await loader({ force: true });
  assert(calls === 2, 'force must re-request once, got ' + calls);

  // A failed force refresh propagates and keeps the previous good cache:
  // the next plain call serves the cache instead of pretending the
  // refresh succeeded or discarding known-good data.
  failNext = true;
  let threw = false;
  try { await loader({ force: true }); } catch { threw = true; }
  assert(threw, 'failure must propagate to the caller');
  await loader();
  assert(calls === 3, 'failed refresh must not be recorded as a new load, got ' + calls);
  assert(state().loaded === true && state().users.length === 2, 'previous cache retained after failed refresh');

  // In a fresh state, an initial failure is NOT recorded as loaded and
  // the next call retries the request.
  const sandbox2 = { console, api: sandbox.api };
  vm.createContext(sandbox2);
  vm.runInContext(block + '\nthis.__loader = ensureAdminUsersLoaded; this.__state = () => ({users: _allUsers, loaded: _allUsersLoaded});', sandbox2);
  const before = calls;
  failNext = true;
  let threw2 = false;
  try { await sandbox2.__loader(); } catch { threw2 = true; }
  assert(threw2, 'initial failure must propagate');
  assert(sandbox2.__state().loaded === false, 'initial failure must not be recorded as loaded');
  await sandbox2.__loader();
  assert(calls === before + 2, 'call after initial failure must retry, got ' + calls);
  assert(sandbox2.__state().loaded === true, 'loaded after successful retry');

  console.log('PASS: admin_users_loader_check (dedup=1 request, cache, force, failure semantics)');
})().catch((e) => { console.error('FAIL: ' + e.message); process.exit(1); });
