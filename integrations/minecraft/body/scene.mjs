// Bounded observations from loaded chunks. No player inventories or inferred intentions.
const station = new Set(['bell','chest','furnace','crafting_table','farmland','wheat','carrots','potatoes','beetroots','water']);
const livestock = new Set(['cow','sheep','pig','chicken','rabbit','goat','horse','donkey','villager']);
export function babyState(bot, entity) {
  if (typeof entity.isBaby==='boolean') return entity.isBaby;
  const names=bot.registry?.entitiesByName?.[entity.name]?.metadataKeys;
  const index=names?.findIndex?.(key=>['baby','is_baby'].includes(key));
  const value=index>=0 ? entity.metadata?.[index] : undefined;
  return typeof value==='boolean' ? value : null;
}
export function daylight(bot) {
  const t = bot.time?.timeOfDay;
  if (bot.game?.dimension !== 'overworld' || !Number.isFinite(t)) return null;
  return t < 11000 ? 'day' : t < 13000 ? 'dusk' : t < 23000 ? 'night' : 'dawn';
}
export function observe(body) {
  const bot = body.bot, eye = bot.entity?.position, owner = body.owner();
  if (!eye) return {};
  const near = entity => entity?.position?.distanceTo && entity.position.distanceTo(eye) <= 16 &&
    (!bot.canSeeEntity || bot.canSeeEntity(entity));
  const xyz = p => ({x:Math.floor(p.x),y:Math.floor(p.y),z:Math.floor(p.z)});
  const players = [];
  for (const entity of new Set([owner, ...Object.values(bot.players || {}).map(p=>p.entity)])) {
    if (!entity || entity === bot.entity || !near(entity)) continue;
    const swing = body.swings?.get(entity.id);
    players.push({owner:entity===owner, ...xyz(entity.position), held:entity.heldItem?.name || null,
      equipment:(entity.equipment || []).filter(Boolean).map(i=>i.name),
      swinging:swing != null && body.now()-swing < 2200,
      moving:entity===owner ? body.now()<body.movingUntil : (entity.velocity?.norm?.() || 0) > 0.1});
    if (players.length>=6) break;
  }
  const animals = Object.values(bot.entities || {}).filter(e=>livestock.has(e.name) && near(e))
    .slice(0,12).map(e=>({id:e.id,name:e.name,baby:babyState(bot,e),...xyz(e.position)}));
  const key = [body.epoch,bot.game?.dimension].join(':');
  if (body.scanKey !== key || body.now() >= body.scanUntil) {
    body.scanUntil = body.now()+3000;
    body.scanKey = key;
    const points = bot.findBlocks && bot.blockAt ? bot.findBlocks({matching:b=>station.has(b.name),maxDistance:10,count:48}) : [];
    const blocks = points.map(p=>bot.blockAt(p)).filter(b=>b && station.has(b.name) &&
      (!bot.canSeeBlock || bot.canSeeBlock(b))).map(b=>({name:b.name,...xyz(b.position),
        ...(b.name==='farmland'?{vacant:['air','cave_air'].includes(bot.blockAt(b.position.offset(0,1,0))?.name)}:{}),
        age:b.getProperties?.()?.age}));
    const ground = [];
    if (bot.blockAt && eye.floored) {
      const center = eye.floored();
      for (let z=-6;z<=6;z++) {
        let line='';
        for (let x=-6;x<=6;x++) {
          const p=center.offset(x,0,z), below=bot.blockAt(p.offset(0,-1,0)), here=bot.blockAt(p);
          line+=!below || !here?'?':here.name==='water'||below.name==='water'?'~':
            here.name==='air' && below.boundingBox==='block'?'.':'#';
        }
        ground.push(line);
      }
      body.terrain = {center:xyz(center),rows:ground};
    } else body.terrain = null;
    body.blocks = blocks;
  }
  return {daylight:daylight(bot),players,animals,nearby_blocks:body.blocks,ground_map:body.terrain,
    free_slots:bot.inventory?.emptySlotCount?.() ?? null};
}
