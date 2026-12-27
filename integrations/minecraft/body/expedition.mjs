// Only ground actually traversed in this connection can teach a route.
export function presence(body) {
  const players = body.bot?.players;
  if (!players) return 'unknown';
  const player = Object.values(players).find(p => p.uuid?.replaceAll('-', '').toLowerCase() === body.binding.owner);
  if (player) return player.entity ? 'visible' : 'online';
  return body.binding.left ? 'offline' : 'unknown';
}

function safe(bot, p) {
  const below = bot.blockAt(p.offset(0,-1,0));
  return below?.boundingBox === 'block' && !/magma|cactus|campfire|powder_snow|leaves|sand$|gravel/.test(below.name)
    && [0,1].every(h => ['air','cave_air'].includes(bot.blockAt(p.offset(0,h,0))?.name));
}

export function sampleGround(body) {
  const {bot, binding:b} = body;
  const p = bot.entity.position?.floored?.();
  if (!p || !bot.blockAt || !bot.entity.onGround || bot.vehicle || !safe(bot,p)) {
    b.lastCell = null;
    return;
  }
  const cell = [p.x,p.y,p.z], dim = bot.game.dimension;
  const key = dim + ':' + cell;
  if (key === b.lastCell) return;
  b.steps.push({n:++b.seq, cell, dim, linked:!!b.lastCell});
  if (b.steps.length > 64) b.steps.shift();
  b.lastCell = key;
}

export function expedition(body) {
  const b = body.binding;
  const equipment = body.bot.inventory?.slots?.slice(5,9).filter(i => i &&
    (!i.maxDurability || i.maxDurability-i.durabilityUsed > 8)).length || 0;
  return {v:1, equipment, presence:presence(body), steps:b.steps, grounded:!!b.lastCell};
}

export function validLeg(p) {
  return typeof p.trip === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(p.trip)
    && p.dimension === 'overworld' && Array.isArray(p.path) && p.path.length >= 2 && p.path.length <= 17
    && p.path.every((cell,i) => Array.isArray(cell) && cell.length===3 && cell.every(Number.isSafeInteger)
      && (!i || (cell[1]===p.path[i-1][1] && Math.max(...cell.map((v,k)=>Math.abs(v-p.path[i-1][k])))===1)));
}

export function walkLeg(body,c) {
  const {bot} = body, {path,dimension} = c.params;
  if (!['visible','online'].includes(presence(body)) || !bot.entity || bot.game.dimension !== dimension ||
      c.owner_stop_revision !== body.localStopRevision || bot.vehicle || bot.entity.isInWater ||
      !(bot.health > 10 && bot.food > 6) || !Number.isFinite(bot.time?.timeOfDay) || bot.time.timeOfDay >= 12000)
    return body.halt('unsafe_or_owner_lost');
  const pos = bot.entity.position, start = pos.floored();
  const cells = path.map(([x,y,z]) => start.offset(x-start.x,y-start.y,z-start.z));
  if (!c.leg && start.distanceTo(cells[0]) !== 0) return body.halt('route_changed');
  if (!cells.every(p => safe(bot,p))) return body.halt('route_blocked');
  const goal = cells.at(-1);
  if (start.distanceTo(goal) === 0 && bot.entity.onGround) {
    body.halt('arrived');
    Object.assign(body.receipts.get(c.command_id),{status:'succeeded',error:null});
    return;
  }
  if (!cells.some(p => p.distanceTo(start) <= 1.5)) return body.halt('route_deviation');
  if (!c.leg) {
    c.leg = true;
    bot.pathfinder.setGoal(bot.pkGoals.near(goal,0));
  }
}
// Local rays end at the first unobserved or unsafe cell. Never infer what is behind it.
export function frontiers(bot) {
  const p = bot.entity?.position?.floored?.();
  if (!p || !bot.canSeeBlock || !bot.entity.onGround || !bot.blockAt) return [];
  const rays = [];
  for (const [dx,dz] of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]) {
    let length = 0;
    for (let n=1; n<=10; n++) {
      const q = p.offset(dx*n,0,dz*n);
      if (!safe(bot,q) || !bot.canSeeBlock(bot.blockAt(q.offset(0,-1,0)))) break;
      if (dx && dz && (!safe(bot,q.offset(-dx,0,0)) || !safe(bot,q.offset(0,0,-dz)))) break;
      length = n;
    }
    if (length) rays.push([dx,dz,length]);
  }
  return rays;
}
