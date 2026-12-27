// Run with the locked body dependencies installed. Real A* over synthetic loaded chunks.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import registryFor from 'prismarine-registry';
import blockFor from 'prismarine-block';
import { Vec3 } from 'vec3';
import WorldSync from 'prismarine-world/src/worldsync.js';
import { frontiers } from '../expedition.mjs';
import pf from 'mineflayer-pathfinder';
import { Body } from '../controller.mjs';
import { followGoal, limitDrops, trailPlanner } from '../follow.mjs';

const registry = registryFor('1.21.1');
const Block = blockFor(registry);
async function terrain(target, material, trail=true, grants={}) {
  let now=0;
  const uuid='a'.repeat(32);
  const changes=new Map(), owner={position:target};
  const dirt={type:registry.itemsByName.dirt.id,name:'dirt',count:8};
  const bot=Object.assign(new EventEmitter(),{
    registry, game:{dimension:'overworld',minY:-64}, health:20, entities:{},
    entity:{position:new Vec3(.5,64,.5), onGround:true, effects:{}},
    players:{owner:{uuid,entity:owner}}, inventory:{items:()=>[dirt]},
    clearControlStates(){}, setControlState(k,v){this[k]=v;},
    pkGoals:{follow:(e,r)=>followGoal(bot,new pf.goals.GoalFollow(e,r)),near:(p,r)=>new pf.goals.GoalNear(p.x,p.y,p.z,r)},
    blockAt(p){
      const pos=p.floored();
      const name=changes.get(pos.toString()) ?? material(pos);
      const block=Block.fromStateId(registry.blocksByName[name].defaultState,0);
      block.position=pos;
      return block;
    },
    canDigBlock:()=>true, canSeeBlock:()=>true,
    async dig(b){ changes.set(b.position.toString(),'air'); },
    async equip(item){this.heldItem=item;},
    async waitForTicks(){if (this.jump) this.entity.position.y+=1.1;},
    async placeBlock(ref,face){changes.set(ref.position.plus(face).toString(),this.heldItem.name);}
  });
  const physics = new Set(bot.listeners('physicsTick'));
  pf.pathfinder(bot);
  // The synthetic world provides no physical transport. Preserve the body tick listeners.
  for (const fn of bot.listeners('physicsTick')) if (!physics.has(fn)) bot.off('physicsTick',fn);
  limitDrops(bot.pathfinder.movements);
  bot.pathfinder.movements.canDig=false;
  bot.pathfinder.movements.scafoldingBlocks=[];
  bot.pathfinder.movements.allowParkour=false;
  bot.pkTrail=trailPlanner(bot,pf);
  const body=new Body(async()=>bot,{now:()=>now});
  await body.connect({session_id:'walk',...grants,host:'localhost',port:25565,version:'1.21.1',username:'Fixture',auth:'offline',owner_uuid:uuid});
  bot.emit('spawn');
  body.submit({session_id:'walk',connection_epoch:body.epoch,command_id:'go',action:'follow',params:{trail},expires_at:120000});
  const advance=async()=>{
    bot.emit('pk_path_failed');
    const before=changes.size;
    for(let n=0;n<10 && changes.size===before;n++){
      now+=500;body.tick();await new Promise(resolve=>setImmediate(resolve));
    }
  };
  return {body,bot,changes,advance,owner,async tick(ms=250){
    now+=ms; body.tick(); await new Promise(resolve=>setImmediate(resolve));
  }};
}

test('hurt during a job triggers immediate retreat from a distant shooter without combat grants',async()=>{
  const f=await terrain(new Vec3(4.5,64,.5),p=>p.y<64?'stone':'air',false);
  f.body.submit({session_id:'walk',connection_epoch:f.body.epoch,command_id:'work',
    action:'explore',params:{},expires_at:120000});
  f.bot.entities[9]={id:9,name:'skeleton',position:new Vec3(9.5,64,.5)};
  f.bot.emit('entityHurt',f.bot.entity);
  assert.equal(f.body.receipts.get('work').error,'job_unsafe');
  assert.equal(f.body.snapshot().game.self_preservation,'retreat');
  assert.ok(f.bot.pathfinder.goal.x<0);
});

