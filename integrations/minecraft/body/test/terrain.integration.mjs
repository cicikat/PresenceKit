// Run with the locked body dependencies installed. Real A* over synthetic loaded chunks.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import registryFor from 'prismarine-registry';
import blockFor from 'prismarine-block';
import { Vec3 } from 'vec3';
import pf from 'mineflayer-pathfinder';
import { Body } from '../controller.mjs';
import { followGoal, limitDrops, trailPlanner } from '../follow.mjs';

const registry = registryFor('1.21.1');
const Block = blockFor(registry);
async function terrain(target, material, trail=true) {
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
  pf.pathfinder(bot);
  limitDrops(bot.pathfinder.movements);
  bot.pathfinder.movements.canDig=false;
  bot.pathfinder.movements.scafoldingBlocks=[];
  bot.pathfinder.movements.allowParkour=false;
  bot.pkTrail=trailPlanner(bot,pf);
  const body=new Body(async()=>bot,{now:()=>now});
  await body.connect({session_id:'walk',host:'localhost',port:25565,version:'1.21.1',username:'Fixture',auth:'offline',owner_uuid:uuid});
  bot.emit('spawn');
  body.submit({session_id:'walk',connection_epoch:body.epoch,command_id:'go',action:'follow',params:{trail},expires_at:120000});
  const advance=async()=>{
    bot.emit('pk_path_failed');
    const before=changes.size;
    for(let n=0;n<10 && changes.size===before;n++){
      now+=500;body.tick();await new Promise(resolve=>setImmediate(resolve));
    }
  };
  return {body,bot,changes,advance,owner};
}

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
