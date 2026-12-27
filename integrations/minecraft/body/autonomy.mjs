import { activity, placeValue } from './cooperation.mjs';
// Local survival decisions belong to the current connection. No model or network
// call is required to interrupt a meal, block a shot or resume a walk.
const foods = new Map(Object.entries({
  cooked_beef:8, cooked_porkchop:8, cooked_mutton:6, cooked_chicken:6, cooked_salmon:6,
  cooked_cod:5, cooked_rabbit:5, bread:5, baked_potato:5, carrot:3, apple:4, melon_slice:2
}));
const grades = ['wooden','leather','golden','chainmail','stone','iron','diamond','netherite'];
const armor = [['helmet','head',5],['chestplate','torso',6],['leggings','legs',7],['boots','feet',8]];
const durable = i => i && i.maxDurability-i.durabilityUsed>=8;
const grade = i => grades.indexOf(i.name.split('_')[0]);
const air = b => ['air','cave_air'].includes(b?.name);
export const supports = ['dirt','cobblestone','cobbled_deepslate','netherrack','stone','andesite','granite','diorite'];
export function support(bot,automatic=true) {
  const items=bot.inventory.items();
  for (const name of automatic?supports:['dirt']) {
    const item=items.find(i=>i.name===name && i.count>0);
    if (item) return item;
  }
}
const ground = new Set([...supports,'grass_block','deepslate','coarse_dirt']);
const natural = b => ground.has(b?.name);
const near = (p,q,r) => p.distanceTo(q)<=r;
const burning = bot => Boolean(bot.entity.isInLava || (bot.entity.metadata?.[0] & 1));
export const visible = (bot,e) => !bot.canSeeEntity || bot.canSeeEntity(e);
export const urgent = bot => burning(bot) || (bot.food<=4 && !!meal(bot));
export const weaponFor = bot => bot.inventory.items().filter(i=>durable(i) && /_(sword|axe)$/.test(i.name))
  .sort((a,b)=>grade(b)-grade(a) || Number(b.name.endsWith('_sword'))-Number(a.name.endsWith('_sword')))[0];

export function allowedSites(sites) {
  return sites===undefined || sites===null || (Array.isArray(sites) && sites.every(s=>s &&
    typeof s.dimension==='string' && [s.x,s.y,s.z].every(Number.isSafeInteger)));
}
export function createSurvival(input) {
  return {enabled:input.allow_survival===true, recover:input.allow_survival===true && input.recover_drops===true, sites:input.protected_sites===undefined?[]:input.protected_sites, local:[],
    steps:[], cooldown:{}, care:null, hurtUntil:0, last:null};
}
export function protectSite(body,p) {
  const list=body.survival.local;
  list.push({dimension:body.bot.game.dimension,x:p.x,y:p.y,z:p.z});
  if (list.length>16) list.shift();
}
export function mayChange(body,p,benefit=5) {
  const cost=placeValue(body,p);
  const urgency=body.now()<body.survival.hurtUntil?5:0;
  return benefit+urgency>cost;
}
export function rememberStep(body,owner) {
  const {survival:s,bot}=body;
  if (!s.enabled || body.paused || !owner.position.floored || owner.isInWater) return;
  if (s.owner!==owner || s.dimension!==bot.game.dimension) {
    s.steps=[]; s.owner=owner; s.dimension=bot.game.dimension;
  }
  const p=owner.position.floored();
  if (s.steps.at(-1)?.p.equals(p)) return;
  if (bot.blockAt(p.offset(0,-1,0))?.boundingBox!=='block' || !air(bot.blockAt(p))) return;
  s.steps.push({p,at:body.now()});
  if (s.steps.length>60) s.steps.shift();
}