test('nearby new item interrupts follow, confirms actual collection and resumes', async()=>{
  const f=await terrain(new Vec3(4.5,64,.5), p=>p.y<64?'stone':'air',false,
    {allow_survival:true,recover_drops:true});
  f.bot.inventory.emptySlotCount=()=>5;
  const item={id:11,name:'item',position:new Vec3(3.5,64,.5),getDroppedItem:()=>({name:'bread',count:2})};
  f.bot.entities[11]=item;
  await f.tick(600);
  assert.equal(f.body.snapshot().game.dropped_items[0].offered,false);
  f.bot.emit('itemDrop',item);
  await f.tick(600);
  assert.equal(f.body.snapshot().game.self_preservation,'pickup');
  f.bot.emit('playerCollect',f.bot.entity,item);
  delete f.bot.entities[11];
  assert.equal(f.body.snapshot().game.recent_pickups[0].name,'bread');
  assert.equal(f.body.snapshot().game.self_preservation,null);
  assert.equal(f.body.current.action,'follow');
  assert.ok(f.bot.pathfinder.goal);
});

test('long autonomous tunnel keeps advancing past both former edit quotas',async()=>{
  const f=await terrain(new Vec3(2.5,64,.5),p=>p.z!==0 || p.y<64 || p.y>65 ? 'bedrock' :
    p.x>0 && p.x<12 && p.x%2===1 ? 'dirt':'air',false,autonomous);
  for(let x=0;x<6;x++){
    f.bot.entity.position.x=x*2+.5;
    f.owner.position.x=x*2+2.5;
    await f.advance(); await f.advance();
  }
  assert.equal(f.changes.size,12);
});

test('observed owner work changes with successive swings and placements',async()=>{
  const {body,bot,owner,tick}=await scene();
  Object.assign(owner,{type:'player',id:6,heldItem:{name:'iron_pickaxe'}});
  for(let n=0;n<2;n++){bot.emit('entitySwingArm',owner);await tick(500);}
  assert.equal(body.snapshot().game.survival.activity,'mining');
  owner.heldItem={name:'oak_planks'};
  for(let x=3;x<=4;x++){
    bot.emit('entitySwingArm',owner);
    bot.emit('blockUpdate',{name:'air'},{name:'oak_planks',position:new Vec3(x,64,1)});
    await tick(500);
  }
  assert.equal(body.snapshot().game.survival.activity,'building');
  await tick(12000);
  assert.equal(body.snapshot().game.survival.activity,'idle');
});

test('the same home that discourages ordinary digging still permits emergency cover',async()=>{
  const f=await terrain(new Vec3(5,64,.5),p=>p.y<64?'stone':p.z!==0 || p.x<0?'bedrock':'air',
    false,{...autonomous,protected_sites:[{dimension:'overworld',x:0,y:64,z:0}]});
  f.bot.health=4;
  f.bot.entities[1]={name:'zombie',position:new Vec3(3.5,64,.5)};
  await f.tick();await f.tick(750);
  assert.equal(f.changes.size,2);
});

const tunnel = obstacle => p => p.z!==0 || p.y<64 || p.y>65 ? 'bedrock' : p.x===1 ? obstacle : 'air';
test('wall blocks arrival and only explicit trail may open a dirt passage',async()=>{
  for (const [trail,block] of [[false,'dirt'],[true,'chest'],[true,'dirt']]) {
    const {bot,changes,advance}=await terrain(new Vec3(2.5,64,.5),tunnel(block),trail);
    assert.equal(bot.pathfinder.goal.isEnd(bot.entity.position.floored()),false);
    await advance();
    if (trail && block==='dirt') {
      assert.equal(changes.size,1);
      assert.equal(bot.pathfinder.goal.isEnd(bot.entity.position.floored()),false);
      await advance();
      assert.equal(changes.size,2);
      assert.equal(bot.pathfinder.goal.isEnd(bot.entity.position.floored()),true);
    } else assert.equal(changes.size,0);
  }
});

