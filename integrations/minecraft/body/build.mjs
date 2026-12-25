// Compile a model's layered drawing into supported placements. Coordinates come from
// surveyed ground or a previously saved job, never from text in a chat message.
const BLOCK = /^(?:[a-z_]+_(?:planks|bricks|concrete|terracotta|wool|stained_glass)|cobblestone|glass|bricks|stone|deepslate|cobbled_deepslate|granite|diorite|andesite|terracotta)$/;
const AIR = new Set(['air', 'cave_air', 'void_air']);
const solid = b => b?.boundingBox === 'block' && !/sand$|gravel|magma|cactus|ice$|leaves|chest|furnace|crafting_table/.test(b.name);
const faces = [[0,-1,0],[-1,0,0],[0,0,-1],[1,0,0],[0,0,1],[0,1,0]];
const directions = {north:[0,-1],south:[0,1],east:[1,0],west:[-1,0]};
const palettes = new WeakMap();
export function buildPalette(bot) {
  if (!palettes.has(bot)) {
    const blocks = bot.registry?.blocksByName;
    const names = blocks ? Object.keys(blocks).filter(k=>blocks[k].boundingBox==='block') :
      ['oak_planks','spruce_planks','birch_planks','cobblestone','stone_bricks','glass','stone'];
    palettes.set(bot,names.filter(k=>BLOCK.test(k) && k.length<=64));
  }
  return palettes.get(bot);
}
export function availableMaterials(bot) {
  const allowed = buildPalette(bot);
  return [...new Set((bot.inventory?.items() || []).filter(i=>i.count>0 && allowed.includes(i.name)).map(i=>i.name))];
}
const keys = (value,allowed) => value && typeof value==='object' && !Array.isArray(value) &&
  Object.keys(value).every(k=>allowed.includes(k));
