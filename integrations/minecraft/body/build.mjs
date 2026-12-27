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
const pens = new WeakMap();
export function penPalette(bot) {
  const blocks=bot.registry?.blocksByName;
  if (!blocks) return [];
  if (!pens.has(blocks)) {
    const fences=Object.keys(blocks).filter(k=>/^[a-z_]{1,32}_fence$/.test(k) &&
      blocks[k+'_gate'] && blocks[k.slice(0,-6)+'_planks']);
    pens.set(blocks, fences.flatMap(k=>[k,k+'_gate']));
  }
  return pens.get(blocks);
}

// Flood the outside of a model-drawn loop. The gate must join that outside
// to an enclosed cell, and the builder must always have an exterior stand.
function penLayout(rows) {
  if (!Array.isArray(rows) || rows.length<3 || rows.length>16 || !rows.every(row=>
      typeof row==='string' && row.length===rows[0].length && /^[FG.]{3,16}$/.test(row))) return null;
  const ring=new Set(), outside=new Set(), depth=rows.length, width=rows[0].length;
  let gate;
  for (const [z,row] of rows.entries()) for (const [x,ch] of [...row].entries()) {
    if (ch==='G') {
      if (gate) return null;
      gate=[x,z];
    }
    if (ch!=='.') ring.add([x,z].join(','));
  }
  if (!gate || ring.size<8) return null;
  const adjacent=([x,z])=>[[x-1,z],[x+1,z],[x,z-1],[x,z+1]];
  const seen=new Set(), stack=[gate];
  while(stack.length) {
    const p=stack.pop(), k=p.join(',');
    if (seen.has(k)) continue;
    seen.add(k);
    const neighbors=adjacent(p).filter(n=>ring.has(n.join(',')));
    if (neighbors.length!==2) return null;
    stack.push(...neighbors);
  }
  if (seen.size!==ring.size) return null;
  stack.push([-1,-1]);
  while(stack.length) {
    const [x,z]=stack.pop(), k=[x,z].join(',');
    if (x< -1 || z< -1 || x>width || z>depth || ring.has(k) || outside.has(k)) continue;
    outside.add(k);
    stack.push(...adjacent([x,z]));
  }
  const door=adjacent(gate).filter(p=>!ring.has(p.join(',')));
  if (door[0][0]+door[1][0]!==2*gate[0] || door[0][1]+door[1][1]!==2*gate[1] ||
      door.filter(p=>outside.has(p.join(','))).length!==1) return null;
  const [ix,iz]=door.find(p=>!outside.has(p.join(',')));
  const next=[2*ix-gate[0],2*iz-gate[1]].join(',');
  if (ring.has(next) || outside.has(next)) return null;
  return {outside,gate,axis:door[0][0]===gate[0]?'z':'x'};
}

