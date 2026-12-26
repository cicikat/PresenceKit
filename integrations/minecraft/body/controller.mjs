import { retryFollow, stepFollow, cancelTrail } from './follow.mjs';
import { randomUUID, createHash } from 'node:crypto';
import { visibleIron, startCollect, stepCollect } from './collect.mjs';
import { CRAFT, JOBS, startJob, visibleTrees } from './survival.mjs';
import { beginDive, diveActive, oxygen, visibleChests, startChest, stepChest } from './water.mjs';
import { HOUSEHOLD,validHousehold } from './household.mjs';
import { observe } from './scene.mjs';
import { penPalette, buildPalette, availableMaterials, validBuildParams, startBuild, stepBuild } from './build.mjs';

const ACTIONS = new Set(['stop', 'follow', 'return', 'pickup', 'defend', 'say', 'collect_iron', 'retrieve_chest', 'approach', 'accompany', 'protect', 'build_house', 'plan_home', 'plan_pen', ...JOBS]);
const HOSTILES = new Set(['creeper', 'witch', 'pillager', 'vindicator', 'bogged', 'zombie_villager', 'phantom', 'zombie', 'husk', 'drowned', 'skeleton', 'stray', 'spider', 'cave_spider', 'silverfish', 'endermite']);
const WALK = new Set(['follow', 'approach', 'return', 'accompany']);
const ID = /^[a-zA-Z0-9_-]{1,64}$/;
const UUID = /^[0-9a-f-]{32,36}$/i;
const RANGED = new Set(['skeleton', 'stray', 'bogged', 'witch', 'pillager']);
const usable = item => item && /_(sword|axe)$/.test(item.name)
  && Number.isFinite(item.maxDurability) && item.maxDurability - item.durabilityUsed >= 8;

function nearby(bot) {
  if (!bot.entity?.position) return [];
  return Object.values(bot.entities || {})
    .filter(e => e.type !== 'player' && e.isValid !== false && e.position && HOSTILES.has(e.name))
    .map(entity => ({entity, distance:entity.position.distanceTo(bot.entity.position)}))
    .filter(t => t.distance < 12).sort((a,b) => a.distance - b.distance);
}

// Only consider loaded, walkable lanes. Reward solid cover between the endpoint and a shooter.
function escapeRoute(bot, owner, threats, blocked) {
  const start = bot.entity.position.floored();
  const air = p => ['air','cave_air'].includes(bot.blockAt(p)?.name);
  const safe = p => {
    const floor = bot.blockAt(p.offset(0,-1,0));
    return floor?.boundingBox === 'block' && !['magma_block','cactus','campfire','soul_campfire','powder_snow'].includes(floor.name)
      && air(p) && air(p.offset(0,1,0));
  };
  let best = null, score = -Infinity;
  for (const [dx,dz] of [[-1,0],[1,0],[0,1],[0,-1],[-1,1],[-1,-1],[1,1],[1,-1]]) {
    for (let n=1; n<=5; n++) {
      const p = start.offset(dx*n,0,dz*n);
      if (!safe(p) || (dx && dz && (!safe(p.offset(-dx,0,0)) || !safe(p.offset(0,0,-dz))))) break;
      const gap = Math.min(...threats.map(t=>p.distanceTo(t.entity.position)));
      if (gap < threats[0].distance - 0.25) break;
      if (blocked && blocked.distanceTo(p) < 2) continue;
      if (gap <= threats[0].distance + 0.5 || p.distanceTo(owner.position)>31) continue;
      const danger = threats[0].entity.position;
      let cover = 0;
      for (let i=1; i<Math.min(6,gap); i++) {
        const wall = p.offset(Math.round((danger.x-p.x)*i/gap),1,Math.round((danger.z-p.z)*i/gap));
        if (bot.blockAt(wall)?.boundingBox === 'block') { cover = 4; break; }
      }
      const value = gap + cover - 0.15*p.distanceTo(owner.position);
      if (value > score) { best = p; score = value; }
    }
  }
  return best;
}

