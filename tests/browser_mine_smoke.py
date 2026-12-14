"""Integrated main-site browser acceptance with isolated synthetic provider fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.asgi_server import ASGIServer
from src.fastapi_app import create_app
from src.web_app import WebApplication
from research.mine_service import MineLab
from research.lab_service import Store
from research.lab_import import Importer
from research.lab_ai import AI
from tests.test_mine_verification import World
from tests.test_mine_walk import seed
ROOT=Path(__file__).resolve().parents[1]
class NearbyWorld(World):
    def nearby(self,*args):
        from tests.test_lab_pipeline import row
        r=row();r.update(location={'lat':31.2005,'lng':121.409,'coordinate_system':'GCJ02'},
                         rating=4.8,tags='自家烘焙;单品咖啡');return [r]
    def search_around(self,origin,**kwargs):
        from tests.test_lab_pipeline import row
        return [{**row(),'name':'公共厕所','poi_id':str(i),'typecode':'200300','type':'公共厕所',
                 'location':{'lng':121.404,'lat':31.202,'coordinate_system':'GCJ02'}} for i in range(3)]
class Reply:
    def complete(self,messages,tools):
        import json
        names={tool['function']['name'] for tool in tools}
        def call(name,args):
            return {'role':'assistant','tool_calls':[{'id':name,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},{}
        if 'walk_state' not in names:
            return {'role':'assistant','content':''},{}
        if messages[-1]['role']=='tool':
            return {'role':'assistant','content':'我把步行信息放在下方，你随时可以看看。'},{}
        query=messages[-1]['content']
        context=json.loads(messages[0]['content'].split('Current context (data): ',1)[1])
        if '测试茶馆' in query:return call('navigate_before_next',{'name':'测试茶馆'})
        if '厕所' in query:return call('find_nearby',{'category':'toilet'})
        if '怎么走' in query and context['previous_places']:
            return call('preview_branch',{'node_id':context['previous_places'][0]['node_id']})
        return call('walk_state',{})

    def stream_reply(self,messages,emit):
        import time
        emit('可以。');time.sleep(.35);emit('你可以看地图上的路线。')
        return '可以。你可以看地图上的路线。',{}

SCRIPT=r'''
const {chromium}=require('./research/node_modules/playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:process.env.PREVIEW_BROWSER||'msedge',headless:true});const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
await page.goto(process.env.MINE_TEST_URL+'/#plan');await page.locator('[data-action="mode"][data-value="make_it_mine"]').click();await page.locator('.mine-page').waitFor();
await page.locator('[data-action="mode"][data-value="places_in_mind"]').click();await page.locator('#setup-form').waitFor();await page.locator('[data-action="mode"][data-value="plan_for_me"]').click();assert.equal(await page.locator('#setup-form').count(),1);
for(const lang of ['en','zh']){
 if(await page.locator('html').getAttribute('lang')!==(lang==='zh'?'zh-CN':'en'))await page.locator('[data-action=language]').click();
 for(const width of [1440,440,320]){
  await page.setViewportSize({width,height:900});
  for(const mode of ['places_in_mind','plan_for_me','make_it_mine']){
   await page.locator('[data-action=mode][data-value="'+mode+'"]').click();
   assert.ok(await page.locator('.setup-heading').count());
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await page.screenshot({path:'.runtime/research/review-'+lang+'-'+width+'-'+mode+'.png'});
  }
 }
}
// A historical ready guide must never take over either entry point.
await page.locator('#mine-share').waitFor();await page.goto(process.env.MINE_TEST_URL+'/#route');
assert.equal(await page.locator('#mine-map').count(),0);
await page.goto(process.env.MINE_TEST_URL+'/#plan');await page.locator('#mine-share').waitFor();
// Supply the verified offline fixture as the response to this explicit import.
const tid=await page.evaluate(async()=>(await(await fetch('/api/mine/tasks')).json()).tasks[0].id);
let imports=0;
await page.route('**/api/mine/tasks/*/import',async route=>{
 const input=route.request().postDataJSON();
 if(!imports++){
  assert.equal(input.share,'https://xhslink.com/o/sample');
  const draft=await (await page.request.get(route.request().url().replace('/import',''))).json();
  await route.fulfill({json:{...draft,mine_status:'importing',job:{action:'import',status:'partial',error:'guide_provider_retry'}}});
  return;
 }
 assert.equal(input.text,'offline fixture');
 const response=await page.request.get(process.env.MINE_TEST_URL+'/api/mine/tasks/'+tid);
 await route.fulfill({json:await response.json()});
});
await page.locator('#mine-share').fill('https://xhslink.com/o/sample');
await page.locator('[data-mine=import]').click();
await page.locator('.mine-page [role=alert]').waitFor();
assert.equal(await page.locator('#mine-share').inputValue(),'https://xhslink.com/o/sample');
await page.locator('#mine-text').fill('offline fixture');await page.locator('[data-mine=import]').click();await page.locator('#mine-map').waitFor();
await page.locator('[name=mine-interest][value=snack]').click();
await page.waitForFunction(()=>!document.querySelector('[data-mine=start]').disabled);
await page.waitForFunction(async tid=>(await(await fetch('/api/mine/tasks/'+tid)).json()).preferences.include.includes('snack'),tid);
await page.waitForFunction(()=>document.querySelector('[value=snack]').checked);
assert.equal(await page.locator('#mine-preferences').count(),0);
assert.match(await page.getByRole('heading',{name:/选填|optional/}).last().innerText(),/选填|optional/);
assert.equal(await page.locator('.mine-itinerary').locator('..').getAttribute('open'),null);
assert.ok(await page.locator('.mine-metrics b').first().textContent()!=='0 m');
for(const width of [1440,440,320]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`overflow ${width}`);await page.screenshot({path:`.runtime/research/mine-${width}.png`,fullPage:true});}
await page.setViewportSize({width:1440,height:1000});
const map=await page.locator('.mine-map-shell').boundingBox(),panel=await page.locator('.mine-panel').boundingBox();assert.ok(panel.x+panel.width<=map.x+1);
assert.equal(await page.locator('[data-mine=access]').count(),0);
await page.evaluate(()=>{window.originalWatch=navigator.geolocation.watchPosition.bind(navigator.geolocation);
 navigator.geolocation.watchPosition=(ok,err)=>{setTimeout(()=>err({code:1}),5);return 0;};});
await page.locator('[data-mine=start]').click();await page.locator('[data-mine=access]').waitFor();
await page.locator('.smart-start [role=status]').waitFor();
const divider=page.locator('.walk-workspace .workspace-divider');
const sidebar=page.locator('#route-itinerary');
const mapShell=page.locator('.mine-map-shell');
assert.equal(await page.locator('.walk-workspace > #route-itinerary').count(),1);
assert.equal(await page.locator('.walk-workspace > #route-map').count(),1);
assert.equal(await page.locator('.itinerary-list .walking-segment').count(),1);
assert.match(await page.locator('.walking-segment').innerText(),/米.*分钟|公里.*分钟|km.*min/);
assert.equal(await page.locator('.mine-map-tools').count(),0);
const thumb=page.locator('.stop-thumbnail img').first();
await thumb.scrollIntoViewIfNeeded();
await page.waitForFunction(()=>document.querySelector('.stop-thumbnail img')?.naturalHeight>1000);
assert.ok((await thumb.boundingBox()).height<=67);
assert.ok((await page.locator('.itinerary-stop').first().boundingBox()).height<140);
const bar=await divider.boundingBox(),sidebarBefore=await sidebar.boundingBox(),mapBefore=await mapShell.boundingBox();
assert.ok(mapBefore.width>500 && sidebarBefore.x+sidebarBefore.width<=mapBefore.x);
assert.ok(Math.abs(await sidebar.evaluate(el=>el.clientWidth)+mapBefore.width+bar.width-1440)<20);
const legend=await mapShell.locator('.map-legend').boundingBox(),launcher=await mapShell.locator('.mine-chat-launcher').boundingBox();
assert.ok(legend.y>=launcher.y+launcher.height || legend.x+legend.width<=launcher.x);

await page.screenshot({path:'.runtime/research/your-walk-imported-desktop.png'});

await page.mouse.move(bar.x+bar.width/2,bar.y+bar.height/2);
await page.mouse.down();
await page.mouse.move(bar.x+bar.width/2+100,bar.y+bar.height/2,{steps:5});
assert.ok((await sidebar.boundingBox()).width>sidebarBefore.width+85);
assert.ok((await mapShell.boundingBox()).width<mapBefore.width-85);
await page.mouse.up();
await divider.focus();await divider.press('Home');assert.equal(await divider.getAttribute('aria-valuenow'),'25');
await divider.press('ArrowRight');assert.equal(await divider.getAttribute('aria-valuenow'),'27');
await page.setViewportSize({width:390,height:844});
assert.equal(await divider.isVisible(),false);
assert.ok(await page.locator('.walk-tools').isVisible());
await page.screenshot({path:'.runtime/research/your-walk-imported-mobile.png'});
await page.locator('a[href="#me"]').click();
await page.locator('.account-task').waitFor();
assert.equal(await page.locator('.account-task .account-current-cover').count(),0);
assert.ok(await page.locator('.account-task .account-current-copy').evaluate(el=>el.clientWidth>innerWidth*.72));
await page.screenshot({path:'.runtime/mobile-my-no-photo.png'});
await page.locator('[data-action=account-open-current]').click();
await page.locator('.smart-start').waitFor();
await mapShell.locator('.mine-chat-launcher').waitFor({timeout:4000});
assert.equal(await mapShell.locator('.map-controls').isVisible(),false);
assert.equal(await mapShell.locator('.walk-arrival-overlay,.map-arrival-history,.arrived-history').count(),0);

assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
await page.setViewportSize({width:1440,height:1000});

await page.locator('[data-mine=back-preview]').click();await page.locator('.route-preview-page #mine-map').waitFor();assert.equal(await page.locator('#mine-adjust').isVisible(),false);
await page.locator('[data-mine=start]').click();
await page.waitForFunction(()=>document.querySelector('.workspace-divider')?.getAttribute('aria-valuenow')==='27');

for(const code of [1,3]){
 await page.evaluate(code=>{navigator.geolocation.watchPosition=(ok,err)=>{setTimeout(()=>err({code}),5);return 0;};},code);
 await page.locator('[data-mine="access"]').click();
 await page.waitForFunction(()=>{const t=document.querySelector('.start-location-note')?.textContent;return t && !t.includes('正在获取')&&!t.includes('Getting your current');});
 assert.equal(await page.locator('.mine-branch').count(),0);
}
await page.evaluate(()=>navigator.geolocation.watchPosition=window.originalWatch);
await page.context().grantPermissions(['geolocation']);await page.context().setGeolocation({latitude:31.2,longitude:121.4,accuracy:8});
await page.locator('[data-mine="access"]').click();await page.waitForFunction(async id=>(await(await fetch('/api/mine/tasks/'+id)).json()).branch?.kind==='start_access',tid);
await page.locator('[data-mine="start-walking"]').click();await page.locator('[data-mine=end]').waitFor();assert.equal(await page.locator('#mine-state').count(),0);assert.equal(await page.locator('#route-itinerary [data-mine=chat-toggle]').count(),0);
await page.locator('.mine-chat-launcher').click();
const chat=page.locator('#mine-chat'),grip=page.locator('.mine-chat-grip');
const beforeChat=await chat.boundingBox(),handle=await grip.boundingBox();
await page.mouse.move(handle.x+32,handle.y+handle.height/2);
await page.mouse.down();
await page.mouse.move(handle.x-68,handle.y+handle.height/2-48,{steps:5});
await page.mouse.up();
const afterChat=await chat.boundingBox();
assert.ok(afterChat.x<beforeChat.x-80 && afterChat.y<beforeChat.y-35);
await grip.press('ArrowRight');
assert.ok((await chat.boundingBox()).x>afterChat.x+15);
await grip.press('Escape');assert.equal(await chat.count(),0);
await page.locator('.mine-chat-launcher').click();
assert.ok((await chat.boundingBox()).x>afterChat.x+15);
for(const [i,query] of ['附近厕所在哪里','怎么走','接下来还有多远'].entries()){
 await page.locator('#mine-chat-text').fill(query);await page.locator('#mine-chat-form button[type=submit]').click();
 assert.equal(await page.locator('.mine-chat-history .user').last().textContent(),query);
 await page.waitForFunction(n=>document.querySelectorAll('.mine-chat-history .assistant:not(#mine-live-reply)').length===n,i+1);
 assert.equal(await page.locator('.mine-chat-history article').count(),i===0?1:0);
}
await page.evaluate(()=>{window.SpeechRecognition=class{
 start(){this.onstart?.();setTimeout(()=>{this.onresult?.({results:[{isFinal:true,0:{transcript:'去下一站之前先导航到测试茶馆'}}]});this.onend?.();},60);}
 stop(){this.onend?.();}abort(){}
};});
await page.locator('[data-walk-mic]').click();
await page.waitForFunction(()=>document.querySelector('#mine-chat-text').value.includes('测试茶馆'));
assert.equal(await page.locator('.mine-chat [data-mine=branch]').count(),0);
await page.locator('#mine-chat-form button[type=submit]').click();
await page.locator('.mine-chat [data-mine=branch]').waitFor();
const preview=await page.evaluate(async id=>(await(await fetch('/api/mine/tasks/'+id)).json()).branch_preview,tid);
assert.equal(preview.before_next,true);assert.equal(preview.legs.length,2);
await page.locator('.mine-chat [data-mine="chat-toggle"]').click();
await page.locator('.mine-debug summary').click();await page.locator('[data-mine="simulation"]').click();await page.locator('#mine-play').waitFor();await page.locator('#mine-speed').selectOption('20');await page.locator('#mine-play').click();await page.locator('#mine-kmh').fill('7');await page.locator('#mine-kmh').press('Tab');await page.waitForFunction(()=>document.querySelector('.mine-discovery [data-mine="branch"]'),{},{timeout:110000});await page.locator('#mine-play').click();
const simId=await page.evaluate(()=>localStorage.getItem('tracemate-mine-task'));assert.notEqual(simId,tid);const sim=await page.evaluate(async id=>(await fetch('/api/mine/tasks/'+id)).json(),simId);assert.equal(sim.clock.mode,'simulation');assert.ok(sim.position);assert.ok(sim.recommendations[0]?.decision_seconds<=180);console.log('Automatic discovery',JSON.stringify({elapsed:sim.clock.now-sim.walk_started_at,metres:sim.spine_progress_m,count:sim.recommendations.length}));
const card=page.locator('.mine-discovery');assert.equal(await card.count(),1);
await card.scrollIntoViewIfNeeded();
await page.mouse.move(4,4);await page.evaluate(()=>document.activeElement?.blur());
await page.locator('[data-mine=expand-discovery]').waitFor({timeout:sim.discovery_bundle.required_ms+7000});
await page.waitForFunction(async ({id,event,required})=>((await(await fetch('/api/mine/tasks/'+id+'?debug=1')).json()).bundle_exposure_ms[event]||0)>=required,
 {id:simId,event:sim.discovery_bundle.id,required:sim.discovery_bundle.required_ms});
await page.locator('[data-mine=expand-discovery]').click();await card.waitFor();
await page.locator('.mine-discovery [data-mine="branch"]').first().waitFor();await page.locator('.mine-discovery [data-mine="branch"]').first().click();await page.locator('[data-mine="return"]').waitFor();await page.locator('[data-mine="return"]').click();await page.waitForFunction(()=>document.querySelector('.mine-branch h2')?.textContent.match(/返回主线|Returning/));await page.locator('[data-mine="cancel_branch"]').click();await page.waitForFunction(()=>!document.querySelector('[data-mine="return"]'));
// Replay a fixed two-member event and advance only one member's spatial validity.
const simUrl=process.env.MINE_TEST_URL+'/api/mine/tasks/'+simId;
const unchanged=await(await page.request.get(simUrl)).json();
const item=sim.recommendations[0],secondId='fixture_second_discovery',eventId='bundle_browser_fixture';
const secondNode={...sim.nodes[item.node_id],node_id:secondId,name:'测试书房',
 attributes:{...sim.nodes[item.node_id].attributes,name:{value:'测试书房',status:'known'},category:{value:'bookshop',status:'known'}}};
const other={...item,node_id:secondId,poi_id:'fixture_poi_2',category:'bookshop',row:{...item.row,name:'测试书房'}};
const forced={...unchanged,job:{action:'position',status:'done'},branch:null,visible_bundle_ms:0,visible_member_ms:{},
 nodes:{...unchanged.nodes,[secondId]:secondNode},discovery_bundle:{id:eventId,initial_count:2,status:'expanded',required_ms:20000,member_ids:[item.node_id,secondId]}};
await page.route('**/api/mine/tasks/'+simId+'/exposure',r=>r.request().postDataJSON().bundle_id===eventId?r.fulfill({json:{saved:true}}):r.continue());
let passed=false;
await page.route(simUrl,r=>r.fulfill({json:{...forced,revision:unchanged.revision+(passed?20:10),
 recommendations:[passed?{...item,off_route:{reason:'passed_departure_after_consistent_fixes',extra_minutes:5}}:item,other],
 discovery_log:{[item.node_id]:{node_id:item.node_id,status:'shown'},[secondId]:{node_id:secondId,status:'shown'}}}}));
await page.setViewportSize({width:390,height:770});
await card.waitFor();assert.equal(await card.locator('[data-discovery-member]').count(),2);
await page.locator('.discovery-peek').waitFor();
await page.screenshot({path:'.runtime/mobile-discovery.png'});
await page.locator('.discovery-peek').click();
await page.locator('.panel-discover .discovery-bundle').waitFor();
await page.locator('[data-mine=panel-close]').click();
await page.setViewportSize({width:1440,height:1000});
await card.locator('[data-mine=discovery-next]').click();
await page.waitForFunction(()=>document.querySelector('[data-discovery-index]')?.textContent==='2 / 2');
assert.ok(await page.locator('[data-marker="'+secondId+'"].selected').count());
await card.locator('[data-mine=discovery-prev]').click();
await page.waitForFunction(()=>document.querySelector('[data-discovery-index]')?.textContent==='1 / 2');
await card.scrollIntoViewIfNeeded();await page.mouse.move(4,4);await page.evaluate(()=>document.activeElement?.blur());
await page.waitForTimeout(1000);passed=true;
await page.waitForFunction(()=>document.querySelector('.discovery-distance')?.textContent.includes('5'));
assert.equal(await card.locator('[data-mine=branch]').first().isEnabled(),true);
await page.waitForTimeout(1000);assert.equal(await card.count(),1);
assert.equal(await card.locator('[data-discovery-member]').count(),2);
await card.waitFor({state:'detached',timeout:27000});
await page.locator('[data-mine=discovery-history]').click();
assert.ok(await page.locator('.discovery-history-card').first().isVisible());
assert.equal(await page.locator('#mine-tab-discoveries').getAttribute('aria-selected'),'true');
await page.locator('.mine-chat [data-mine=chat-toggle]').click();
await page.unroute(simUrl);await page.unroute('**/api/mine/tasks/'+simId+'/exposure');
const original=await page.evaluate(async id=>(await fetch('/api/mine/tasks/'+id)).json(),tid);assert.equal(original.clock.mode,'real');assert.equal(original.position.mode,'gps');
await page.reload();await page.locator('#mine-map').waitFor();assert.equal(await page.locator('.arrival-card,[data-action=nav-demo],[data-action=settings]').count(),0);await page.goto(process.env.MINE_TEST_URL+'/#plan');await page.reload();await page.locator('[data-action=mode][data-value=make_it_mine]').click();await page.locator('#mine-share').waitFor();assert.equal(await page.locator('#mine-share').inputValue(),'');
await page.goto(process.env.MINE_TEST_URL+'/#route');await page.locator('#mine-map').waitFor();assert.equal(await page.locator('#mine-share').count(),0);
if(await page.locator('[data-mine=real]').count()){
 if(!await page.locator('[data-mine=real]').isVisible())await page.locator('.mine-debug summary').click();
 await page.locator('[data-mine=real]').click();
}
await page.locator('[data-mine=end]').click();await page.locator('.settlement-page a[href="#me"]').waitFor();
assert.equal(await page.locator('.settlement-metrics section').count(),3);
for(const width of [1440,440,320]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);}
await page.setViewportSize({width:1440,height:1000});
await page.reload();await page.locator('.settlement-page').waitFor();
assert.equal((await page.evaluate(async()=>(await(await fetch('/api/bootstrap')).json()).mine_task)),null);
const journal=await page.evaluate(async()=>(await(await fetch('/api/mine/history')).json()).walks);
assert.equal(journal.length,1);assert.equal(journal[0].stops.length,2);
await page.locator('.settlement-page a[href="#me"]').click();await page.locator('.account-history [data-action=account-record]').waitFor();
assert.equal(await page.locator('.account-current-card').count(),0);
await page.locator('.account-history [data-action=account-record]').first().click();await page.locator('.settlement-page').waitFor();

// Each classic setup reaches the same shared workspace and isolated simulator.
for(const [mode,intent] of [
 ['plan_for_me',{available_minutes:180,interest_tags:['architecture','local_life'],preferred_zone:'wukang_fuxing_xujiahui'}],
 ['places_in_mind',{available_minutes:240,must_go_poi_ids:['p28','p5'],preferred_zone:'west_bund'}]
]){
 const generated=await page.evaluate(async ({mode,intent})=>(await fetch('/api/generate',{method:'POST',
  headers:{'Content-Type':'application/json'},body:JSON.stringify({expected_current_trip_id:null,intent:{route_mode:mode,...intent}})})).json(),{mode,intent});
 assert.equal(generated.entry.status,'success',JSON.stringify(generated.entry.errors));
 await page.goto(process.env.MINE_TEST_URL+'/#route');
 await page.reload();
 await page.locator('.route-preview-page #mine-map').waitFor();assert.equal(new URL(page.url()).hash,'#preview');
 assert.equal(await page.locator('#mine-adjust').isVisible(),false);
 await page.locator('[data-mine=start]').click();await page.locator('.smart-start').waitFor();
 await page.locator('#mine-map').waitFor();
 assert.match(await page.locator('.route-heading h1').innerText(),/→/);
 assert.equal(await page.locator('[data-action=nav-demo],[data-action=settings],.arrival-card').count(),0);
 assert.equal(await page.locator('.mine-debug').getAttribute('open'),null);
 await page.locator('.mine-debug summary').click();
 await page.locator('[data-mine=simulation]').click();
 await page.locator('#mine-play').waitFor().catch(async error=>{console.log('Classic simulation',mode,await page.locator('.mine-debug,.mine-message,.start-location-note').allTextContents());throw error;});
 await page.locator('#mine-speed').selectOption('20');
 await page.locator('#mine-play').click();
 await page.waitForFunction(()=>Number(document.querySelector('#mine-simulator progress').value)>5);
 assert.ok(await page.locator('.mine-findings').count());
 assert.match(await page.locator('.route-metrics').innerText(),/距下一站|To next stop/);
 await page.locator('[data-mine=end]').click();await page.locator('.settlement-page').waitFor();
 await page.reload();await page.locator('.settlement-page').waitFor();
 const simEnd=await page.evaluate(async()=>(await(await fetch('/api/bootstrap')).json()));
 assert.equal(simEnd.trip,null);assert.equal(simEnd.settlement.kind,'simulation');
 await page.locator('.settlement-page a[href="#me"]').click();
 await page.locator('.account-history [data-action=account-restore][data-value="'+generated.trip.trip_id+'"]').click();
 await page.locator('#mine-map').waitFor();
 const first=generated.trip.active_route.ordered_pois[0].estimated_coordinates;
 await page.route('**/api/guidance/location',r=>{const current=r.request().postDataJSON().location;
  return r.fulfill({json:{location:{...current,coordinate_system:'GCJ02'}}});});
 await page.context().setGeolocation({latitude:first[0],longitude:first[1],accuracy:8});
 await page.locator('.smart-start [data-action=start]').click({timeout:16000});
 await page.waitForFunction(async ()=>(await(await fetch('/api/bootstrap')).json()).trip.visited_poi_ids.length===1);
 await page.waitForFunction(()=>document.querySelector('.itinerary-stop.past .stop-number svg'));
 assert.equal(await page.locator('.walk-arrival-overlay,.map-arrival-history').count(),0);
 assert.equal(await page.locator('[data-action=manual-start],[data-mine=complete-classic],.arrival-card').count(),0);
 assert.ok(await page.locator('.walk-heading-title .show-walk-stop').isVisible());
 assert.equal(await page.locator('[data-mine=back-preview]').count(),0);
 await page.locator('.mine-chat-launcher').click();
 await page.locator('#mine-chat-text').fill('接下来还要走多久？');
 await page.locator('#mine-chat-form button[type=submit]').click();
 await page.locator('.mine-chat-history .assistant:not(#mine-live-reply)').waitFor();
 await page.locator('.mine-chat [data-mine=chat-toggle]').click();
 const metrics=await page.locator('.route-metrics').boundingBox(),favorite=await page.locator('.walk-heading-stats .favorite-button').boundingBox();
 assert.ok(favorite.x>=metrics.x+metrics.width && favorite.y<metrics.y+metrics.height,'Favorite belongs beside walking metrics');
 await page.locator('#route-itinerary').evaluate(panel=>{panel.scrollTop=0;});
 await page.screenshot({path:'.runtime/research/your-walk-'+mode+'-active.png'});
 await page.locator('[data-mine=end]').click();
 await page.locator('[data-action=confirm-action]').click();
 await page.locator('.settlement-page').waitFor();
 await page.reload();await page.locator('.settlement-page').waitFor();
 const ended=await page.evaluate(async()=>(await(await fetch('/api/bootstrap')).json()));
 assert.equal(ended.trip,null);assert.equal(ended.settlement.kind,'classic');
 assert.equal(ended.account.current_trip_id,null);
}
assert.deepEqual(errors,[]);await browser.close();console.log('main-site Make it mine: 3 modes, 1440/440/320, free walk, contextual assistant, continuous simulation, discovery branch/return/cancel, isolation, restore passed');
})().catch(e=>{console.error(e);process.exit(1)});
'''
if __name__=='__main__':
    (ROOT/'.runtime/research').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'AMAP_API_KEY':'','AMAP_WEB_SERVICE_KEY':'','AMAP_JS_API_KEY':'','DEEPSEEK_API_KEY':'','TRACEMATE_PUBLIC_HOST':'','TRACEMATE_PUBLIC_HOST_FILE':'','RENDER_EXTERNAL_HOSTNAME':''}):
        business=WebApplication(db_path=Path(tmp)/'accounts.db');token,session=business.session()
        owner=session['owner'];lab=MineLab(Store(Path(tmp)/'t.db'),NearbyWorld(),ai=AI(Reply()),importer=Importer(Path(tmp)/'imports'));fixture=seed(lab,owner);fixture['preferences']['include']=['cafe']
        tall='data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%20width=%22300%22%20height=%223000%22/%3E'
        fixture['nodes'][fixture['original'][0]['node_id']]['attributes']['photo']={'value':tall}
        lab.store.save(fixture,fixture['revision'])
        app=create_app(business);app.state.mine=lab
        # Bootstrap fixture session, retaining regular request ownership checks.
        original_session=business.session
        business.session=lambda supplied=None:original_session(supplied or token)
        server=ASGIServer(('127.0.0.1',0),app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            result=subprocess.run(['node','-e',SCRIPT],cwd=ROOT,env={**os.environ,'MINE_TEST_URL':f'http://127.0.0.1:{server.server_port}'},timeout=300)
            if result.returncode:raise SystemExit(result.returncode)
        finally:server.shutdown();server.server_close();thread.join(5);lab.shutdown();business.database.conn.close()