function needs(bot) {
  const inv=bot.inventory.items(), result=[];
  if (!inv.some(i=>foods.has(i.name))) result.push('food');
  if (!inv.some(i=>i.name==='torch')) result.push('light');
  if (!support(bot)) result.push('blocks');
  if (!inv.some(i=>i.name.endsWith('_pickaxe') && durable(i))) result.push('pickaxe');
  if (!weaponFor(bot)) result.push('weapon');
  if (bot.inventory.emptySlotCount?.()<=1) result.push('space');
  return result;
}
// Read-only intent and needs for future cooperative planning. Preferences may
// rank feasible choices, but never extend a grant or bypass immediate safety.
export function observeSurvival(body) {
  const {bot,survival:s,reflex:r,current:c}=body;
  if (!s.enabled) return {enabled:false};
  const loss=s.loss;
  const recoverable=loss && !body.paused && body.now()-loss.at<90000 && bot.game.dimension===loss.dimension &&
    bot.health>14 && bot.food>=10 && !bot.entity.isInWater && near(bot.entity.position,loss.pos,8)
    ? [...loss.ids].filter(id=>{
      const e=bot.entities[id];
      return e && e.isValid!==false && near(e.position,loss.pos,3) && visible(bot,e) &&
        loss.items.has(e.getDroppedItem?.()?.name) && natural(bot.blockAt(e.position.floored().offset(0,-1,0)));
    }) : [];
  const pos=bot.entity?.position?.floored?.();
  if (!s.place || s.place.dimension!==bot.game?.dimension || s.place.until<=body.now() || !s.place.pos || !pos?.equals?.(s.place.pos))
    s.place={pos,dimension:bot.game?.dimension,until:body.now()+1000,value:placeValue(body,pos)};
  const value=s.place.value;
  const owner=body.owner();
  return {enabled:true,...activity(body),base:s.base,sleeping:!!owner && owner===s.sleepingOwner,
    lost_sight:!!owner && !visible(bot,owner),place:value>=5?'home':value>=2?'settled':'wild',recoverable,paused:body.paused,mode:r?.tactic || (r?.rescue?'rescue':r?.mode) || s.care?.mode ||
      c?.route?.stage || (c?.tracking?'trail':null),
    needs:needs(bot), blocked:!!c?.route, last:s.last, objective:c?.action || null,
    hazards:{burning:burning(bot),owner_hurt:body.now()<s.hurtUntil,night:bot.time?.isDay===false}};
}

function fit(bot) {
  for (const [kind,slot,index] of armor) {
    const worn=bot.inventory.slots?.[index];
    if (worn && (!worn.name.endsWith('_'+kind) || worn.enchants?.length)) continue;
    const item=bot.inventory.items().filter(i=>i.name.endsWith('_'+kind) && durable(i)
      && !i.enchants?.some(e=>e.name.includes('curse')) && grade(i)>=0)
      .sort((a,b)=>grade(b)-grade(a))[0];
    if (item && (!worn || grade(item)>grade(worn) || (!durable(worn) && grade(item)>=grade(worn))))
      return {mode:'armor',slot,item};
  }
}

function meal(bot) {
  const deficit=20-bot.food;
  if (!(deficit>=4 || (deficit>0 && bot.health<18))) return;
  const items=bot.inventory.items().filter(i=>foods.has(i.name) && i.count>0);
  const cost=i=>Math.abs(foods.get(i.name)-deficit);
  const item=items.sort((a,b)=>cost(a)-cost(b))[0];
  if (item) return {mode:'eat',item};
}

// Only empty a bucket where the water cannot run into wiring, crops or a drop.
function basin(body,p) {
  const bot=body.bot;
  return mayChange(body,p,16) && air(bot.blockAt(p)) && natural(bot.blockAt(p.offset(0,-1,0))) &&
    [[1,0],[-1,0],[0,1],[0,-1]].every(([x,z])=>natural(bot.blockAt(p.offset(x,0,z))));
}

