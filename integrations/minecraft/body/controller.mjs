import { frontiers, presence, sampleGround, expedition, validLeg, walkLeg } from './expedition.mjs';
import { watchWork } from './cooperation.mjs';
import { createSurvival, observeSurvival, rememberStep, tend, interruptCare, defend, releaseGuard,
  weaponFor, allowedSites, visible, urgent, protectSite } from './autonomy.mjs';
import { retryFollow, stepFollow, cancelTrail } from './follow.mjs';
import { randomUUID, createHash } from 'node:crypto';
import { visibleIron, startCollect, stepCollect } from './collect.mjs';
import { CRAFT, JOBS, startJob, visibleTrees } from './survival.mjs';
import { beginDive, diveActive, oxygen, visibleChests, startChest, stepChest } from './water.mjs';
import { HOUSEHOLD,validHousehold } from './household.mjs';
import { observe, daylight } from './scene.mjs';
import { penPalette, buildPalette, availableMaterials, validBuildParams, startBuild, stepBuild } from './build.mjs';

const ACTIONS = new Set(['stop', 'follow', 'return', 'pickup', 'defend', 'say', 'collect_iron', 'retrieve_chest', 'approach', 'accompany', 'protect', 'build_house', 'plan_home', 'plan_pen', ...JOBS]);
const HOSTILES = new Set(['creeper', 'witch', 'wither_skeleton', 'blaze', 'piglin_brute', 'ravager', 'warden', 'evoker', 'vex', 'guardian', 'ghast', 'pillager', 'vindicator', 'bogged', 'zombie_villager', 'phantom', 'zombie', 'husk', 'drowned', 'skeleton', 'stray', 'spider', 'cave_spider', 'silverfish', 'endermite']);
const WALK = new Set(['follow', 'approach', 'return', 'accompany']);
const ID = /^[a-zA-Z0-9_-]{1,64}$/;
const UUID = /^[0-9a-f-]{32,36}$/i;
const RANGED = new Set(['skeleton', 'stray', 'bogged', 'witch', 'pillager', 'guardian', 'blaze', 'ghast']);
const usable = item => item && /_(sword|axe)$/.test(item.name)
  && Number.isFinite(item.maxDurability) && item.maxDurability - item.durabilityUsed >= 8;

// Stop immediately before a new route is installed. The plugin's graceful
// stop can otherwise clear that new route when its path_stop timer expires.
function stopCombat(bot) {
  if (bot.pvp?.forceStop) bot.pvp.forceStop();
  else bot.pvp?.stop();
}