test('ordinary following descends three blocks to a cave but avoids a damaging drop',async()=>{
  for(const depth of [3,4,5]){
    const {bot}=await terrain(new Vec3(3.5,64-depth,.5),p=>{
      if (depth===4 && p.x>=1 && p.y===60) return 'water';
      return p.y<(p.x<1?64:64-depth)?'stone':'air';
    },false);
    const search=bot.pathfinder.getPathFromTo(bot.pathfinder.movements,bot.entity.position,bot.pathfinder.goal,
      {searchRadius:5,timeout:300,optimizePath:false});
    let result;
    do { result=search.next().value.result; } while(result.status==='partial');
    assert.equal(result.status==='success',depth===3);
  }
});

test('tree canopy above follow radius needs a jump and dirt support, not a bridge',async()=>{
  const {bot,changes,advance}=await terrain(new Vec3(1.5,68,.5),p=>p.y<64?'grass_block':
    p.y===67 && p.x===1 && p.z===0?'oak_leaves':'air');
  await advance();
  assert.equal(changes.get(new Vec3(0,64,0).toString()),'dirt');
  assert.equal(bot.jump,false);
});

test('hazard behind a dirt wall blocks excavation, and stop cancels an equipped pillar',async()=>{
  const wall=tunnel('dirt');
  const dry=await terrain(new Vec3(2.5,64,.5),p=>p.x===1 && p.z===1?'lava':wall(p));
  await dry.advance();
  assert.equal(dry.changes.size,0);
  const climb=await terrain(new Vec3(1.5,68,.5),p=>p.y<64?'grass_block':
    p.y===67 && p.x===1 && p.z===0?'oak_leaves':'air');
  let equipped=false;
  climb.bot.equip=async item=>{
    equipped=true;
    climb.bot.heldItem=item;
    climb.bot.emit('chat','owner','停下');
  };
  await climb.advance();
  assert.ok(equipped);
  assert.equal(climb.body.current,null);
  assert.equal(climb.changes.size,0);
});

test('rock requires a usable pick and is rechecked after tool selection',async()=>{
  for (const mode of ['empty','pick','changed']) {
    const {bot,advance,changes}=await terrain(new Vec3(2.5,64,.5),tunnel('stone'));
    const tool={type:registry.itemsByName.iron_pickaxe.id,name:'iron_pickaxe',count:1,maxDurability:250,durabilityUsed:1};
    if (mode!=='empty') bot.inventory.items=()=>[tool];
    if (mode==='changed') bot.equip=async item=>{
      bot.heldItem=item;
      changes.set(new Vec3(1,65,0).toString(),'chest');
    };
    await advance();
    assert.equal([...changes.values()].includes('air'),mode==='pick');
  }
});

const surface = p => p.y<64?'grass_block':'air';
const autonomous = {allow_survival:true};
const scene = (grants=autonomous) => terrain(new Vec3(3.5,64,.5),surface,false,grants);

test('ordinary follow can dig after one survival grant, except near saved homes',async()=>{
  for (const home of [true,false]) {
    const protected_sites=home?[{dimension:'overworld',x:0,y:64,z:1}]:[];
    const f=await terrain(new Vec3(2.5,64,.5),tunnel('dirt'),false,{...autonomous,protected_sites});
    await f.advance();
    assert.equal(f.changes.size,home?0:1);
  }
});

test('a short shallow gap accepts a supported bridge but no pillar into a ravine',async()=>{
  for(const depth of [2,15]){
    const f=await terrain(new Vec3(6.5,64,.5),p=>p.z!==0?'bedrock':
      p.y<(p.x===1?64-depth:64)?'grass_block':'air',false,autonomous);
    await f.advance();
    assert.equal(f.changes.get(new Vec3(1,63,0).toString()),depth===2?'dirt':undefined);
  }
});

test('hungry companion eats safe food, wears armour, then resumes following without a model',async()=>{
  const {bot,body,tick}=await scene();
  const items=[{name:'rotten_flesh'},{name:'bread',count:2},{name:'iron_chestplate',maxDurability:240,durabilityUsed:0}];
  bot.inventory.items=()=>items;
  bot.inventory.slots=[];
  bot.food=10;bot.health=11;
  bot.equip=async(item,slot)=>{if(slot==='hand') bot.heldItem=item;else bot.inventory.slots[6]=item;};
  let ate;
  bot.consume=async()=>{ ate=bot.heldItem.name;bot.food=15; };
  await tick(); assert.equal(ate,'bread');
  bot.food=20;
  await tick(2100); await tick();
  assert.equal(bot.inventory.slots[6]?.name,'iron_chestplate');
  assert.equal(bot.pathfinder.goal?.entity,bot.players.owner.entity);
  assert.equal(body.snapshot().game.survival.enabled,true);
});

