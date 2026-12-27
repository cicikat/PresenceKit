// Explicit, verified household actions. No chat commands, generic block edits or arbitrary containers.
import { penEntrance } from './build.mjs';
import { babyState } from './scene.mjs';
const fields={lure:['pen','entity_id','item'],breed:['item','entity_id','partner_id'],place_station:['item'],inspect_chest:['container'],deposit:['item','count','container'],
  withdraw:['item','count','container'],give:['item','count'],cook:['item'],bake_bread:[],
  till:[],plant:['item'],harvest:[],feed:['item','entity_id']};
export const HOUSEHOLD=Object.keys(fields);
export const cooked={beef:'cooked_beef',porkchop:'cooked_porkchop',chicken:'cooked_chicken',rabbit:'cooked_rabbit',
  mutton:'cooked_mutton',cod:'cooked_cod',salmon:'cooked_salmon',potato:'baked_potato'};
const crops={wheat_seeds:'wheat',carrot:'carrots',potato:'potatoes',beetroot_seeds:'beetroots'};
const foods={cow:['wheat'],sheep:['wheat'],pig:['carrot','potato','beetroot'],
  chicken:['wheat_seeds','beetroot_seeds','melon_seeds','pumpkin_seeds']};
const cardinal=[[1,0],[-1,0],[0,1],[0,-1]];
export function validHousehold(action,p) {
  const required=fields[action];
  if (Object.keys(p).length!==required.length || !required.every(k=>Object.hasOwn(p,k))) return false;
  if ('item' in p && (typeof p.item!=='string'|| !/^[a-z0-9_]{1,64}$/.test(p.item))) return false;
  if ('count' in p && (!Number.isInteger(p.count) || p.count<1 || p.count>64)) return false;
  if ('entity_id' in p && !Number.isInteger(p.entity_id)) return false;
  if (action==='breed' && (!Number.isInteger(p.partner_id) || p.partner_id===p.entity_id)) return false;
  if ('container' in p && (!p.container || typeof p.container.dimension!=='string' ||
      !['x','y','z'].every(k=>Number.isInteger(p.container[k]) && Math.abs(p.container[k])<=30000000))) return false;
  if (action==='place_station') return ['chest','crafting_table','furnace'].includes(p.item);
  if (action==='plant') return Object.hasOwn(crops,p.item);
  if (action==='cook') return Object.hasOwn(cooked,p.item);
  return true;
}

