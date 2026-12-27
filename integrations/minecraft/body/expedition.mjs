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
  return {v:1, detours:1, equipment, presence:presence(body), steps:b.steps, grounded:!!b.lastCell};
}

export function validLeg(p) {
  return (p.extra === undefined || (Number.isInteger(p.extra) && p.extra>=0 && p.extra<=8))
    && typeof p.trip === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(p.trip)
    && p.dimension === 'overworld' && Array.isArray(p.path) && p.path.length >= 2 && p.path.length <= 17
    && p.path.every((cell,i) => Array.isArray(cell) && cell.length===3 && cell.every(Number.isSafeInteger)
      && (!i || (cell[1]===p.path[i-1][1] && Math.max(...cell.map((v,k)=>Math.abs(v-p.path[i-1][k])))===1)));
}

const key = p => [p.x,p.y,p.z].join(',');
const length = points => points.slice(1).reduce((n,p,i)=>n+p.distanceTo(points[i]),0);

function clearEdge(bot,a,b) {
  if (!safe(bot,b)) return false;
  if (a.y!==b.y) {
    const low = a.y<b.y?a:b;
    return ['air','cave_air'].includes(bot.blockAt(low.offset(0,2,0))?.name);
  }
  return a.x===b.x || a.z===b.z ||
    (safe(bot,a.offset(b.x-a.x,0,0)) && safe(bot,a.offset(0,0,b.z-a.z)));
}

// Search only the loaded corridor around this approved segment, never dig or place.
// Both directions need clearance, including above the lower side of a step.
function bypass(bot,start,goal,corridor,budget,avoid) {
  const open=[{point:start,path:[start],cost:0,rank:0}];
  const best=new Map([[key(start),0]]);
  for(let n=0;open.length && n<384;n++) {
    open.sort((a,b)=>b.rank-a.rank);
    const {point,path,cost}=open.pop();
    if(cost>best.get(key(point))) continue;
    if(point.distanceTo(goal)===0) return path;
    for(const [x,z] of [[1,0],[-1,0],[0,1],[0,-1]]) {
      for(const dy of [0,1,-1]) {
        const q=point.offset(x,dy,z), id=key(q);
        const next=cost+point.distanceTo(q), rank=next+q.distanceTo(goal);
        if(rank>budget+1e-6 || next>=(best.get(id)??Infinity) || avoid.has(id) ||
           !corridor.some(p=>p.distanceTo(q)<=4) || !clearEdge(bot,point,q)) continue;
        best.set(id,next);
        open.push({point:q,path:[...path,q],cost:next,rank});
      }
    }
  }
}

function waypoint(points) {
  let i=1;
  const a=points[0], b=points[1];
  // Stop at turns and on each elevation change so pathfinder cannot cut corners.
  while(i+1<points.length && points[i+1].y===a.y && b.y===a.y &&
        points[i+1].x-points[i].x===b.x-a.x && points[i+1].z-points[i].z===b.z-a.z) i++;
  return points[i];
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
  const goal = cells.at(-1);
  if (!c.lane) {
    c.lane=cells;
    c.spent=0;
    c.base=length(cells);
    c.avoid=new Set();
    c.replans=0;
  }
  if (!bot.entity.onGround && c.leg) return;
  if (!safe(bot,start)) return body.halt('route_blocked');
  const index=c.lane.findIndex(p=>p.distanceTo(start)===0);
  if(index<0) return body.halt('route_deviation');
  if(index>0) {
    c.spent+=length(c.lane.slice(0,index+1));
    c.lane=c.lane.slice(index);
  }
  if (start.distanceTo(goal) === 0 && bot.entity.onGround) {
    body.halt('arrived');
    Object.assign(body.receipts.get(c.command_id),{status:'succeeded',error:null});
    return;
  }
  if(c.retry || !c.lane.every((p,i)=>!i || clearEdge(bot,c.lane[i-1],p))) {
    if(!c.params.extra || ++c.replans>3) return body.halt('route_blocked');
    if(c.retry) c.avoid.add(key(c.lane[1]));
    c.retry=false;
    const lane=bypass(bot,start,goal,cells,c.base+c.params.extra-c.spent,c.avoid);
    if(!lane) return body.halt('route_blocked');
    c.lane=lane;
    c.leg=false;
    body.receipts.get(c.command_id).detour_cost=Math.max(0,Math.ceil(c.spent+length(lane)-c.base-1e-6));
  }
  const next=waypoint(c.lane);
  if(!c.leg || c.waypointKey!==key(next)) {
    c.leg=true;
    c.waypointKey=key(next);
    bot.pathfinder.setGoal(bot.pkGoals.near(next,0));
  }
}
// A ray to the block center hits nearer ground even on a perfectly flat field.
// Aim just inside the top face and require that exact block as the first hit.
function visibleFloor(bot, q) {
  const floor = bot.blockAt(q.offset(0,-1,0));
  if (!bot.world?.raycast) return bot.canSeeBlock(floor);
  const eye = bot.entity.position.offset(0,bot.entity.eyeHeight || 1.62,0);
  const delta = q.offset(.5,-.01,.5).minus(eye);
  const hit = bot.world.raycast(eye,delta.unit(),delta.norm()+.01);
  return !!hit?.position.equals(floor.position);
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
      if (!safe(bot,q) || !visibleFloor(bot,q)) break;
      if (dx && dz && (!safe(bot,q.offset(-dx,0,0)) || !safe(bot,q.offset(0,0,-dz)))) break;
      length = n;
    }
    if (length) rays.push([dx,dz,length]);
  }
  return rays;
}