test('a stop while equipping food prevents consumption and stale movement',async()=>{
  const {bot,body,tick}=await scene();
  bot.food=6;
  bot.inventory.items=()=>[{name:'bread',count:2}];
  let release, ate=false;
  bot.equip=()=>new Promise(resolve=>{release=resolve;});
  bot.consume=()=>{ate=true;};
  await tick();
  assert.equal(body.snapshot().game.self_preservation,'eat');
  bot.emit('chat','owner','停下');release();
  await tick();
  assert.equal(ate,false);assert.equal(bot.pathfinder.goal,null);
});

test('player footprints route a blocked companion around a corner before editing',async()=>{
  const f=await scene();
  f.bot.setControlState=()=>{};
  f.owner.position=new Vec3(.5,64,4.5);
  // Sample the owner along the side passage, then beyond its exit.
  f.bot.emit('physicsTick');
  f.owner.position=new Vec3(7.5,64,4.5);
  f.bot.emit('pk_path_failed');await f.tick(550);
  assert.equal(f.bot.pathfinder.goal.z,4);
  assert.equal(f.bot.pathfinder.goal.x,0);
  assert.equal(f.changes.size,0);
});

test('a shooter interrupts a meal, raises a shield and releases it after retreat',async()=>{
  const {bot,body,tick}=await scene();
  bot.food=8;
  bot.inventory.slots=[];
  const shield={name:'shield',maxDurability:336,durabilityUsed:0};
  bot.inventory.items=()=>[{name:'bread',count:1},shield];
  const actions=[];
  bot.equip=async(item,slot)=>{if(slot==='off-hand') bot.inventory.slots[45]=item;else bot.heldItem=item;};
  let finishMeal;
  bot.consume=()=>new Promise(resolve=>{finishMeal=resolve;});
  bot.lookAt=async()=>{};
  bot.activateItem=off=>actions.push(off?'shield':'eat');
  bot.deactivateItem=()=>actions.push('release');
  await tick();assert.equal(body.snapshot().game.self_preservation,'eat');
  bot.entities[5]={name:'skeleton',position:new Vec3(8,64,0)};
  await tick();finishMeal();
  assert.deepEqual(actions,['release','shield']);
  assert.equal(body.snapshot().game.survival.mode,'shield');
  bot.entities={};bot.food=20;await tick(2000);
  assert.deepEqual(actions,['release','shield','release']);
  assert.equal(bot.pathfinder.goal.entity,bot.players.owner.entity);
});

test('cornered at low health, builds a screen, not a trap at the owner’s feet',async()=>{
  for(const occupied of [false,true]){
    const {bot,changes,tick,body}=await terrain(new Vec3(occupied?1.5:5,64,.5),
      p=>p.y<64?'stone':p.z!==0 || p.x<0?'bedrock':'air',false,autonomous);
    bot.health=4;
    bot.entities[1]={name:'zombie',position:new Vec3(3.5,64,.5)};
    await tick();await tick(750);
    assert.equal(changes.size,occupied?0:2);
    if(!occupied) assert.equal(body.snapshot().game.survival.last.mode,'shelter');
  }
});

test('a hurt owner extends defensive range only with permission and a safe single target',async()=>{
  for(const enabled of [true,false]){
    const {bot,tick,owner,body}=await scene({...autonomous,allow_defend:enabled});
    owner.position=new Vec3(8,64,0);
    bot.pvp={stop(){this.target=null;},attack(e){this.target=e;}};
    bot.inventory.items=()=>[{name:'iron_sword',maxDurability:250,durabilityUsed:0}];
    bot.entities[2]={name:'zombie',position:new Vec3(7.5,64,0)};
    await tick();assert.ok(!bot.pvp.target);
    bot.emit('entityHurt',owner);await tick();await tick();
    assert.equal(!!bot.pvp.target,enabled);
    if(enabled) assert.equal(body.snapshot().game.survival.mode,'rescue');
    bot.entities[3]={name:'creeper',position:new Vec3(2,64,0)};
    await tick();assert.ok(!bot.pvp.target);
  }
});