function planCare(body,owner) {
  const {bot,survival:s}=body, now=body.now();
  const ready=k=>!(s.cooldown[k]>now);
  const pos=bot.entity.position;
  if (burning(bot) && ready('escape')) {
    s.cooldown.escape=now+1000;
    const water=bot.findBlock?.({matching:b=>b.name==='water' && air(bot.blockAt(b.position.offset(0,1,0)))
      && natural(bot.blockAt(b.position.offset(0,-1,0))),maxDistance:7});
    if (water) return {mode:'escape',target:water.position};
    const bucket=bot.inventory.items().find(i=>i.name==='water_bucket');
    if (bucket && bot.game.dimension==='overworld' && bot.entity.onGround && basin(body,pos.floored()))
      return {mode:'extinguish',item:bucket,feet:pos.floored()};
  }
  if (!bot.entity.onGround || bot.entity.isInWater || bot.vehicle || bot.currentWindow || burning(bot)) return;
  const food=ready('eat') && meal(bot);
  if (food) return food;
  const equipment=ready('armor') && fit(bot);
  if (equipment) return equipment;
  if (bot.health<=10 && bot.food>=18 && ready('recover')) return {mode:'recover'};
  if (!owner || body.current?.params?.trip || !pos.floored || !bot.blockAt) return;
  const feet=pos.floored(), floor=feet.offset(0,-1,0);
  if (s.sleepingOwner===owner && bot.game.dimension==='overworld' && bot.time?.isDay===false && ready('sleep')) {
    s.cooldown.sleep=now+5000;
    const bed=bot.findBlock?.({maxDistance:3, matching:b=>bot.isABed(b) && !bot.parseBedMetadata(b).occupied});
    if (bed && bot.canSeeBlock(bed)) return {mode:'sleep',block:bed};
  }
  if (ready('light') && (bot.blockAt(feet)?.light??15)<5 && (bot.blockAt(feet)?.skyLight??15)<5) {
    const item=bot.inventory.items().find(i=>i.name==='torch');
    if (item && natural(bot.blockAt(floor)) && air(bot.blockAt(feet)) && mayChange(body,feet))
      return {mode:'light',item,feet};
  }
  if (s.recover && ready('pickup') && ['follow','accompany'].includes(body.current?.action)
      && !body.current.route && bot.health > 10 && near(pos,owner.position,8)
      && bot.inventory.emptySlotCount?.() > 0 && !(now < body.movingUntil)) {
    const drop = body.drops(owner).find(d => d.offered);
    if (drop) return {mode:'pickup', target:bot.entities[drop.entity_id]};
  }
  if (s.door && ready('door')) {
    const door=bot.blockAt(s.door);
    if (!door?.getProperties?.().open || !near(pos,s.door,4) || !door.name.endsWith('_door')) s.door=null;
    else if (!near(pos,s.door,1.8) && !near(owner.position,s.door,1.8)
      && !Object.values(bot.entities).some(e=>e.position && near(e.position,s.door,1.8)))
      return {mode:'door',block:door,close:true};
  }
  if (body.current?.route && ready('door') && !s.door && !body.current.route.pending) {
    const target=owner.position.minus(feet);
    for (const [x,z] of [[1,0],[-1,0],[0,1],[0,-1]]) {
      if (x*target.x+z*target.z<=0) continue;
      const block=bot.blockAt(feet.offset(x,0,z));
      if (block && /^(oak|birch|spruce|jungle|acacia|dark_oak|mangrove|cherry|bamboo)_door$/.test(block.name)
          && block.getProperties().open===false && bot.canSeeBlock(block)) return {mode:'door',block};
    }
  }
}

export function interruptCare(body) {
  const s=body.survival, care=s?.care;
  if (!care) return;
  s.care=null;
  if (care.mode==='eat' && care.using) body.bot.deactivateItem?.();
  if (['escape','pickup'].includes(care.mode)) body.bot.pathfinder.setGoal(null);
  if (care.mode==='sleep' && body.bot.isSleeping) void body.bot.wake().catch(()=>{});
  s.cooldown[care.mode]=body.now()+1500;
}

