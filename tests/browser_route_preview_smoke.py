"""Real Chrome layout/client acceptance with isolated, replayed backend states.

Requests are fulfilled in the browser; this does not require a loopback server,
real account, Amap key, or live model. Backend behavior is asserted separately
in test_route_preview.py using the same planner and tool-call fixtures.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from research.mine_service import public_task
from tests.test_route_preview import RoutePreviewTests


def states():
    test=RoutePreviewTests();test.setUp()
    try:
        empty=test.app.bootstrap(test.app.session()[1]);out={'empty':empty,'modes':{}}
        empty['capabilities'].update(live_world=False,map_js_key='')
        for mode in ('plan_for_me','places_in_mind','make_it_mine'):
            session,s,trip=test.prepare(mode)
            initial=public_task(s)
            s=test.adjust(s,'把起点换成测试新增起点');adjusted=public_task(s)
            s=test.confirm(session,s,s['assistant_proposal'])
            out['modes'][mode]={'initial':initial,'adjusted':adjusted,'confirmed':public_task(s),
                'trip':trip,'confirmedTrip':test.app.current_trip(session) if trip else None}
            if trip:
                # Separate, unedited route: GPS at the other endpoint triggers
                # the real canonical Smart Start direction change.
                session,s,trip=test.prepare(mode)
                smart={'initial':public_task(s),'trip':trip}
                s=test.edit(s,'prepare_walk')
                reverse=test.app.request_route(session,'guidance_direction',
                    {'direction':'reverse','revision':trip['state_revision']},expected_trip_id=trip['trip_id'])['trip']
                from src.mine_classic import sync_classic
                s=sync_classic(test.lab,session['owner'],reverse)
                smart.update(reversedTrip=reverse,reversed=public_task(s))
                started=test.app.request_route(session,'action',{'action':'start','revision':reverse['state_revision']},
                    expected_trip_id=trip['trip_id'])['trip']
                smart.update(startedTrip=started,started=public_task(sync_classic(test.lab,session['owner'],started)))
                out['modes'][mode]['smart']=smart
        return out
    finally:test.doCleanups()


SCRIPT=r'''
const fs=require('node:fs');const path=require('node:path');const assert=require('node:assert/strict');
const {chromium}=require('./research/node_modules/playwright');
const fixture=JSON.parse(fs.readFileSync(process.env.PREVIEW_FIXTURE,'utf8'));
const frontend=path.resolve('frontend'),base='http://tracemate-preview.test';
const clone=x=>structuredClone(x);
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const types={'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8','.json':'application/json; charset=utf-8','.jpg':'image/jpeg','.png':'image/png','.svg':'image/svg+xml','.webp':'image/webp'};
(async()=>{
 const browser=await chromium.launch({channel:process.env.PREVIEW_BROWSER||'chrome',headless:true});
 try{
  for(const mode of Object.keys(fixture.modes)){
   const spec=fixture.modes[mode],boot=clone(fixture.empty),errors=[],requests=[];
   let task=null,flow=spec,smart=false,importReadyAt=0,failImport=false,directionSyncAttempts=0;
   function restoreTask(key){
    const old=task;task=clone(flow[key]);
    if(old?.id===task.id){for(const k of ['include','exclude','adjacent','willing_detour'])task.preferences[k]=old.preferences[k];task.active_discovery=old.active_discovery;task.revision=Math.max(task.revision,old.revision+1);}
   }
   function responseTask(){return {...task,current_classic_trip:boot.trip?.trip_id||null,current_mine_task:boot.mine_task||null};}
   const context=await browser.newContext({viewport:{width:1440,height:980}});
   await context.route('**/*',async route=>{
    const url=new URL(route.request().url());if(url.origin!==base)return route.abort();
    const p=url.pathname,body=route.request().method()==='POST'?route.request().postDataJSON():null;
    const send=(value,status=200)=>route.fulfill({status,json:value});
    if(p==='/api/bootstrap')return send(boot);
    if(p==='/api/curated')return send({walks:[]});
    if(p==='/api/poi-images')return send({});
    if(p==='/api/generate'){
     assert.equal(body.intent.route_mode,mode);boot.trip=clone(flow.trip);restoreTask('initial');requests.push('generate');await delay(850);
     return send({entry:{status:'success'},trip:boot.trip});
    }
    if(p==='/api/mine/classic'){
     assert.equal(body.trip_id,boot.trip.trip_id);await delay(750);
     if(!task)restoreTask('initial');
     if(smart&&task.classic_revision!==boot.trip.state_revision){
      // Simulate an in-flight GPS command returning the old mirror, followed
      // by a temporary bridge failure. The one reliable fix must be enough.
      if(boot.trip.status==='PLANNED'){
       directionSyncAttempts++;
       if(directionSyncAttempts===1)return send(responseTask());
       if(directionSyncAttempts===2)return send({error:'temporarily unavailable'},503);
      }
      restoreTask(boot.trip.status==='ACTIVE'?'started':'reversed');
     }
     return send(responseTask());
    }
    if(p==='/api/mine/tasks'&&body){
     await delay(500);if(failImport){failImport=false;return send({error:'guide upload unavailable'},503);}
     restoreTask('initial');Object.assign(task,{mine_status:'importing',nodes:{},original:[],versions:[],active_version:null,proposals:{},roles:[],job:null});return send(responseTask());
    }
    if(p==='/api/mine/history')return send({walks:[],favorites:[]});
    if(p.startsWith('/api/mine/tasks/')){
     const action=p.split('/')[5];
     if(action==='weather')return send({status:'unavailable'});
     if(!action){if(importReadyAt&&Date.now()>=importReadyAt){restoreTask('initial');importReadyAt=0;}return send(responseTask());}
     if(action==='import'){requests.push('import');await delay(500);task.job={action:'import',status:'queued'};task.revision++;importReadyAt=Date.now()+1800;return send(responseTask());}
     if(action==='preferences'){
      requests.push('preferences');assert.equal(body.revision,task.revision);Object.assign(task.preferences,{include:body.include,exclude:body.exclude,adjacent:body.adjacent,willing_detour:body.willing_detour});task.active_discovery=body.enabled;task.revision++;return send(responseTask());
     }
     if(action==='preview_adjust'){
      assert.equal(body.revision,task.revision);assert.match(body.text,/测试新增起点/);requests.push(action);restoreTask('adjusted');return send(responseTask());
     }
     if(action==='confirm'){
      assert.equal(body.proposal_id,task.assistant_proposal);assert.equal(body.revision,task.revision);requests.push(action);restoreTask('confirmed');
      if(spec.confirmedTrip)boot.trip=clone(spec.confirmedTrip);return send(responseTask());
     }
     if(action==='prepare_walk'){
      assert.equal(body.revision,task.revision);if(!smart){assert.equal(task.active_discovery,false);assert.deepEqual(task.preferences.include,['bookshop']);}requests.push(action);
      task.preview_confirmed_version=task.active_version;task.revision++;return send(responseTask());
     }
     if(action==='activate'){boot.mine_task=task.id;boot.trip=null;requests.push(action);return send({active:task.id});}
     if(action==='discovery-ui')return send({saved:true});
     if(action==='access'||action==='access_fix'||action==='position'){
      if(body?.location){task.position={location:body.location,accuracy:body.accuracy,mode:'gps',at:new Date().toISOString()};task.revision++;}
      return send(responseTask());
     }
     return send({error:'unhandled_fixture_command'},409);
    }
    if(p==='/api/reality')return send({weather:{status:'unavailable'}});
    if(p==='/api/guidance/location')return send({location:{...body.location,coordinate_system:'GCJ02'}});
    if(p==='/api/guidance/direction'){
     assert.ok(smart);assert.equal(body.direction,'reverse');assert.equal(body.revision,boot.trip.state_revision);
     requests.push('direction');boot.trip=clone(flow.reversedTrip);return send({trip:boot.trip});
    }
    if(p==='/api/guidance/route')return send({mode:body.mode,availability:'UNAVAILABLE',segments:[]});
    if(p==='/api/trip/action'&&smart){
     assert.equal(body.action,'start');assert.equal(body.revision,boot.trip.state_revision);
     assert.equal(task.preview_confirmed_version,task.active_version);
     requests.push('start-walk');boot.trip=clone(flow.startedTrip);return send({trip:boot.trip});
    }
    if(p.startsWith('/api/'))return send({error:'unavailable'},409);
    const file=path.resolve(frontend,'.'+(p==='/'?'/index.html':decodeURIComponent(p)));
    if(!file.startsWith(frontend+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile())return route.fulfill({status:404,body:'Not found'});
    return route.fulfill({status:200,body:fs.readFileSync(file),contentType:types[path.extname(file)]||'application/octet-stream'});
   });
   const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
   await page.addInitScript(()=>{
    const readFix=()=>JSON.parse(sessionStorage.getItem('preview-test-gps')||'null');
    const emit=(ok,err)=>{const fix=readFix();if(fix)ok({coords:{latitude:fix[0],longitude:fix[1],accuracy:5,heading:null,speed:null},timestamp:Date.now()});else err({code:1});};
    navigator.geolocation.getCurrentPosition=(ok,err)=>setTimeout(()=>emit(ok,err),0);
    navigator.geolocation.watchPosition=(ok,err)=>setTimeout(()=>emit(ok,err),30);
    navigator.geolocation.clearWatch=id=>clearTimeout(id);
   });
   if(mode==='plan_for_me'){
    await page.goto(base+'/#home');
    for(const width of [1440,440,430,390,375,320]){
     await page.setViewportSize({width,height:900});
     const actions=page.locator(width>760?'.hero-actions':'.journal-actions');
     await actions.waitFor();
     const plan=actions.locator('[data-action=plan]');
     assert.equal(await actions.locator('button,a').count(),1);
     assert.match(await plan.innerText(),/Plan my walk/);
     const bounds=await plan.boundingBox(),group=await actions.boundingBox();
     assert.ok(Math.abs(bounds.x+bounds.width/2-group.x-group.width/2)<2,'Primary action centered in its container');
     assert.ok(Math.abs(bounds.x+bounds.width/2-width/2)<2,'Primary action centered on the page');
     assert.equal(await page.getByText('Find your starting point',{exact:true}).count(),0);
     await page.screenshot({path:path.join(process.env.PREVIEW_SCREENSHOTS,'home-'+width+'.png')});
    }
    await page.locator('[data-action=language]').click();
    assert.match(await page.locator('.journal-actions [data-action=plan]').innerText(),/规划我的漫步/);
    assert.equal(await page.getByText('寻找出发的地方',{exact:true}).count(),0);
    await page.locator('[data-action=language]').click();
    await page.setViewportSize({width:1440,height:980});
    await page.locator('.hero-actions [data-action=plan]').click();
    await page.waitForURL('**/#plan');
    console.log('PASS centered single home action · 1440/440/320 · EN/ZH');
   }else await page.goto(base+'/#plan');
   await page.locator('[data-action=mode][data-value='+mode+']').click();
   if(mode==='make_it_mine'){
    await page.locator('#mine-share').fill('isolated guide fixture');await page.locator('[data-mine=import]').click();
   }else{
    if(mode==='plan_for_me')await page.locator('[data-action=interest][data-value=architecture]').click();
    else{
     const place=boot.pois.find(x=>x.id==='p28');await page.locator('[data-input=query]').fill(place.name_zh);await page.locator('[data-action=place][data-value=p28]').click();
    }
    await page.locator('#setup-form [type=submit]').click();
   }
   const loader=page.locator('.generation-page');
   await loader.waitFor();assert.equal(await loader.locator('.route-loader').count(),1);
   assert.equal(await loader.locator('.loading-line').count(),1);
   assert.match(await loader.innerText(),mode==='make_it_mine'?/Extracting and verifying your guide/:/Finding a connected walk around your preferences/);
   assert.equal(await page.locator('.setup-page .generation-page').count(),0);
   await page.screenshot({path:path.join(process.env.PREVIEW_SCREENSHOTS,mode+'-loading.png')});
   await page.waitForURL('**/#preview');await loader.waitFor();
   await page.locator('.route-preview-page #mine-map').waitFor();assert.equal(new URL(page.url()).hash,'#preview');
   assert.equal(await page.locator('#mine-adjust').isVisible(),false);
   assert.equal(await page.locator('.preview-source [aria-current=true]').count(),1);
   assert.equal(await page.locator('.preview-summary .preview-your-route,.preview-summary .preview-theme').count(),0);
   assert.equal(await page.locator('.preview-interests > p.small').first().innerText(),'Let TraceMate surprise you with hidden gems and interesting places along your walk, tailored to your interests.');
   const stops=()=>page.locator('[data-preview-stop]').evaluateAll(els=>els.map(el=>el.dataset.previewStop));
   const initialStops=await stops();
   assert.ok(initialStops.length>=2);
   const fit=()=>page.waitForFunction(()=>{
    const host=document.querySelector('#mine-map'),box=host.getBoundingClientRect(),ids=[...document.querySelectorAll('[data-preview-stop]')].map(el=>el.dataset.previewStop);
    return ids.length>0&&ids.every(id=>{const marker=host.querySelector('[data-marker="'+id+'"]');if(!marker)return false;const r=marker.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return x>=box.left&&x<=box.right&&y>=box.top&&y<=box.bottom;});
   });
   const align=async()=>{
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    const heading=await page.locator('.preview-heading').boundingBox(),workspace=await page.locator('.preview-workspace').boundingBox();
    assert.ok(Math.abs(heading.x-workspace.x)<2,'Heading and workspace must share the left edge');
   };
   for(const width of [1440,440,430,390,375,320]){
    await page.setViewportSize({width,height:980});await align();await fit();
    const font=selector=>page.locator(selector).first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize));
    assert.ok(await font('.preview-node-title')>=16);
    assert.ok(await font('.preview-source')>=14);
    assert.ok(await font('.preview-interests .mine-chips label')>=15);
    assert.ok(await font('.preview-toggle-main')>=18);
    assert.ok(await font('.preview-toggle-main')>await font('.preview-interests .mine-chips label'));
    const rail=page.locator('[data-preview-timeline]');
    if(await rail.evaluate(el=>el.scrollWidth>el.clientWidth+1)){
     await rail.evaluate(el=>{el.scrollLeft=0;el.dispatchEvent(new Event('scroll'));});
     assert.ok(await page.locator('[data-preview-scroll="-1"]').isHidden());
     await page.locator('[data-preview-scroll="1"]').click();await page.waitForFunction(()=>document.querySelector('[data-preview-timeline]').scrollLeft>0);
    }
    await page.screenshot({path:path.join(process.env.PREVIEW_SCREENSHOTS,mode+'-'+width+'.png'),fullPage:true});
   }
   assert.equal(await page.locator('.sheet-handle').count(),0);
   await page.locator('.preview-expand').click();assert.ok(await page.locator('.mine-map-shell.is-full').isVisible());
   await page.locator('.preview-expand').click();
   await page.locator('.preview-interests').scrollIntoViewIfNeeded();
   assert.ok(await page.locator('#mine-adjust').isVisible());
   await page.reload();await page.locator('#mine-adjust').waitFor();
   assert.ok(await page.locator('.preview-actions').evaluate(el=>getComputedStyle(el).position==='fixed'));
   await page.locator('#route-preview-adjust summary').click();
   await page.setViewportSize({width:1440,height:980});
   await page.locator('[data-preview-stop]').nth(1).click();
   assert.equal(await page.locator('[data-preview-stop]').nth(1).getAttribute('aria-pressed'),'true');
   const id=initialStops[1];assert.ok(await page.locator('[data-marker="'+id+'"].selected').count());
   await page.locator('[data-action=language]').click();assert.match(await page.locator('.preview-heading h1').innerText(),/路线预览/);await align();
   await page.locator('[data-action=language]').click();
   // Actual checkbox handlers persist each edit; nothing changes the spine.
   for(const input of await page.locator('[name=mine-interest]').all()){
    const desired=await input.getAttribute('value')==='bookshop';if(await input.isChecked()!==desired)await input.setChecked(desired);
   }
   await page.locator('#mine-active').uncheck();await page.waitForFunction(()=>!document.querySelector('#mine-active').checked);
   await page.waitForTimeout(300);assert.deepEqual(await stops(),initialStops);
   assert.deepEqual(task.preferences.include,['bookshop']);assert.equal(task.active_discovery,false);
   await page.locator('#route-preview-adjust summary').click();await page.locator('#mine-adjust').fill('把起点换成测试新增起点');
   await page.locator('[data-mine=improve]').click();await page.locator('.preview-change-note').waitFor();await fit();
   const revisedStops=await stops();assert.notEqual(revisedStops[0],initialStops[0]);assert.deepEqual(revisedStops.slice(1),initialStops.slice(1));
   assert.equal(await page.locator('[data-mine=start]').count(),0);
   await page.reload();await page.locator('.preview-change-note').waitFor();assert.deepEqual(await stops(),revisedStops);
   assert.equal(await page.locator('#mine-active').isChecked(),false);
   await page.locator('[data-mine=confirm]').click();await page.locator('[data-mine=start]').waitFor();
   await page.locator('[data-mine=start]').click();await page.locator('.smart-start').waitFor();
   assert.equal(new URL(page.url()).hash,'#route');assert.equal(await page.locator('.route-preview-page').count(),0);
   assert.ok(requests.includes('preview_adjust')&&requests.includes('confirm')&&requests.includes('prepare_walk'));
   if(mode==='make_it_mine')assert.ok(requests.includes('activate'));
   await page.locator('[data-mine=back-preview]').click();await page.locator('.route-preview-page #mine-map').waitFor();
   await page.locator(mode==='make_it_mine'?'[data-mine=new]':'[data-mine=back-planning]').click();
   await page.locator(mode==='make_it_mine'?'#mine-share':'#setup-form').waitFor();
   assert.equal(new URL(page.url()).hash,'#plan');assert.equal(await page.locator('[data-action=mode][data-value='+mode+']').getAttribute('aria-pressed'),'true');
   if(mode==='make_it_mine'){
    failImport=true;await page.locator('#mine-share').fill('keep this guide after failure');
    await page.locator('[data-mine=import]').click();await loader.waitFor();
    await page.locator('#mine-share').waitFor();assert.equal(await page.locator('#mine-share').inputValue(),'keep this guide after failure');
    assert.equal(await page.locator('[data-mine=import]').isEnabled(),true);
   }else{
    // Do not rely on the AI-edited (direction-locked) fixture to test GPS.
    smart=true;flow=spec.smart;task=null;
    // The earlier refresh restores the preview, not an unsaved setup form.
    if(mode==='plan_for_me'){
     const tag=page.locator('[data-action=interest][data-value=architecture]');
     if(await tag.getAttribute('aria-pressed')!=='true')await tag.click();
    }else{
     const place=boot.pois.find(x=>x.id==='p28');
     await page.locator('[data-input=query]').fill(place.name_zh);
     const pick=page.locator('[data-action=place][data-value=p28]');
     if(await pick.getAttribute('aria-pressed')!=='true')await pick.click();
    }
    await page.locator('#setup-form [type=submit]').click();
    await page.locator('.route-preview-page #mine-map').waitFor();
    await page.evaluate(coords=>{sessionStorage.setItem('preview-test-gps',JSON.stringify(coords));window.smartHashes=[];window.addEventListener('hashchange',()=>window.smartHashes.push(location.hash));},flow.trip.active_route.ordered_pois.at(-1).estimated_coordinates);
    await page.locator('[data-mine=start]').click();
    await page.locator('.smart-start.start-ready').waitFor();
    assert.ok(requests.includes('direction'));
    assert.equal(task.classic_revision,boot.trip.state_revision);
    assert.equal(task.preview_confirmed_version,task.active_version);
    assert.deepEqual(await page.evaluate(()=>window.smartHashes),['#route']);
    const reversedFirst=flow.reversed.versions.find(v=>v.id===flow.reversed.active_version).stops[0].node_id;
    assert.ok(directionSyncAttempts>=3);
    assert.equal(await page.locator('.itinerary-stop').first().getAttribute('data-stop'),reversedFirst);
    await page.waitForTimeout(1500);assert.equal(new URL(page.url()).hash,'#route');
    await page.reload();await page.locator('.smart-start.start-ready').waitFor();
    assert.equal(new URL(page.url()).hash,'#route');
    await page.locator('[data-action=start]').click();await page.locator('.smart-start').waitFor({state:'hidden'});
    assert.ok(requests.includes('start-walk'));
    await page.locator('.walk-workspace').waitFor();assert.equal(boot.trip.status,'ACTIVE');assert.equal(new URL(page.url()).hash,'#route');
    console.log('PASS GPS reversal, preview confirmation, reload and start '+mode);
   }
   assert.deepEqual(errors,[]);console.log('PASS browser '+mode+' · 1440/440/320 · EN/ZH · map focus · AI preview · reload · preferences · Smart Start');
   await context.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
'''

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        fixture=Path(tmp)/'preview.json';fixture.write_text(json.dumps(states(),ensure_ascii=False),encoding='utf-8')
        screenshots=ROOT/'.runtime/research/route-preview-smoke';screenshots.mkdir(parents=True,exist_ok=True)
        env={**os.environ,'PREVIEW_FIXTURE':str(fixture),'PREVIEW_SCREENSHOTS':str(screenshots)}
        subprocess.run(['node','-'],input=SCRIPT,text=True,encoding='utf-8',cwd=ROOT,env=env,check=True,timeout=180)
