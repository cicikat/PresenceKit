// Finite survival jobs. Only use local blocks, registry recipes and bounded destinations.
export const CRAFT = new Set(['planks', 'stick', 'crafting_table', 'furnace', 'torch',
  ...['wooden', 'stone', 'iron'].flatMap(t => ['axe', 'pickaxe', 'sword', 'shovel'].map(k => t + '_' + k))]);
export const JOBS = ['chop_tree', 'craft', 'smelt_iron', 'explore', 'find_village'];
const log = /^(oak|birch|spruce|jungle|acacia|dark_oak|cherry|mangrove)_log$/;
const ground = b => b?.boundingBox === 'block' && !/cactus|magma|leaves|ice|sandstone_wall|campfire|powder_snow/.test(b.name);
const air = b => b?.name === 'air' || b?.name === 'cave_air';
const count = (bot, name) => bot.inventory.items().reduce((n, i) => n + (i.name === name ? i.count : 0), 0);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
function requireJob(ok, error) {
  if (!ok) throw new Error(error);
}
function find(bot, predicate, radius, limit = 16) {
  return bot.findBlocks({matching: predicate, maxDistance: radius, count: limit})
    .map(p => bot.blockAt(p)).filter(Boolean);
}

function village(bot) {
  const resident = Object.values(bot.entities).find(e => e.name === 'villager' &&
    e.position.distanceTo(bot.entity.position) <= 32);
  const bell = find(bot, b => b.name === 'bell', 32, 1)[0];
  if (!resident && !bell) return null;
  const p = (bell || resident).position;
  return {evidence: resident && bell ? 'bell_and_villager' : bell ? 'bell' : 'villager',
    x: Math.floor(p.x), y: Math.floor(p.y), z: Math.floor(p.z)};
}

