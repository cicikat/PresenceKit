import { placeValue } from './cooperation.mjs';
// Finite survival jobs. Only use local blocks, registry recipes and bounded destinations.
import { HOUSEHOLD, household, cooked } from './household.mjs';
export const CRAFT = new Set(['chest','planks', 'stick', 'crafting_table', 'furnace', 'torch',
  ...['wooden', 'stone', 'iron'].flatMap(t => ['axe', 'pickaxe', 'sword', 'shovel','hoe'].map(k => t + '_' + k))]);
export const JOBS = [...HOUSEHOLD,'chop_tree', 'craft', 'smelt_iron', 'explore', 'find_tree', 'find_village'];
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
  const resident = Object.values(bot.entities).find(e => e.name === 'villager' && bot.canSeeEntity?.(e) &&
    e.position.distanceTo(bot.entity.position) <= 32);
  const bell = find(bot, b => b.name === 'bell', 16, 4).find(b => bot.canSeeBlock?.(b));
  if (!resident && !bell) return null;
  const p = (bell || resident).position;
  return {evidence: resident && bell ? 'bell_and_villager' : bell ? 'bell' : 'villager',
    x: Math.floor(p.x), y: Math.floor(p.y), z: Math.floor(p.z)};
}

// Share the natural-tree check between perception and execution. Never use a
// timber block by itself as evidence of a tree.
export function visibleTrees(bot) {
  if (!bot.findBlocks || !bot.canSeeBlock) return [];
  const trees = [];
  // Check each trunk's own crown so nearby foliage cannot crowd out distant trees.
  for (const b of find(bot, b => log.test(b.name), 24, 128)) {
    const p = b.position;
    if (!log.test(b.name) || !/^(grass_block|dirt|podzol|coarse_dirt|rooted_dirt|mud|mycelium)$/.test(
      bot.blockAt(p.offset(0,-1,0))?.name)) continue;
    let height = 1, seen = bot.canSeeBlock(b);
    while (height < 16) {
      const next = bot.blockAt(p.offset(0,height,0));
      if (next?.name !== b.name) break;
      seen ||= bot.canSeeBlock(next);
      height++;
    }
    if (!seen || height < 2) continue;
    const leaves = b.name.replace('_log','_leaves');
    const crown = p.offset(0,height,0);
    if ([[0,0],[1,0],[-1,0],[0,1],[0,-1]].some(([x,z]) =>
      [0,1,-1].some(y => height+y >= 2 && bot.blockAt(crown.offset(x,y,z))?.name === leaves))) trees.push(b);
    if (trees.length >= 8) break;
  }
  return trees;
}