export function tend(body,c,owner) {
  const {bot,survival:s}=body, now=body.now();
  if (!s.enabled || body.paused || c?.route?.pending) return false;
  if (s.care) {
    const care=s.care;
    if (burning(bot) && !['escape','extinguish'].includes(care.mode)) care.finish(false);
    else if (care.mode==='pickup' && (bot.entities[care.target.id] !== care.target ||
        !near(owner.position,bot.entity.position,8) || now<body.movingUntil)) care.finish(false);
    else if ((care.mode==='recover' && bot.health>10) || (care.mode==='escape' && !burning(bot))
        || (care.mode==='sleep' && care.asleep && !bot.isSleeping)) care.finish(true);
    else if (now>=care.until || bot.entity.isInWater || (care.mode==='sleep' && s.sleepingOwner!==owner)) care.finish(false);
    return !!s.care;
  }
  const action=planCare(body,owner);
  if (!action) return false;
  if (c) {
    c.route=null; c.waypoint=false; c.tracking=false;
    if (c.climbing) bot.setControlState('jump',false);
    c.climbing=false;
  }
  bot.pathfinder.setGoal(null);
  const {mode,item,feet}=action, dimension=bot.game.dimension;
  const care=s.care={mode,until:now+(mode==='recover'?6000:4500)};
  const live=()=>s.care===care && body.bot===bot && body.current===c && (c?.params?.trip ? body.binding.trip===c.params.trip : body.owner()===owner)
    && body.status==='connected' && !body.paused && !body.reflex && bot.health>0
    && body.now()<=body.binding.lease && (!c || body.now()<c.expires_at) && bot.game.dimension===dimension;
  care.finish=ok=>{
    if (s.care!==care) return;
    const resume=live();
    interruptCare(body);
    s.cooldown[mode]=body.now()+(ok?1200:5000);
    s.last={mode,status:ok?'done':'interrupted'};
    if (resume && c) {
      if (c.action==='protect') c.followingOwner=false;
      else body.begin(c);
    }
  };
  if (mode==='escape') bot.pathfinder.setGoal(bot.pkGoals.near(action.target,0));
  else if (mode==='pickup') {
    care.target=action.target;
    bot.pathfinder.setGoal(bot.pkGoals.near(action.target.position,0));
  }
  else if (mode==='sleep') {
    care.until=now+15000;
    void bot.sleep(action.block).then(()=>{
      if (live()) care.asleep=true;
      else if (bot.isSleeping) void bot.wake().catch(()=>{});
    },()=>care.finish(false));
  } else if (mode!=='recover') {
    const execute=async()=>{
      if (!live()) return false;
      if (mode==='door') {
        const block=bot.blockAt(action.block.position);
        if (block?.name!==action.block.name || block.getProperties().open!==!!action.close) return false;
        await bot.activateBlock(block);
        await bot.waitForTicks(3);
        if (!live() || bot.blockAt(block.position)?.getProperties?.().open!==!action.close) return false;
        s.door=action.close?null:block.position;
        return true;
      }
      await bot.equip(item,action.slot || 'hand');
      if (!live()) return false;
      if (mode==='armor') {
        const index=armor.find(([,slot])=>slot===action.slot)[2];
        return bot.inventory.slots?.[index]?.name===item.name;
      }
      if (bot.heldItem?.name!==item.name) return false;
      if (mode==='extinguish') {
        if (!burning(bot) || !feet.equals(bot.entity.position.floored()) || !basin(body,feet)) return false;
        await bot.lookAt(feet.offset(.5,0,.5),true);
        if (!live() || !basin(body,feet) || bot.heldItem?.name!=='water_bucket') return false;

        bot.activateItem();
        await bot.waitForTicks(4);
        return bot.blockAt(feet)?.name==='water';
      }
      if (mode==='eat') {
        care.using=true;
        const before=bot.food;
        await bot.consume();
        return bot.food>before;
      } else if (mode==='light') {
        if (!mayChange(body,feet) || !air(bot.blockAt(feet)) || !near(bot.entity.position,feet,1.6)) return false;
        const floor=bot.blockAt(feet.offset(0,-1,0));
        if (!natural(floor)) return false;

        await bot.placeBlock(floor,feet.minus(floor.position));
        return bot.blockAt(feet)?.name==='torch';
      }
      return true;
    };
    void execute().then(care.finish,()=>care.finish(false));
  }
  return true;
}