export function startJob(body, c) {
  const bot = body.bot, receipt = body.receipts.get(c.command_id);
  const s = c.job = {stage: 'prepare', changed: false, dimension: bot.game.dimension};
  const current = () => body.current === c && body.bot === bot;
  function check() {
    requireJob(current() && body.binding && body.binding.lease > body.now() && body.now() < c.expires_at &&
      bot.game.dimension === s.dimension && bot.health > 8 && body.owner() &&
      body.owner().position.distanceTo(bot.entity.position) <= 32 && !body.snapshot().game.threats.length, 'job_unsafe');
  }
  function stage(name) { check(); s.stage = receipt.stage = name; }
  async function waitFor(test, ms) {
    const deadline = body.now() + ms;
    for (;;) {
      check();
      if (test()) return;
      requireJob(body.now() < deadline, 'job_timeout');
      await sleep(250);
    }
  }
  async function approach(p, distance) {
    stage('approach');
    if (bot.entity.position.distanceTo(p) <= distance) return;
    bot.pathfinder.setGoal(bot.pkGoals.near(p, distance - 0.5));
    await waitFor(() => bot.entity.position.distanceTo(p) <= distance, 16000);
    bot.pathfinder.setGoal(null);
  }
  async function chop() {
    stage('find_tree');
    const leaves = find(bot, b => b.name.endsWith("_leaves"), 12, 128);
    const roots = find(bot, b => log.test(b.name), 8).filter(b => {
      const p = b.position;
      return /^(grass_block|dirt|podzol|coarse_dirt|rooted_dirt|mud)$/.test(bot.blockAt(p.offset(0,-1,0))?.name)
        && bot.canSeeBlock(b) && bot.blockAt(p.offset(0,1,0))?.name === b.name
        && leaves.some(a => a.name === b.name.replace('_log','_leaves') &&
          a.position.distanceTo(p) < 7 && a.position.y >= p.y + 2);
    });
    requireJob(roots.length, 'job_no_tree');
    const {position: root, name} = roots[0];
    const before = count(bot, name);
    await approach(root, 3);
    const axe = bot.inventory.items().find(i => i.name.endsWith('_axe') && i.maxDurability - i.durabilityUsed > 6);
    check();
    if (axe) { stage('equip'); await bot.equip(axe, 'hand'); }
    else if (bot.heldItem) { stage('equip'); await bot.unequip('hand'); }
    for (let i = 0; i < 5; i++) {
      stage('chop');
      const p = root.offset(0,i,0), b = bot.blockAt(p);
      if (b?.name !== name || !bot.canSeeBlock(b) || !bot.canDigBlock(b)) break;
      requireJob(bot.inventory.emptySlotCount() > 0 && p.y >= Math.floor(bot.entity.position.y) &&
        [[0,1,0],[1,0,0],[-1,0,0],[0,0,-1],[0,0,1]].every(d => {
          const n = bot.blockAt(p.offset(...d));
          return n && !/sand|gravel|water|lava|concrete_powder|anvil/.test(n.name);
        }), 'job_unsafe_tree');
      s.changed = true;
      await bot.dig(b);
      check();
      requireJob(air(bot.blockAt(p)), 'job_tree_changed');
      receipt.cut = i + 1;
    }
    requireJob(receipt.cut, 'job_tree_unreachable');
    stage('pickup');
    await approach(root, 1.4);
    await waitFor(() => count(bot, name) > before, 3500);
    receipt.collected = count(bot, name) - before;
    receipt.item = name;
  }
  async function craft() {
    // Resolve lower-level recipes against the inventory, never a model-supplied
    // recipe or block list. Only make the intermediate sticks and planks needed.
    stage('craft');
    const target = c.params.item;
    const tool = /^(wooden|stone|iron)_(pickaxe|sword|shovel|axe)$/.exec(target);
    const nearTable = tool || target === 'furnace';
    let table = null;
    if (nearTable) {
      table = find(bot, b => b.name === 'crafting_table', 8, 1)[0];
      requireJob(table, 'job_table_or_ingredients_missing');
      await approach(table.position, 3);
      check();
      requireJob(bot.canSeeBlock(table) && bot.blockAt(table.position)?.name === table.name, 'job_table_unreachable');
    }
    async function make(item, station = null) {
      stage('craft');
      if (item === 'planks') item = bot.inventory.items().find(i => log.test(i.name))?.name.replace('_log','_planks');
      const id = bot.registry.itemsByName[item]?.id;
      requireJob(Number.isInteger(id), 'job_ingredients_missing');
      const recipe = bot.recipesFor(id, null, 1, station)[0];
      requireJob(recipe, 'job_ingredients_missing');
      const before = count(bot, item);
      s.changed = true;
      await bot.craft(recipe, 1, station);
      check();
      const produced = count(bot, item) - before;
      requireJob(produced > 0, 'job_unconfirmed');
      Object.assign(receipt, {item, produced});
    }
    const sticks = tool ? (tool[2] === 'sword' ? 1 : 2) : Number(target === 'torch');
    const wood = tool && tool[1] === 'wooden' ? ({pickaxe:3,axe:3,sword:2,shovel:1})[tool[2]] : 0;
    const boards = wood + (target === 'crafting_table' ? 4 : 0)
      + (target === 'stick' || count(bot, 'stick') < sticks ? 2 : 0);
    const available = () => bot.inventory.items().reduce((n,i) => n + (i.name.endsWith('_planks') ? i.count : 0), 0);
    for (let i = 0; i < 2 && available() < boards; i++) await make('planks');
    if (count(bot, 'stick') < sticks) await make('stick');
    await make(target, table);
  }
  async function smelt() {
    stage('find_furnace');
    const block = find(bot, b => b.name === 'furnace', 8, 1)[0];
    const input = bot.inventory.items().find(i => i.name === 'raw_iron');
    const fuel = bot.inventory.items().find(i => ['charcoal','coal'].includes(i.name));
    requireJob(block && input && fuel && bot.inventory.emptySlotCount(), 'job_furnace_or_materials_missing');
    await approach(block.position, 3);
    check();
    requireJob(bot.canSeeBlock(block) && bot.blockAt(block.position)?.name === 'furnace', 'job_furnace_unreachable');
    const before = count(bot, 'iron_ingot');
    const furnace = await bot.openFurnace(block);
    try {
      stage('smelt');
      requireJob(!furnace.inputItem() && !furnace.outputItem() && !furnace.fuelItem() && !furnace.fuel, 'job_furnace_busy');
      s.changed = true;
      const amount = Math.min(8, input.count);
      await furnace.putInput(input.type, null, amount);
      check();
      requireJob(furnace.inputItem()?.name === 'raw_iron' && !furnace.fuelItem(), 'job_furnace_changed');
      await furnace.putFuel(fuel.type, null, 1);
      await waitFor(() => furnace.outputItem()?.name === 'iron_ingot' && furnace.outputItem().count === amount, 95000);
      stage('take_output');
      await furnace.takeOutput();
      check();
      requireJob(count(bot, 'iron_ingot') - before >= amount, 'job_unconfirmed');
      Object.assign(receipt, {item: 'iron_ingot', produced: amount});
    } finally { furnace.close(); }
  }
  async function explore() {
    const origin = bot.entity.position.floored();
    const routes = [[1,0],[0,1],[-1,0],[0,-1]];
    const start = (body.exploreIndex || 0) % routes.length;
    body.exploreIndex = start + 1;
    receipt.visited = 0;
    for (let i = 0; i < 4; i++) {
      stage('survey');
      if (c.action === 'find_village' && (receipt.clue = village(bot))) return;
      const [x,z] = routes[(start+i)%4];
      const p = [0,1,-1,2,-2].map(y => origin.offset(x*10,y,z*10)).find(p =>
        p.distanceTo(body.owner().position) < 22 && ground(bot.blockAt(p.offset(0,-1,0)))
        && air(bot.blockAt(p)) && air(bot.blockAt(p.offset(0,1,0))));
      if (!p) continue;
      await approach(p, 2);
      stage('survey');
      receipt.visited++;
      if (c.action === 'find_village' && (receipt.clue = village(bot))) return;
    }
    requireJob(receipt.visited, 'job_no_safe_route');
    if (c.action === 'find_village') receipt.evidence = 'none_nearby';
    await approach(body.owner().position, 3);
  }
  const run = {chop_tree: chop, craft, smelt_iron: smelt, explore, find_village: explore}[c.action];
  Promise.resolve().then(run).then(() => {
    check(); bot.pathfinder.setGoal(null);
    body.finish(c.command_id, 'succeeded');
  }).catch(error => {
    if (!current()) return;
    const code = /^job_[a-z_]+$/.test(error.message) ? error.message : 'job_execution_failed';
    body.halt(code);
    if (!s.changed) receipt.status = 'failed';
  });
}
