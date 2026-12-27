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
// One deliberately square input exercises old saved dimensions, not a runtime template.
const wall=['AA.AA','A...A','A...A','A...A','AAAAA'], slab=Array(5).fill('AAAAA');
const drawing={palette:{A:'oak_planks'},layers:[slab,wall,wall,slab],direction:'south'};
const site={x:4,y:64,z:0,dimension:'overworld'};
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
  const command = (id,action='build_house',params={design:drawing,site})=>({session_id:'build_fixture',connection_epoch:body.epoch,command_id:id,action,params,expires_at:121000});
  return {bot,body,blocks,key,command,placements:()=>placements,setMaterials:n=>{materialCount=n;}};
}
test('hut confirms 80 placements, keeps doorway/interior air and never digs',async()=>{
  const f=await fixture(); assert.equal(blueprint(drawing).targets.length,80);
  assert.equal(f.body.submit(f.command('hut')).status,'running');
  for(let n=0;n<90;n++){f.body.tick();await settle();}
  const r=f.body.receipts.get('hut');assert.equal(r.status,'succeeded');assert.equal(r.placed,80);
  assert.equal(f.placements(),80);assert.equal(f.bot.blockAt(new Point(6,65,0)).name,'air');
  assert.equal(f.bot.blockAt(new Point(6,66,2)).name,'air');assert.equal(f.bot.pkBuildOrigin,null);
});
test('missing materials, occupied terrain and invalid schema cannot start placing',async()=>{
  const f=await fixture();f.setMaterials(79);assert.equal(f.body.submit(f.command('short')).error,'build_materials_insufficient');
  f.setMaterials(100);f.blocks.set('4,64,0','chest');assert.equal(f.body.submit(f.command('occupied')).error,'build_site_not_clear');
  assert.throws(()=>f.body.submit(f.command('bad','build_house',{design:{...drawing,palette:{A:'tnt'}},site})),/invalid_build/);
  assert.throws(()=>f.body.submit(f.command('missing','build_house',{design:drawing})),/invalid_build/);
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

test('automatic home preserves the drawing and finds a clear site on the requested side', async () => {
  const f = await fixture();
  f.blocks.set('-2,64,3','chest');
  const r = f.body.submit(f.command('home','plan_home',{design:drawing}));
  assert.equal(r.status,'running');
  assert.ok(r.site.z>0 && !(r.site.x===-2 && r.site.z===3));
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
  f.bot.canSeeEntity=()=>false;
  f.body.submit(f.command('hidden','find_village',{}));await settle();
  assert.equal(f.body.receipts.get('hidden').clue,null);
  f.bot.canSeeEntity=()=>true;
  f.body.submit(f.command('search','find_village',{}));await settle();
  assert.equal(f.body.receipts.get('search').clue.evidence,'villager');
});

test('selected stock wins over a larger pile and never silently substitutes a different material', async () => {
  const f = await fixture();
  f.bot.registry = {blocksByName:{oak_planks:{boundingBox:'block'},cobblestone:{boundingBox:'block'},cherry_planks:{boundingBox:'block'}}};
  f.bot.inventory.items = () => [{name:'oak_planks',count:100},{name:'cherry_planks',count:80}];
  assert.deepEqual(f.body.snapshot().game.build_materials, ['oak_planks', 'cherry_planks']);
  const plan=material=>({design:{...drawing,palette:{A:material}}});
  assert.equal(f.body.submit(f.command('missing','plan_home',plan('cobblestone'))).error, 'build_materials_insufficient');
  assert.throws(()=>f.body.submit(f.command('bad','plan_home',plan('tnt'))), /invalid_build/);
  const result = f.body.submit(f.command('selected','plan_home',plan('cherry_planks')));
  assert.equal(result.status, 'running');
  assert.ok(f.body.current.build.targets.every(t=>t.material==='cherry_planks'));
});

test('non-square two-material drawing resumes by actual cells, never overwrites foreign blocks',async()=>{
  const f=await fixture();
  const floor=['AAAAAA','AAAAAA','AAAAAA','AAAA..'];
  const sides=['AA.AAA','A....A','A..AAA','AAAA..'];
  const design={direction:'east',palette:{A:'oak_planks',B:'stone'},layers:[floor,sides,sides,floor.map(s=>s.replaceAll('A','B'))]};
  const plan=(id)=>f.command(id,'build_house',{design,site});
  const first=f.body.submit(plan('short'));
  assert.equal(first.error,'build_materials_insufficient');
  assert.deepEqual(first.missing,{stone:22});
  assert.equal(f.placements(),0);
  f.bot.inventory.items=()=>[{name:'oak_planks',count:90},{name:'stone',count:22}];
  const original=f.bot.placeBlock;
  f.bot.placeBlock=async (ref,face)=>{
    await original(ref,face);
    f.blocks.set(f.key(ref.position.offset(face.x,face.y,face.z)),f.bot.heldItem.name);
  };
  f.body.submit(plan('go'));
  for(let i=0;i<13;i++){f.body.tick();await settle();}
  f.body.submit(f.command('halt','stop',{}));
  assert.equal(f.placements(),13);
  f.blocks.set('9,65,0','chest');
  assert.equal(f.body.submit(plan('blocked')).error,'build_site_not_clear');
  assert.equal(f.blocks.get('9,65,0'),'chest');
  f.blocks.delete('9,65,0');
  const resumed=f.body.submit(plan('again'));
  assert.equal(resumed.placed,13);
  for(let i=0;i<100;i++){f.body.tick();await settle();}
  assert.equal(f.body.receipts.get('again').status,'succeeded');
  assert.equal(f.placements(),resumed.total);
  assert.equal(f.blocks.get('9,67,0'),'stone');
  assert.equal(f.blocks.has('9,64,3'),false);
  assert.equal(f.blocks.has('6,65,0'),false);
});

test('invalid layers, closed entrances and unsupported roofs cannot alter the world',async()=>{
  const f=await fixture();
  for(const layers of [[slab,wall,wall,['A']], [slab,slab,slab,slab], [slab,wall,wall,wall.map(()=> '?????')]]) {
    assert.throws(()=>f.body.submit(f.command('invalid','plan_home',{design:{...drawing,layers}})),/invalid_build/);
  }
  const floating=['.....','.....','..A..','.....','.....'];
  const design={...drawing,layers:[slab,wall,wall,slab,floating,floating.map(s=>s.replace('..A..','....A'))]};
  assert.equal(f.body.submit(f.command('roof','plan_home',{design})).error,'build_unsupported_layer');
  assert.equal(f.placements(),0);
});

test('search walks and reports evidence without breaking blocks when there is no tree', async () => {
  const f = await fixture();
  f.bot.findBlocks = () => [];
  f.bot.canSeeBlock = () => true;
  assert.deepEqual(f.body.snapshot().game.visible_trees, []);
  f.body.submit(f.command('search','find_tree',{}));
  await settle();
  const r = f.body.receipts.get('search');
  assert.equal(r.status,'succeeded');
  assert.ok(r.visited > 0);
  assert.equal(r.evidence,'none_nearby');
  assert.equal(f.blocks.size, 0);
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
  f.body.now = () => 3000;
  assert.deepEqual(f.body.snapshot().game.visible_trees, [{name:'oak_log',x:2,y:64,z:0}]);
  f.body.submit(f.command('tree','chop_tree',{}));await settle();
  assert.equal(f.body.receipts.get('tree').collected,2);
});

for (const reachable of [true,false]) test('distant tree with hidden base, upper trunk reachable: '+reachable,async()=>{
  const f=await fixture(), root=new Point(17,64,0);
  f.blocks.set('17,63,0','dirt');
  const points=Array.from({length:6},(_,i)=>root.offset(0,i,0));
  for(const p of points) f.blocks.set(f.key(p),'oak_log');
  f.blocks.set('17,70,0','oak_leaves');
  f.bot.findBlocks=({matching,maxDistance})=>points.filter(p=>p.distanceTo(f.bot.entity.position)<=maxDistance && matching(f.bot.blockAt(p)));
  f.bot.canSeeBlock=b=>b.position.y>64 || f.bot.entity.position.x>10;
  f.bot.canDigBlock=b=>b.position.y<67 || (reachable && f.bot.entity.position.x===17.5);
  f.bot.pathfinder.setGoal=p=>{if(p) f.bot.entity.position=f.bot.entity.position.x===0?p.offset(-2,0,0):p;};
  const inventory=[];
  f.bot.inventory.emptySlotCount=()=>5;
  f.bot.inventory.items=()=>inventory;
  f.bot.dig=async b=>{f.blocks.delete(f.key(b.position));inventory.push({name:b.name,count:1});};
  f.body.submit(f.command('tall','chop_tree',{})); await settle();
  const receipt=f.body.receipts.get('tall');
  assert.equal(receipt.collected,reachable?6:3);
  assert.equal(receipt.cut,receipt.collected);
  assert.equal(receipt.status,reachable?'succeeded':'outcome_unknown');
  assert.equal(receipt.error,reachable?null:'job_tree_unreachable');
});

test('a second independent drawing builds a connected paddock and rejects a broken ring', async()=>{
  const f=await fixture(), {bot,body}=f;
  bot.registry={blocksByName:{oak_planks:{},oak_fence:{},oak_fence_gate:{}}};
  bot.inventory.items=()=>[{name:'oak_fence',count:30},{name:'oak_fence_gate',count:1}];
  const design={direction:'east',palette:{F:'oak_fence',G:'oak_fence_gate'},
    layers:[['FFGFFF','F....F','F..FFF','F..F..','FFFF..']]};
  const bad={...design,layers:[['FFG.FF',...design.layers[0].slice(1)]]};
  assert.throws(()=>body.submit(f.command('gap','plan_pen',{design:bad})),/invalid_build/);
  assert.equal(f.blocks.size,0);
  const read=bot.blockAt;
  let properties={open:false,facing:'north'};
  bot.blockAt=p=>({...read(p),getProperties:()=>properties});
  bot.placeBlock=async(ref,face)=>f.blocks.set(f.key(ref.position.offset(face.x,face.y,face.z)),bot.heldItem.name);
  const start=body.submit(f.command('pen','plan_pen',{design,site}));
  assert.equal(start.status,'running');
  for(let n=0;n<35;n++){body.tick();await settle();}
  assert.equal(body.receipts.get('pen').status,'succeeded');
  assert.equal(f.blocks.get('6,64,0'),'oak_fence_gate');
  assert.equal(f.blocks.size,18);
  assert.equal(f.blocks.has('6,64,1'),false);
  for (const [id,state] of [['unknown',{}],['open',{open:true,facing:'north'}],['sideways',{open:false,facing:'east'}]]) {
    properties=state;
    body.submit(f.command(id,'plan_pen',{design,site}));
    body.tick();
    assert.equal(body.receipts.get(id).error,'build_gate_unverified');
  }
});

test('pair feeding requires two matching animals and counts only newly observed young',async()=>{
  const f=await fixture(), {bot}=f;
  const cow=(id,baby=false)=>({name:'cow',id,position:new Point(1,64,0),isBaby:baby});
  bot.entities={1:cow(1),2:cow(2),3:cow(3,true)};
  const wheat={name:'wheat',count:5};
  bot.inventory.items=()=>[wheat];
  bot.activateEntity=async()=>{wheat.count--;if(wheat.count===3) bot.entities[4]=cow(4,true);};
  const pair={entity_id:1,partner_id:2,item:'wheat'};
  const bad=await job(f,'breed',{...pair,partner_id:3},'young');
  assert.equal(bad.status,'failed');assert.equal(wheat.count,5);
  const r=await job(f,'breed',pair);
  assert.equal(r.status,'succeeded'); assert.equal(r.offspring_seen,true);
  assert.deepEqual(r.fed_ids,[1,2]);assert.equal(wheat.count,3);
});

test('luring verifies the saved fence, animal location and closed gate',async()=>{
  const f=await fixture(), {bot}=f;
  bot.registry={blocksByName:{oak_planks:{},oak_fence:{},oak_fence_gate:{}}};
  const design={direction:'east',palette:{F:'oak_fence',G:'oak_fence_gate'},
    layers:[['FFGFF','F...F','F...F','FFFFF']]};
  for (const [z,row] of design.layers[0].entries()) for (const [x,ch] of [...row].entries()) {
    if (ch!=='.') f.blocks.set([site.x+x,64,z].join(','),design.palette[ch]);
  }
  const animal={id:8,name:'cow',position:new Point(5,64,-2)};
  bot.entities={8:animal};
  bot.inventory.items=()=>[{name:'wheat',count:1}];
  bot.unequip=async()=>{bot.heldItem=null;};
  bot.canSeeBlock=()=>true;
  const read=bot.blockAt,move=bot.pathfinder.setGoal;
  let open=false, clicks=0;
  bot.blockAt=p=>({...read(p),getProperties:()=>({open,facing:'north'})});
  bot.activateBlock=async b=>{assert.equal(b.name,'oak_fence_gate');open=!open;clicks++;};
  bot.pathfinder.setGoal=p=>{
    move(p);
    if (p && open && bot.heldItem?.name==='wheat') animal.position=p;
  };
  const params={pen:{design,site},entity_id:8,item:'wheat'};
  f.blocks.delete('4,64,1');
  assert.equal((await job(f,'lure',params,'broken')).status,'failed');
  assert.equal(clicks,0);
  f.blocks.set('4,64,1','oak_fence');
  open=undefined;
  assert.equal((await job(f,'lure',params,'unreadable')).status,'failed');
  assert.equal(clicks,0);
  open=false;
  const receipt=await job(f,'lure',params);
  assert.equal(receipt.enclosed,'cow');
  assert.equal(receipt.gate_open,false);
  assert.equal(clicks,2);
  assert.ok(animal.position.z>0 && animal.position.z<3);
  // A stop before the server acknowledges opening must leave a warning.
  animal.position=new Point(5,64,-2);
  let release;
  bot.activateBlock=async()=>{open=true;clicks++;await new Promise(resolve=>{release=resolve;});};
  await job(f,'lure',params,'interrupted');
  f.body.submit(f.command('stop','stop',{}));
  release(); await settle();
  const interrupted=f.body.receipts.get('interrupted');
  assert.equal(interrupted.status,'outcome_unknown');
  assert.equal(interrupted.gate_open,true);
  assert.equal(clicks,3);
});

test('a stop after feeding one animal prevents a second interaction',async()=>{
  const f=await fixture(), {bot}=f;
  const sheep=id=>({id,name:'sheep',position:new Point(1,64,0)});
  bot.entities={7:sheep(7),8:sheep(8)};
  const food={name:'wheat',count:3};
  bot.inventory.items=()=>[food];
  let release;
  bot.activateEntity=async()=>{food.count--;await new Promise(resolve=>{release=resolve;});};
  await job(f,'breed',{item:'wheat',entity_id:7,partner_id:8});
  f.body.submit(f.command('stop','stop',{}));
  release(); await settle();
  assert.equal(food.count,2);
  assert.equal(f.body.receipts.get('breed').status,'outcome_unknown');
  assert.equal(f.body.receipts.get('breed').offspring_seen,undefined);
});

test('scene includes equipment, swing, crops and animals without guessing player stats',async()=>{
  const f=await fixture(), player=f.bot.players.owner.entity;
  f.body.now=()=>5000;
  Object.assign(player,{type:'player',id:81,heldItem:{name:'stone_axe'},food:12,equipment:[null,{name:'iron_helmet'}]});
  f.bot.emit('entitySwingArm',player);
  f.bot.entities={82:{id:82,name:'cow',position:new Point(3,64,1)}};
  f.bot.findBlocks=({matching})=>[new Point(3,64,2)].filter(p=>matching(f.bot.blockAt(p)));
  f.bot.canSeeBlock=()=>true;
  f.blocks.set('3,64,2','farmland');
  const scene=f.body.snapshot().game;
  assert.equal(scene.players[0].held,'stone_axe');
  assert.equal(scene.players[0].swinging,true);
  assert.equal(scene.players[0].food,undefined);
  assert.equal(scene.nearby_blocks[0].name,'farmland');
  assert.equal(scene.animals[0].name,'cow');
  assert.equal(scene.ground_map.rows.length,13);
  f.body.now=()=>8000;
  assert.equal(f.body.snapshot().game.players[0].swinging,false);
});

async function job(f,action,params={},id=action) {
  f.body.submit(f.command(id,action,params));await settle();return f.body.receipts.get(id);
}

test('independent chest round trip with 32 empty slots refuses a joined container',async()=>{
  const f=await fixture(), bot=f.bot;
  bot.canSeeBlock=()=>true;
  let stored=0, carried=4, closed=0;
  bot.inventory={emptySlotCount:()=>32,items:()=>[{name:'chest',count:1},{name:'iron_ingot',type:5,count:carried}]};
  bot.placeBlock=async(ref,face)=>{f.blocks.set(f.key(ref.position.offset(face.x,face.y,face.z)),bot.heldItem.name);};
  bot.openContainer=async()=>({
    containerItems:()=>stored?[{name:'iron_ingot',type:5,count:stored}]:[],
    deposit:async(t,m,n)=>{stored+=n;carried-=n;},withdraw:async(t,m,n)=>{stored-=n;carried+=n;},
    close(){closed++;}
  });
  const placed=await job(f,'place_station',{item:'chest'});
  assert.equal(placed.status,'succeeded');
  const {container}=placed;
  const deposited=await job(f,'deposit',{container,item:'iron_ingot',count:4});
  assert.deepEqual(deposited.contents,{iron_ingot:4});assert.equal(carried,0);
  const withdrawn=await job(f,'withdraw',{container,item:'iron_ingot',count:1});
  assert.deepEqual(withdrawn.contents,{iron_ingot:3});assert.equal(carried,1);
  f.blocks.set([container.x+1,container.y,container.z].join(','),'chest');
  assert.equal((await job(f,'inspect_chest',{container})).error,'job_container_unavailable');
  assert.equal(closed,2);
});

test('a stop while opening storage blocks late writes and closes the window',async()=>{
  const f=await fixture();f.blocks.set('2,64,0','chest');f.bot.canSeeBlock=()=>true;
  let close=0,writes=0,release;
  f.bot.openContainer=()=>new Promise(resolve=>{release=resolve;});
  await job(f,'deposit',{container:{x:2,y:64,z:0,dimension:'overworld'},item:'oak_planks',count:1});
  f.body.submit(f.command('halt','stop',{}));
  release({deposit:async()=>{writes++;},close(){close++;}});
  await settle();assert.equal(writes,0);assert.equal(close,1);
});

test('farm verifies soil, seed, maturity, feeding and drop without claiming pickup',async()=>{
  const f=await fixture(), bot=f.bot, field=new Point(2,64,0), top=field.offset(0,1,0);
  f.blocks.set(f.key(field),'dirt');
  const items=[{name:'wooden_hoe',count:1},{name:'wheat_seeds',count:2},{name:'wheat',count:2},{name:'bread',count:2,type:4}];
  bot.inventory.items=()=>items;
  let age=1;
  const read=bot.blockAt;
  bot.blockAt=p=>({...read(p),getProperties:()=>({age})});
  bot.canSeeBlock=bot.canDigBlock=()=>true;
  bot.findBlocks=({matching})=>[field,top].filter(p=>matching(bot.blockAt(p)));
  bot.activateBlock=async b=>{if(b.name==='dirt')f.blocks.set(f.key(field),'farmland');else f.blocks.set(f.key(top),'wheat');};
  bot.dig=async b=>f.blocks.delete(f.key(b.position));
  bot.entities={4:{id:4,name:'cow',position:new Point(1,64,0)}};
  bot.activateEntity=async e=>{assert.equal(e.id,4);items[2].count--;};
  bot.lookAt=async()=>{};
  bot.waitForTicks=async()=>{};
  bot.toss=async(t,m,n)=>{assert.equal(t,4);items[3].count-=n;};
  assert.equal((await job(f,'till')).status,'succeeded');
  assert.equal((await job(f,'plant',{item:'wheat_seeds'})).planted,'wheat');
  assert.equal((await job(f,'harvest',{},'early')).status,'failed');
  age=7;assert.equal((await job(f,'harvest')).harvested,'wheat');
  assert.equal((await job(f,'feed',{item:'wheat',entity_id:4})).fed,'cow');
  const dropped=await job(f,'give',{item:'bread',count:1});
  assert.equal(dropped.dropped,1);assert.equal(dropped.received,undefined);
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
  input=null;output=null;inventory[0].name='beef';
  const bot=f.bot, open=bot.openFurnace;
  bot.openFurnace=async()=>({...await open(),async putFuel(){output={name:'cooked_beef',count:3};}});
  assert.equal((await job(f,'cook',{item:'beef'})).status,'succeeded');
  assert.equal(inventory.at(-1).name,'cooked_beef');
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

test('handoff cancels if player leaves while facing update reaches server',async()=>{
  const f=await fixture(), {bot}=f;
  bot.inventory.items=()=>[{name:'torch',count:4,type:4}];
  bot.lookAt=async()=>{};
  bot.waitForTicks=async()=>{bot.players.owner.entity.position=new Point(7,64,0);};
  let drops=0;
  bot.toss=async()=>{drops++;};
  const receipt=await job(f,'give',{item:'torch',count:4});
  assert.equal(drops,0);
  assert.equal(receipt.error,'job_owner_moved');
});

test('builder clears the target with its whole hitbox before placing',async()=>{
  const f=await fixture();
  f.bot.entity.position=new Point(4.2,64,.5);
  let goal;
  f.bot.pathfinder.setGoal=p=>{if(p)goal=p;};
  f.body.submit(f.command('clearance'));
  f.body.tick();await settle();
  assert.equal(f.placements(),0);
  f.bot.entity.position=goal;
  f.body.tick();await settle();
  assert.equal(f.placements(),1);
});

test('a stalled stand is replaced without placing from out of reach or extending the deadline',async()=>{
  const f=await fixture();
  let now=1000;
  f.body.now=()=>now;
  const goals=[];
  f.bot.pathfinder.setGoal=p=>{if(p) goals.push(p);};
  f.body.submit(f.command('stuck'));
  f.body.tick();
  for(let i=0;i<4;i++){now+=1000; f.body.tick();await settle();}
  assert.ok(goals.length>=2);
  assert.ok(goals[0].distanceTo(goals[1])>0);
  assert.equal(f.placements(),0);
  for(now=6000;now<=16000;now+=1000){
    f.body.heartbeat({session_id:'build_fixture',connection_epoch:f.body.epoch});
    f.body.tick();await settle();
  }
  now=16001;f.body.tick();
  assert.equal(f.body.receipts.get('stuck').error,'build_stage_timeout');
  assert.equal(f.placements(),0);
});