test('night sleep requires a sleeping owner and a free bed in the overworld',async()=>{
  for(const dimension of ['overworld','the_nether']){
    const f=await scene();
    const {bot,owner,tick}=f;
    bot.game.dimension=dimension;
    bot.time={isDay:false};
    bot.findBlock=()=>({name:'red_bed'});
    let sleeps=0;
    bot.sleep=async()=>{sleeps++;bot.isSleeping=true;};
    bot.wake=async()=>{bot.isSleeping=false;};
    await tick();assert.equal(sleeps,0);
    bot.emit('entitySleep',owner);await tick();
    assert.equal(sleeps,dimension==='overworld'?1:0);
    bot.emit('entityWake',owner);await tick();
    assert.ok(!bot.isSleeping);
  }
});

test('dark cave lighting consumes a torch outside the protected home only',async()=>{
  for(const home of [true,false]){
    const f=await scene({...autonomous,protected_sites:home?[{dimension:'overworld',x:1,y:64,z:2}]:[]});
    const blockAt=f.bot.blockAt;
    f.bot.blockAt=p=>Object.assign(blockAt(p),{light:0,skyLight:0});
    f.bot.inventory.items=()=>[{name:'torch',count:5}];
    await f.tick();
    assert.equal(f.changes.get(new Vec3(0,64,0).toString()),home?undefined:'torch');
  }
});

test('local death recovery only proposes recent matching drops with pickup permission',async()=>{
  for(const grant of [true,false]){
    const {bot,body}=await scene({...autonomous,recover_drops:grant});
    bot.food=20;bot.respawn=()=>{};
    bot.emit('death');
    for(const [id,name] of [[55,'dirt'],[56,'diamond']]){
      bot.entities[id]={id,name:'item',position:bot.entity.position.clone(),getDroppedItem:()=>({name,count:1})};
      bot.emit('itemDrop',bot.entities[id]);
    }
    bot.emit('spawn');
    assert.deepEqual(body.snapshot().game.survival.recoverable,grant?[55]:[]);
    assert.equal(body.current,null);
    bot.emit('chat','owner','停下');
    assert.deepEqual(body.snapshot().game.survival.recoverable,[]);
  }
});

test('a burning companion seeks shallow water, then resumes when extinguished',async()=>{
  const {bot,tick,body}=await scene();
  bot.entity.metadata=[1];
  bot.findBlock=()=>({position:new Vec3(3,64,1)});
  await tick();
  assert.equal(body.snapshot().game.survival.mode,'escape');
  assert.equal(bot.pathfinder.goal.z,1);
  bot.entity.metadata=[0];await tick();
  assert.equal(bot.pathfinder.goal.entity,bot.players.owner.entity);
});

test('wooden door opens on a blocked route and closes after both players pass',async()=>{
  const {bot,tick,body,owner}=await scene();
  const blockAt=bot.blockAt;
  let open=false;
  bot.blockAt=p=>p.x===1 && p.z===0 && p.y===64?
    {name:'oak_door',position:p,getProperties:()=>({open})}:blockAt(p);
  bot.activateBlock=async()=>{open=!open;};
  bot.emit('pk_path_failed');await tick();
  assert.equal(open,true);
  bot.entity.position=new Vec3(3.5,64,.5);owner.position=new Vec3(4.5,64,.5);
  await tick(1800);
  assert.equal(open,false);
  assert.equal(body.snapshot().game.survival.last.status,'done');
});

test('an expired connection cannot resume a pending meal or follow',async()=>{
  const {bot,body,tick}=await scene();
  bot.food=5;
  bot.inventory.items=()=>[{name:'bread',count:1}];
  let resume;
  bot.equip=()=>new Promise(resolve=>{resume=resolve;});
  let eaten=false;
  bot.consume=async()=>{eaten=true;};
  await tick();
  await tick(16000);
  resume(); await tick();
  assert.equal(eaten,false);
  assert.equal(body.status,'disconnected');
  assert.equal(bot.pathfinder.goal,null);
});

