// Static frontend architecture & AST drift gate (Phase D).
// Enforces file caps, global/inline hygiene, cross-page DOM boundaries, debt ceilings, and shell/registry 1:1 contracts.
const fs = require('node:fs');
const path = require('node:path');
const acorn = require('acorn');

const args = process.argv.slice(2);
let root = path.resolve(__dirname, '../admin/static');
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--root' && args[i + 1]) {
    root = path.resolve(args[i + 1]);
    i++;
  }
}

const DEFAULT_SPLIT_LINE_CAP = 500;
const LEGACY_LINE_CAPS = {
  'js/setup.js': 828,
  'js/character.js': 776,
  'js/mcp.js': 706,
  'js/dream-settings.js': 684,
};

const INFRA_SCRIPTS = new Set([
  'js/core.js',
  'js/admin-page-data.js',
  'js/admin-page-registry.js',
  'js/admin-design.js',
  'js/admin-copy.js',
  'js/admin-editor.js',
  'js/admin-theme.js',
  'js/admin-theme-boot.js',
  'js/i18n-runtime.js',
  'js/admin-command-palette.js',
]);

const ALLOWED_NON_FUNCTION_WINDOW_STATE = {
  'js/listening-player.js': new Set(['_listeningPlayer']),
  'js/local-runtime.js': new Set(['_lrSherpa']),
  'js/setup.js': new Set(['_charName', '_setupBasePresetName']),
  'js/status-users.js': new Set(['_runtimeWarningHasMore']),
};

const MAX_OWNER_PAGES = 3;
const OWNER_PAGE_OVERRIDES = {
  'js/settings-feature-center.js': 5,
  'js/scheduler.js': 4,
};

const RETIRED_SCRIPTS = new Set([
  'js/observability.js',
  'js/settings.js',
  'js/settings-center.js',
  'js/admin-page-layout.js',
  'js/ui-version.js',
  'js/ui-version-boot.js',
]);

const MAX_HTML_ONCHANGE_INPUT = 39; // tightened to measured total after P1-E legacy domain deletions
const MAX_TOTAL_INNER_HTML = 261; // tightened from 270 to measured total after P1-E legacy domain deletions
const LEGACY_HTML_ATTR_FILES = {
  'js/dream-settings.js': 2,
  'js/image-generation.js': 3,
  'js/lorebook.js': 8,
  'js/provenance-vector.js': 2,
};

function walk(node, visit) {
  if (!node || typeof node !== 'object') return;
  if (node.type) visit(node);
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) value.forEach(item => walk(item, visit));
    else if (value && typeof value === 'object') walk(value, visit);
  }
}

function listFiles(dir, extension) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, {withFileTypes: true}).flatMap(entry =>
    entry.isDirectory()
      ? listFiles(path.join(dir, entry.name), extension)
      : entry.name.endsWith(extension) ? [path.join(dir, entry.name)] : [],
  );
}

function propKeyName(prop) {
  return prop?.name || prop?.value || '';
}