export class Fault extends Error {
  constructor(code, status = 409) { super(code); this.status = status; }
}
export function strict(value, allowed) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(k => !allowed.includes(k))) throw new Fault('invalid_fields', 422);
}
export class Body {
  constructor(factory, { now = () => Date.now(), leaseMs = 15000 } = {}) {
    this.factory = factory; this.now = now; this.leaseMs = leaseMs;
    this.bot = null; this.binding = null; this.status = 'disconnected';
    this.epoch = randomUUID(); this.receipts = new Map(); this.events = [];
    this.sequence = 0; this.current = null; this.error = null;
    this.localStopRevision = 0;
    this.localStopReason = null;
  }
  async connect(input) {
    strict(input, ['session_id', 'host', 'port', 'version', 'username', 'auth', 'owner_uuid', 'allow_defend']);
    if (input.allow_defend !== undefined && typeof input.allow_defend !== 'boolean') throw new Fault('invalid_connection', 422);
    if (input.auth === 'offline' && !/^[A-Za-z0-9_]{1,16}$/.test(input.username || '')) throw new Fault('invalid_connection', 422);
    if (!ID.test(input.session_id || '') || typeof input.host !== 'string' || !input.host || input.host.length > 253 || !Number.isInteger(input.port) || input.port < 1 || input.port > 65535 || typeof input.version !== 'string' || !/^[0-9.]{3,20}$/.test(input.version) || typeof input.username !== 'string' || !input.username || input.username.length > 128 || !['offline', 'microsoft'].includes(input.auth) || !UUID.test(input.owner_uuid || '')) throw new Fault('invalid_connection', 422);
    if (this.binding) throw new Fault('body_already_bound');
    this.epoch = randomUUID(); this.receipts.clear(); this.events = []; this.sequence = 0;
    this.localStopRevision = 0;
    this.localStopReason = null;
    this.paused = false;
    this.binding = { allowDefend: input.allow_defend === true, session: input.session_id, owner: input.owner_uuid.replaceAll('-', '').toLowerCase(), lease: this.now() + this.leaseMs };
    this.status = 'connecting'; this.error = null;
    try {
      const bot = await this.factory(input);
      this.bot = bot;
      const live = () => this.bot === bot && this.binding;
      this.swings = new Map();
      bot.on('entitySwingArm', e => {
        if (!live() || !e || e===bot.entity || e.type!=='player') return;
        if (this.swings.size >= 64) this.swings.clear();
        this.swings.set(e.id,this.now());
      });
      let sample = null, floating = false;
      this.movingUntil = 0;
      // Runs after pathfinder, even when there is no movement job or an owner has stopped it.
      const monitorWaterAndMotion = () => {
        if (!live() || this.status !== 'connected' || !bot.entity || !(bot.health > 0)) return;
        const now = this.now();
        if (now > this.binding.lease) return;
        const inWater = Boolean(bot.entity.isInWater && !bot.vehicle);
        const diving = diveActive(this);
        if (inWater && this.current && oxygen(bot) <= 8) this.halt('dive_aborted');
        if (inWater || floating) bot.setControlState('jump', inWater && !diving);
        floating = inWater;
        const player = this.owner();
        if (!player) {
          sample = null;
          this.movingUntil = 0;
        } else if (!sample || sample.player !== player || now - sample.at >= 400) {
          const { x, z } = player.position;
          if (sample?.player === player && Math.hypot(x - sample.x, z - sample.z) >= 0.6)
            this.movingUntil = now + 1600;
          sample = { x, z, player, at: now };
        }
      };
      // Plugins may be injected after createBot returns. Attach on first spawn
      // so the last word on surfacing belongs to the reflex, even after respawn.
      bot.once('spawn', () => { if (live()) bot.on('physicsTick', monitorWaterAndMotion); });
      bot.on('spawn', () => {
        if (!live()) return;
        this.status = 'connected';
        sample = null; this.movingUntil = 0; floating = false;
      });
      bot.on('end', () => { if (live()) { this.halt('connection_lost'); this.bot = null; this.status = 'disconnected'; this.binding = null; } });
      bot.on('error', () => { if (live()) this.error = 'connection_error'; });
      bot.on('kicked', () => { if (live()) this.error = 'server_kicked'; });
      bot.on('death', () => {
        if (!live() || this.status === 'respawning') return;
        this.status = 'respawning';
        this.halt('bot_died');
        bot.respawn();
      });
      bot.on('pk_path_failed', () => {
        if (!live()) return;
        if (this.reflex) {
          this.reflex.avoidFight = true;
          this.reflex.blocked = this.reflex.destination;
          bot.pathfinder.setGoal(null);
        } else if (!retryFollow(this)) this.halt('path_unavailable');
      });
      bot.on('itemDrop', entity => {
        const s = this.current?.collect;
        if (!live() || !s || !s.changed || s.existingItems.has(String(entity.id)) || s.eligibleItems.size >= 16) return;
        if (entity.getDroppedItem?.()?.name === 'raw_iron' && entity.position.distanceTo(s.targets[s.index]) <= 2) s.eligibleItems.add(entity.id);
      });
      bot.on('playerCollect', (collector, collected) => {
        if (live() && collector === bot.entity && this.current?.collect?.eligibleItems.has(collected.id)) this.current.collect.pickupSeen = true;
        if (!live() || collector !== bot.entity || this.current?.action !== 'pickup' || this.current.params.entity_id !== collected.id) return;
        const id = this.current.command_id; this.halt('collected');
        Object.assign(this.receipts.get(id), { status: 'succeeded', error: null });
      });
      const receive = (sender, message) => {
        if (!live() || typeof sender !== 'string' || typeof message !== 'string' || !message.trim()) return;
        const uuid = sender.replaceAll('-', '').toLowerCase();
        if (uuid === bot.player?.uuid?.replaceAll('-', '').toLowerCase()) return;
        if (uuid !== this.binding.owner) return;
        // Emergency stop is local and never waits for the backend or a model.
        if (['!pk stop', '停下', '停止', '取消计划', '!pk cancel'].includes(message.trim())) {
          this.events.length = 0; // Do not replay pending requests after an explicit stop.
          this.localStopRevision++; this.localStopReason = "owner_stop"; this.halt('owner_stop');
        }
        if (this.events.length >= 100) this.events.shift();
        this.events.push({ seq: ++this.sequence, text: message.slice(0, 500), occurred_at: this.now() });
      };
      // Modern Java chat carries the sender UUID independently of display formatting.
      if (bot._client && Number(input.version.split('.')[1]) >= 19) {
        bot._client.on('playerChat', ({sender, plainMessage}) => receive(sender, plainMessage));
      } else {
        bot.on('chat', (name, message) => {
          if (name !== bot.username) receive(bot.players?.[name]?.uuid, message);
        });
      }
      return this.snapshot();
    } catch (e) { this.binding = null; this.bot = null; this.status = 'disconnected'; throw e instanceof Fault ? e : new Fault('connection_failed', 503); }
  }
  check(input) {
    if (!this.binding || input.session_id !== this.binding.session || input.connection_epoch !== this.epoch) throw new Fault('stale_binding');
    if (this.now() > this.binding.lease) { this.disconnect('lease_expired'); throw new Fault('lease_expired'); }
  }
  heartbeat(input) {
    strict(input, ['session_id', 'connection_epoch']); this.check(input);
    this.binding.lease = this.now() + this.leaseMs; return this.snapshot();
  }
  owner() {
    return Object.values(this.bot?.players || {}).find(p => (p.uuid || '').replaceAll('-', '').toLowerCase() === this.binding?.owner)?.entity || null;
  }
  snapshot() {
    const bot = this.bot; const owner = this.owner();
    // Internal physics checks also call snapshot. Do not scan chunks each frame.
    if (bot && this.status === 'connected' && (this.treeEpoch !== this.epoch || this.now() >= this.treeRefresh)) {
      this.trees = visibleTrees(bot).slice(0, 4).map(b => ({name: b.name, position: b.position}));
      this.treeEpoch = this.epoch;
      this.treeRefresh = this.now() + 1500;
    }
    const position = p => p ? { x: Math.round(p.x * 10) / 10, y: Math.round(p.y * 10) / 10, z: Math.round(p.z * 10) / 10 } : null;
    return {
      protocol_version: 1, connection_epoch: this.epoch, status: this.status,
      session_id: this.binding?.session || null, observed_at: this.now(), error: this.error,
      owner_stop_revision: this.localStopRevision, local_stop_reason: this.localStopReason,
      bot_uuid: bot?.player?.uuid || bot?.players?.[bot?.username]?.uuid || bot?.entity?.uuid || null,
      game: bot && this.status === 'connected' ? {
        ...observe(this), pen_palette:penPalette(bot), build_palette: buildPalette(bot),
        time_of_day: bot.time?.timeOfDay ?? null,
        dimension: bot.game?.dimension || 'unknown', position: position(bot.entity?.position),
        health: bot.health ?? null, food: bot.food ?? null, owner_visible: Boolean(owner),
        owner_moving: Boolean(owner && this.now() < this.movingUntil),
        in_water: Boolean(bot.entity?.isInWater), oxygen: oxygen(bot) ?? null,
        diving: Boolean(this.current?.dive), visible_water_chests: visibleChests(bot).length,
        owner_distance: owner && bot.entity?.position ? Math.round(owner.position.distanceTo(bot.entity.position) * 10) / 10 : null,
        inventory: (bot.inventory?.items() || []).slice(0, 36).map(i => ({ name: i.name, count: i.count })),
        self_preservation: this.reflex?.mode || null,
        threats: nearby(bot).slice(0, 8).map(({entity, distance}) => ({ id: entity.id, name: entity.name, distance: Math.round(distance * 10) / 10 })),
        dropped_items: Object.values(bot.entities || {}).filter(e => ['item', 'Item'].includes(e.name) && bot.entity?.position && e.position.distanceTo(bot.entity.position) <= 8).slice(0, 8).map(e => ({ entity_id: e.id, name:e.getDroppedItem?.()?.name, count:e.getDroppedItem?.()?.count })),
        build_materials: availableMaterials(bot),
        visible_trees: (this.trees || []).map(t => ({name: t.name, ...position(t.position)})),
        visible_iron: visibleIron(bot).map(b => ({x: b.position.x, y: b.position.y, z: b.position.z})),
        terrain: 'local_loaded_only'
      } : null,
      current: this.current ? { command_id: this.current.command_id, action: this.current.action,
        stage: this.reflex?.mode || this.current.route?.stage || this.current.chest?.stage || this.current.job?.stage || this.current.collect?.stage || this.current.build?.stage, collected: this.current.collect?.collected,
        placed: this.current.build?.index, total: this.current.build?.all.length } : null,
      receipts: [...this.receipts.values()].slice(-30).map(({ digest, ...r }) => r),
      event_seq: this.sequence
    };
  }
  halt(reason = 'canceled') {
    cancelTrail(this);
    this.reflex = null;
    if (['owner_stop', 'bot_died', 'command_expired', 'unsafe_or_owner_lost'].includes(reason)) this.paused = true;
    if (reason === 'bot_died' || (this.current && ['unsafe_or_owner_lost', 'path_unavailable', 'low_health', 'dive_aborted'].includes(reason))) {
      this.localStopRevision++;
      this.localStopReason = reason;
    }
    const bot = this.bot;
    if (bot?.pathfinder?.movements) bot.pathfinder.movements.maxDropDown = 1;
    if (bot) { bot.pkBuildOrigin = null; bot.stopDigging?.(); bot.pvp?.stop(); bot.pathfinder?.setGoal(null); bot.clearControlStates?.(); }
    if (this.current) this.finish(this.current.command_id, this.current.changedTerrain || this.current.chest?.changed || this.current.job?.changed || this.current.collect?.changed || this.current.build?.changed ? 'outcome_unknown' : 'canceled', reason);
  }
  finish(id, status, error = null) {
    const r = this.receipts.get(id); if (!r || r.status !== 'running') return;
    Object.assign(r, { status, error, finished_at: this.now() });
    if (this.current?.command_id === id) this.current = null;
  }
  disconnect(reason = 'disconnected') {
    this.halt(reason); const bot = this.bot; this.bot = null; this.binding = null;
    this.status = 'disconnected'; bot?.quit?.(); return this.snapshot();
  }
  submit(input) {
    strict(input, ['session_id', 'connection_epoch', 'command_id', 'action', 'expires_at', 'params', 'owner_stop_revision']);
    this.check(input);
    if (!ID.test(input.command_id || '') || !ACTIONS.has(input.action) || !Number.isFinite(input.expires_at) || input.expires_at <= this.now() || input.expires_at > this.now() + 120000) throw new Fault('invalid_command', 422);
    if (input.action !== 'stop' && input.owner_stop_revision !== undefined && input.owner_stop_revision !== this.localStopRevision) throw new Fault('owner_stopped_since_snapshot');
    const p = input.params || {};
    if (HOUSEHOLD.includes(input.action)) {
      strict(p,Object.keys(p));
      if (!validHousehold(input.action,p)) throw new Fault('invalid_household',422);
    } else if (input.action === 'follow') {
      strict(p, ['trail']);
      if (p.trail !== undefined && typeof p.trail !== 'boolean') throw new Fault('invalid_params', 422);
    } else strict(p, input.action === 'craft' ? ['item'] : input.action === 'say' ? ['text'] : input.action === 'pickup' ? ['entity_id'] : input.action === 'collect_iron' ? ['count', 'radius'] : ['build_house','plan_home','plan_pen'].includes(input.action) ? ['design','site'] : []);
    if (['protect','defend'].includes(input.action) && !this.binding.allowDefend) throw new Fault('capability_disabled');
    if (input.action === 'craft' && !CRAFT.has(p.item) && !penPalette(this.bot).includes(p.item)) throw new Fault('invalid_recipe', 422);
    if (['build_house','plan_home','plan_pen'].includes(input.action) && (!validBuildParams(p,this.bot,input.action==='plan_pen') ||
        (input.action==='build_house' && !p.site))) throw new Fault('invalid_build', 422);
    if (input.action === 'collect_iron' && (!Number.isInteger(p.count) || p.count < 1 || p.count > 8 || !Number.isInteger(p.radius) || p.radius < 1 || p.radius > 8)) throw new Fault('invalid_collection', 422);
    if (input.action === 'say' && (typeof p.text !== 'string' || !p.text.trim() || p.text.length > 240 || /[\r\n\u0000-\u001f]/.test(p.text) || p.text.trimStart().startsWith('/'))) throw new Fault('invalid_chat', 422);
    if (input.action === 'pickup' && !Number.isInteger(p.entity_id)) throw new Fault('invalid_pickup', 422);
    const digest = createHash('sha256').update(JSON.stringify({ action: input.action, params: p })).digest('hex');
    const old = this.receipts.get(input.command_id);
    if (old) { if (old.digest !== digest) throw new Fault('command_conflict'); return { ...old, digest: undefined }; }
    if (input.action !== 'stop' && this.status !== 'connected') throw new Fault('not_spawned');
    const changeTask = WALK.has(this.current?.action) && (WALK.has(input.action)
      || JOBS.includes(input.action) || ['plan_home','plan_pen','build_house','collect_iron','retrieve_chest','pickup'].includes(input.action));
    if (!['stop', 'say'].includes(input.action) && (this.reflex || (this.current && !changeTask))) throw new Fault('body_busy');
    if (this.receipts.size >= 256) {
      if (input.action === 'stop') { this.halt('owner_stop'); return { command_id: input.command_id, action: 'stop', status: 'succeeded', accepted_at: this.now(), error: null, event_seq: this.sequence }; }
      throw new Fault('receipt_limit');
    }
    if (changeTask) this.halt('owner_task');
    const receipt = { command_id: input.command_id, action: input.action, status: 'running', accepted_at: this.now(), error: null, digest };
    this.receipts.set(input.command_id, receipt);
    if (input.action === 'stop') {
      receipt.event_seq = this.sequence;
      this.halt('owner_stop'); this.finish(input.command_id, 'succeeded');
    }
    else if (input.action === 'say') {
      this.bot.chat(p.text); this.finish(input.command_id, 'succeeded');
    } else {
      this.paused = false;
      this.current = { ...input, params: p, started_at: this.now() };
      try { this.begin(this.current); } catch (e) {
        const code = e instanceof Fault || /^build_[a-z_]+$/.test(e.message) ? e.message : 'execution_failed';
        this.halt(code); receipt.status = 'failed'; receipt.error = code;
      }
    }
    return { ...receipt, digest: undefined };
  }
  begin(command) {
    const bot = this.bot; const owner = this.owner();
    if (!owner || !bot.entity) throw new Fault('owner_not_nearby');
    if (!WALK.has(command.action)
        && owner.position.distanceTo(bot.entity.position) > 32) throw new Fault('owner_not_nearby');
    if (!(bot.health > 0)) throw new Fault('bot_died');
    if (['follow','accompany','protect'].includes(command.action)) {
      command.followOwner = owner;
      command.dimension = bot.game?.dimension;
      // Pathfinder measures feet to solid floor, including the support block.
      if (bot.pathfinder.movements) bot.pathfinder.movements.maxDropDown = 4;
    }
    if (command.action === 'follow') bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 3), true);
    if (command.action === 'accompany') bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 2.5), true);
    if (command.action === 'approach') bot.pathfinder.setGoal(bot.pkGoals.near(owner.position, 1.5));
    if (command.action === 'return') bot.pathfinder.setGoal(bot.pkGoals.near(owner.position, 2));
    if (['defend', 'protect'].includes(command.action)) {
      const weapon = bot.inventory.items().find(usable);
      if (!weapon) throw new Fault('weapon_unavailable');
      command.defendReady = false;
      Promise.resolve().then(() => {
        if (this.current === command && this.bot === bot) return bot.equip(weapon, 'hand');
      }).then(() => {
        if (this.current === command && this.bot === bot) command.defendReady = true;
      }).catch(() => {
        if (this.current === command && this.bot === bot) {
          this.halt('equip_failed'); Object.assign(this.receipts.get(command.command_id), {status: 'failed', error: 'equip_failed'});
        }
      });
    }
    if (command.action === 'collect_iron') {
      try { startCollect(this, command); } catch (e) { throw new Fault(['no_visible_iron', 'pickaxe_unavailable'].includes(e.message) ? e.message : 'collection_unavailable'); }
    }
    if (JOBS.includes(command.action)) startJob(this, command);
    if (command.action === 'retrieve_chest' && !startChest(this, command)) throw new Fault('chest_unavailable');
    if (['plan_home','plan_pen','build_house'].includes(command.action)) startBuild(this, command);
    if (command.action === 'pickup') {
      const entity = bot.entities[command.params.entity_id];
      if (!entity || !['item', 'Item'].includes(entity.name) || entity.position.distanceTo(bot.entity.position) > 8 || bot.inventory.emptySlotCount() <= 0) throw new Fault('pickup_unavailable');
      // Explicit entity selection is required; ownership cannot be inferred from a dropped item.
      if (bot.entity.isInWater && entity.position.y < bot.entity.position.y - 0.8) {
        if (!beginDive(this, command, entity.position)) throw new Fault('unsafe_dive');
      } else bot.pathfinder.setGoal(bot.pkGoals.near(entity.position, 0));
    }
  }
  respond(c, owner) {
    const bot = this.bot, now = this.now();
    const guard = ['protect','defend'].includes(c?.action);
    const threats = nearby(bot).filter(({entity,distance}) =>
      distance <= (RANGED.has(entity.name) ? 11 : 6)
      && (!bot.canSeeEntity || bot.canSeeEntity(entity)));
    const previous = this.reflex;
    if (!threats.length || bot.entity.isInWater || !(bot.health > 0)) {
      if (!previous) return false;
      if (!threats.length && previous.mode !== 'fight' && now < previous.until && !bot.entity.isInWater) return true;
      bot.pvp.stop(); bot.pathfinder.setGoal(null);
      this.reflex = null;
      if (c && WALK.has(c.action) && bot.health > 0) this.begin(c);
      return false;
    }
    const {entity, distance} = threats[0];
    const weapon = usable(bot.heldItem) ? bot.heldItem : bot.inventory.items().find(usable);
    if (previous?.mode === 'fight' && (guard ? c.defendReady : previous.ready) && bot.heldItem && !usable(bot.heldItem)) {
      previous.avoidFight = true;
    }
    const fight = this.binding.allowDefend && weapon && bot.health > 10
      && threats.length === 1 && !['creeper','witch','vindicator'].includes(entity.name)
      && distance <= (guard ? 6 : 4) && (!guard || entity.position.distanceTo(owner.position) <= 6)
      && owner.position.distanceTo(bot.entity.position) <= 32 && !previous?.avoidFight;
    const mode = fight ? 'fight' : 'retreat';
    if (previous?.mode !== mode) {
      cancelTrail(this);
      bot.pvp.stop(); bot.pathfinder.setGoal(null);
      if (c) c.followingOwner = false;
      this.reflex = {mode, next:0, ready:guard || usable(bot.heldItem), avoidFight:previous?.avoidFight};
    }
    const state = this.reflex;
    state.until = now + 1600;
    if (!fight) {
      if (now >= state.next) {
        state.next = now + 750;
        const route = escapeRoute(bot, owner, threats, state.blocked);
        state.destination = route;
        bot.pathfinder.setGoal(route ? bot.pkGoals.near(route, 0) : null);
      }
    } else if (guard ? c.defendReady : state.ready) {
      if (bot.pvp.target !== entity) bot.pvp.attack(entity);
    } else if (!guard && !state.equipping) {
      state.equipping = true;
      Promise.resolve().then(() => {
        if (this.reflex === state) return bot.equip(weapon, 'hand');
      }).then(() => { state.ready = true; }).catch(() => { state.avoidFight = true; });
    }
    return true;
  }

  tick() {
    if (this.binding && this.now() > this.binding.lease) return this.disconnect('lease_expired');
    const c = this.current; if (!this.bot || this.status !== 'connected') return;
    const bot = this.bot; const owner = this.owner();
    if (!c) {
      if (!this.paused && bot.health > 0 && owner && bot.entity && owner.position.distanceTo(bot.entity.position) <= 32) this.respond(null, owner);
      else if (this.reflex) this.halt('unsafe_or_owner_lost');
      return;
    }
    if (!(bot.health > 0)) return this.halt('bot_died');
    if (this.now() >= c.expires_at) return this.halt('command_expired');
    if (!owner || !bot.entity || (!WALK.has(c.action)
        && owner.position.distanceTo(bot.entity.position) > 32)) return this.halt('unsafe_or_owner_lost');
    if ((WALK.has(c.action) || ['protect', 'defend'].includes(c.action)) && this.respond(c, owner)) return;
    if (['follow','accompany','protect'].includes(c.action) && (c.action !== 'protect' || c.followingOwner))
      stepFollow(this, c, owner);
    if (c.action === 'return' && owner.position.distanceTo(bot.entity.position) <= 2.5) { this.halt('arrived'); const r = this.receipts.get(c.command_id); r.status = 'succeeded'; r.error = null; }
    if (c.action === 'approach' && owner.position.distanceTo(bot.entity.position) <= 2) { this.halt('arrived'); const r = this.receipts.get(c.command_id); r.status = 'succeeded'; r.error = null; }
    if (c.action === 'pickup' && !bot.entities[c.params.entity_id]) { this.halt('item_disappeared'); const r = this.receipts.get(c.command_id); r.status = 'outcome_unknown'; }
    if (c.action === 'collect_iron') stepCollect(this, c);
    if (c.chest) void stepChest(this, c).catch(() => { if (this.current === c) this.halt('chest_unavailable'); });
    if (c.job && (c.job.dimension !== bot.game.dimension || this.snapshot().game.threats.length)) return this.halt('job_unsafe');
    if (c.build) stepBuild(this, c);
    if (c.action === 'protect' && c.defendReady && !c.followingOwner) {
      bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 2.5), true);
      c.followingOwner = true;
    }
  }
}
