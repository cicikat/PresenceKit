// A dive is a short, vertical part of a specific job. Walking into water is never a dive.
const water = b => b?.name === 'water' || b?.name === 'flowing_water';
const air = b => b?.name === 'air' || b?.name === 'cave_air';

export function oxygen(bot) {
  // On Java 1.21.1 air_supply is entity metadata index 1 (300 ticks). Some
  // Mineflayer versions update oxygenLevel on metadata from *other* entities too.
  const ticks = bot.entity?.metadata?.[1];
  return Number.isFinite(ticks) ? Math.max(0, Math.round(ticks / 15)) : bot.oxygenLevel;
}

function clearColumn(bot, floor) {
  if (!bot.blockAt || !bot.entity.position.floored) return false;
  const here = bot.entity.position.floored();
  if (Math.abs(here.y - floor) > 4) return false;
  for (let y = Math.min(floor, here.y); y <= floor + 4; y++) {
    const p = here.offset(0, y - here.y, 0);
    const block = bot.blockAt(p);
    if (air(block)) return air(bot.blockAt(p.offset(0, 1, 0)));
    if (!water(block)) return false;
  }
  return false;
}

export function beginDive(body, c, target) {
  const bot = body.bot, here = bot.entity.position;
  const floor = Math.floor(target.y);
  if (!bot.entity.isInWater || bot.vehicle || bot.health < 8 || !(oxygen(bot) >= 16)
      || Math.hypot(here.x - target.x, here.z - target.z) > 2
      || !clearColumn(bot, floor)) return false;
  bot.pathfinder.setGoal(null);
  c.dive = { floor, dimension: bot.game.dimension, until: body.now() + 8000,
    progressAt: body.now(), lastY: here.y };
  return true;
}

export function diveActive(body) {
  const c = body.current, d = c?.dive, bot = body.bot;
  if (!d) return false;
  const now = body.now(), y = bot.entity.position.y;
  if (y < d.lastY - 0.2) { d.lastY = y; d.progressAt = now; }
  const drop = c.action === 'pickup' && bot.entities[c.params.entity_id];
  const targetLost = c.action === 'pickup' && (!drop || drop.position.distanceTo(bot.entity.position) > 5);
  if (!(oxygen(bot) > 8) || bot.health < 8 || bot.vehicle || !body.owner() || now >= d.until
      || !body.binding || now > body.binding.lease || now >= c.expires_at
      || targetLost || d.dimension !== bot.game.dimension || !clearColumn(bot, d.floor)
      || (y > d.floor + 0.8 && now - d.progressAt > 2000)) {
    body.halt('dive_aborted');
    return false;
  }
  return true;
}

export function visibleChests(bot) {
  if (!bot.entity?.isInWater || !bot.findBlocks) return [];
  return bot.findBlocks({ matching: b => b.name === 'chest', maxDistance: 5, count: 4 })
    .map(p => bot.blockAt(p)).filter(b => b?.name === 'chest' && bot.canSeeBlock(b)
      && water(bot.blockAt(b.position.offset(0, 1, 0))));
}

export function startChest(body, c) {
  const bot = body.bot, targets = visibleChests(bot);
  // Never guess between multiple containers, or open trapped/ender chests.
  if (targets.length !== 1 || bot.inventory.emptySlotCount() < 1 || body.snapshot().game.threats.length)
    return false;
  const p = targets[0].position;
  if (!beginDive(body, c, p.offset(0, 1, 0))) return false;
  c.chest = {position: p, stage: 'descend', changed: false};
  return true;
}

export async function stepChest(body, c) {
  const bot = body.bot, s = c.chest;
  const live = () => body.current === c && body.bot === bot;
  const block = bot.blockAt(s.position);
  if (block?.name !== 'chest' || !bot.canSeeBlock(block) || body.snapshot().game.threats.length)
    return body.halt('chest_unavailable');
  if (s.stage !== 'descend' || bot.entity.position.distanceTo(s.position) > 2.5) return;
  s.stage = 'open';
  let window;
  try {
    window = await bot.openContainer(block);
    if (!live() || !diveActive(body)) return;
    if (bot.blockAt(s.position)?.name !== 'chest' || body.snapshot().game.threats.length)
      return body.halt('chest_unavailable');
    const item = window.containerItems()[0];
    if (!item || bot.inventory.emptySlotCount() < 1) return body.halt('chest_unavailable');
    const count = () => bot.inventory.items().filter(i => i.type === item.type)
      .reduce((n, i) => n + i.count, 0);
    const before = count(), amount = item.count;
    s.stage = 'withdraw'; s.changed = true;
    await window.withdraw(item.type, item.metadata, amount, item.nbt);
    if (!live()) return;
    if (count() - before !== amount) return body.halt('chest_unconfirmed');
    body.finish(c.command_id, 'succeeded');
    Object.assign(body.receipts.get(c.command_id), {item: item.name, collected: amount});
  } catch {
    if (live()) body.halt('chest_unavailable');
  } finally {
    if (window && bot.currentWindow === window) window.close();
  }
}