function runGate(staticRoot) {
  const errors = [];
  const pagesDir = path.join(staticRoot, 'pages');
  const jsDir = path.join(staticRoot, 'js');
  const indexPath = path.join(staticRoot, 'index.html');
  const indexRaw = fs.readFileSync(indexPath, 'utf8');
  const indexNoComments = indexRaw.replace(/<!--[\s\S]*?-->/g, '');

  const htmlFiles = [indexPath, ...listFiles(pagesDir, '.html')];
  const cssFiles = listFiles(staticRoot, '.css');
  const jsFiles = listFiles(jsDir, '.js');

  // Collect element IDs per HTML source
  const shellIds = new Set([...indexRaw.matchAll(/\bid=["']([^"']+)["']/g)].map(m => m[1]));
  const pageIds = new Map();
  for (const file of listFiles(pagesDir, '.html')) {
    const pageId = path.basename(file, '.html');
    const html = fs.readFileSync(file, 'utf8');
    for (const m of html.matchAll(/\bid=["']([^"']+)["']/g)) {
      if (!pageIds.has(m[1])) pageIds.set(m[1], new Set());
      pageIds.get(m[1]).add(pageId);
    }
  }

  // Rule 5: Shell / fragment / nav / guide / registry / asset integrity
  const fragmentNames = new Set(listFiles(pagesDir, '.html').map(f => path.basename(f, '.html')));
  const placeholderMatches = [...indexRaw.matchAll(/<div class="page(?:\s+active)?" id="page-([a-z0-9-]+)" data-page-fragment="([a-z0-9-]+)"><\/div>/g)];
  const placeholderPages = new Set();
  for (const m of placeholderMatches) {
    if (m[1] !== m[2]) errors.push(`Placeholder id/fragment mismatch in index.html: page-${m[1]} vs ${m[2]}`);
    placeholderPages.add(m[1]);
  }
  for (const name of fragmentNames) {
    if (!placeholderPages.has(name)) errors.push(`Fragment ${name}.html missing matching placeholder in index.html`);
  }
  for (const name of placeholderPages) {
    if (!fragmentNames.has(name)) errors.push(`index.html placeholder #page-${name} has no fragment file pages/${name}.html`);
  }

  const navSection = (indexRaw.split('<nav id="admin-navigation">')[1] || '').split('</nav>')[0];
  const navTargets = new Set([...navSection.matchAll(/data-action="goto"[^>]*data-action-args='\["([^"]+)"\]'/g)].map(m => m[1]));
  const expectedNav = new Set([...fragmentNames].filter(name => name !== 'integrations'));
  // V3.5 IA (prototype): the sidebar carries only the overview row, the
  // guide row and one landing row per module group; settings pages are
  // reached through module landings -> area drawers -> section views, so
  // full-page reachability is asserted via the guide + registry contracts
  // below and the IA data table (test_admin_navigation_ui.py).
  const expectedNavTargets = new Set(['overview', 'guide',
    ...[...fragmentNames].filter(name => name.startsWith('module-'))]);
  for (const name of expectedNavTargets) {
    if (!navTargets.has(name)) errors.push(`Module/overview page ${name} missing navigation link in #admin-navigation`);
  }
  for (const name of navTargets) {
    if (!expectedNavTargets.has(name)) errors.push(`Extra navigation target ${name} in #admin-navigation (sidebar carries module rows only)`);
  }

  const guideHtml = fs.readFileSync(path.join(pagesDir, 'guide.html'), 'utf8');
  const guideTargets = new Set([...guideHtml.matchAll(/data-action="goto"[^>]*data-action-args='\["([^"]+)"\]'/g)].map(m => m[1]));
  for (const name of expectedNav) {
    if (name !== 'guide' && !guideTargets.has(name)) errors.push(`Page ${name} missing guide entry in pages/guide.html`);
  }

  const registryPath = path.join(jsDir, 'admin-page-registry.js');
  const registrySrc = fs.readFileSync(registryPath, 'utf8');
  let registryObj;
  try {
    registryObj = new Function(`${registrySrc}\nreturn AdminPageRegistry;`)();
  } catch (err) {
    errors.push(`Failed to evaluate admin-page-registry.js: ${err.message}`);
  }
  const fileToOwnedPages = new Map();
  if (registryObj?.descriptors) {
    const regNames = new Set(Object.keys(registryObj.descriptors));
    for (const name of expectedNav) {
      if (!regNames.has(name)) errors.push(`AdminPageRegistry missing descriptor for ${name}`);
    }
    for (const name of regNames) {
      if (!expectedNav.has(name)) errors.push(`AdminPageRegistry has descriptor for missing page ${name}`);
    }
    for (const desc of Object.values(registryObj.descriptors)) {
      if (desc.fragment !== `pages/${desc.id}.html`) {
        errors.push(`AdminPageRegistry descriptor ${desc.id} has mismatched fragment ${desc.fragment}`);
      }
      for (const owner of desc.owners || []) {
        if (!fs.existsSync(path.join(staticRoot, owner))) {
          errors.push(`AdminPageRegistry owner ${owner} (for ${desc.id}) does not exist on disk`);
        }
        if (!fileToOwnedPages.has(owner)) fileToOwnedPages.set(owner, new Set());
        fileToOwnedPages.get(owner).add(desc.id);
      }
    }
  }

  // Script & stylesheet tag checks in index.html
  const seenAssets = new Set();
  for (const m of indexNoComments.matchAll(/<(?:script[^>]+src|link[^>]+href)="(\/static\/[^"]+)"/g)) {
    const rawUrl = m[1];
    const [assetPath, query] = rawUrl.slice('/static/'.length).split('?');
    if (!query || !query.startsWith('v=')) errors.push(`Static asset missing ?v= cache-buster: ${rawUrl}`);
    if (seenAssets.has(assetPath)) errors.push(`Duplicate asset include in index.html: ${assetPath}`);
    seenAssets.add(assetPath);
    if (RETIRED_SCRIPTS.has(assetPath)) errors.push(`Retired monolith script referenced in index.html: ${assetPath}`);
    if (!fs.existsSync(path.join(staticRoot, assetPath))) {
      errors.push(`Missing static asset referenced by index.html: ${assetPath}`);
    }
  }
  const coreMatch = indexNoComments.match(/\/static\/js\/core\.js\?v=([^"]+)/);
  const coreSrc = fs.readFileSync(path.join(jsDir, 'core.js'), 'utf8');
  const fragVerMatch = coreSrc.match(/ADMIN_UI_FRAGMENT_VERSION\s*=\s*['"]([^'"]+)['"]/);
  if (!coreMatch || !fragVerMatch || coreMatch[1] !== fragVerMatch[1]) {
    errors.push(`ADMIN_UI_FRAGMENT_VERSION (${fragVerMatch?.[1]}) does not match core.js?v= (${coreMatch?.[1]})`);
  }

  // Rule 2 (HTML inline scripts/styles/handlers) & Rule 4 (.admin-inline-\d+ zero tolerance)
  let totalHtmlOnChangeInput = 0;
  for (const file of htmlFiles) {
    const rel = path.relative(staticRoot, file).replaceAll('\\', '/');
    const html = fs.readFileSync(file, 'utf8');
    if (/\badmin-inline-\d+\b/.test(html)) errors.push(`Forbidden admin-inline-* utility class in ${rel}`);
    if (/<style\b/i.test(html)) errors.push(`Forbidden <style> tag in ${rel}`);
    for (const m of html.matchAll(/<script\b([^>]*)>/gi)) {
      if (!/\bsrc=/.test(m[1])) errors.push(`Forbidden inline <script> tag in ${rel}`);
    }
    if (/\bstyle\s*=/i.test(html)) errors.push(`Forbidden inline style= attribute in ${rel}`);
    if (/\bon(click|load|submit|mouseover|mouseenter|keydown|keyup|focus|blur)\s*=/i.test(html)) {
      errors.push(`Forbidden inline event attribute in ${rel}`);
    }
    const changeInputs = html.match(/\bon(?:change|input)\s*=/gi) || [];
    totalHtmlOnChangeInput += changeInputs.length;
  }
  if (totalHtmlOnChangeInput > MAX_HTML_ONCHANGE_INPUT) {
    errors.push(`HTML inline onchange=/oninput= grew above ledger cap (${totalHtmlOnChangeInput} > ${MAX_HTML_ONCHANGE_INPUT})`);
  }

  for (const file of cssFiles) {
    const rel = path.relative(staticRoot, file).replaceAll('\\', '/');
    const css = fs.readFileSync(file, 'utf8');
    if (/\badmin-inline-\d+\b/.test(css)) errors.push(`Forbidden .admin-inline-* class in ${rel}`);
  }

  // Rules 1, 2, 3, 4 on JS via Acorn AST
  let totalInnerHtml = 0;
  for (const file of jsFiles) {
    const rel = path.relative(staticRoot, file).replaceAll('\\', '/');
    const src = fs.readFileSync(file, 'utf8');
    const isShared = rel.startsWith('js/shared/');
    const isInfra = isShared || INFRA_SCRIPTS.has(rel);

    if (/\badmin-inline-\d+\b/.test(src)) errors.push(`Forbidden admin-inline-* class reference in ${rel}`);

    const lineCount = src.split(/\r?\n/).length;
    const lineCap = LEGACY_LINE_CAPS[rel] ?? DEFAULT_SPLIT_LINE_CAP;
    if (lineCount > lineCap) errors.push(`File ${rel} exceeds line cap (${lineCount} > ${lineCap})`);

    if (!isInfra && fileToOwnedPages.has(rel)) {
      const ownedCount = fileToOwnedPages.get(rel).size;
      const ownerCap = OWNER_PAGE_OVERRIDES[rel] ?? MAX_OWNER_PAGES;
      if (ownedCount > ownerCap) {
        errors.push(`Domain script ${rel} owns too many pages in AdminPageRegistry (${ownedCount} > ${ownerCap})`);
      }
    }

    const htmlAttrMatches = src.match(/\bon(?:click|change|input|load)\s*=\s*["']/gi) || [];
    const allowedAttrs = LEGACY_HTML_ATTR_FILES[rel] ?? 0;
    if (htmlAttrMatches.length > allowedAttrs) {
      errors.push(`JS template inline on*= attribute regression in ${rel} (${htmlAttrMatches.length} > ${allowedAttrs})`);
    }

    let ast;
    try {
      ast = acorn.parse(src, {ecmaVersion: 'latest', sourceType: 'script'});
    } catch (err) {
      errors.push(`Acorn JS parse error in ${rel}: ${err.message}`);
      continue;
    }

    const allowedWindowProps = ALLOWED_NON_FUNCTION_WINDOW_STATE[rel] || new Set();
    walk(ast, node => {
      if (node.type === 'AssignmentExpression' && node.left.type === 'MemberExpression') {
        const obj = node.left.object;
        const prop = propKeyName(node.left.property);
        if (obj.type === 'Identifier' && obj.name === 'window') {
          const isFn = node.right.type === 'FunctionExpression' || node.right.type === 'ArrowFunctionExpression';
          if (!isInfra) {
            if (isFn || !allowedWindowProps.has(prop)) {
              errors.push(`Forbidden domain window.${prop} mount in ${rel}`);
            }
          }
        }
        if (prop === 'innerHTML') totalInnerHtml++;
      }

      if (!isInfra && node.type === 'CallExpression' && node.callee.type === 'MemberExpression') {
        const calleeProp = propKeyName(node.callee.property);
        const obj = node.callee.object;
        if (calleeProp === 'getElementById' && obj.type === 'Identifier' && obj.name === 'document' && node.arguments[0]?.type === 'Literal') {
          const targetId = String(node.arguments[0].value);
          if (!shellIds.has(targetId) && pageIds.has(targetId)) {
            const defPages = [...pageIds.get(targetId)];
            const owned = fileToOwnedPages.get(rel) || new Set();
            if (!defPages.some(pageId => owned.has(pageId))) {
              errors.push(`Cross-page DOM ID coupling in ${rel}: '${targetId}' belongs to [${defPages.join(', ')}]`);
            }
          }
        }
      }
    });
  }

  // fe-hygiene-r2 S7: retired legacy Users/Blacklist functions (removed in
  // S2) must not be revived, and the /users/ list fetch keeps a single
  // owner (ensureAdminUsersLoaded in core.js, S5).
  const RETIRED_ADMIN_FUNCTIONS = [
    'loadUsers', 'filterUsers', 'renderUsers', 'toggleUserRelPanel',
    'saveUserRelInline', 'loadBlacklist', 'renderBlacklist',
    'addBlacklist', 'removeBlacklist',
  ];
  const usersListCall = /api\(\s*['"]GET['"]\s*,\s*['"]\/users\/['"]\s*\)/g;
  let usersListCallSites = [];
  for (const file of jsFiles) {
    const rel = path.relative(staticRoot, file).replaceAll(path.sep, '/');
    const src = fs.readFileSync(file, 'utf8');
    for (const name of RETIRED_ADMIN_FUNCTIONS) {
      if (new RegExp(`\\b${name}\\s*\\(`).test(src)) {
        errors.push(`Retired admin function ${name} reappeared in ${rel} (removed in fe-hygiene-r2 S2)`);
      }
    }
    const hits = src.match(usersListCall) || [];
    if (hits.length) usersListCallSites.push({rel, count: hits.length});
  }
  if (usersListCallSites.length !== 1 || usersListCallSites[0].rel !== 'js/core.js' || usersListCallSites[0].count !== 1) {
    errors.push(`The /users/ list fetch must live exactly once, in js/core.js (ensureAdminUsersLoaded); found: ${JSON.stringify(usersListCallSites)}`);
  }

  if (totalInnerHtml > MAX_TOTAL_INNER_HTML) {
    errors.push(`Raw innerHTML assignment debt grew above ledger (${totalInnerHtml} > ${MAX_TOTAL_INNER_HTML})`);
  }

  return {
    ok: errors.length === 0,
    errors,
    stats: {
      fragments: fragmentNames.size,
      scripts: jsFiles.length,
      totalInnerHtml,
      totalHtmlOnChangeInput,
    },
  };
}

if (require.main === module) {
  const result = runGate(root);
  if (!result.ok) {
    console.error('FAIL: admin_architecture_gate detected violations:\n' + result.errors.map(e => ' - ' + e).join('\n'));
    process.exitCode = 1;
  } else {
    console.log(`PASS: admin_architecture_gate (${result.stats.fragments} fragments, ${result.stats.scripts} scripts, innerHTML=${result.stats.totalInnerHtml}, html_on=${result.stats.totalHtmlOnChangeInput}).`);
  }
}

module.exports = {runGate};