export function validBuildParams(p,bot,pen=false) {
  if (!keys(p,['design','site']) || !keys(p.design,['palette','layers','direction'])) return false;
  if (p.site!=null && (!keys(p.site,['x','y','z','dimension']) ||
      !['x','y','z'].every(k=>Number.isInteger(p.site[k]) && Math.abs(p.site[k])<=29999984) ||
      p.site.y < -60 || p.site.y > 312 || typeof p.site.dimension!=='string')) return false;
  const {palette,layers,direction}=p.design;
  if (pen) {
    return typeof direction==='string' && Object.hasOwn(directions,direction) && keys(palette,['F','G']) &&
      penPalette(bot).includes(palette.F) && palette.G===palette.F+'_gate' &&
      Array.isArray(layers) && layers.length===1 && !!penLayout(layers[0]);
  }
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
// A missing block state cannot confirm that the gate is closed.
function gateOpen(block,axis) {
  const state=block?.getProperties?.();
  const directions=axis==='z' ? ['north','south'] : ['east','west'];
  if (!directions.includes(state?.facing)) return null;
  if (String(state.open)==='true') return true;
  if (String(state.open)==='false') return false;
  return null;
}

export function penEntrance(bot,pen) {
  if (!pen?.site || !validBuildParams(pen,bot,true) || bot.game.dimension!==pen.site.dimension) return null;
  const {site,design}=pen, rows=design.layers[0], layout=penLayout(rows);
  const [gx,gz]=layout.gate, base=bot.entity.position;
  const origin=base.offset(site.x-base.x,site.y-base.y,site.z-base.z), gate=origin.offset(gx,0,gz);
  const inside=p=>{
    const x=Math.floor(p.x)-site.x,z=Math.floor(p.z)-site.z;
    return rows[z]?.[x]==='.' && !layout.outside.has([x,z].join(',')) && Math.abs(site.y-p.y)<1.25;
  };
  const intact=()=>rows.every((row,z)=>[...row].every((ch,x)=>ch==='.' ||
    bot.blockAt(origin.offset(x,0,z))?.name===design.palette[ch]));
  const isOpen=()=>gateOpen(bot.blockAt(gate),layout.axis);
  if (!intact() || isOpen()===null) return null;
  for (const [x,z] of [[1,0],[-1,0],[0,1],[0,-1]]) {
    if (inside(gate.offset(x,0,z)) && inside(gate.offset(x*2,0,z*2))) {
      return {inside,intact,gate,isOpen,entry:gate.offset(.5-2*x,0,.5-2*z),destination:gate.offset(.5+2*x,0,.5+2*z)};
    }
  }
  return null;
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
    if(s.pen && (!solid(bot.blockAt(s.origin.offset(x,-1,z))) ||
        !AIR.has(bot.blockAt(s.origin.offset(x,1,z))?.name))) throw new Error('build_pen_obstructed');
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
  if (c.action==='plan_pen') shape.pen=penLayout(design.layers[0]);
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
    if(s.pen) {
      if (!s.pen.outside.has([target.x+dx,target.z+dz].join(',')) &&
          target.x+dx>=0 && target.x+dx<s.width && target.z+dz>=0 && target.z+dz<s.depth) continue;
      if (target.material.endsWith('_gate') && (s.pen.axis==='z'?dx:dz)) continue;
    }
    for(const dy of s.pen ? [0] : [0,1,2]) {
      const p=s.origin.offset(target.x+dx,dy,target.z+dz);
      if (target.pos.offset(.5,.5,.5).distanceTo(p.offset(.5,1.62,.5))>4.3 ||
          !solid(bot.blockAt(p.offset(0,-1,0))) || !AIR.has(bot.blockAt(p)?.name) ||
          !AIR.has(bot.blockAt(p.offset(0,1,0))?.name)) continue;
      const center=p.offset(.5,0,.5);
      if (!target.tried?.some(q=>q.distanceTo(center)===0)) options.push(center);
    }
  }
  // Leave room for the difference between the goal center and actual feet.
  const rank=p=>p.distanceTo(bot.entity.position)+Math.abs(p.y-bot.entity.position.y)*1.5+
    (target.pos.offset(.5,.5,.5).distanceTo(p.offset(0,1.62,0))>3.6 ? 10 : 0);
  options.sort((a,b)=>rank(a)-rank(b));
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
    if (s.pen) {
      const [x,z]=s.pen.gate;
      const gate=bot.blockAt(s.origin.offset(x,0,z));
      if (gateOpen(gate,s.pen.axis)!==false) return fail('build_gate_unverified');
    }
    try { assess(bot,s,c.params.design,true); } catch { return fail('build_verification_failed'); }
    body.finish(c.command_id,'succeeded'); bot.pkBuildOrigin=null; bot.pathfinder.setGoal(null); return;
  }
  const target=s.targets[0], pos=target.pos;
  if (!AIR.has(bot.blockAt(pos)?.name)) return fail('build_target_changed');
  // A reachable cell can still leave us wedged against a newly placed block.
  // Retry another stand for this block only, within the original stage deadline.
  if(s.goal && body.now()-s.progressAt>=3000) {
    (target.tried??=[]).push(s.goal);
    s.goal=null;
  }
  if(!s.goal) {
    s.goal=stand(bot,s,target);
    if (!s.goal) return fail('build_stand_unavailable');
    s.progressAt=body.now();
    s.bestDistance=Infinity;
    bot.pathfinder.setGoal(bot.pkGoals.near(s.goal,0.4));
  }
  const feet=bot.entity.position;
  const distance=feet.distanceTo(s.goal);
  if(distance<s.bestDistance-.25) {
    s.bestDistance=distance;
    s.progressAt=body.now();
  }
  // Being close to the stand point can still leave the player in the target.
  if(distance>.85 || pos.offset(.5,.5,.5).distanceTo(feet.offset(0,1.62,0))>4.5 || (feet.y<pos.y+1 && feet.y+1.8>pos.y &&
      Math.abs(feet.x-pos.x-.5)<.8 && Math.abs(feet.z-pos.z-.5)<.8)) return;
  bot.pathfinder.setGoal(null);
  const item=bot.inventory.items().find(i=>i.name===target.material && i.count>0);
  if (!item) return fail('build_materials_insufficient');
  const ref=faces.map(([x,y,z])=>bot.blockAt(pos.offset(x,y,z))).find(solid);
  if (!ref) return fail('build_reference_unavailable');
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
