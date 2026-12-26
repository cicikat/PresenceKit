import { placeValue } from './cooperation.mjs';
import { mayChange, supports, support } from './autonomy.mjs';

// The live pathfinder never edits terrain. Use a separate planner for an
// authorized trail and validate each edit again at execution time.
const soft = new Set(['dirt','grass_block','coarse_dirt','rooted_dirt']);
const rock = new Set(['stone','deepslate','andesite','diorite','granite']);
const terrain = b => soft.has(b?.name) || rock.has(b?.name) || supports.includes(b?.name);
const needsPick = b => rock.has(b.name) || supports.includes(b.name) && b.name!=='dirt';
const air = b => b && ['air','cave_air'].includes(b.name);
const directions = [[0,1,0],[0,-1,0],[1,0,0],[-1,0,0],[0,0,1],[0,0,-1]];
const pick = bot => bot.inventory.items().find(i => i.name.endsWith('_pickaxe') && i.maxDurability-i.durabilityUsed >= 8);

export function followGoal(bot, goal) {
  const within = goal.isEnd.bind(goal);
  goal.isEnd = node => {
    const dx = goal.x-node.x, dy = goal.y-node.y, dz = goal.z-node.z;
    if (Math.abs(dy)>1 || (dy>0 && !goal.entity.isInWater) || !within(node)) return false;
    // A nearby player behind a wall or a floor is still unreachable.
    const steps = Math.ceil(Math.hypot(dx,dy,dz)*3);
    for (let i=1; i<steps; i++) {
      const p = node.offset(.5+dx*i/steps,1.5+dy*i/steps,.5+dz*i/steps);
      const block = bot.blockAt(p.floored(), false);
      if (!block || block.boundingBox === 'block') return false;
      if (!dy && bot.blockAt(p.offset(0,-1,0).floored(),false)?.boundingBox !== 'empty') return false;
    }
    return true;
  };
  goal.hasChanged = () => {
    const p = goal.entity.position.floored();
    if (goal.y === p.y && Math.hypot(goal.x-p.x,goal.z-p.z)<1.5) return false;
    goal.x=p.x; goal.y=p.y; goal.z=p.z;
    return true;
  };
  return goal;
}

function safeDig(bot, block, hasPick, auto) {
  if (!block || !(soft.has(block.name) || (rock.has(block.name) && hasPick)
      || (auto && (block.name.endsWith('_leaves') || (hasPick && supports.includes(block.name)))))) return false;
  const p = block.position;
  for (const dir of directions) {
    const b = bot.blockAt(p.offset(...dir), false);
    if (!b || b.getProperties?.().waterlogged || /water|lava|sand$|gravel|concrete_powder|anvil|torch|rail|redstone|chest|barrel|furnace|door|ladder|sign|carpet|bed$|fire$/.test(b.name))
      return false;
  }
  return !Object.values(bot.entities).some(e => e.position && e.name !== 'item'
    && Math.abs(e.position.x-p.x-.5)<.85 && Math.abs(e.position.z-p.z-.5)<.85
    && e.position.y>=p.y && e.position.y<p.y+2);
}

// Pathfinder counts solid floors from the support block, but liquid from
// the surface. Cap actual feet-to-feet descent in either case.
export function limitDrops(moves) {
  const landing = moves.getLandingBlock.bind(moves);
  moves.getLandingBlock = (node,dir) => {
    const block = landing(node,dir);
    return block && node.y-block.position.y<=3 ? block : null;
  };
}

export function trailPlanner(bot, pf) {
  const moves = new pf.Movements(bot);
  moves.allowParkour = false;
  moves.infiniteLiquidDropdownDistance = false;
  moves.maxDropDown = 4;
  moves.climbables.add(bot.registry.blocksByName.vine.id);
  limitDrops(moves);

  moves.liquidCost = 6;
  let hasPick, cost;
  moves.exclusionAreasBreak.push(b => safeDig(bot,b,hasPick,bridges) ? cost(b.position) : 100);
  let bridges = false;
  const neighbors = moves.getNeighbors.bind(moves);
  moves.getNeighbors = node => neighbors(node).filter(m =>
    m.toPlace.every(p=>p.jump || (bridges && p.dy===0 && !p.useOne && !m.toBreak.length &&
      Math.abs(p.dx)+Math.abs(p.dz)===1 && bridgeSite(bot,p))) && m.toBreak.every(p=>p.x!==node.x || p.z!==node.z));
  return (goal, allowBridge=false, editCost=()=>0) => {
    bridges = allowBridge;
    moves.scafoldingBlocks=(bridges?supports:['dirt']).map(name=>bot.registry.itemsByName[name]?.id).filter(Number.isInteger);
    const cache=new Map();
    cost=p=>{
      const key=p.toString();
      if (!cache.has(key)) cache.set(key,editCost(p));
      return cache.get(key);
    };
    hasPick = Boolean(pick(bot));
    return bot.pathfinder.getPathFromTo(moves, bot.entity.position, goal,
      {optimizePath:false, searchRadius:allowBridge?128:24, timeout:1800, tickTimeout:12});
  };
}