export function startJob(body, c) {
  const bot = body.bot, receipt = body.receipts.get(c.command_id);
  const s = c.job = {stage: 'prepare', changed: false, dimension: bot.game.dimension};
  const current = () => body.current === c && body.bot === bot;
  function check() {
    requireJob(current() && body.binding && body.binding.lease > body.now() && body.now() < c.expires_at &&
      bot.game.dimension === s.dimension && bot.health > 0 && body.owner() &&
      body.owner().position.distanceTo(bot.entity.position) <= 32 && !body.danger().length, 'job_unsafe');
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
    const roots = visibleTrees(bot);
    if (c.automatic) {
      // Leave the trunk the player is working on and prefer wild trees.
      const owner=body.owner().position;
      const cost=b=>placeValue(body,b.position)+8/(1+owner.distanceTo(b.position));
      roots.sort((a,b)=>cost(a)-cost(b));
      requireJob(roots.length && cost(roots[0])<7,'job_no_tree');
    }
    requireJob(roots.length, 'job_no_tree');
    const {position: root, name} = roots[0];
    const before = count(bot, name);
    const center = root.offset(.5,0,.5);
    await approach(center, 3);
    const axe = bot.inventory.items().find(i => i.name.endsWith('_axe') && i.maxDurability - i.durabilityUsed > 6);
    check();
    if (axe) { stage('equip'); await bot.equip(axe, 'hand'); }
    else if (bot.heldItem) { stage('equip'); await bot.unequip('hand'); }
    receipt.item = name;
    let remaining = false;
    for (let i = 0; i < 16; i++) {
      stage('chop');
      const p = root.offset(0,i,0);
      let b = bot.blockAt(p);
      requireJob(b, 'job_tree_unloaded');
      if (b.name !== name) break;
      if (!bot.canSeeBlock(b) || !bot.canDigBlock(b)) {
        // Once two logs are clear we can stand under the trunk.
        await approach(center, i >= 2 ? 0.9 : 1.6);
        stage('chop');
        b = bot.blockAt(p);
        requireJob(b?.name === name, 'job_tree_changed');
        if (!bot.canSeeBlock(b) || !bot.canDigBlock(b)) {
          remaining = true;
          break;
        }
      }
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
      receipt.collected = Math.max(0, count(bot, name) - before);
      body.treeRefresh = 0;
    }
    requireJob(receipt.cut, 'job_tree_unreachable');
    await approach(center, 1.4);
    stage('pickup');
    await waitFor(() => {
      receipt.collected = Math.max(0, count(bot, name) - before);
      return receipt.collected >= receipt.cut;
    }, 4500);
    requireJob(!remaining && bot.blockAt(root.offset(0,receipt.cut,0))?.name !== name, 'job_tree_unreachable');
  }
  async function craft() {
    // Resolve lower-level recipes against the inventory, never a model-supplied
    // recipe or block list. Only make the intermediate sticks and planks needed.
    stage('craft');
    const target = c.action==='bake_bread'?'bread':c.params.item;
    const tool = /^(wooden|stone|iron)_(pickaxe|sword|shovel|axe|hoe)$/.exec(target);
    receipt.requested=target;
    const fence = /^([a-z_]+)_fence(_gate)?$/.exec(target);
    const nearTable = fence || tool || ['furnace','chest','bread'].includes(target);
    let table = null;
    if (nearTable) {
      table = find(bot, b => b.name === 'crafting_table', 8, 1)[0];
      if (!table) receipt.missing={crafting_table:1};
      requireJob(table, 'job_table_or_ingredients_missing');
      await approach(table.position, 3);
      check();
      requireJob(bot.canSeeBlock(table) && bot.blockAt(table.position)?.name === table.name, 'job_table_unreachable');
    }
    async function make(item, station = null) {
      stage('craft');
      if (item === 'planks') item = bot.inventory.items()
        .find(i => log.test(i.name) && (!fence || i.name===fence[1]+'_log'))?.name.replace('_log','_planks');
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
    const sticks = fence ? (fence[2]?4:2) : tool ? (tool[2] === 'sword' ? 1 : 2) : Number(target === 'torch');
    const wood = fence ? (fence[2]?2:4) : tool && tool[1] === 'wooden' ? ({pickaxe:3,axe:3,sword:2,shovel:1,hoe:2})[tool[2]] : 0;
    const boards = wood + (target === 'crafting_table' ? 4 : target==='chest'?8:0)
      + (target === 'stick' || count(bot, 'stick') < sticks ? 2 : 0);
    const available = () => bot.inventory.items().reduce((n,i) => n + ((fence ? i.name===fence[1]+'_planks' : i.name.endsWith('_planks')) ? i.count : 0), 0);
    const missing={};
    const capacity=available()+bot.inventory.items().filter(i=>log.test(i.name) && (!fence || i.name===fence[1]+'_log')).reduce((n,i)=>n+4*i.count,0);
    if (capacity < boards) missing.planks=boards-capacity;
    if (tool && tool[1]==='iron') {
      const iron=({pickaxe:3,axe:3,sword:2,shovel:1,hoe:2})[tool[2]]-count(bot,'iron_ingot');
      if (iron>0) missing.iron_ingot=iron;
    }
    if (target==='bread' && count(bot,'wheat')<3) missing.wheat=3-count(bot,'wheat');
    if (Object.keys(missing).length) {
      receipt.missing=missing;
      throw new Error('job_ingredients_missing');
    }
    for (let i = 0; i < 2 && available() < boards; i++) await make('planks');
    if (count(bot, 'stick') < sticks) await make('stick');
    await make(target, table);
  }
  async function smelt() {
    stage('find_furnace');
    const block = find(bot, b => b.name === 'furnace', 8, 1)[0];
    const raw=c.action==='cook'?c.params.item:'raw_iron';
    const output=c.action==='cook'?cooked[raw]:'iron_ingot';
    const input = bot.inventory.items().find(i => i.name === raw);
    const fuel = bot.inventory.items().find(i => ['charcoal','coal'].includes(i.name));
    requireJob(block && input && fuel && bot.inventory.emptySlotCount(), 'job_furnace_or_materials_missing');
    await approach(block.position, 3);
    check();
    requireJob(bot.canSeeBlock(block) && bot.blockAt(block.position)?.name === 'furnace', 'job_furnace_unreachable');
    const before = count(bot, output);
    const furnace = await bot.openFurnace(block);
    try {
      stage('smelt');
      requireJob(!furnace.inputItem() && !furnace.outputItem() && !furnace.fuelItem() && !furnace.fuel, 'job_furnace_busy');
      s.changed = true;
      const amount = Math.min(8, input.count);
      await furnace.putInput(input.type, null, amount);
      check();
      requireJob(furnace.inputItem()?.name === raw && !furnace.fuelItem(), 'job_furnace_changed');
      await furnace.putFuel(fuel.type, null, 1);
      await waitFor(() => furnace.outputItem()?.name === output && furnace.outputItem().count === amount, 95000);
      stage('take_output');
      await furnace.takeOutput();
      check();
      requireJob(count(bot, output) - before >= amount, 'job_unconfirmed');
      Object.assign(receipt, {item: output, produced: amount});
    } finally { furnace.close(); }
  }
  function found() {
    if (c.action === 'find_village') return Boolean(receipt.clue = village(bot));
    if (c.action !== 'find_tree') return false;
    const tree = visibleTrees(bot)[0];
    if (!tree) return false;
    receipt.evidence = tree.name;
    return true;
  }
  async function explore() {
    const origin = bot.entity.position.floored();
    const routes = [[1,0],[0,1],[-1,0],[0,-1]];
    const start = (body.exploreIndex || 0) % routes.length;
    body.exploreIndex = start + 1;
    receipt.visited = 0;
    for (let i = 0; i < 4; i++) {
      stage('survey');
      if (found()) return;
      const [x,z] = routes[(start+i)%4];
      const p = [0,1,-1,2,-2].map(y => origin.offset(x*10,y,z*10)).find(p =>
        p.distanceTo(body.owner().position) < 22 && ground(bot.blockAt(p.offset(0,-1,0)))
        && air(bot.blockAt(p)) && air(bot.blockAt(p.offset(0,1,0))));
      if (!p) continue;
      await approach(p, 2);
      stage('survey');
      receipt.visited++;
      if (found()) return;
    }
    requireJob(receipt.visited, 'job_no_safe_route');
    if (c.action !== 'explore') receipt.evidence = 'none_nearby';
    await approach(body.owner().position, 3);
  }
  const run = {chop_tree: chop, craft, bake_bread:craft, cook:smelt, smelt_iron: smelt, explore, find_tree: explore, find_village: explore}[c.action]
    || (()=>household(body,c,{check,stage,approach,waitFor,find,requireJob}));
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
