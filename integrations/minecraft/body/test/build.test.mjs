import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { Body } from '../controller.mjs';
import { blueprint } from '../build.mjs';

class Point {
  constructor(x, y, z) {Object.assign(this, {x,y,z});}
  floored() {return new Point(Math.floor(this.x),Math.floor(this.y),Math.floor(this.z));}
  offset(x,y,z) {return new Point(this.x+x,this.y+y,this.z+z);}
  distanceTo(p) {return Math.hypot(this.x-p.x,this.y-p.y,this.z-p.z);}
}
const settle = () => new Promise(r => setImmediate(r));
async function fixture() {
  const bot = new EventEmitter(), blocks = new Map(), owner = new Point(0,64,0);
  const key = p => `${p.x},${p.y},${p.z}`;
  let materialCount = 100, placements = 0;
  Object.assign(bot, {entity:{position:owner},health:20,food:20,game:{dimension:'overworld'},entities:{},
    players:{owner:{uuid:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',entity:{position:owner}}},
    inventory:{items:()=>[{name:'oak_planks',count:materialCount}]},
    blockAt:p=>({name:blocks.get(key(p)) || (p.y===63?'stone':'air'),boundingBox:blocks.has(key(p)) || p.y===63?'block':'empty',position:p}),
    pkGoals:{near:p=>p},pathfinder:{setGoal:p=>{if(p) bot.entity.position=p;}},
    equip:async i=>{bot.heldItem=i;}, placeBlock:async (ref,face)=>{const p=ref.position.offset(face.x,face.y,face.z);blocks.set(key(p),'oak_planks');materialCount--;placements++;},
    pvp:{stop(){}},clearControlStates(){},quit(){}});
  const body = new Body(async()=>bot,{now:()=>1000});
  await body.connect({session_id:'build_fixture',host:'localhost',port:25565,version:'1.21.1',username:'BodyFixture',auth:'offline',owner_uuid:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'});bot.emit('spawn');
  const command = (id,action='build_house',params={material:'oak_planks',x:4,y:64,z:0})=>({session_id:'build_fixture',connection_epoch:body.epoch,command_id:id,action,params,expires_at:121000});
  return {bot,body,blocks,key,command,placements:()=>placements,setMaterials:n=>{materialCount=n;}};
}
test('hut confirms 80 placements, keeps doorway/interior air and never digs',async()=>{
  const f=await fixture(); assert.equal(blueprint(new Point(4,64,0)).length,80);
  assert.equal(f.body.submit(f.command('hut')).status,'running');
  for(let n=0;n<90;n++){f.body.tick();await settle();}
  const r=f.body.receipts.get('hut');assert.equal(r.status,'succeeded');assert.equal(r.placed,80);
  assert.equal(f.placements(),80);assert.equal(f.bot.blockAt(new Point(6,65,0)).name,'air');
  assert.equal(f.bot.blockAt(new Point(6,66,2)).name,'air');assert.equal(f.bot.pkBuildOrigin,null);
});
test('missing materials, occupied terrain and invalid schema cannot start placing',async()=>{
  const f=await fixture();f.setMaterials(79);assert.equal(f.body.submit(f.command('short')).error,'build_materials_insufficient');
  f.setMaterials(100);f.blocks.set('4,64,0','chest');assert.equal(f.body.submit(f.command('occupied')).error,'build_site_not_clear');
  assert.throws(()=>f.body.submit(f.command('bad','build_house',{material:'tnt',x:4,y:64,z:0})),/invalid_build/);
  assert.throws(()=>f.body.submit(f.command('missing','build_house',{material:'oak_planks'})),/invalid_build/);
  assert.equal(f.placements(),0);
});
test('stop during sent placement leaves unknown partial outcome and cannot continue',async()=>{
  const f=await fixture();let release; const original=f.bot.placeBlock;
  f.bot.placeBlock=async(...args)=>{await new Promise(r=>{release=r;});await original(...args);};
  f.body.submit(f.command('hut'));f.body.tick();await settle();assert.ok(release);
  f.body.submit(f.command('stop','stop',{}));release();await settle();
  for(let n=0;n<4;n++){f.body.tick();await settle();}
  assert.equal(f.body.receipts.get('hut').status,'outcome_unknown');assert.equal(f.placements(),1);
  assert.equal(f.body.current,null);assert.equal(f.bot.pkBuildOrigin,null);
  assert.equal(f.body.submit(f.command('hut')).status,'outcome_unknown');
});
test('another entity entering the footprint halts a partial build',async()=>{
  const f=await fixture();f.body.submit(f.command('hut'));f.body.tick();await settle();
  f.bot.entities.visitor={name:'player',position:new Point(6,65,2)};f.body.tick();
  assert.equal(f.body.receipts.get('hut').status,'outcome_unknown');assert.equal(f.placements(),1);
});

test('automatic home selects materials and a free site, then verifies the actual hut', async () => {
  const f = await fixture();
  f.blocks.set('-2,64,3','chest');
  const r = f.body.submit(f.command('home','plan_home',{}));
  assert.equal(r.status,'running');
  assert.notEqual(r.site.z,3);
  for(let n=0;n<100;n++){f.body.tick();await settle();}
  assert.equal(f.body.receipts.get('home').status,'succeeded');
  assert.equal(f.placements(),80);
  assert.equal(f.blocks.get('-2,64,3'),'chest');
});

test('authorized work replaces following but rejects arbitrary recipes and late craft success', async () => {
  const f = await fixture();
  f.bot.pkGoals.follow=()=>null;
  f.body.submit(f.command('with','accompany',{}));
  assert.throws(()=>f.body.submit(f.command('x','craft',{item:'tnt'})),/invalid_recipe/);
  const inventory = [{name:'oak_log',count:2}];
  f.bot.inventory.items=()=>inventory;
  f.bot.registry={itemsByName:{oak_planks:{id:4}}};
  f.bot.recipesFor=id=>id===4?[{id}]:[];
  let release;
  f.bot.craft=async recipe=>{assert.equal(recipe.id,4);await new Promise(r=>{release=r;});inventory.push({name:'oak_planks',count:4});};
  f.body.submit(f.command('craft','craft',{item:'planks'}));
  await settle();
  assert.equal(f.body.receipts.get('with').status,'canceled');
  f.body.submit(f.command('stop','stop',{}));
  release(); await settle();
  assert.equal(f.body.receipts.get('craft').status,'outcome_unknown');
  f.body.submit(f.command('second','craft',{item:'planks'}));
  await settle(); release(); await settle();
  assert.equal(f.body.receipts.get('second').produced,4);
});

test('surveys loaded safe ground, only reports village evidence, never claims a village', async () => {
  const f=await fixture();
  f.bot.findBlocks=()=>[];
  f.body.submit(f.command('survey','explore',{}));await settle();
  assert.equal(f.body.receipts.get('survey').visited,4);
  f.bot.entities={1:{name:'villager',position:new Point(4,64,3)}};
  f.body.submit(f.command('search','find_village',{}));await settle();
  assert.equal(f.body.receipts.get('search').clue.evidence,'villager');
});

test('tree requires foliage and matching logs, confirms inventory gain', async () => {
  const f=await fixture();
  f.bot.canSeeBlock=f.bot.canDigBlock=()=>true;
  f.bot.inventory.emptySlotCount=()=>5;
  const inventory=[];
  f.bot.inventory.items=()=>inventory;
  const root = new Point(2,64,0);
  const points=[root,root.offset(0,1,0),root.offset(0,3,0)];
  f.blocks.set('2,63,0','dirt'); f.blocks.set('2,64,0','oak_log'); f.blocks.set('2,65,0','oak_log');
  f.bot.findBlocks=({matching})=>points.filter(p=>matching(f.bot.blockAt(p)));
  f.bot.dig=async block=>{f.blocks.delete(f.key(block.position)); inventory.push({name:block.name,count:1});};
  f.body.submit(f.command('beam','chop_tree',{}));await settle();
  assert.equal(f.body.receipts.get('beam').error,'job_no_tree'); assert.equal(inventory.length,0);
  f.blocks.set('2,67,0','oak_leaves');
  f.body.submit(f.command('tree','chop_tree',{}));await settle();
  assert.equal(f.body.receipts.get('tree').collected,2);
});

test('smelting refuses occupied furnaces and confirms ingots after taking output', async () => {
  const f=await fixture();
  f.blocks.set('2,64,0','furnace');
  f.bot.findBlocks=({matching})=>[new Point(2,64,0)].filter(p=>matching(f.bot.blockAt(p)));
  f.bot.canSeeBlock=()=>true;
  const inventory=[{name:'raw_iron',count:3,type:4},{name:'coal',count:1,type:2}];
  f.bot.inventory={items:()=>inventory,emptySlotCount:()=>5};
  let input={name:'sand'},output=null,closed=0;
  f.bot.openFurnace=async()=>({
    inputItem:()=>input,outputItem:()=>output,fuelItem:()=>null,close(){closed++;},
    async putInput(id,meta,n){assert.equal(n,3);input=inventory[0];},
    async putFuel(id){assert.equal(id,2);output={name:'iron_ingot',count:3};},
    async takeOutput(){inventory.push(output);}
  });
  f.body.submit(f.command('busy','smelt_iron',{}));await settle();
  assert.equal(f.body.receipts.get('busy').error,'job_furnace_busy');
  input=null;
  f.body.submit(f.command('smelt','smelt_iron',{}));await settle();
  assert.equal(f.body.receipts.get('smelt').produced,3); assert.equal(closed,2);
});

test('making a wooden pickaxe handles intermediate planks and sticks beside a table', async () => {
  const f = await fixture(), inventory = {oak_log:2};
  f.blocks.set('2,64,0','crafting_table');
  f.bot.findBlocks=({matching})=>[new Point(2,64,0)].filter(p=>matching(f.bot.blockAt(p)));
  f.bot.canSeeBlock=()=>true;
  f.bot.inventory.items=()=>Object.entries(inventory).filter(([,n])=>n>0).map(([name,count])=>({name,count}));
  f.bot.registry={itemsByName:{oak_planks:{id:1},stick:{id:2},wooden_pickaxe:{id:3}}};
  f.bot.recipesFor=(id,meta,n,table)=>id!==3 || table?.name==='crafting_table'?[id]:[];
  f.bot.craft=async id=>{
    if(id===1){inventory.oak_log--;inventory.oak_planks=(inventory.oak_planks||0)+4;}
    if(id===2){inventory.oak_planks-=2;inventory.stick=4;}
    if(id===3){inventory.oak_planks-=3;inventory.stick-=2;inventory.wooden_pickaxe=1;}
    assert.ok(Object.values(inventory).every(n=>n>=0));
  };
  f.body.submit(f.command('tool','craft',{item:'wooden_pickaxe'}));await settle();
  assert.equal(f.body.receipts.get('tool').status,'succeeded');
  assert.equal(inventory.wooden_pickaxe,1);
});