// A step across a shallow, loaded trench. No sneak-walking over void or liquids.
function bridgeSite(bot,place) {
  const feet=bot.entity.position.floored();
  const base=feet.offset(place.x-feet.x,place.y-feet.y,place.z-feet.z);
  const dest=base.offset(place.dx,0,place.dz);
  const solid=terrain;
  if (!solid(bot.blockAt(base)) || ![0,1,2].every(y=>air(bot.blockAt(dest.offset(0,y,0))))) return;
  for (let n=1;n<=3;n++) {
    const b=bot.blockAt(dest.offset(0,-n,0));
    if (solid(b)) return {base,dest};
    if (!air(b)) return;
  }
}

function authorized(body,c,p) {
  return c.autoTrail ? mayChange(body,p) : c.params.trail;
}

export function cancelTrail(body) {
  const c = body.current;
  if (!c) return;
  if (c.climbing) body.bot.setControlState('jump',false);
  c.climbing=false;
  c.waypoint = false;
  c.tracking = false;
  if (!c.route) return;
  if (c.route.stage === 'pillaring') body.bot.setControlState('jump',false);
  if (c.route.stage === 'digging' && c.changedTerrain) body.bot.stopDigging?.();
  if (c.changedTerrain) { c.uncertainTerrain=true; c.changedTerrain=false; }
  c.route = null;
}

export function retryFollow(body) {
  const c = body.current;
  if (!['accompany','follow','protect'].includes(c?.action)) return false;
  if (c.route?.pending) return true;
  c.route = {stage:'replanning', next:body.now()+500};
  body.bot.pathfinder.setGoal(null);
  return true;
}

function resume(body,c,owner) {
  cancelTrail(body);
  const bot = body.bot;
  bot.pathfinder.setGoal(bot.pkGoals.follow(owner,c.action==='follow'?3:2.5),true);
  c.progressAt = body.now();
  c.lastPosition = null;
}

function canEdit(body,c,owner,r) {
  const bot = body.bot;
  return body.current===c && c.route===r && !body.reflex && body.owner()===owner
    && body.now()<c.expires_at && body.now()<=body.binding.lease && bot.game.dimension===r.dimension
    && bot.health>10 && !bot.entity.isInWater && !bot.vehicle && owner.position.distanceTo(r.target)<2
    && !body.snapshot().game.threats.length;
}

async function edit(body,c,owner,r,move) {
  const bot = body.bot;
  const feet = bot.entity.position.floored();
  if (!bot.entity.onGround || !canEdit(body,c,owner,r)) return;
  if (move.toBreak.length) {
    const p = move.toBreak[0];
    const block = bot.blockAt(p);
    const tool = pick(bot);
    if (!authorized(body,c,p) || (feet.x===p.x && feet.z===p.z) || !safeDig(bot,block,tool,c.autoTrail)) return;
    r.stage = 'digging';
    if (needsPick(block)) await bot.equip(tool,'hand');
    if (!canEdit(body,c,owner,r) || !bot.entity.position.floored().equals(feet)
        || !authorized(body,c,p) || !bot.entity.onGround || bot.blockAt(p)?.name!==block.name || !safeDig(bot,block,tool,c.autoTrail)
        || !bot.canDigBlock(block) || !bot.canSeeBlock(block)
        || (needsPick(block) && bot.heldItem?.name!==tool.name)) return;
    c.changedTerrain = true;
    await bot.dig(block,true);
    if (!air(bot.blockAt(p))) throw new Error('dig_unconfirmed');
    c.changedTerrain = false;
  } else {
    const dirt = support(bot,c.autoTrail);
    if (!dirt) return;
    const place=move.toPlace[0];
    if (!place.jump) {
      if (!c.autoTrail) return;
      const site=bridgeSite(bot,place);
      if (!site || !mayChange(body,site.dest) || !site.base.equals(feet.offset(0,-1,0))) return;
      r.stage='bridging';
      await bot.equip(dirt,'hand');
      if (!canEdit(body,c,owner,r) || bot.heldItem?.name!==dirt.name || !bot.entity.onGround ||
          !bot.entity.position.floored().equals(feet) || !bridgeSite(bot,place) || !mayChange(body,site.dest)
          || Object.values(bot.entities).some(e=>e.position?.distanceTo(site.dest.offset(.5,.5,.5))<1)) return;
      c.changedTerrain = true;
      await bot.placeBlock(bot.blockAt(site.base),site.dest.minus(site.base));
      if (bot.blockAt(site.dest)?.name!==dirt.name) throw new Error('bridge_unconfirmed');
      c.changedTerrain=false;
      return;
    }
    if (!authorized(body,c,feet) || Math.floor(owner.position.y)<=feet.y) return;
    const base = feet.offset(0,-1,0);
    const clear = () => {
      const floor = bot.blockAt(base);
      return (terrain(floor) || floor?.name.endsWith('_leaves'))
        && [0,1,2].every(y=>air(bot.blockAt(feet.offset(0,y,0))))
        && !Object.values(bot.entities).some(e=>e!==bot.entity && e.position?.distanceTo(feet.offset(.5,.5,.5))<1);
    };
    if (!clear()) return;
    await bot.equip(dirt,'hand');
    if (!canEdit(body,c,owner,r) || !clear() || !bot.entity.onGround || !bot.entity.position.floored().equals(feet)) return;
    r.stage = 'pillaring';
    bot.setControlState('jump',true);
    for (let tick=0; tick<10 && bot.entity.position.y<feet.y+1; tick++) {
      await bot.waitForTicks(1);
      if (c.route!==r) return;
    }
    if (!canEdit(body,c,owner,r) || !authorized(body,c,feet) || !clear() || bot.heldItem?.name!==dirt.name
        || !bot.entity.position.floored().equals(feet.offset(0,1,0))) return;
    c.changedTerrain = true;
    await bot.placeBlock(bot.blockAt(base),feet.minus(base));
    if (bot.blockAt(feet)?.name!==dirt.name) throw new Error('place_unconfirmed');
    c.changedTerrain = false;
  }
}

