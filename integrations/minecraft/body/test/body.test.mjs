import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { Body } from '../controller.mjs';
import { createServer } from '../server.mjs';

function fixture() {
  let clock = 1000; const bot = new EventEmitter(); const pos = { x: 0, y: 64, z: 0, distanceTo: () => 1 };
  Object.assign(bot, { username: 'BodyFixture', players: { owner: { uuid: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', entity: { position: pos } } }, entity: { position: pos }, health: 20, food: 20, entities: {}, inventory: { items: () => [], emptySlotCount: () => 4 }, pkGoals: { follow: () => 'follow', near: () => 'near' }, pathfinder: { setGoal: g => { bot.goal = g; } }, pvp: { stop: () => {}, attack: () => {} }, clearControlStates: () => {}, quit: () => { bot.quitCalled = true; }, chat: t => { bot.sent = t; } });
  const body = new Body(async () => bot, { now: () => clock });
  return { bot, body, advance: ms => { clock += ms; }, connect: async (permissions = {}) => { await body.connect({ ...permissions, session_id: 'fixture_session', host: 'localhost', port: 25565, version: '1.21.1', username: 'BodyFixture', auth: 'offline', owner_uuid: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' }); bot.emit('spawn'); }, command: (id, action, params = {}) => ({ session_id: 'fixture_session', connection_epoch: body.epoch, command_id: id, action, params, expires_at: clock + 10000 }) };
}
test('buoyancy works while idle, after path control resets and owner stop, and releases on land', async () => {
  const f = fixture(); await f.connect();
  const controls = {};
  f.bot.setControlState = (key, value) => { controls[key] = value; };
  f.bot.clearControlStates = () => { controls.jump = false; };
  f.bot.entity.isInWater = true;
  f.bot.oxygenLevel = 7;
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, true);
  assert.equal(f.body.snapshot().game.oxygen, 7);
  f.body.submit(f.command('move', 'follow'));
  controls.jump = false;
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, true);
  f.bot.emit('chat', 'owner', '停下');
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, true);
  assert.equal(f.bot.goal, null);
  f.bot.entity.isInWater = false;
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, false);
  controls.jump = true;
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, true); // no interference with land jumps
  f.body.disconnect();
  f.bot.entity.isInWater = true;
  f.bot.emit('physicsTick');
  assert.equal(controls.jump, false);
});

async function pool(permissions) {
  const f = fixture(); await f.connect(permissions);
  const point = (x, y, z) => ({x, y, z,
    floored() { return point(Math.floor(x), Math.floor(y), Math.floor(z)); },
    offset(a,b,c) { return point(x+a,y+b,z+c); },
    clone() { return point(x,y,z); },
    distanceTo(p) { return Math.hypot(x-p.x,y-p.y,z-p.z); }});
  f.point = point;
  f.target = point(1, 61, 0);
  Object.assign(f.bot, {
    entity: {position: point(0.5, 63, 0.5), isInWater: true, metadata: {1:300}},
    game: {dimension:'overworld'}, oxygenLevel: 0,
    setControlState(key, value) { if (key === 'jump') f.jump = value; },
    blockAt(p) {
      const name = p.distanceTo(f.target) === 0 ? f.block :
        p.y >= 65 ? 'air' : p.y < 61 || (f.roof && p.y === 64) ? 'stone' : 'water';
      return {name, position:p};
    },
    findBlocks({matching}) {return matching(this.blockAt(f.target)) ? [f.target] : [];},
    canSeeBlock() {return true;}
  });
  f.block = 'chest';
  f.physics = () => f.bot.emit('physicsTick');
  return f;
}

test('a specific submerged drop permits descent only until oxygen, progress or target is lost', async () => {
  for (const reason of ['air', 'stuck', 'lost', 'stop', 'ceiling']) {
    const f = await pool();
    f.bot.entities[3] = {name:'item', position:f.target};
    f.body.submit(f.command('grab','pickup',{entity_id:3}));
    f.physics();
    assert.equal(f.jump, false);
    assert.equal(f.body.snapshot().game.diving, true);
    if (reason === 'air') f.bot.entity.metadata[1] = 120;
    if (reason === 'stuck') f.advance(2200);
    if (reason === 'lost') delete f.bot.entities[3];
    if (reason === 'stop') f.bot.emit('chat','owner','停下');
    if (reason === 'ceiling') f.roof = true;
    f.physics();
    assert.equal(f.jump, true, reason);
    assert.equal(f.body.current, null);
  }
});

test('underwater chest checks the ascent route and confirms inventory before surfacing', async () => {
  const f = await pool();
  f.roof = true;
  assert.equal(f.body.submit(f.command('unsafe','retrieve_chest')).status, 'failed');
  f.roof = false;
  const item = {name:'apple', type:10, count:3};
  const items = [];
  f.bot.inventory.items = () => items;
  f.bot.openContainer = async () => ({containerItems:()=>[item], withdraw:async()=>items.push(item)});
  assert.equal(f.body.submit(f.command('safe','retrieve_chest')).status, 'running');
  f.physics(); assert.equal(f.jump, false);
  f.bot.entity.position = f.point(.5,62,.5);
  f.body.tick(); await new Promise(r=>setImmediate(r));
  assert.equal(f.body.receipts.get('safe').collected, 3);
  assert.equal(f.body.receipts.get('safe').status, 'succeeded');
  f.physics(); assert.equal(f.jump, true);
});

test('owner stop during chest opening prevents a delayed withdrawal', async () => {
  const f = await pool();
  let opened, withdrawals = 0;
  f.bot.openContainer = () => new Promise(resolve=>{opened=resolve;});
  f.body.submit(f.command('open','retrieve_chest'));
  f.body.tick();
  f.bot.emit('chat','owner','停止');
  opened({containerItems:()=>[{name:'apple',type:10,count:1}],withdraw:()=>withdrawals++});
  await new Promise(r=>setImmediate(r));
  f.physics(); assert.equal(f.jump, true);
  assert.equal(withdrawals, 0);
});

test('a submerged iron job descends beside the ore and never digs before reaching solid ground', async () => {
  const f = await pool(); f.block = 'iron_ore';
  const pick = {name:'iron_pickaxe',maxDurability:200,durabilityUsed:0};
  f.bot.inventory.items = () => [pick];
  Object.assign(f.bot, {equip:async()=>{},heldItem:pick,canDigBlock:()=>true,
    digTime:()=>3000, dig:async()=>{ f.block='water'; }});
  f.body.submit(f.command('ore','collect_iron',{count:1,radius:4}));
  await new Promise(r=>setImmediate(r)); f.body.tick(); f.physics();
  assert.equal(f.jump, false);
  assert.equal(f.block, 'iron_ore');
  f.bot.entity.position = f.point(.5,61,.5); f.bot.entity.onGround = true;
  f.body.tick(); await new Promise(r=>setImmediate(r));
  assert.equal(f.block,'water');
  f.bot.entity.metadata[1] = 90; f.physics();
  assert.equal(f.jump, true);
  assert.equal(f.body.receipts.get('ore').status,'outcome_unknown');
});

test('owner walking is sampled over time, not from a single noisy velocity packet', async () => {
  const f = fixture(); await f.connect();
  const owner = f.bot.players.owner.entity;
  owner.position = {...owner.position};
  f.bot.emit('physicsTick');
  f.advance(500);
  owner.position.x += 2;
  f.bot.emit('physicsTick');
  assert.equal(f.body.snapshot().game.owner_moving, true);
  f.advance(2000);
  f.bot.emit('physicsTick');
  assert.equal(f.body.snapshot().game.owner_moving, false);
});

test('stop preempts follow; duplicated command cannot restart motion', async () => {
  const f = fixture(); await f.connect(); const c = f.command('one', 'follow'); f.body.submit(c);
  f.body.submit(f.command('stop', 'stop')); assert.equal(f.bot.goal, null);
  assert.equal(f.body.submit(c).status, 'canceled'); assert.equal(f.bot.goal, null);
  assert.throws(() => f.body.submit({ ...c, action: 'return' }), /command_conflict/);
});
test('expired lease disconnects; stale epoch and command fail closed', async () => {
  const f = fixture(); await f.connect(); f.body.submit(f.command('follow', 'follow')); f.advance(16000); f.body.tick();
  assert.equal(f.body.status, 'disconnected'); assert.equal(f.bot.goal, null); assert.ok(f.bot.quitCalled);
  assert.throws(() => f.body.submit(f.command('late', 'return')), /stale_binding/);
});
test('chat can accompany movement; stop remains available when receipts are full', async () => {
  const f = fixture(); await f.connect(); f.body.submit(f.command('follow', 'follow'));
  assert.equal(f.body.submit(f.command('chat', 'say', { text: 'Fixture response' })).status, 'succeeded');
  assert.equal(f.bot.goal, 'follow');
  for (let n = f.body.receipts.size; n < 256; n++) f.body.receipts.set('fixture-' + n, { status: 'succeeded' });
  assert.equal(f.body.submit(f.command('stop-at-limit', 'stop')).status, 'succeeded');
  assert.equal(f.bot.goal, null); assert.equal(f.body.receipts.size, 256);
});
test('owner UUID gates incoming messages; local stop precedes model', async () => {
  const f = fixture(); await f.connect(); f.body.submit(f.command('follow', 'follow'));
  f.bot.emit('chat', 'stranger', 'stop'); assert.equal(f.body.events.length, 0);
  f.bot.emit('chat', 'owner', '停下'); assert.equal(f.bot.goal, null); assert.equal(f.body.events.length, 1);
  assert.throws(() => f.body.submit({...f.command('late-follow', 'follow'), owner_stop_revision:0}), /owner_stopped_since_snapshot/);
  assert.equal(f.body.snapshot().owner_stop_revision, 1);
});
test('canceling a shared plan stops locally and discards older queued requests', async () => {
  const f = fixture(); await f.connect(); f.body.submit(f.command('follow', 'follow'));
  f.bot.emit('chat', 'owner', '继续跟我走');
  f.bot.emit('chat', 'stranger', '取消计划');
  assert.equal(f.bot.goal, 'follow');
  f.bot.emit('chat', 'owner', '取消计划');
  assert.equal(f.bot.goal, null);
  assert.deepEqual(f.body.events.map(e=>e.text), ['取消计划']);
  assert.throws(() => f.body.submit({...f.command('late','follow'), owner_stop_revision:0}), /owner_stopped_since_snapshot/);
});
test('rejects arbitrary fields and server commands but low health does not freeze movement', async () => {
  const f = fixture(); await f.connect({allow_defend:true});
  assert.throws(() => f.body.submit({ ...f.command('x', 'stop'), shell: 'bad' }), /invalid_fields/);
  assert.throws(() => f.body.submit(f.command('say', 'say', { text: '/op player' })), /invalid_chat/);
  assert.equal(f.body.submit(f.command('defend-empty', 'defend')).error, 'weapon_unavailable');
  f.bot.health = 4; assert.equal(f.body.submit(f.command('f', 'follow')).status, 'running');
  f.body.tick(); assert.equal(f.bot.goal, 'follow');
});
test('HTTP rejects unauthenticated mutation and caps request size', async () => {
  const f = fixture(); const server = createServer(f.body, 'x'.repeat(32)); await new Promise(r => server.listen(0, '127.0.0.1', r));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    assert.equal((await fetch(url + '/v1/connect', { method: 'POST', body: '{}' })).status, 401);
    assert.equal((await fetch(url + '/v1/connect', { method: 'POST', headers: { authorization: 'Bearer ' + 'x'.repeat(32) }, body: JSON.stringify({ x: 'x'.repeat(9000) }) })).status, 413);
    assert.equal((await fetch(url + '/health')).status, 200);
    const headers = { authorization: 'Bearer ' + 'x'.repeat(32) };
    const state = await (await fetch(url + '/v1/state', {headers})).json();
    const permissions = {allow_defend:true, allow_survival:true, protected_sites:[], recover_drops:true};
    for (const key of Object.keys(permissions)) assert.ok(state.connect_fields.includes(key));
    await f.connect(permissions);
    assert.equal(f.body.snapshot().status, 'connected');
  } finally { server.closeAllConnections(); await new Promise(r => server.close(r)); }
});

test('collection requires explicit bounded params and visible ore, never hidden mining', async () => {
  const f = fixture(); await f.connect();
  assert.throws(() => f.body.submit(f.command('oversized', 'collect_iron', {count: 9, radius: 4})), /invalid_collection/);
  assert.equal(f.body.submit(f.command('empty', 'collect_iron', {count: 1, radius: 4})).error, 'no_visible_iron');
});

test('collection verifies inventory and return; stop invalidates pending digging', async () => {
  const f = fixture(); await f.connect();
  const vec = {x: 1, y: 64, z: 1, clone() {return this;}, offset() {return {neighbor:true};}, distanceTo() {return 1;}};
  const pick = {name:'stone_pickaxe',maxDurability:131,durabilityUsed:0,count:1};
  let mined = false, gained = 0;
  Object.assign(f.bot, {game:{dimension:'overworld'}, entity:{position:vec}, heldItem:pick,
    findBlocks:()=>[vec], canSeeBlock:()=>true, canDigBlock:()=>true,
    blockAt:p=>({name:p.neighbor?'air':mined?'air':'iron_ore',position:vec}),
    equip:async()=>{}, dig:async()=>{mined=true;}, stopDigging:()=>{},
    inventory:{items:()=>[pick,{name:'raw_iron',count:gained}],emptySlotCount:()=>4}});
  f.body.submit(f.command('mine', 'collect_iron', {count:1,radius:4}));
  await new Promise(r=>setImmediate(r));
  f.body.tick(); await new Promise(r=>setImmediate(r));
  assert.equal(f.body.current.collect.stage,'pickup');
  gained=1; f.body.tick();
  assert.equal(f.body.current.collect.stage,'pickup'); // Inventory alone cannot prove this task collected it.
  const dropped = {id:101,position:vec,getDroppedItem:()=>({name:'raw_iron'})};
  f.bot.emit('itemDrop',dropped); f.bot.emit('playerCollect',f.bot.entity,dropped);
  f.body.tick(); f.body.tick(); f.body.tick();
  assert.equal(f.body.receipts.get('mine').status,'succeeded');
  assert.equal(f.body.receipts.get('mine').collected,1);
  mined=false; let release; f.bot.dig=()=>new Promise(r=>{release=r;});
  f.body.submit(f.command('pending', 'collect_iron', {count:1,radius:4}));
  await new Promise(r=>setImmediate(r)); f.body.tick(); await new Promise(r=>setImmediate(r));
  f.body.submit(f.command('cancel', 'stop')); release(); await new Promise(r=>setImmediate(r));
  assert.equal(f.body.current,null); assert.equal(f.bot.goal,null);
  assert.equal(f.body.receipts.get('pending').status,'outcome_unknown');
});

test('approach finishes near owner; protection follows and cannot chase past its local radius', async () => {
  const f = fixture(); await f.connect({allow_defend:true});
  f.body.submit(f.command('near', 'approach')); f.body.tick();
  assert.equal(f.body.receipts.get('near').status,'succeeded');
  f.bot.inventory.items = () => [{name:'stone_sword',maxDurability:131,durabilityUsed:0}];
  f.bot.equip = async()=>{};
  f.bot.pvp.attack = target => {f.bot.pvp.target=target;};
  f.bot.pvp.stop = () => {f.bot.pvp.target=null;};
  f.body.submit(f.command('protect', 'protect')); await new Promise(r=>setImmediate(r)); f.body.tick();
  assert.equal(f.bot.goal,'follow');
  const target={id:42,name:'zombie',position:{distanceTo:()=>2}};
  f.bot.entities={42:target}; f.body.tick(); assert.equal(f.bot.pvp.target,target);
  target.position.distanceTo=()=>8; f.body.tick(); assert.equal(f.bot.pvp.target,null); assert.equal(f.bot.goal,'follow');
  f.body.submit(f.command('stop', 'stop')); assert.equal(f.bot.goal,null);
});

test('snapshot identifies the spawned bot independently of the owner and reports daylight', async () => {
  const f = fixture();
  await f.connect();
  f.bot.player = { uuid: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb' };
  f.bot.time = { timeOfDay: 12500 };
  assert.equal(f.body.snapshot().bot_uuid, f.bot.player.uuid);
  assert.equal(f.body.snapshot().game.time_of_day, 12500);
});

test('losing sight invalidates old decisions even if owner returns before heartbeat', async () => {
  const f = fixture(); await f.connect();
  f.body.submit(f.command('walking', 'accompany'));
  const owner = f.bot.players.owner;
  delete f.bot.players.owner; f.body.tick(); f.bot.players.owner = owner;
  assert.equal(f.bot.goal, null);
  assert.equal(f.body.snapshot().local_stop_reason, 'unsafe_or_owner_lost');
  assert.throws(() => f.body.submit({...f.command('late', 'follow'), owner_stop_revision:0}), /owner_stopped_since_snapshot/);
});

test('walking goals can replace one another while a distant player remains visible', async () => {
  const f = fixture(); await f.connect();
  f.body.submit(f.command('first', 'approach'));
  assert.equal(f.body.submit(f.command('second', 'follow')).status, 'running');
  f.bot.players.owner.entity.position.distanceTo = () => 40;
  f.body.tick();
  assert.equal(f.body.snapshot().current.command_id, 'second');
  assert.equal(f.body.snapshot().receipts[0].status, 'canceled');
});

test('death requests one respawn and fresh commands work after spawn', async () => {
  const f = fixture(); let count = 0;
  f.bot.respawn = () => count++;
  await f.connect(); f.body.submit(f.command('walking', 'follow'));
  f.bot.emit('death'); f.bot.emit('death');
  assert.equal(count, 1); assert.equal(f.bot.goal, null);
  assert.equal(f.body.snapshot().game, null);
  f.bot.emit('spawn');
  assert.equal(f.body.submit(f.command('again', 'follow')).status, 'running');
});

test('modern chat accepts bound UUID without parsing display names or double delivery', async () => {
  const f = fixture(); f.bot._client = new EventEmitter();
  await f.connect();
  const sender = f.bot.players.owner.uuid;
  f.bot._client.emit('playerChat', {sender:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', plainMessage:'stop'});
  f.bot._client.emit('playerChat', {sender, plainMessage:'在吗'});
  f.bot.emit('chat', 'owner', '在吗');
  delete f.bot.players.owner;
  f.bot._client.emit('playerChat', {sender, plainMessage:'你好'});
  assert.deepEqual(f.body.events.map(e => e.text), ['在吗','你好']);
});

test('a new connection has no pending owner messages from a previous game', async () => {
  const f = fixture(); await f.connect();
  f.bot.emit('chat', 'owner', 'hello');
  assert.equal(f.body.snapshot().event_seq, 1);
  f.body.disconnect();
  await f.connect();
  assert.equal(f.body.snapshot().event_seq, 0);
});

test('companionship fights only with permission, breaks off for danger and resumes after safety', async () => {
  for (const enabled of [false, true]) {
    const f = fixture(); await f.connect({allow_defend:enabled});
    const {bot,body} = f;
    if (!enabled) assert.throws(() => body.submit(f.command('guard','protect')), /capability_disabled/);
    const point = (x,y,z) => ({x,y,z, offset:(a,b,c)=>point(x+a,y+b,z+c),
      floored:()=>point(Math.floor(x),Math.floor(y),Math.floor(z)),distanceTo:p=>Math.hypot(x-p.x,y-p.y,z-p.z)});
    bot.entity.position = point(0,64,0);
    bot.players.owner.entity.position = point(9,64,0);
    bot.blockAt = p => p.x < -3 ? null : p.y < 64 ? {name:'stone',boundingBox:'block'} : {name:'air'};
    bot.pkGoals.near = p => p;
    bot.inventory.items = () => [{name:'iron_sword',maxDurability:250,durabilityUsed:0}];
    bot.equip = async item => {bot.heldItem = item;};
    bot.pvp.attack = e => {bot.pvp.target=e;};
    bot.pvp.stop = () => {bot.pvp.target=null;};
    body.submit(f.command('walk','accompany'));
    bot.entities[1] = {id:1,name:'zombie',position:point(2,64,0)};
    body.tick(); await new Promise(r=>setImmediate(r)); body.tick();
    if (enabled) assert.equal(bot.pvp.target,bot.entities[1]);
    else { assert.ok(!bot.pvp.target); assert.ok(bot.goal.x < 0 && bot.goal.x >= -3); }
    bot.entities[3] = {id:3,name:'husk',position:point(3,64,0)};
    body.tick(); assert.ok(!bot.pvp.target); assert.ok(bot.goal.x < 0);
    delete bot.entities[3];
    bot.health = 6; body.tick();
    assert.ok(!bot.pvp.target); assert.ok(bot.goal.x < 0);
    bot.health = 20; bot.entities[2] = {id:2,name:'creeper',position:point(3,64,0)};
    body.tick(); assert.ok(!bot.pvp.target);
    assert.ok(body.snapshot().game.threats.some(t=>t.name==='creeper'));
    bot.entities={}; f.advance(2500); body.tick(); assert.equal(bot.goal,'follow');
    bot.entities[2]={id:2,name:'creeper',position:point(2,64,0)};
    body.tick(); bot.emit('chat','owner','停下'); body.tick();
    assert.equal(bot.goal,null); assert.ok(!bot.pvp.target);
  }
});

test('idle self-defense ignores players and unseen mobs and cancels pending equipment on stop', async () => {
  const f = fixture(); await f.connect({allow_defend:true});
  const {bot,body} = f;
  bot.entities[1] = {name:'zombie',type:'player',position:bot.entity.position};
  bot.entities[2] = {name:'zombie',type:'mob',position:bot.entity.position};
  bot.canSeeEntity = e => e !== bot.entities[2];
  bot.inventory.items = () => [{name:'iron_sword',maxDurability:250,durabilityUsed:0}];
  let attacks = 0;
  bot.pvp.attack = () => { attacks++; };
  bot.equip = async () => {};
  body.tick(); assert.equal(body.snapshot().game.self_preservation,null);
  bot.canSeeEntity = () => true;
  body.tick(); assert.equal(body.snapshot().game.self_preservation,'fight');
  body.submit(f.command('stop','stop'));
  await new Promise(resolve=>setImmediate(resolve));
  body.tick(); assert.equal(attacks,0); assert.equal(bot.goal,null);
});

test('an unreachable path retries without abandoning companionship or changing blocks', async () => {
  const f = fixture(); await f.connect();
  f.bot.players.owner.entity.position = {distanceTo:()=>8};
  f.body.submit(f.command('walk','accompany'));
  f.bot.emit('pk_path_failed');
  assert.equal(f.body.snapshot().current?.action,'accompany');
  f.advance(3200); f.body.tick();
  assert.equal(f.bot.goal,'follow');
  f.bot.emit('pk_path_failed');
  f.body.submit(f.command('cancel','stop'));
  f.advance(3200); f.body.tick(); assert.equal(f.bot.goal,null);
});

test('long sessions accept new tasks past 256 receipts and still deduplicate recent commands',async()=>{
  const f=fixture(); await f.connect();
  for (let i=0;i<260;i++) f.body.submit(f.command('msg'+i,'say',{text:'hello'}));
  const command=f.command('walk','follow');
  const receipt=f.body.submit(command);
  assert.equal(receipt.status,'running');
  assert.equal(f.bot.goal,'follow');
  assert.deepEqual(f.body.submit(command),receipt);
});

test('only leased route segments may leave sight, owner logout cancels movement', async () => {
  const f = await pool({allow_survival:true});
  const {bot,body} = f;
  bot.entity.isInWater = false;
  bot.entity.onGround = true;
  bot.time = {timeOfDay:1000};
  bot.blockAt = p => ({name:p.y < 63 ? 'stone':'air', boundingBox:p.y < 63?'block':'empty',position:p});
  bot.players.owner.entity = null;
  bot.emit('physicsTick');
  assert.equal(body.snapshot().game.expedition?.presence, 'online');
  assert.equal(body.submit(f.command('ordinary','return')).status,'failed');
  const leg = {...f.command('leg1','return',{trip:'test_trip',dimension:'overworld',path:[[0,63,0],[1,63,0]]}),owner_stop_revision:0};
  assert.throws(() => body.submit(leg), /trip_not_authorized/);
  body.heartbeat({session_id:leg.session_id,connection_epoch:leg.connection_epoch,trip:'test_trip',stop_revision:0});
  assert.throws(() => body.submit({...leg,params:{...leg.params,trip:'other'}}), /trip_not_authorized/);
  assert.equal(body.submit(leg).status,'running');
  assert.equal(bot.goal,'near');
  delete bot.players.owner;
  body.tick();
  assert.equal(body.current,null);
  assert.equal(bot.goal,null);
  assert.equal(body.receipts.get('leg1').status,'canceled');
  assert.throws(() => body.submit(leg), /owner_stopped_since_snapshot/);
});

test('a leased trip cannot outlive revocation, world change, blocked ground, owner stop or heartbeat loss', async () => {
  for (const reason of ['revoke','dimension','blocked','stop','timeout','death']) {
    const f = await pool({allow_survival:true});
    const {bot,body} = f;
    bot.entity.isInWater = false;
    bot.entity.onGround = true;
    bot.time = {timeOfDay:1000};
    bot.respawn = () => {};
    bot.blockAt = p => ({name:p.y < 63 ? 'stone':'air', boundingBox:p.y < 63?'block':'empty',position:p});
    const leg = {...f.command('test1','return',{trip:'test_trip',dimension:'overworld',path:[[0,63,0],[1,63,0]]}),owner_stop_revision:0};
    const binding = {session_id:leg.session_id,connection_epoch:leg.connection_epoch};
    body.heartbeat({...binding,trip:'test_trip',stop_revision:0});
    bot.players.owner.entity = null;
    assert.equal(body.submit(leg).status,'running');
    if (reason === 'revoke') body.heartbeat({...binding,trip:null});
    if (reason === 'dimension') bot.game.dimension = 'the_nether';
    if (reason === 'blocked') bot.blockAt = () => null;
    if (reason === 'stop') bot.emit('chat','owner','!pk revoke');
    if (reason === 'timeout') f.advance(16000);
    if (reason === 'death') bot.emit('death');
    body.tick();
    assert.equal(bot.goal,null,reason);
    assert.equal(body.current,null,reason);
    assert.equal(body.receipts.get('test1').status,'canceled',reason);
    if (reason === 'timeout') assert.equal(body.binding,null);
    if (reason === 'stop') assert.throws(()=>body.submit({...leg,command_id:'late'}),/owner_stopped/);
  }
});

test('bounded detours walk around walls and over a reversible ledge, without digging', async () => {
  for (const mode of ['wall','ledge','sealed','no_budget','changed']) {
    const f = await pool({allow_survival:true});
    const {bot,body,point} = f;
    bot.entity.isInWater=false;
    bot.entity.onGround=true;
    bot.time={timeOfDay:1000};
    bot.pkGoals.near=p=>p;
    let changed=false;
    bot.blockAt=p=>{
      if (Math.abs(p.z)>2 || p.x<0 || p.x>4) return null;
      const wall = p.x===2 && (mode==='sealed'||mode==='ledge'||(p.z===0 && (mode!=='changed'||changed)));
      const solid = p.y<63 || (wall && p.y<(mode==='ledge'?64:67));
      return {position:p,name:solid?'stone':'air',boundingBox:solid?'block':'empty'};
    };
    const path = [0,1,2,3,4].map(x=>[x,63,0]);
    const cmd={...f.command('around','return',{trip:'trip',dimension:'overworld',path,extra:mode==='no_budget'?0:6}),owner_stop_revision:0};
    body.heartbeat({session_id:cmd.session_id,connection_epoch:cmd.connection_epoch,trip:'trip',stop_revision:0});
    body.submit(cmd);
    if(mode==='changed'){changed=true;body.tick();}
    const visited=[];
    for(let i=0;body.current && i<12;i++){
      assert.ok(bot.goal);
      visited.push(bot.goal);
      bot.entity.position=bot.goal.offset(.5,0,.5);
      bot.emit('physicsTick');
      body.tick();
    }
    const receipt=body.receipts.get(cmd.command_id);
    if (['sealed','no_budget'].includes(mode)) {
      assert.equal(receipt.status,'canceled',mode);
      assert.equal(visited.length,0);
    } else {
      assert.equal(receipt.status,'succeeded',mode);
      assert.ok(visited.some(p=>mode==='ledge'?p.y===64:p.z!==0),mode);
      assert.equal(bot.entity.position.x,4.5);
      assert.ok(receipt.detour_cost>0 && receipt.detour_cost<=6);
    }
  }
});
test('late factory result cannot replace a newer session after lease expiry', async () => {
  const f=fixture(), old=fixture().bot;
  let release;
  f.body.factory=()=>new Promise(resolve=>{release=resolve;});
  const first=f.connect();
  f.advance(16000); f.body.tick();
  f.body.factory=async()=>f.bot;
  await f.connect();
  release(old);
  await assert.rejects(first,/stale_binding/);
  assert.equal(old.quitCalled,true);
  assert.equal(f.body.bot,f.bot);
  assert.equal(f.body.snapshot().status,'connected');
});