export function releaseGuard(body) {
  if (body.reflex?.raised || body.bot?.pvp?.target && body.bot.usingHeldItem) body.bot?.deactivateItem?.();
}

// Retreat takes precedence over building. When pinned, put a screen between
// the danger and the bot, leaving the other sides available for an exit.
function cover(body,owner,enemy) {
  const bot=body.bot, p=bot.entity.position.floored();
  const dx=enemy.position.x-p.x-.5, dz=enemy.position.z-p.z-.5;
  const side=Math.abs(dx)>Math.abs(dz)?p.offset(Math.sign(dx),0,0):p.offset(0,0,Math.sign(dz));
  if (side.equals(p) || !bot.entity.onGround || bot.vehicle || bot.entity.isInWater) return;
  for (const y of [0,1]) {
    const dest=side.offset(0,y,0), base=bot.blockAt(dest.offset(0,-1,0));
    if (!air(bot.blockAt(dest)) || !natural(base) || !mayChange(body,dest,bot.health<=10?18:10)) continue;
    const center=dest.offset(.5,.5,.5);
    if (near(owner.position,center,1.6) || Object.values(bot.entities).some(e=>e.position &&
      Math.abs(e.position.x-center.x)<.9 && Math.abs(e.position.z-center.z)<.9 && Math.abs(e.position.y-center.y)<2)) continue;
    return {dest,base};
  }
}

export function defend(body,state,threats,owner,ranged) {
  const {bot,survival:s,current:c}=body;
  const dimension=bot.game?.dimension;
  const primary=threats.find(t=>t.entity.name==='creeper' && t.distance<4) || threats[0];
  const {entity:enemy,distance}=primary;
  if (state.pending || state.nextGuard>body.now()) return;
  const live=()=>body.reflex===state && bot.game?.dimension===dimension && body.bot===bot && body.current===c && body.owner()===owner &&
    !body.paused && bot.health>0 && body.now()<=body.binding.lease && (!c || body.now()<c.expires_at) &&
    Object.values(bot.entities).includes(enemy) && visible(bot,enemy);
  const off=bot.inventory.slots?.[45];
  const shield=off?.name==='shield' && durable(off)?off:!off && bot.inventory.items().find(i=>i.name==='shield' && durable(i));
  const dirt=support(bot);
  const screen=!state.destination && !state.raised && dirt && bot.entity.position.floored && cover(body,owner,enemy);
  const block=shield && enemy.name!=='enderman' && (ranged || distance<=4 || !state.destination);
  if (!screen && !block) {
    releaseGuard(body);state.raised=false;state.tactic=null;
    return;
  }
  state.pending=true;
  state.nextGuard=body.now()+500;
  const act=async()=>{
    if (block && (!screen || distance<=3)) {
      if (shield!==off) await bot.equip(shield,'off-hand');
      if (!live() || bot.inventory.slots?.[45]?.name!=='shield') return;
      await bot.lookAt(enemy.position.offset(0,1,0),true);
      if (!live()) return;
      if (!state.raised) bot.activateItem(true);
      state.raised=true;state.tactic='shield';
    } else if (screen) {
      state.tactic='shelter';
      await bot.equip(dirt,'hand');
      if (!live() || bot.heldItem?.name!==dirt.name || state.destination) return;
      const current=cover(body,owner,enemy);
      if (!current || !current.dest.equals(screen.dest)) return;

      await bot.placeBlock(current.base,current.dest.minus(current.base.position));
      if (live() && bot.blockAt(current.dest)?.name===dirt.name) s.last={mode:'shelter',status:'done'};
    }
  };
  void act().catch(()=>{state.nextGuard=body.now()+3000;state.tactic=null;}).finally(()=>{state.pending=false;});
}