export function stepFollow(body,c,owner) {
  const bot = body.bot, now = body.now(), pos = bot.entity.position;
  if (c.followOwner !== owner || c.dimension !== bot.game?.dimension) return body.halt('unsafe_or_owner_lost');
  const r = c.route;
  if (c.autoTrail && !r && !body.survival.care && pos.floored && bot.blockAt) {
    const climbing=owner.position.y>pos.y+.8 && ['ladder','vine'].includes(bot.blockAt(pos.floored())?.name);
    if (climbing || c.climbing) bot.setControlState('jump',climbing);
    c.climbing=climbing;
  }
  if (!r) {
    if (!pos.floored) return;
    if (c.waypoint && (!bot.pathfinder.goal || bot.pathfinder.goal.isEnd(pos.floored()))) {
      c.waypoint = false;
      if (c.tracking) return resume(body,c,owner);
      return retryFollow(body);
    }
    if (!c.lastPosition || pos.distanceTo(c.lastPosition)>.8 || bot.pathfinder.goal?.isEnd(pos.floored())) {
      c.lastPosition = pos.offset(0,0,0); c.progressAt = now;
    } else if (now-c.progressAt>4000) retryFollow(body);
    return;
  }
  if (r.pending || now<r.next) return;

  if (!r.search && c.autoTrail && pos.floored && !c.tracking) {
    const s=body.survival;
    const step=s.owner===owner && s.dimension===c.dimension && s.steps.find(({p,at})=>
      at>(c.lastStep??-1) && now-at<24000 && pos.distanceTo(p)>2 && pos.distanceTo(p)<12 &&
      p.distanceTo(owner.position)>1 && air(bot.blockAt(p)) && air(bot.blockAt(p.offset(0,1,0)))
      && bot.blockAt(p.offset(0,-1,0))?.boundingBox==='block');
    if (step) {
      c.lastStep=step.at;
      c.route=null; c.waypoint=true; c.tracking=true; c.lastPosition=null;
      bot.pathfinder.setGoal(bot.pkGoals.near(step.p,0));
      return;
    }
  }
  if ((!c.params.trail && !c.autoTrail) || c.changedTerrain || !bot.pkTrail || owner.position.distanceTo(pos)>32 || !bot.entity.onGround)
    return resume(body,c,owner);
  if (!r.search) {
    r.dimension = bot.game.dimension;
    r.target = owner.position.clone();
    r.origin = pos.floored();
    r.search = bot.pkTrail(bot.pkGoals.follow(owner,2),c.autoTrail,
      p=>c.autoTrail?placeValue(body,p):0);
  }
  if (!pos.floored().equals(r.origin)) return resume(body,c,owner);
  const result = r.search.next().value?.result;
  if (result?.status==='partial') return;
  if (result?.status!=='success' || !canEdit(body,c,owner,r)) return resume(body,c,owner);
  const index = result.path.findIndex(m=>m.toBreak.length || m.toPlace.length);
  if (index<0) return resume(body,c,owner);
  if (index>0) {
    const p = result.path[index-1];
    cancelTrail(body);
    c.waypoint = true;
    bot.pathfinder.setGoal(bot.pkGoals.near(p,0));
    c.lastPosition = null;
    return;
  }
  r.pending = true;
  void edit(body,c,owner,r,result.path[0]).catch(()=>{
    if (c.route===r) body.halt('trail_unconfirmed');
  }).finally(()=>{
    if (c.route!==r) return;
    if (body.owner()===owner && body.now()<c.expires_at && body.now()<=body.binding.lease) resume(body,c,owner);
    else cancelTrail(body);
  });
}