test('a retreat goal survives stopping the previous melee pursuit',async()=>{
  const {bot,tick,body}=await scene({...autonomous,allow_defend:true});
  const goals=[];
  bot.pvp={forceStop(){this.target=null;},stop(){goals.push(()=>bot.pathfinder.setGoal(null));},attack(e){this.target=e;}};
  bot.inventory.items=()=>[{name:'iron_sword',maxDurability:250,durabilityUsed:0}];
  bot.entities[2]={name:'zombie',position:new Vec3(2,64,0)};
  await tick();await tick();
  assert.equal(bot.pvp.target,bot.entities[2]);
  bot.health=5;
  await tick();
  for (const delayedStop of goals) delayedStop();
  assert.equal(body.snapshot().game.survival.mode,'retreat');
  assert.ok(bot.pathfinder.goal.x<0);
  assert.equal(bot.pvp.target,null);
});

test('automatic company finishes on arrival, leaving the body available for work',async()=>{
  const {body,bot,tick,owner}=await scene();
  const key={session_id:'walk',connection_epoch:body.epoch,expires_at:120000,params:{}};
  body.submit({...key,command_id:'meet',action:'accompany',automatic:true});
  owner.position=new Vec3(1.5,64,.5);
  bot.pathfinder.goal.hasChanged();
  await tick();
  assert.equal(body.snapshot().current,null);
  assert.equal(body.snapshot().game.survival.paused,false);
  assert.equal(body.snapshot().receipts.at(-1).status,'succeeded');
});

test('without dirt a companion can pillar with spare cobblestone',async()=>{
  const f=await terrain(new Vec3(1.5,68,.5),p=>p.y<64?'grass_block':
    p.x===1 && p.y<68?'bedrock':'air',false,autonomous);
  f.bot.inventory.items=()=>[{name:'cobblestone',type:registry.itemsByName.cobblestone.id,count:5}];
  await f.advance();
  assert.equal(f.changes.get(new Vec3(0,64,0).toString()),'cobblestone');
});

test('sleep near a workstation identifies a likely base while a field camp does not',async()=>{
  for (const furnished of [true,false]) {
    const {bot,body,owner,changes}=await scene();
    const station=new Vec3(4,64,1);
    if (furnished) changes.set(station.toString(),'crafting_table');
    bot.findBlocks=({matching})=>furnished && matching(bot.blockAt(station))?[station]:[];
    bot.emit('entitySleep',owner);
    assert.equal(body.snapshot().game.survival.base?.x,furnished?3:undefined);
  }
});

test('heartbeat maintains a long automatic journey without replacing the command',async()=>{
  const {body,owner,tick}=await scene();
  const binding={session_id:'walk',connection_epoch:body.epoch};
  owner.position.x=15;
  body.submit({...binding,command_id:'journey',action:'accompany',automatic:true,expires_at:120000,params:{}});
  for (let i=0;i<14;i++) {
    await tick(10000);
    assert.equal(body.heartbeat(binding).current.command_id,'journey');
  }
});

test('a placement arriving before the swing is attributed only after owner confirmation',async()=>{
  const {body,bot,owner}=await scene();
  Object.assign(owner,{type:'player',id:9,heldItem:{name:'oak_planks'}});
  bot.emit('blockUpdate',{name:'air'},{name:'oak_planks',position:new Vec3(4,64,1)});
  assert.equal(body.snapshot().game.survival.activity,'idle');
  bot.emit('entitySwingArm',owner);
  assert.equal(body.snapshot().game.survival.material,'oak_planks');
});

test('surface survey sees the exposed top of distant ground but stops at walls',async()=>{
  const {bot,changes}=await terrain(new Vec3(2,64,0),p=>p.y<64?'stone':'air',false);
  bot.world={getBlock:p=>bot.blockAt(p),raycast:WorldSync.prototype.raycast};
  const eye=bot.entity.position.offset(0,1.62,0);
  bot.canSeeBlock=b=>bot.world.raycast(eye,b.position.offset(.5,.5,.5).minus(eye).normalize(),16)?.position.equals(b.position);
  const east=()=>frontiers(bot).find(([x,z])=>x===1 && z===0)?.[2];
  assert.equal(east(),10);
  changes.set(new Vec3(6,64,0).toString(),'stone');
  assert.equal(east(),5);
});