export async function household(body,c,ops) {
  const {check,stage,approach,waitFor,find,requireJob:ok}=ops;
  const bot=body.bot, r=body.receipts.get(c.command_id), p=c.params;
  const action=c.action, inv=()=>bot.inventory.items(), item=()=>inv().find(i=>i.name===p.item);
  const count=(items,name)=>items.filter(i=>i.name===name).reduce((n,i)=>n+i.count,0);
  const empty=pos=>['air','cave_air'].includes(bot.blockAt(pos)?.name);
  const alone=pos=>cardinal.every(([x,z])=>{
    const block=bot.blockAt(pos.offset(x,0,z));
    return block && !['chest','trapped_chest'].includes(block.name);
  });
  const posOf=pos=>({x:pos.x,y:pos.y,z:pos.z,dimension:bot.game.dimension});
  const up=bot.entity.position.offset(-bot.entity.position.x,1-bot.entity.position.y,-bot.entity.position.z);
  async function equip(tool) {
    check(); ok(tool,'job_ingredients_missing');
    await bot.equip(tool,'hand'); check();
    ok(bot.heldItem?.name===tool.name,'job_equip_failed');
  }
  const touch=block=>bot.entity.position.distanceTo(block.position)<=4 && bot.canSeeBlock(block);
  const visible=entity=>entity && (!bot.canSeeEntity || bot.canSeeEntity(entity));
  stage(action);
  if(action==='give') {
    const player=body.owner();
    await approach(player.position,2.5);
    const close=()=>body.owner()===player && visible(player) && bot.entity.position.distanceTo(player.position)<=3;
    check(); ok(close() && item() && item().count>=p.count,'job_target_unavailable');
    // Forced rotation only updates the local yaw until physics sends it.
    const target=player.position.offset(0,0,0);
    await bot.lookAt(target,true); check();
    await bot.waitForTicks(2); check();
    ok(player.position.distanceTo(target)<.6,'job_owner_moved');
    ok(close(),'job_owner_moved');
    const before=count(inv(),p.item), stack=item();
    ok(stack && stack.count>=p.count,'job_ingredients_missing');
    c.job.changed=true;
    await bot.toss(stack.type,stack.metadata,p.count);
    check(); ok(count(inv(),p.item)===before-p.count,'job_unconfirmed');
    Object.assign(r,{item:p.item,dropped:p.count}); return;
  }
  if(action==='lure') {
    const animal=bot.entities[p.entity_id], pen=penEntrance(bot,p.pen);
    ok(pen && animal && foods[animal.name]?.includes(p.item) && !pen.inside(animal.position),
      'job_pen_or_animal_unavailable');
    const live=()=>bot.entities[p.entity_id]===animal && visible(animal);
    const gate=()=>bot.blockAt(pen.gate);
    const {isOpen}=pen;
    const clear=()=>![bot.entity,body.owner(),...Object.values(bot.entities)].some(e=>
      e?.position && e.position.distanceTo(pen.gate.offset(.5,0,.5))<1);
    async function toggle(open) {
      check();
      ok(pen.intact() && touch(gate()) && clear() && isOpen()===!open,'job_gate_changed');
      c.job.changed=true;
      // Opening may reach the server even if the lease ends before its acknowledgement.
      if (open) r.gate_open=true;
      await bot.activateBlock(gate());
      await waitFor(()=>pen.intact() && isOpen()===open,2200);
      r.gate_open=open;
    }
    ok(isOpen()===false && pen.entry.distanceTo(animal.position)<=8,'job_animal_too_far');
    await approach(animal.position,3);
    await equip(item());
    await approach(pen.entry,.95);
    await waitFor(()=>live() && animal.position.distanceTo(pen.entry)<4,6000);
    await toggle(true);
    try {
      await approach(pen.destination,.95);
      await waitFor(()=>live() && pen.inside(animal.position) && clear(),8000);
      check();
      await bot.unequip('hand');
      await approach(pen.entry,.95);
    } finally {
      // Never continue using the gate after a stop, disconnect or lost lease.
      check();
      if (isOpen() && touch(gate()) && clear()) await toggle(false);
    }
    ok(live() && pen.inside(animal.position) && pen.intact() && isOpen()===false,'job_pen_unconfirmed');
    Object.assign(r,{enclosed:animal.name,entity_id:animal.id,gate_open:false});
    return;
  }
  if(action==='breed') {
    const pair=[bot.entities[p.entity_id],bot.entities[p.partner_id]];
    const eligible=()=>pair.every(e=>e && bot.entities[e.id]===e && visible(e) &&
      e.name===pair[0].name && foods[e.name]?.includes(p.item) && babyState(bot,e)!==true) &&
      pair[0].position.distanceTo(pair[1].position)<=8;
    ok(eligible() && count(inv(),p.item)>=2,'job_pair_unavailable');
    const known=new Set(Object.values(bot.entities).map(e=>e.id));
    r.fed_ids=[];
    r.item=p.item;
    for(const animal of pair) {
      check(); ok(eligible(),'job_pair_changed');
      await approach(animal.position,2.5);
      await equip(item());
      ok(eligible() && animal.position.distanceTo(bot.entity.position)<=3,'job_pair_changed');
      const before=count(inv(),p.item);
      c.job.changed=true;
      await bot.activateEntity(animal);
      await waitFor(()=>count(inv(),p.item)===before-1,3000);
      r.fed_ids.push(animal.id);
    }
    stage('observe_young');
    const newborn=()=>Object.values(bot.entities).some(e=>!known.has(e.id) &&
      e.name===pair[0].name && babyState(bot,e)===true && visible(e) &&
      pair.every(parent=>parent.position.distanceTo(e.position)<=6));
    const deadline=body.now()+8000;
    await waitFor(()=>newborn() || body.now()>=deadline,8500);
    r.offspring_seen=newborn();
    r.fed=pair[0].name;
    return;
  }
  if(action==='feed') {
    const target=bot.entities[p.entity_id];
    const valid=()=>target && bot.entities[p.entity_id]===target && visible(target) &&
      foods[target.name]?.includes(p.item);
    ok(valid(),'job_target_unavailable');
    await approach(target.position,3);
    await equip(item());
    ok(valid() && bot.entity.position.distanceTo(target.position)<=3,'job_target_changed');
    const before=count(inv(),p.item);
    c.job.changed=true;
    await bot.activateEntity(target);
    await waitFor(()=>count(inv(),p.item)<before,3000);
    Object.assign(r,{fed:target.name,entity_id:target.id,item:p.item}); return;
  }
  if(action==='place_station') {
    const center=bot.entity.position.floored();
    const clear=pos=>empty(pos) && empty(pos.offset(0,1,0)) &&
      /^(?:stone|cobblestone|dirt|grass_block|coarse_dirt|deepslate|granite|diorite|andesite|bricks|[a-z_]+_(?:planks|bricks|concrete))$/.test(bot.blockAt(pos.offset(0,-1,0))?.name)
      && (p.item!=='chest' || alone(pos)) && ![bot.entity,body.owner(),...Object.values(bot.entities||{})]
        .some(e=>e?.position && e.position.distanceTo(pos.offset(.5,0,.5))<1.2);
    const pos=[2,3].flatMap(n=>cardinal.map(([x,z])=>center.offset(x*n,0,z*n))).find(clear);
    ok(pos,'job_no_clear_site');
    await equip(item());
    const ground=bot.blockAt(pos.offset(0,-1,0));
    ok(clear(pos) && touch(ground),'job_site_changed');
    c.job.changed=true;
    await bot.placeBlock(ground,up);
    await waitFor(()=>bot.blockAt(pos)?.name===p.item,2000);
    if(p.item==='chest') {
      ok(alone(pos),'job_site_changed');
      Object.assign(r,{container:posOf(pos),contents:{}});
    }
    r.item=p.item; return;
  }
  if(p.container) {
    const {x,y,z,dimension}=p.container, here=bot.entity.position;
    const pos=here.offset(x-here.x,y-here.y,z-here.z);
    const valid=()=>bot.game.dimension===dimension && bot.blockAt(pos)?.name==='chest' && alone(pos);
    ok(pos.distanceTo(here)<=24 && valid(),'job_container_unavailable');
    await approach(pos,3);
    check(); ok(valid() && touch(bot.blockAt(pos)),'job_container_changed');
    const window=await bot.openContainer(bot.blockAt(pos));
    try {
      check(); ok(valid() && touch(bot.blockAt(pos)),'job_container_changed');
      if(action!=='inspect_chest') {
        const source=action==='deposit'?inv():window.containerItems();
        const stack=source.find(i=>i.name===p.item && i.count>=p.count);
        ok(stack,'job_ingredients_missing');
        const before=count(inv(),p.item), stored=count(window.containerItems(),p.item);
        const delta=action==='deposit'?-p.count:p.count;
        c.job.changed=true;
        await window[action](stack.type,stack.metadata,p.count,stack.nbt);
        check();
        ok(valid() && count(inv(),p.item)===before+delta && count(window.containerItems(),p.item)===stored-delta,'job_unconfirmed');
        Object.assign(r,{item:p.item,count:p.count});
      }
      const contents={};
      for(const i of window.containerItems()) contents[i.name]=(contents[i.name]||0)+i.count;
      Object.assign(r,{container:posOf(pos),contents});
    } finally { window.close(); }
    return;
  }
  const matches=block=>{
    if(!block) return false;
    if(action==='harvest') return Object.values(crops).includes(block.name) &&
      Number(block.getProperties?.()?.age)===(block.name==='beetroots'?3:7);
    if (action==='plant') return block.name==='farmland';
    return ['dirt','grass_block'].includes(block.name);
  };
  const target=find(bot,b=>action==='harvest'?Object.values(crops).includes(b.name):matches(b),8,64)
    .find(b=>matches(b) && bot.canSeeBlock(b) && (action==='harvest'||empty(b.position.offset(0,1,0))));
  ok(target,'job_no_crop_site');
  const pos=target.position;
  await approach(pos,3);
  if(action==='plant') await equip(item());
  if(action==='till') await equip(inv().find(i=>i.name.endsWith('_hoe')));
  check();
  const current=bot.blockAt(pos);
  ok(matches(current) && current.name===target.name && touch(current),'job_target_changed');
  if(action==='harvest') {
    ok(bot.canDigBlock(current),'job_crop_unreachable');
    c.job.changed=true;
    await bot.dig(current);
    await waitFor(()=>empty(pos),2500);
    r.harvested=current.name;
  } else {
    ok(empty(pos.offset(0,1,0)),'job_target_changed');
    c.job.changed=true;
    await bot.activateBlock(current,up);
    const expected=action==='plant'?crops[p.item]:'farmland';
    await waitFor(()=>bot.blockAt(pos.offset(0,action==='plant'?1:0,0))?.name===expected,2500);
    r.planted=expected;
  }
}
