// Isolated Playwright smoke: real fragments, scroll container, events and network responses.
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(__dirname, '../admin/static');
const origin = 'http://127.0.0.1:8769';
const delay = ms => new Promise(r => setTimeout(r, ms));

async function exercise(browser, width) {
  const page = await browser.newPage({viewport:{width,height:740}});
  page.setDefaultTimeout(5500);
  const calls=[], errors=[];
  const chars = ['alpha','beta','gamma'].map(id => ({id,label:id.toUpperCase(),filename:id+'.json'}));
  const tools = Array.from({length:110},(_,i)=>({name:'fixture_'+i, category:'self',description:'工具 '+i, execution_enabled:false}));
  const flags = {studio_spaces:{label:'共创空间',scope:'character',consumer_wired:true,enabled:false,override_value:null}};
  const autonomy = {enabled:true, daily_evaluation_budget:42, min_interval_seconds:900};
  let active='alpha', readMismatch=false, failSwitch=false, slowAvatar=false, failRole=false;
  const toolSel=i=>'[data-center-name="fixture_'+i+'"]';
  page.on('pageerror', e=>errors.push(e.message));
  await page.route('**/*', async route=>{
    const req=route.request(), url=new URL(req.url()), p=url.pathname;
    if (url.origin!==origin) return route.abort();
    if (p.startsWith('/static/')) {
      const file=path.resolve(root,decodeURIComponent(p.slice(8)));
      assert.ok(file.startsWith(root+path.sep));
      return route.fulfill({path:file});
    }
    calls.push(req.method()+' '+p);
    const json=(data,status=200)=>route.fulfill({json:data,status});
    const body=req.method()==='GET'?null:req.postDataJSON();
    if(p==='/scheduler/config') {
      if(body) return json({message:'ok'});
      return json({enabled:!readMismatch});
    }
    if(p==='/settings/tools') {
      if(body?.exposure) assert.deepEqual(body.exposure.path_c.categories,['self']);
      if (body?.execution_enabled) {
        const [name,value]=Object.entries(body.execution_enabled)[0];
        if(failSwitch) {await delay(80);return json({detail:'rejected'},422);}
        tools.find(row=>row.name===name).execution_enabled=readMismatch?!value:value;
        const snapshot=structuredClone(tools);
        await delay(name==='fixture_76'?180:60);
        return json({tools:snapshot});
      }
      return json({tools,path_exposure:body?.exposure || {}});
    }
    if(p==='/settings/feature-flags'){
      if(body){
        flags.studio_spaces.override_value=body.clear_overrides?null:body.flags.studio_spaces;
        flags.studio_spaces.enabled=flags.studio_spaces.override_value??false;
      }
      return json({flags,characters:chars});
    }
    if(p==='/admin/control-center/effective-state') return json({features:[]});
    if(p==='/admin/autonomy/config') {
      if(body) {Object.assign(autonomy,body);await delay(120);}
      if(body) assert.ok(req.headers()['if-match'],'missing autonomy target binding');
      return route.fulfill({json:autonomy,headers:{etag:'"test-autonomy-target"'}});
    }
    if(p==='/characters') return json({characters:chars,active_id:active});
    if(p==='/characters/active-info') return json({char_id:active,name:active.toUpperCase()});
    if(p==='/characters/active'){
      if(failRole) return json({detail:'rejected'},422);
      active=body.id;return json({active_id:active,label:active.toUpperCase(),message:'OK'});
    }
    if(p.startsWith('/characters/')) return json({type:'json',name:p.split('/').pop().split('.')[0],presence_ext:{}});
    if(p.startsWith('/settings/character-avatar/')) {
      if(p.endsWith('gamma'))return json({},404);
      if(slowAvatar&&p.endsWith('alpha'))await delay(360);
      return route.fulfill({body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=','base64'),contentType:'image/png'});
    }
    return json({enabled:false});
  });
  async function start(){
    await page.goto(origin+'/static/index.html');
    await page.evaluate(()=>{document.getElementById('auth-overlay').style.display='none';document.getElementById('app').style.display='flex';});
  }
  await start();
  await page.evaluate(()=>goto('feature-center'));
  await page.waitForSelector(toolSel(80),{state:'attached'});
  await page.evaluate(()=>document.querySelectorAll('#page-feature-center>.behavior-section').forEach(c=>{if(c.dataset.pkCollapsed==='true') c.querySelector(':scope>.cardhead>.pk-collapse')?.click();}));
  await page.waitForSelector('[data-tool-state="fixture_80"]',{state:'attached'});
  const budget=page.locator('[data-autonomy-field="daily_evaluation_budget"]');
  await budget.fill('27');
  await page.evaluate(()=>document.querySelector('#page-feature-center details').open=true);
  const target=page.locator(toolSel(80));
  await target.evaluate(e=>{e.scrollIntoView({block:'center'});e.focus({preventScroll:true});});
  await page.waitForTimeout(250);
  const snap=()=>target.evaluate(e=>({scroll:document.querySelector('main').scrollTop,y:e.getBoundingClientRect().y,focus:e===document.activeElement,open:document.querySelector('#page-feature-center details').open,budget:document.querySelector('[data-autonomy-field="daily_evaluation_budget"]').value}));
  assert.equal(calls.filter(x=>x==='GET /settings/tools').length,1);
  const before=await snap();
  calls.length=0;
  await target.click();
  await page.waitForFunction(()=>document.querySelector('[data-tool-state="fixture_80"]').dataset.enabled==='true');
  await page.waitForTimeout(240);
  const after=await snap();
  console.log({width,before,after,calls,errors});
  assert.ok(before.scroll>500);
  assert.deepEqual(after,before);
  assert.deepEqual(calls,['PUT /settings/tools','GET /admin/control-center/effective-state']);
  calls.length=0;
  const fast=page.locator(toolSel(77)), slow=page.locator(toolSel(76));
  await slow.click();
  await slow.press('Space');
  await fast.click();
  await page.waitForFunction(()=>[76,77].every(n=>document.querySelector('[data-tool-state="fixture_'+n+'"]').dataset.enabled==='true'));
  assert.equal(await slow.isChecked(),true);
  assert.equal(await fast.isChecked(),true);
  assert.equal(calls.filter(c=>c.startsWith('PUT')).length,2);
  failSwitch=true;
  await target.click();
  await page.waitForFunction(()=>!document.querySelector('[data-center-name="fixture_80"]').hasAttribute('aria-busy'));
  assert.equal(await target.isChecked(),true);
  assert.equal(await target.evaluate(e=>document.activeElement===e),true);
  failSwitch=false;
  readMismatch=true;
  await target.click();
  await page.waitForFunction(()=>!document.querySelector('[data-center-name="fixture_80"]').hasAttribute('aria-busy'));
  assert.equal(await target.isChecked(),true,'authoritative reply wins');
  const schedule=page.locator('[data-center-source="scheduler"]');
  await schedule.click();
  await page.waitForFunction(()=>!document.querySelector('[data-center-source="scheduler"]').hasAttribute('aria-busy'));
  assert.ok(calls.includes('GET /scheduler/config'),'missing fields require selective backread');
  assert.equal(await schedule.isChecked(),false);
  readMismatch=false;
  const save=page.locator('[data-action="saveCenterAutonomy"]');
  await save.click();
  await budget.fill('31');
  await page.waitForFunction(()=>!document.querySelector('[data-action="saveCenterAutonomy"]').hasAttribute('aria-busy'));
  assert.equal(autonomy.daily_evaluation_budget,27);
  assert.equal(await budget.inputValue(),'31');
  const picker=page.locator('#feature-flag-context');
  await picker.selectOption('beta');
  const flag=page.locator('[data-center-name="studio_spaces"][data-center-char="beta"]');
  await flag.click();
  assert.equal(await budget.inputValue(),'31','changing context only replaces flags');
  const undo=page.locator('[data-action="clearFlagOverride"]');
  await undo.click();
  await undo.waitFor({state:'detached'});
  assert.equal(await flag.isChecked(),false);
  assert.equal(await target.isDisabled(),true,'shared tools must be read-only in a character view');
  assert.equal(await budget.isDisabled(),true,'shared limits must be read-only in a character view');
  await page.locator('#feature-center-list [data-action="editCenterGlobal"]').click();
  await page.waitForFunction(()=>!document.querySelector('[data-center-name="fixture_80"]').disabled);
  assert.equal(await picker.inputValue(),'');
  assert.equal(await budget.inputValue(),'31','shared budget draft survives scope switches');
  const search=page.locator('#page-feature-center input[type=search]');
  // Search must still match translated tool descriptions without showing them beside switches.
  await search.fill('工具 80');
  assert.equal(await target.evaluate(input=>input.closest('[data-feature-row]').innerText.includes('工具 80')),false);
  await target.click();
  await page.waitForFunction(()=>!document.querySelector('[data-center-name="fixture_80"]').hasAttribute('aria-busy'));
  assert.equal(await search.inputValue(),'工具 80');
  assert.equal(await page.locator(toolSel(76)).isVisible(),false);

  await page.evaluate(()=>gotoSection('feature-center','tools'));
  const selfPath=page.locator('[data-tool-path-category="path_c"][data-tool-category="self"]');
  await selfPath.check();
  const pathButton=page.locator('[data-action="savePathExposure"]');
  const original=await selfPath.elementHandle();
  await pathButton.click();
  await page.waitForFunction(()=>!document.querySelector('[data-action="savePathExposure"]').hasAttribute('aria-busy'));
  assert.equal(await original.evaluate(input=>input.isConnected&&input.checked),true);
  assert.equal(await pathButton.evaluate(e=>document.activeElement===e),true);

  async function go(name) { await page.evaluate(name=>goto(name),name); }
  const avatar=page.locator('#page-module-persona [data-active-avatar]');
  const persona=page.locator('#page-module-persona [data-active-name]');
  const overview=page.locator('#ov-hero-name');
  async function checkIdentity(id,hasAvatar=true) {
    await page.waitForFunction(({id,hasAvatar})=>{
      const names=[...document.querySelectorAll('[data-active-name]')];
      const avatars=[...document.querySelectorAll('[data-active-avatar]')];
      return names.length===2 && names.every(n=>n.textContent===(id?id.toUpperCase():'—')&&n.dataset.activeId===id)
        && avatars.length===2 && avatars.every(n=>{
          const image=n.querySelector('img');
          return hasAvatar?image?.dataset.activeId===id&&image.naturalWidth>0:!image;
        });
    },{id,hasAvatar},{timeout:5000});
  }
  await go('overview');
  await overview.getByText('ALPHA').waitFor();
  await page.locator('#page-overview .character button').click();
  await persona.waitFor();
  await checkIdentity('alpha');
  await page.locator('#page-module-persona .heroidentity button').click();
  await page.locator('#admin-drawer .ia-drawer-row').filter({hasText:'当前角色'}).first().click();
  const card=page.locator('#char-select');
  const activate=page.locator('#page-character [data-action="setActiveCharacter"]');
  async function reveal(locator) {
    await locator.waitFor({state:'attached'});
    await locator.evaluate(node=>{
      for(let el=node.parentElement;el;el=el.parentElement){
        if(el.dataset.pkCollapsed==='true')el.querySelector(':scope > .cardhead > .pk-collapse')?.click();
        if(el.tagName==='DETAILS'&&!el.open)el.querySelector(':scope > summary')?.click();
      }
    });
  }
  await reveal(card);
  await reveal(activate);
  async function choose(id) {
    await reveal(card);
    await reveal(activate);
    await card.selectOption(id);
    await activate.click();
  }
  await card.selectOption('beta');
  assert.equal(await persona.textContent(),'ALPHA','browsing must not activate');
  await activate.click();
  await checkIdentity('beta');
  failRole=true;
  await choose('alpha');
  await page.locator('#toast').filter({hasText:'切换失败'}).waitFor();
  await checkIdentity('beta');
  failRole=false;
  slowAvatar=true;
  const old=page.waitForRequest(req=>req.url().endsWith('character-avatar/alpha'));
  await choose('alpha');
  await old;
  await choose('beta');
  await checkIdentity('beta');
  await delay(400);
  await checkIdentity('beta');
  await start();
  await go('module-persona');
  await avatar.locator('img').waitFor();
  assert.equal(await persona.textContent(),'BETA');
  await go('overview');
  await checkIdentity('beta');
  await go('character');
  await choose('gamma');
  await checkIdentity('gamma',false);
  active='';
  await go('module-persona');
  await checkIdentity('',false);
  console.log('stable toggles, readback, draft, override, active character and avatar PASS',width);
  assert.deepEqual(errors,[]);
  await page.close();
}
(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.PK_TEST_CHANNEL?{channel:process.env.PK_TEST_CHANNEL}:{})});
  try{for (const w of [1440,480]) await exercise(browser,w);}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