export function validBuildParams(p,bot) {
  if (!keys(p,['design','site']) || !keys(p.design,['palette','layers','direction'])) return false;
  if (p.site!=null && (!keys(p.site,['x','y','z','dimension']) ||
      !['x','y','z'].every(k=>Number.isInteger(p.site[k]) && Math.abs(p.site[k])<=29999984) ||
      p.site.y < -60 || p.site.y > 312 || typeof p.site.dimension!=='string')) return false;
  const {palette,layers,direction}=p.design;
  if (!Object.hasOwn(directions,direction) || !palette || typeof palette!=='object' || Array.isArray(palette) ||
      Object.keys(palette).length>12 || !Object.entries(palette).every(([ch,k])=>/^[A-Z]$/.test(ch) &&
      buildPalette(bot).includes(k)) || !Array.isArray(layers) || layers.length<4 || layers.length>6) return false;
  const d=layers[0]?.length,w=layers[0]?.[0]?.length;
  if (!(d>=3 && d<=16 && w>=3 && w<=16) || !layers.every(rows=>Array.isArray(rows) && rows.length===d &&
      rows.every(row=>typeof row==='string' && row.length===w && [...row].every(ch=>ch==='.' || Object.hasOwn(palette,ch))))) return false;
  const passage=(x,z)=>layers[0][z][x]!=='.' && layers[1][z][x]==='.' && layers[2][z][x]==='.';
  for(let z=1;z<d-1;z++) for(let x=1;x<w-1;x++) {
    if (passage(x,z) && layers.slice(3).some(l=>l[z][x]!=='.') &&
      faces.slice(1,5).some(([dx,,dz])=>passage(x+dx,z+dz) &&
       [x+dx,w-1-x-dx,z+dz,d-1-z-dz].includes(0))) return true;
  }
  return false;
}
export function blueprint(design) {
  const {layers,palette}=design, depth=layers[0].length,width=layers[0][0].length;
  const targets=[], built=new Set();
  for (const [y,layer] of layers.entries()) {
    const cells=[];
    for (const [z,row] of layer.entries()) for (const [x,ch] of [...row].entries()) {
      if (ch!=='.') cells.push({x,y,z,material:palette[ch]});
    }
    if (!cells.length || targets.length+cells.length>640) throw new Error('build_invalid_layer');
    // Keep nearby placements together. An unsupported roof section is never sent.
    while(cells.length) {
      const i=cells.findIndex(t=>!targets.length || faces.slice(0,5).some(([dx,dy,dz])=>
        built.has([t.x+dx,t.y+dy,t.z+dz].join(','))));
      if (i<0) throw new Error('build_unsupported_layer');
      const [t]=cells.splice(i,1);
      built.add([t.x,t.y,t.z].join(','));
      targets.push(t);
    }
  }
  return {targets,width,depth,height:layers.length};
}
function occupied(bot,s) {
  const o=s.origin;
  return [...Object.values(bot.entities || {}),...Object.values(bot.players || {}).map(p=>p.entity)]
    .some(e=>e && e!==bot.entity && e.position && !['item','Item','experience_orb'].includes(e.name) &&
      e.position.x>=o.x-0.3 && e.position.x<o.x+s.width+0.3 && e.position.z>=o.z-0.3 &&
      e.position.z<o.z+s.depth+0.3 && e.position.y>=o.y-1 && e.position.y<o.y+s.height);
}
function assess(bot,s,design,resume) {
  if (occupied(bot,s)) throw new Error('build_site_occupied');
  for(let x=0;x<s.width;x++) for(let z=0;z<s.depth;z++) {
    if(design.layers[0][z][x]!=='.' && !solid(bot.blockAt(s.origin.offset(x,-1,z)))) throw new Error('build_foundation_unavailable');
    for(let y=0;y<s.height;y++) {
      const actual=bot.blockAt(s.origin.offset(x,y,z))?.name;
      if (!AIR.has(actual) && !(resume && actual && actual===design.palette[design.layers[y][z][x]]))
        throw new Error('build_site_not_clear');
    }
  }
}
function sites(body,p,shape) {
  const center=body.owner().position.floored();
  if (p.site) {
    if (body.bot.game.dimension!==p.site.dimension) throw new Error('build_wrong_dimension');
    return [center.offset(p.site.x-center.x,p.site.y-center.y,p.site.z-center.z)];
  }
  const [dx,dz]=directions[p.design.direction], options=[];
  for(const gap of [3,5,7]) for(const side of [0,-3,3]) for(const dy of [0,1,-1]) {
    options.push(center.offset(dx ? (dx>0 ? gap : -gap-shape.width) : side-Math.floor(shape.width/2),dy,
      dz ? (dz>0 ? gap : -gap-shape.depth) : side-Math.floor(shape.depth/2)));
  }
  return options;
}
export function startBuild(body,c) {
  const bot=body.bot, {design,site}=c.params;
  if (body.snapshot().game.threats.length) throw new Error('build_unsafe');
  const shape=blueprint(design);
  for(const origin of sites(body,c.params,shape)) {
    const s={...shape,origin,dimension:bot.game.dimension,stage:'approach',pending:false,changed:false,
      deadline:body.now()+15000,goal:null};
    if(origin.offset(s.width/2,0,s.depth/2).distanceTo(body.owner().position)>22) {
      if(site) throw new Error('build_site_too_far');
      continue;
    }
    try { assess(bot,s,design,Boolean(site)); } catch(e) { if(site) throw e; continue; }
    s.all=s.targets.map(t=>({...t,pos:origin.offset(t.x,t.y,t.z)}));
    s.targets=s.all.filter(t=>bot.blockAt(t.pos)?.name!==t.material);
    s.index=s.all.length-s.targets.length;
    const missing={};
    for (const t of s.targets) missing[t.material]=(missing[t.material]||0)+1;
    const remaining={...missing};
    for (const i of bot.inventory.items()) if (missing[i.name] && (missing[i.name]-=i.count)<=0) delete missing[i.name];
    Object.assign(body.receipts.get(c.command_id),{placed:s.index,total:s.all.length,missing,remaining,
      site:{x:origin.x,y:origin.y,z:origin.z,dimension:s.dimension}});
    if (Object.keys(missing).length) throw new Error('build_materials_insufficient');
    c.build=s;
    bot.pkBuildOrigin=origin;
    return;
  }
  throw new Error('build_no_safe_site');
}
function stand(bot,s,target) {
  const options=[];
  // Work on the completed floor as well as from the perimeter for broad rooms.
  for(let dx=-4;dx<=4;dx++) for(let dz=-4;dz<=4;dz++) {
    if(!dx && !dz) continue;
    for(const dy of [0,1,2]) {
      const p=s.origin.offset(target.x+dx,dy,target.z+dz);
      if (target.pos.offset(.5,.5,.5).distanceTo(p.offset(.5,1.62,.5))>4.3 ||
          !solid(bot.blockAt(p.offset(0,-1,0))) || !AIR.has(bot.blockAt(p)?.name) ||
          !AIR.has(bot.blockAt(p.offset(0,1,0))?.name)) continue;
      options.push(p.offset(.5,0,.5));
    }
  }
  options.sort((a,b)=>a.distanceTo(bot.entity.position)-b.distanceTo(bot.entity.position));
  return options[0];
}
export function stepBuild(body,c) {
  const bot=body.bot,s=c.build, receipt=body.receipts.get(c.command_id);
  const live=()=>body.current===c && body.bot===bot;
  if(!s || !live()) return;
  const fail=code=>{
    if(!live()) return;
    body.halt(code);
    Object.assign(receipt,{status:s.changed?'outcome_unknown':'failed',error:code});
  };
  if(bot.game.dimension!==s.dimension || body.snapshot().game.threats.length || occupied(bot,s)) return fail('build_unsafe');
  if(body.now()>s.deadline) return fail('build_stage_timeout');
  if(s.pending) return;
  if(!s.targets.length) {
    if(!s.all.every(t=>bot.blockAt(t.pos)?.name===t.material)) return fail('build_verification_failed');
    try { assess(bot,s,c.params.design,true); } catch { return fail('build_verification_failed'); }
    body.finish(c.command_id,'succeeded'); bot.pkBuildOrigin=null; bot.pathfinder.setGoal(null); return;
  }
  const target=s.targets[0], pos=target.pos;
  if (!AIR.has(bot.blockAt(pos)?.name)) return fail('build_target_changed');
  if(!s.goal) {
    s.goal=stand(bot,s,target);
    if (!s.goal) return fail('build_stand_unavailable');
    bot.pathfinder.setGoal(bot.pkGoals.near(s.goal,0.4));
  }
  if(bot.entity.position.distanceTo(s.goal)>.85) return;
  bot.pathfinder.setGoal(null);
  const item=bot.inventory.items().find(i=>i.name===target.material && i.count>0);
  if (!item) return fail('build_materials_insufficient');
  const ref=faces.map(([x,y,z])=>bot.blockAt(pos.offset(x,y,z))).find(solid);
  if (!ref || pos.offset(.5,.5,.5).distanceTo(bot.entity.position.offset(0,1.62,0))>4.5) return fail('build_reference_unavailable');
  const face=pos.offset(-ref.position.x,-ref.position.y,-ref.position.z);
  s.pending=true;
  Promise.resolve().then(async()=>{
    if(!live()) return;
    await bot.equip(item,'hand');
    if(!live()) return;
    if(occupied(bot,s) || !AIR.has(bot.blockAt(pos)?.name) || bot.heldItem?.name!==target.material ||
        bot.game.dimension!==s.dimension || body.snapshot().game.threats.length ||
        !solid(bot.blockAt(ref.position))) return fail('build_target_changed');
    s.changed=true;
    await bot.placeBlock(ref,face);
    if(!live()) return;
    if(bot.blockAt(pos)?.name!==target.material) return fail('build_not_confirmed');
    if (--receipt.remaining[target.material]===0) delete receipt.remaining[target.material];
    s.targets.shift(); receipt.placed=++s.index; s.goal=null; s.deadline=body.now()+15000;
  }).catch(()=>fail('build_execution_failed')).finally(()=>{s.pending=false;});
}
