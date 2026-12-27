// Evidence is local to the current owner entity and dimension. A block update
// has no author in the protocol, so correlate it with reach, held item and swing.
function context(body) {
  const s=body.survival, owner=body.owner(), dimension=body.bot.game?.dimension;
  if (!s.context || s.context.owner!==owner || s.context.dimension!==dimension)
    s.context={owner,dimension,samples:[],placed:new Map(),episode:0};
  return s.context;
}

function note(body,kind,weight,material=null) {
  const ctx=context(body), now=body.now();
  ctx.samples=ctx.samples.filter(e=>now-e.at<10000);
  ctx.samples.push({kind,weight,material,at:now});
}

export function watchWork(body,bot,live) {
  const watching=()=>live() && body.survival.enabled && !body.paused && body.status==='connected';
  function placement(ctx,p,name) {
    ctx.placed.set(p.toString(),p);
    note(body,'building',3,name);
    ctx.pending=null;
  }
  bot.on('entitySwingArm',e=>{
    if (!watching() || !e || e!==body.owner() || (bot.canSeeEntity && !bot.canSeeEntity(e))) return;
    const held=e.heldItem?.name || '';
    const ctx=context(body), pending=ctx.pending;
    // Placement and swing are separate packets and can arrive in either order.
    if (pending && pending.name===held && body.now()-pending.at<500)
      placement(ctx,pending.p,held);
    if (held.endsWith('_pickaxe')) note(body,'mining',1);
    if (held.endsWith('_axe')) note(body,'logging',1);
    if (held.endsWith('_hoe') || held.endsWith('_seeds')) note(body,'farming',1);
    if (/_sword$|^bow$|^crossbow$/.test(held)) note(body,'combat',1);
  });
  bot.on('blockUpdate',(before,after)=>{
    if (!watching() || !before || !after?.position || before.name===after.name) return;
    const ctx=context(body), owner=ctx.owner, p=after.position;
    ctx.placed.delete(p.toString());
    if (ctx.pending?.p.equals(p)) ctx.pending=null;
    if (!owner || owner.position.distanceTo(p)>6 ||
        (bot.canSeeEntity && !bot.canSeeEntity(owner))) return;
    const held=owner.heldItem?.name;
    const placed=after.name===held && /^(air|cave_air|grass|short_grass|water)$/.test(before.name);
    if (body.now()-(body.swings.get(owner.id)??-Infinity)>1500) {
      if (placed) ctx.pending={p,name:held,at:body.now()};
      return;
    }
    if (Object.values(bot.players || {}).some(player => {
      const e = player.entity;
      return e && e !== owner && e !== bot.entity && e.position.distanceTo(p) <= 6 &&
        body.now()-(body.swings.get(e.id)??-Infinity) < 1500;
    })) return;
    if (/^(wheat|carrots|potatoes|beetroots|farmland)$/.test(after.name) ||
        /^(wheat|carrots|potatoes|beetroots)$/.test(before.name)) note(body,'farming',3);
    else if (placed) placement(ctx,p,held);
    else if (after.name==='air') {
      if (before.name.endsWith('_log')) note(body,'logging',3);
      else if (held?.endsWith('_pickaxe')) note(body,'mining',3);
    }
  });
}

export function activity(body) {
  const ctx=context(body), now=body.now(), scores=new Map();
  for (const e of ctx.samples) {
    const age=now-e.at;
    if (age<10000) scores.set(e.kind,(scores.get(e.kind)||0)+e.weight*(1-age/10000));
  }
  let kind=now<body.survival.hurtUntil?'combat':null;
  if (!kind) {
    const best=[...scores].sort((a,b)=>b[1]-a[1])[0];
    kind=best && best[1]>=(ctx.kind===best[0] ? 0.45 : 1.5)?best[0]:now<body.movingUntil?'travel':'idle';
  }
  const material=kind==='building'?ctx.samples.findLast(e=>e.material)?.material:null;
  if (ctx.kind!==kind || ctx.material!==material) {
    ctx.episode++;ctx.kind=kind;ctx.material=material;
  }
  return {activity:kind,material,episode:ctx.episode,evidence:ctx.owner ? "inferred" : "unknown"};
}

// Proximity to remembered places fades continuously. Furnishings, recent
// construction and the actual block matter more than a distant waypoint.
export function placeValue(body,p) {
  const {bot,survival:s}=body;
  if (!p?.offset || !bot.blockAt) return 0;
  let value=0;
  for (const q of [...(s.sites||[]),...s.local]) {
    if (q.dimension!==bot.game?.dimension) continue;
    value=Math.max(value,9/(1+((q.x-p.x)**2+4*(q.y-p.y)**2+(q.z-p.z)**2)/49));
  }
  const built=context(body).placed;
  let fixtures=0;
  for(let x=-2;x<=2;x++) for(let z=-2;z<=2;z++) for(let y=-1;y<=2;y++){
    const q=p.offset(x,y,z), name=bot.blockAt(q,false)?.name || '';
    if (built.has(q.toString())) {
      // A lone dirt plug in the wild is weaker evidence than a finished wall.
      const temporary=/^(dirt|coarse_dirt|cobblestone|netherrack)$/.test(name);
      fixtures+=temporary?1:(x||y||z?2:12);
    }
    if (/chest|barrel|furnace|bed$|door|redstone|hopper|crafting_table/.test(name)) fixtures+=4;
    else if (/planks|brick|glass|rail|fence|sign$|stairs|slab|carpet|lantern|concrete|wool/.test(name)) fixtures+=1;
  }
  return value+Math.min(14,fixtures);
}
