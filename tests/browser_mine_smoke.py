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
        r=row();r['location']={'lat':31.2005,'lng':121.409,'coordinate_system':'GCJ02'};return [r]
    def services(self,origin,category):
        from tests.test_lab_pipeline import row
        return [{**row(),'name':'公共厕所','poi_id':str(i),'location':{'lng':121.404,'lat':31.202,'coordinate_system':'GCJ02'}} for i in range(3)]
class Reply:
    def complete(self,messages,tools):
        import json
        if messages[-1]['role']=='user' and 'request' in messages[-1]['content']:
            data=json.loads(messages[-1]['content']);query=data['request']
            if '测试茶馆' in query:
                return {'role':'assistant','tool_calls':[{'id':'detour','type':'function','function':{'name':'navigate_before_next','arguments':json.dumps({'name':'测试茶馆'})}}]},{}
            if '厕所' in query or ('怎么走' in query and data['previous_places']):
                name,args=('find_nearby',{'category':'toilet'}) if '厕所' in query else ('preview_branch',{'node_id':data['previous_places'][0]['node_id']})
                return {'role':'assistant','tool_calls':[{'id':'t','type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},{}
        name='finish' if messages[-1]['role']=='tool' else 'walk_state'
        return {'role':'assistant','content':None,'tool_calls':[{'id':name,'type':'function','function':{'name':name,'arguments':'{}'}}]},{}
SCRIPT=r'''
const {chromium}=require('./research/node_modules/playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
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
await page.route('**/api/mine/tasks/*/import',async route=>{
 const response=await page.request.get(process.env.MINE_TEST_URL+'/api/mine/tasks/'+tid);
 await route.fulfill({json:await response.json()});
});
await page.locator('#mine-share').fill('offline fixture');await page.locator('[data-mine=import]').click();await page.locator('#mine-map').waitFor();
await page.locator('[name=mine-interest][value=snack]').click();
await page.waitForFunction(()=>!document.querySelector('[data-mine=start]').disabled);
await page.waitForFunction(async tid=>(await(await fetch('/api/mine/tasks/'+tid)).json()).preferences.include.includes('snack'),tid);
await page.waitForFunction(()=>document.querySelector('[value=snack]').checked);
assert.equal(await page.locator('#mine-preferences').count(),0);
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
assert.match(await page.locator('.walking-segment').innerText(),/km.*分钟|km.*min/);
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
assert.equal(await page.locator('.sheet-handle').isVisible(),true);
await page.screenshot({path:'.runtime/research/your-walk-imported-mobile.png'});
const mobileLauncher=await mapShell.locator('.mine-chat-launcher').boundingBox(),mobileControls=await mapShell.locator('.map-controls').boundingBox();
assert.ok(mobileLauncher.x+mobileLauncher.width<mobileControls.x);

assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
await page.setViewportSize({width:1440,height:1000});

await page.locator('[data-mine=back-preview]').click();await page.locator('#mine-adjust').waitFor();
await page.locator('[data-mine=start]').click();
await page.waitForFunction(()=>document.querySelector('.workspace-divider')?.getAttribute('aria-valuenow')==='27');

for(const code of [1,3]){
 await page.evaluate(code=>{navigator.geolocation.watchPosition=(ok,err)=>{setTimeout(()=>err({code}),5);return 0;};},code);
 await page.locator('[data-mine="access"]').click();
 await page.waitForFunction(()=>{const t=document.querySelector('.mine-message').textContent;return t && !t.includes('正在获取')&&!t.includes('Getting your current');});
 assert.equal(await page.locator('.mine-branch').count(),0);
}
await page.evaluate(()=>navigator.geolocation.watchPosition=window.originalWatch);
await page.context().grantPermissions(['geolocation']);await page.context().setGeolocation({latitude:31.2,longitude:121.4,accuracy:8});
await page.locator('[data-mine="access"]').click();await page.waitForFunction(async id=>(await(await fetch('/api/mine/tasks/'+id)).json()).branch?.kind==='start_access',tid);
await page.locator('[data-mine="arrive"]').click();await page.locator('[data-mine=end]').waitFor();assert.equal(await page.locator('#mine-state').count(),0);assert.equal(await page.locator('#route-itinerary [data-mine=chat-toggle]').count(),0);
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
 await page.waitForFunction(n=>document.querySelectorAll('.mine-chat-history .assistant').length===n,i+1);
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
const simId=await page.evaluate(()=>localStorage.getItem('tracemate-mine-task'));assert.notEqual(simId,tid);const sim=await page.evaluate(async id=>(await fetch('/api/mine/tasks/'+id)).json(),simId);assert.equal(sim.clock.mode,'simulation');assert.ok(sim.position);assert.ok(sim.clock.now-sim.walk_started_at>=300);console.log('Automatic discovery',JSON.stringify({elapsed:sim.clock.now-sim.walk_started_at,metres:sim.spine_progress_m,count:sim.recommendations.length}));
const card=page.locator('.mine-discovery');assert.equal(await card.count(),1);
await card.scrollIntoViewIfNeeded();
await page.mouse.move(4,4);await page.evaluate(()=>document.activeElement?.blur());
await page.locator('[data-mine=expand-discovery]').waitFor({timeout:22000});
await page.locator('[data-mine=expand-discovery]').click();await card.waitFor();
await page.locator('.mine-discovery [data-mine="branch"]').first().waitFor();await page.locator('.mine-discovery [data-mine="branch"]').first().click();await page.locator('[data-mine="return"]').waitFor();await page.locator('[data-mine="return"]').click();await page.waitForFunction(()=>document.querySelector('.mine-branch h2')?.textContent.match(/返回主线|Returning/));await page.locator('[data-mine="cancel_branch"]').click();await page.waitForFunction(()=>!document.querySelector('[data-mine="return"]'));
// Isolate display timing from route progress: expire a visible recommendation
// one second after it appears, as a fast simulator tick can do.
const simUrl=process.env.MINE_TEST_URL+'/api/mine/tasks/'+simId;
const unchanged=await(await page.request.get(simUrl)).json();
const item=sim.recommendations[0];
const forced={...unchanged,job:{action:'position',status:'done'},branch:null};
let passed=false;
await page.route(simUrl,r=>r.fulfill({json:{...forced,revision:unchanged.revision+(passed?20:10),
 recommendations:passed?[]:[item],discovery_log:{[item.node_id]:{node_id:item.node_id,status:passed?'passed':'shown'}}}}));
await card.waitFor();
await card.scrollIntoViewIfNeeded();await page.mouse.move(4,4);await page.evaluate(()=>document.activeElement?.blur());
await page.waitForTimeout(1000);passed=true;
await page.locator('.mine-discovery[data-retired="true"]').waitFor();
assert.equal(await card.locator('[data-mine=branch]').count(),0);
await page.waitForTimeout(1000);assert.equal(await card.count(),1);
await card.waitFor({state:'detached',timeout:22000});
await page.unroute(simUrl);
const original=await page.evaluate(async id=>(await fetch('/api/mine/tasks/'+id)).json(),tid);assert.equal(original.clock.mode,'real');assert.equal(original.position.mode,'gps');
await page.reload();await page.locator('#mine-map').waitFor();assert.equal(await page.locator('.arrival-card').count(),0);await page.goto(process.env.MINE_TEST_URL+'/#plan');await page.reload();await page.locator('[data-action=mode][data-value=make_it_mine]').click();await page.locator('#mine-share').waitFor();assert.equal(await page.locator('#mine-share').inputValue(),'');
await page.goto(process.env.MINE_TEST_URL+'/#route');await page.locator('#mine-map').waitFor();assert.equal(await page.locator('#mine-share').count(),0);
await page.locator('[data-mine=end]').click();await page.locator('.mine-page a[href="#me"]').waitFor();
const journal=await page.evaluate(async()=>(await(await fetch('/api/mine/history')).json()).walks);
assert.equal(journal.length,1);assert.equal(journal[0].stops.length,2);
assert.deepEqual(errors,[]);await browser.close();console.log('main-site Make it mine: 3 modes, 1440/440/320, free walk, contextual assistant, continuous simulation, discovery branch/return/cancel, isolation, restore passed');
})().catch(e=>{console.error(e);process.exit(1)});
'''
if __name__=='__main__':
    (ROOT/'.runtime/research').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'AMAP_API_KEY':'','AMAP_WEB_SERVICE_KEY':'','AMAP_JS_API_KEY':'','DEEPSEEK_API_KEY':'','TRACEMATE_PUBLIC_HOST':'','TRACEMATE_PUBLIC_HOST_FILE':'','RENDER_EXTERNAL_HOSTNAME':''}):
        business=WebApplication();token,session=business.session();import hashlib
        owner=hashlib.sha256(token.encode()).hexdigest();lab=MineLab(Store(Path(tmp)/'t.db'),NearbyWorld(),ai=AI(Reply()),importer=Importer(Path(tmp)/'imports'));fixture=seed(lab,owner);fixture['preferences']['include']=['cafe']
        tall='data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%20width=%22300%22%20height=%223000%22/%3E'
        fixture['nodes'][fixture['original'][0]['node_id']]['attributes']['photo']={'value':tall}
        lab.store.save(fixture,fixture['revision'])
        app=create_app(business);app.state.mine=lab
        # Bootstrap fixture session, retaining regular request ownership checks.
        original_session=business.session
        business.session=lambda supplied=None:original_session(supplied or token)
        server=ASGIServer(('127.0.0.1',0),app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            result=subprocess.run(['node','-e',SCRIPT],cwd=ROOT,env={**os.environ,'MINE_TEST_URL':f'http://127.0.0.1:{server.server_port}'},timeout=170)
            if result.returncode:raise SystemExit(result.returncode)
        finally:server.shutdown();server.server_close();thread.join(5);lab.executor.shutdown()