function nearby(bot) {
  if (!bot.entity?.position) return [];
  return Object.values(bot.entities || {})
    .filter(e => e.type !== 'player' && e.isValid !== false && e.position && (HOSTILES.has(e.name)
      || (e.name==='enderman' && e.metadata?.[bot.registry?.entitiesByName?.enderman?.metadataKeys?.indexOf('creepy')]===true)))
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
export const CONNECT_FIELDS = Object.freeze(['session_id', 'host', 'port', 'version', 'username', 'auth', 'owner_uuid', 'allow_defend', 'allow_survival', 'protected_sites', 'recover_drops']);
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
    strict(input, CONNECT_FIELDS);
    if ((input.allow_survival !== undefined && typeof input.allow_survival !== 'boolean')
        || (input.recover_drops !== undefined && typeof input.recover_drops !== 'boolean')
        || !allowedSites(input.protected_sites)) throw new Fault('invalid_connection', 422);
    if (input.allow_defend !== undefined && typeof input.allow_defend !== 'boolean') throw new Fault('invalid_connection', 422);
    if (input.auth === 'offline' && !/^[A-Za-z0-9_]{1,16}$/.test(input.username || '')) throw new Fault('invalid_connection', 422);
    if (!ID.test(input.session_id || '') || typeof input.host !== 'string' || !input.host || input.host.length > 253 || !Number.isInteger(input.port) || input.port < 1 || input.port > 65535 || typeof input.version !== 'string' || !/^[0-9.]{3,20}$/.test(input.version) || typeof input.username !== 'string' || !input.username || input.username.length > 128 || !['offline', 'microsoft'].includes(input.auth) || !UUID.test(input.owner_uuid || '')) throw new Fault('invalid_connection', 422);
    if (this.binding) throw new Fault('body_already_bound');
    this.epoch = randomUUID(); this.receipts.clear(); this.events = []; this.sequence = 0;
    this.localStopRevision = 0;
    this.localStopReason = null;
    this.survival = createSurvival(input);
    this.offers = new WeakMap();
    this.pickups = [];
    this.paused = false;
    this.binding = { steps:[], seq:0, allowDefend: input.allow_defend === true, session: input.session_id, owner: input.owner_uuid.replaceAll('-', '').toLowerCase(), lease: this.now() + this.leaseMs };
    this.status = 'connecting'; this.error = null;
    const binding = this.binding;
    try {
      const bot = await this.factory(input);
      if (this.binding !== binding || this.now() > binding.lease) {
        bot.on('error', () => {});
        bot.quit?.();
        throw new Fault('stale_binding');
      }
      this.bot = bot;
      bot.on('playerLeft', player => {
        if (this.bot !== bot || !this.binding || player.uuid?.replaceAll('-', '').toLowerCase() !== this.binding.owner) return;
        this.binding.left = true;
        if (this.current?.params.trip) this.halt('unsafe_or_owner_lost');
      });
      bot.on('entitySleep', e => {
        if (this.bot!==bot || !e || e!==this.owner()) return;
        this.survival.sleepingOwner=e;
        if (this.survival.enabled && !this.paused && bot.game?.dimension==='overworld' && e.position?.floored) {
          const p=e.position.floored();
          const furnished=observe(this).nearby_blocks?.some(b=>
            ['chest','crafting_table','furnace'].includes(b.name) && Math.hypot(b.x-p.x,b.y-p.y,b.z-p.z)<9);
          if (furnished) {
            this.survival.base={dimension:bot.game.dimension,x:p.x,y:p.y,z:p.z};
            protectSite(this,p);
          }
        }
      });
      bot.on('entityWake', e => {
        if (this.bot===bot && e===this.survival.sleepingOwner) this.survival.sleepingOwner=null;
      });
      bot.on('entityHurt', entity => {
        if (this.bot === bot && entity === bot.entity && !this.paused && this.status === 'connected') this.tick();
        if (this.bot === bot && entity === this.owner()) this.survival.hurtUntil = this.now()+4000;
      });
      const live = () => this.bot === bot && this.binding;
      this.swings = new Map();
      watchWork(this,bot,live);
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
        sampleGround(this);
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
          rememberStep(this,player);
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
        if (this.status==='respawning' && this.survival.enabled && this.localStopReason==='bot_died' &&
            !this.survival.stopped) this.paused=false;
        this.status = 'connected';
        sample = null; this.movingUntil = 0; floating = false;
      });
      bot.on('end', () => { if (live()) { this.halt('connection_lost'); this.bot = null; this.status = 'disconnected'; this.binding = null; } });
      bot.on('error', () => { if (live()) this.error = 'connection_error'; });
      bot.on('kicked', () => { if (live()) this.error = 'server_kicked'; });
      bot.on('death', () => {
        if (!live() || this.status === 'respawning') return;
        if (this.survival.recover && !this.paused && bot.entity?.position) {
          this.survival.loss = {dimension:bot.game.dimension, at:this.now(), pos:bot.entity.position.clone(),
            items:new Set(bot.inventory.items().map(i=>i.name)), ids:new Set()};
        }
        this.binding.lastCell = null;
        this.status = 'respawning';
        this.halt('bot_died');
        bot.respawn();
      });
      bot.on('pk_path_failed', () => {
        if (!live()) return;
        if (this.survival.care) { this.survival.care.finish(false); return; }
        if (this.reflex) {
          this.reflex.avoidFight = true;
          this.reflex.blocked = this.reflex.destination;
          this.reflex.destination = null;
          bot.pathfinder.setGoal(null);
        } else if (this.current?.params.trip) {
          this.current.retry=true;
          bot.pathfinder.setGoal(null);
        } else if (!retryFollow(this)) this.halt('path_unavailable');
      });
      bot.on('itemDrop', entity => {
        const loss = this.survival.loss;
        const owner = this.owner();
        if (live() && this.survival.recover && !this.paused && owner && entity.name === 'item'
            && this.current?.action !== 'give' && !this.offers.has(entity)
            && entity.position.distanceTo(owner.position) <= 2.5
            && entity.position.distanceTo(bot.entity.position) > 1.2) {
          this.offers.set(entity, this.now());
        }
        if (live() && loss && this.now()-loss.at<2500 && loss.ids.size<40
            && bot.game.dimension===loss.dimension && entity.position.distanceTo(loss.pos)<3
            && loss.items.has(entity.getDroppedItem?.()?.name)) loss.ids.add(entity.id);
        const s = this.current?.collect;
        if (!live() || !s || !s.changed || s.existingItems.has(String(entity.id)) || s.eligibleItems.size >= 16) return;
        if (entity.getDroppedItem?.()?.name === 'raw_iron' && entity.position.distanceTo(s.targets[s.index]) <= 2) s.eligibleItems.add(entity.id);
      });
      bot.on('playerCollect', (collector, collected) => {
        if (live() && collector === bot.entity) {
          const care = this.survival.care;
          if (care?.mode === 'pickup' && care.target === collected) care.finish(true);
          const item = collected.getDroppedItem?.();
          if (item?.name) {
            this.pickups.push({name:item.name, entity_id:collected.id, at:this.now(), dimension:bot.game?.dimension,
              near_owner_drop:this.offers.has(collected)});
            this.pickups = this.pickups.slice(-6);
          }
        }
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
        if (['!pk stop', '!pk revoke', '停下', '停止', '取消计划', '!pk cancel'].includes(message.trim())) {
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
    } catch (e) {
      if (this.binding === binding) this.disconnect('connection_failed');
      throw e instanceof Fault ? e : new Fault('connection_failed', 503);
    }
  }
  check(input) {
    if (!this.binding || input.session_id !== this.binding.session || input.connection_epoch !== this.epoch) throw new Fault('stale_binding');
    if (this.now() > this.binding.lease) { this.disconnect('lease_expired'); throw new Fault('lease_expired'); }
  }
  heartbeat(input) {
    strict(input, ['session_id', 'connection_epoch','protected_sites','trip','stop_revision']); this.check(input);
    if (!allowedSites(input.protected_sites)) throw new Fault('invalid_fields',422);
    if (input.protected_sites !== undefined) this.survival.sites = input.protected_sites;
    if (input.trip === null) {
      this.binding.trip = null;
      if (this.current?.params.trip) this.halt('unsafe_or_owner_lost');
    } else if (input.trip !== undefined) {
      if (!this.survival.enabled || typeof input.trip !== 'string' || !ID.test(input.trip)) throw new Fault('invalid_trip',422);
      if (input.stop_revision === this.localStopRevision && ['online','visible'].includes(presence(this)))
        this.binding.trip = input.trip;
    }
    this.binding.lease = this.now() + this.leaseMs;
    // A live journey continues through heartbeats without stopping mid-dig.
    const c=this.current;
    if (c?.automatic && c.action==='accompany' && c.expires_at>this.now())
      c.expires_at=Math.max(c.expires_at,this.binding.lease);
    const view = this.snapshot();
    if (view.game && !c && this.survival.enabled) view.game.expedition.rays = frontiers(this.bot);
    return view;
  }
  owner() {
    return Object.values(this.bot?.players || {}).find(p => (p.uuid || '').replaceAll('-', '').toLowerCase() === this.binding?.owner)?.entity || null;
  }
  drops(owner) {
    const bot = this.bot;
    return Object.values(bot.entities || {}).filter(e => ['item','Item'].includes(e.name) && e.isValid !== false &&
      bot.entity?.position && e.position.distanceTo(bot.entity.position) <= 8).map(e => {
      const item = e.getDroppedItem?.(), p = e.position.floored?.();
      const age = this.now() - this.offers.get(e);
      const offered = Boolean(owner && item && age >= 500 && age < 15000 && p && visible(bot,e)
        && e.position.distanceTo(owner.position) <= 5 && bot.blockAt(p)?.name === 'air'
        && bot.blockAt(p.offset(0,1,0))?.name === 'air'
        && bot.blockAt(p.offset(0,-1,0))?.boundingBox === 'block'
        && !/magma|cactus|campfire|powder_snow/.test(bot.blockAt(p.offset(0,-1,0)).name));
      return {entity_id:e.id, name:item?.name, count:item?.count, offered};
    }).sort((a,b) => Number(b.offered)-Number(a.offered)).slice(0,8);
  }
  danger() {
    return nearby(this.bot).filter(({entity,distance}) =>
      distance <= (RANGED.has(entity.name) ? 11 : 6) && visible(this.bot,entity));
  }
  snapshot() {
    const bot = this.bot; const owner = this.owner();
    // Internal physics checks also call snapshot. Do not scan chunks each frame.
    if (bot && this.status === 'connected' && (this.treeEpoch !== this.epoch ||
        this.treeDimension !== bot.game?.dimension || this.now() >= this.treeRefresh)) {
      this.treeDimension = bot.game?.dimension;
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
        ...observe(this), expedition: expedition(this), pen_palette:penPalette(bot), build_palette: buildPalette(bot),
        time_of_day: bot.time?.timeOfDay ?? null,
        dimension: bot.game?.dimension || 'unknown', position: position(bot.entity?.position),
        health: bot.health ?? null, food: bot.food ?? null, owner_visible: Boolean(owner),
        owner_moving: Boolean(owner && this.now() < this.movingUntil),
        in_water: Boolean(bot.entity?.isInWater), oxygen: oxygen(bot) ?? null,
        diving: Boolean(this.current?.dive), visible_water_chests: visibleChests(bot).length,
        owner_distance: owner && bot.entity?.position ? Math.round(owner.position.distanceTo(bot.entity.position) * 10) / 10 : null,
        inventory: (bot.inventory?.items() || []).slice(0, 36).map(i => ({ name: i.name, count: i.count })),
        self_preservation: this.reflex?.mode || this.survival.care?.mode || null,
        survival: observeSurvival(this),
        recent_pickups: this.pickups.filter(p => this.now()-p.at < 45000 && p.dimension === bot.game?.dimension),
        nearby_hostiles: nearby(bot).filter(t => visible(bot,t.entity)).slice(0,8)
          .map(({entity,distance}) => ({name:entity.name,distance:Math.round(distance)})),
        threats: this.danger().slice(0, 8).map(({entity, distance}) => ({ id: entity.id, name: entity.name, distance: Math.round(distance * 10) / 10 })),
        dropped_items: this.drops(owner),
        build_materials: availableMaterials(bot),
        visible_trees: (this.trees || []).map(t => ({name: t.name, ...position(t.position)})),
        visible_iron: visibleIron(bot).map(b => ({x: b.position.x, y: b.position.y, z: b.position.z})),
        terrain: 'local_loaded_only'
      } : null,
      current: this.current ? { automatic:this.current.automatic===true, command_id: this.current.command_id, action: this.current.action,
        stage: this.reflex?.mode || this.survival.care?.mode || this.current.route?.stage || this.current.chest?.stage || this.current.job?.stage || this.current.collect?.stage || this.current.build?.stage, collected: this.current.collect?.collected,
        placed: this.current.build?.index, total: this.current.build?.all.length } : null,
      receipts: [...this.receipts.values()].slice(-30).map(({ digest, ...r }) => r),
      event_seq: this.sequence
    };
  }
  halt(reason = 'canceled') {
    if (this.binding && ['owner_stop','bot_died','unsafe_or_owner_lost','command_expired'].includes(reason))
      this.binding.trip = null;
    cancelTrail(this);
    interruptCare(this);
    releaseGuard(this);
    this.reflex = null;
    if (['owner_stop', 'bot_died', 'command_expired', 'unsafe_or_owner_lost'].includes(reason)) this.paused = true;
    if (this.survival?.enabled && reason==='command_expired' && !this.survival.stopped) this.paused=false;
    if (this.survival && ['owner_stop','bot_died','unsafe_or_owner_lost'].includes(reason)) {
      if (reason==='owner_stop') {
        this.survival.stopped=true;
        this.survival.loss=null;
      }
      this.survival.steps=[];
      this.survival.door=null;
    }
    if (reason === 'bot_died' || (this.current && ['unsafe_or_owner_lost', 'path_unavailable', 'low_health', 'dive_aborted'].includes(reason))) {
      this.localStopRevision++;
      this.localStopReason = reason;
    }
    const bot = this.bot;
    if (bot?.pathfinder?.movements) bot.pathfinder.movements.maxDropDown = 1;
    if (bot) { bot.pkBuildOrigin = null; bot.stopDigging?.(); stopCombat(bot); bot.pathfinder?.setGoal(null); bot.clearControlStates?.(); }
    if (this.current) this.finish(this.current.command_id, this.current.uncertainTerrain || this.current.changedTerrain || this.current.chest?.changed || this.current.job?.changed || this.current.collect?.changed || this.current.build?.changed ? 'outcome_unknown' : 'canceled', reason);
  }
  finish(id, status, error = null) {
    const r = this.receipts.get(id); if (!r || r.status !== 'running') return;
    Object.assign(r, { status, error, finished_at: this.now() });
    if (this.current?.command_id === id) {
      if (this.current.build?.origin && this.bot) protectSite(this,this.current.build.origin);
      this.current = null;
    }
  }
  disconnect(reason = 'disconnected') {
    this.halt(reason); const bot = this.bot; this.bot = null; this.binding = null;
    this.status = 'disconnected'; bot?.quit?.(); return this.snapshot();
  }
  submit(input) {
    strict(input, ['session_id', 'connection_epoch', 'command_id', 'action', 'expires_at', 'params', 'owner_stop_revision', 'automatic']);
    this.check(input);
    if (input.automatic!==undefined && (typeof input.automatic!=='boolean' || !this.survival.enabled))
      throw new Fault('invalid_command',422);
    if (!ID.test(input.command_id || '') || !ACTIONS.has(input.action) || !Number.isFinite(input.expires_at) || input.expires_at <= this.now() || input.expires_at > this.now() + 120000) throw new Fault('invalid_command', 422);
    if (input.action !== 'stop' && input.owner_stop_revision !== undefined && input.owner_stop_revision !== this.localStopRevision) throw new Fault('owner_stopped_since_snapshot');
    const p = input.params || {};
    if (input.action === 'return' && p.trip !== undefined) {
      strict(p,['trip','dimension','path','extra']);
      if (this.binding.trip !== p.trip) throw new Fault('trip_not_authorized');
      if (!this.survival.enabled || !validLeg(p) || input.owner_stop_revision !== this.localStopRevision) throw new Fault('invalid_trip',422);
    } else if (HOUSEHOLD.includes(input.action)) {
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
    const digest = createHash('sha256').update(JSON.stringify({ action: input.action, params: p, automatic:input.automatic })).digest('hex');
    const old = this.receipts.get(input.command_id);
    if (old) { if (old.digest !== digest) throw new Fault('command_conflict'); return { ...old, digest: undefined }; }
    if (input.action !== 'stop' && this.status !== 'connected') throw new Fault('not_spawned');
    const changeTask = (this.current?.automatic && !input.automatic && !['say','stop'].includes(input.action))
      || WALK.has(this.current?.action) && (WALK.has(input.action)
      || JOBS.includes(input.action) || ['plan_home','plan_pen','build_house','collect_iron','retrieve_chest','pickup'].includes(input.action));
    if (!['stop', 'say'].includes(input.action) && (this.reflex || this.survival.care || (this.current && !changeTask))) throw new Fault('body_busy');
    if (input.action === 'stop' && this.binding.trip) {
      this.localStopRevision++;
      this.localStopReason = 'owner_stop';
    }
    if (this.receipts.size >= 256) {
      if (input.action === 'stop') { this.halt('owner_stop'); return { command_id: input.command_id, action: 'stop', status: 'succeeded', accepted_at: this.now(), error: null, event_seq: this.sequence }; }
      // Keep idempotency through the entire validity of each accepted command.
      for (const [id,r] of this.receipts) {
        if (r.status!=='running' && r.accepted_at+120000<=this.now()) this.receipts.delete(id);
        if (this.receipts.size<256) break;
      }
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
      this.survival.stopped=false;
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
    if (command.params.trip) {
      if (command.leg) {
        // A care interruption can finish mid-segment. Revalidate from that cell.
        const p = bot.entity.position.floored();
        const index = command.lane.findIndex(q => q.distanceTo(p)===0);
        if (index < 0) return this.halt('route_deviation');
        command.waypointKey=null;
        return walkLeg(this,command);
      }
      command.leg = false;
      return walkLeg(this,command);
    }
    if (!owner || !bot.entity) throw new Fault('owner_not_nearby');
    if (!WALK.has(command.action)
        && owner.position.distanceTo(bot.entity.position) > 32) throw new Fault('owner_not_nearby');
    if (!(bot.health > 0)) throw new Fault('bot_died');
    if (['follow','accompany','protect'].includes(command.action)) {
      command.followOwner = owner;
      command.autoTrail = this.survival.enabled;
      command.dimension = bot.game?.dimension;
      // Pathfinder measures feet to solid floor, including the support block.
      if (bot.pathfinder.movements) bot.pathfinder.movements.maxDropDown = 4;
    }
    if (command.action === 'follow') bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 3), true);
    if (command.action === 'accompany') bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 2.5), true);
    if (command.action === 'approach') bot.pathfinder.setGoal(bot.pkGoals.near(owner.position, 1.5));
    if (command.action === 'return') bot.pathfinder.setGoal(bot.pkGoals.near(owner.position, 2));
    if (['defend', 'protect'].includes(command.action)) {
      const weapon = weaponFor(bot);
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
      if (command.automatic && !this.snapshot().game.survival.recoverable?.includes(entity.id)
          && !this.drops(this.owner()).some(d => d.entity_id === entity.id && d.offered)) throw new Fault('pickup_unavailable');
      // Explicit entity selection is required; ownership cannot be inferred from a dropped item.
      if (bot.entity.isInWater && entity.position.y < bot.entity.position.y - 0.8) {
        if (!beginDive(this, command, entity.position)) throw new Fault('unsafe_dive');
      } else bot.pathfinder.setGoal(bot.pkGoals.near(entity.position, 0));
    }
  }
  respond(c, owner) {
    const bot = this.bot, now = this.now();
    const guard = ['protect','defend'].includes(c?.action);
    const auto = this.survival.enabled;
    if (auto && !this.reflex && (bot.entity.isInLava || (bot.entity.metadata?.[0] & 1))
        && tend(this,c,owner)) return true;
    const assist = !c?.params.trip && auto && this.binding.allowDefend && now < this.survival.hurtUntil;
    const threats = nearby(bot).filter(({entity,distance}) =>
      (distance <= (RANGED.has(entity.name) ? 11 : 6)
       || (assist && distance<=9 && entity.position.distanceTo(owner.position)<=3))
      && visible(bot,entity));
    if (threats.length && !bot.entity.isInWater) interruptCare(this);
    const previous = this.reflex;
    if (!threats.length || bot.entity.isInWater || !(bot.health > 0)) {
      if (!previous) return false;
      if (!threats.length && previous.mode !== 'fight' && now < previous.until && !bot.entity.isInWater) return true;
      releaseGuard(this);
      stopCombat(bot); bot.pathfinder.setGoal(null);
      this.reflex = null;
      if (c && WALK.has(c.action) && bot.health > 0) this.begin(c);
      return false;
    }
    const {entity, distance} = threats[0];
    if (auto && entity.name==='enderman' && bot.look) {
      // Look below its eyes even while waiting for a path out.
      void bot.look(bot.entity.yaw,-.95,true).catch(()=>{});
    }
    const weapon = usable(bot.heldItem) ? bot.heldItem : weaponFor(bot);
    if (previous?.mode === 'fight' && previous.ready && (auto || bot.heldItem) && !usable(bot.heldItem)) {
      previous.avoidFight = true;
    }
    const rescue = assist && entity.position.distanceTo(owner.position)<=3;
    const fight = !c?.params.trip && this.binding.allowDefend && weapon && bot.health > (rescue ? 13 : 10)
      && threats.length === 1 && !['creeper','witch','vindicator','enderman','warden','ravager','piglin_brute','ghast','evoker','blaze'].includes(entity.name)
      && distance <= (rescue ? 9 : guard ? 6 : auto && !RANGED.has(entity.name) ? 5 : 4) && (!guard || auto || entity.position.distanceTo(owner.position) <= 6)
      && owner.position.distanceTo(bot.entity.position) <= 32 && !previous?.avoidFight;
    const mode = fight ? 'fight' : 'retreat';
    if (previous?.mode !== mode) {
      cancelTrail(this);
      releaseGuard(this);
      stopCombat(bot); bot.pathfinder.setGoal(null);
      if (c) c.followingOwner = false;
      this.reflex = {mode, next:0, ready:usable(bot.heldItem) || (guard && !bot.heldItem && !auto), avoidFight:previous?.avoidFight};
    }
    const state = this.reflex;
    state.until = now + 1600;
    state.rescue = !!(fight && rescue);
    if (!fight) {
      if (now >= state.next) {
        state.next = now + 750;
        const route = escapeRoute(bot, c?.params.trip ? bot.entity : owner, threats, state.blocked);
        state.destination = route;
        bot.pathfinder.setGoal(route ? bot.pkGoals.near(route, 0) : null);
      }
      if (auto && !c?.params.trip) defend(this, state, threats, owner, RANGED.has(entity.name));
    } else if (state.ready && (!guard || c.defendReady)) {
      if (bot.pvp.target !== entity && !state.attacking) {
        if (bot.pvp.target) stopCombat(bot);
        state.attacking = true;
        Promise.resolve(bot.pvp.attack(entity)).then(() => {
          if (this.reflex !== state && bot.pvp.target === entity) stopCombat(bot);
        }).catch(()=>{state.avoidFight = true;}).finally(()=>{state.attacking = false;});
      }
    } else if ((!guard || c.defendReady) && !state.equipping) {
      state.equipping = true;
      Promise.resolve().then(() => {
        if (this.reflex === state) return bot.equip(weapon, 'hand');
      }).then(() => {
        state.ready = !auto || usable(bot.heldItem);
        if (!state.ready) state.avoidFight = true;
      }).catch(() => { state.avoidFight = true; });
    }
    return true;
  }

  tick() {
    if (this.binding && this.now() > this.binding.lease) return this.disconnect('lease_expired');
    const c = this.current; if (!this.bot || this.status !== 'connected') return;
    const bot = this.bot; const owner = this.owner();
    if (!c) {
      if (!this.paused && bot.health > 0 && owner && bot.entity && owner.position.distanceTo(bot.entity.position) <= 32) {
        if (!this.respond(null, owner)) tend(this, null, owner);
      } else if (this.reflex || this.survival.care) this.halt('unsafe_or_owner_lost');
      return;
    }
    if (!(bot.health > 0)) return this.halt('bot_died');
    if (this.now() >= c.expires_at) return this.halt('command_expired');
    if (c.params.trip) {
      if (this.binding.trip !== c.params.trip || !bot.entity || !['online','visible'].includes(presence(this)) || bot.game.dimension !== c.params.dimension)
        return this.halt('unsafe_or_owner_lost');
      if (this.respond(c,owner) || this.current !== c || tend(this,c,owner) || this.current !== c) return;
      return walkLeg(this,c);
    }
    if (!owner || !bot.entity || (!WALK.has(c.action)
        && owner.position.distanceTo(bot.entity.position) > 32)) return this.halt('unsafe_or_owner_lost');
    if (c.followOwner && (c.followOwner!==owner || c.dimension!==bot.game?.dimension))
      return this.halt('unsafe_or_owner_lost');
    if (WALK.has(c.action) || ['protect', 'defend'].includes(c.action)) {
      if (this.respond(c, owner)) return;
      if (c.action !== 'defend' && (c.action !== 'protect' || c.defendReady) && tend(this,c,owner)) return;
    } else if (!c.dive && (this.danger().length || (this.survival.enabled && urgent(bot)))) {
      this.halt('job_unsafe');
      if (!this.respond(null, owner)) tend(this,null,owner);
      return;
    }
    if (c.automatic && ['explore','find_tree'].includes(c.action) && ['dusk','night'].includes(daylight(bot)))
      return this.halt('sunset');
    if (c.automatic && !WALK.has(c.action) && this.now()<this.movingUntil &&
        owner.position.distanceTo(bot.entity.position)>16 && !c.job?.changed && !c.collect?.changed)
      return this.halt('regroup');
    if (c.automatic && c.action==='accompany' && !c.route && !c.waypoint && this.now()>=this.movingUntil &&
        bot.entity.position.floored && bot.pathfinder.goal?.isEnd?.(bot.entity.position.floored())) {
      this.halt('arrived');
      Object.assign(this.receipts.get(c.command_id),{status:'succeeded',error:null});
      return;
    }
    if (['follow','accompany','protect'].includes(c.action) && (c.action !== 'protect' || c.followingOwner))
      stepFollow(this, c, owner);
    if (c.action === 'return' && owner.position.distanceTo(bot.entity.position) <= 2.5) { this.halt('arrived'); const r = this.receipts.get(c.command_id); r.status = 'succeeded'; r.error = null; }
    if (c.action === 'approach' && owner.position.distanceTo(bot.entity.position) <= 2) { this.halt('arrived'); const r = this.receipts.get(c.command_id); r.status = 'succeeded'; r.error = null; }
    if (c.action === 'pickup' && !bot.entities[c.params.entity_id]) { this.halt('item_disappeared'); const r = this.receipts.get(c.command_id); r.status = 'outcome_unknown'; }
    if (c.action === 'collect_iron') stepCollect(this, c);
    if (c.chest) void stepChest(this, c).catch(() => { if (this.current === c) this.halt('chest_unavailable'); });
    if (c.job && c.job.dimension !== bot.game.dimension) return this.halt('job_unsafe');
    if (c.build) stepBuild(this, c);
    if (this.current !== c) return;
    if (c.action === 'protect' && c.defendReady && !c.followingOwner) {
      bot.pathfinder.setGoal(bot.pkGoals.follow(owner, 2.5), true);
      c.followingOwner = true;
    }
  }
}
