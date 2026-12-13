"""Offline browser acceptance using an explicit fake SDK and guidance fixtures. Requires Playwright + Edge."""
import os,subprocess,threading,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='',TRACEMATE_ENABLE_DEMO_MODE='1')
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
from src.web_app import WebApplication
server=ThreadingHTTPServer(('127.0.0.1',8824),handler_for(WebApplication()))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r"""
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch({channel:process.env.PREVIEW_BROWSER||'msedge',headless:true});try{
 const p=await b.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});const errors=[];p.on('pageerror',e=>errors.push(e.message));await p.route('https://**/*',r=>r.abort());
 await p.addInitScript(()=>{window.gpsWatches=0;window.gpsClears=0;Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok){window.gpsWatches++;window.emitGps=(lat,lng)=>ok({coords:{latitude:lat,longitude:lng,accuracy:5},timestamp:Date.now()});return window.gpsWatches;},clearWatch(){window.gpsClears++;}}});window.mapInstances=0;class Overlay{constructor(o){this.o=o;}getPosition(){return this.o.position;}}window.AMap={Polyline:Overlay,Marker:Overlay,Circle:Overlay,Map:class{constructor(host,o){window.mapInstances++;window.testMap=this;this.host=host;this.options=o;this.objects=new Set();this.events={};host.innerHTML='<div style="position:absolute;inset:0;background:#e8ece4"></div>';host.onclick=()=>this.events.click?.({lnglat:{getLat:()=>31.21,getLng:()=>121.45}});}on(n,fn){this.events[n]=fn;if(n==='complete')setTimeout(fn,10);}add(xs){for(const x of Array.isArray(xs)?xs:[xs])this.objects.add(x);}remove(xs){for(const x of xs)this.objects.delete(x);}setFitView(){}getCenter(){return {lng:121.45,lat:31.21};}getZoom(){return 14;}setZoom(){}setZoomAndCenter(){}destroy(){}}};});
 await p.route('**/api/bootstrap',async r=>{const res=await r.fetch(),d=await res.json();d.capabilities.map_js_key='TEST';d.capabilities.natural_language=true;await r.fulfill({json:d});});
 await p.route('**/api/guidance/route',async r=>{const q=r.request().postDataJSON();await r.fulfill({json:{...q,availability:'AVAILABLE',duration_s:{walking:700,transit:450,taxi:300,bicycle:400}[q.mode],distance_m:1200,segments:[{kind:q.mode,polyline:[[q.origin.lng,q.origin.lat],[q.destination.lng,q.destination.lat]]}],steps:[]}});});
 await p.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
 await p.route('**/api/mine/tasks/*/position',r=>{const fix=r.request().postDataJSON();return r.continue({postData:JSON.stringify({...fix,location:{...fix.location,coordinate_system:'GCJ02'}})});});
 await p.route('**/api/nearby',r=>r.fulfill({json:{status:'AVAILABLE',results:[{service_poi_id:'amap:test',name:'Test Cafe',name_en:'Test Cafe',primary_category:'CAFE',distance_m:100,location:{lat:31.21,lng:121.455,coordinate_system:'GCJ02'}}]}}));
 await p.goto('http://127.0.0.1:8824/#plan');await p.waitForSelector('#setup-form');await p.locator('[data-action=interest][data-value=architecture]').click();await p.locator('[data-action=interest][data-value=local_life]').click();await p.locator('.setup-more summary').click();await p.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await p.locator('#setup-form button[type=submit]').click();await p.locator('[data-mine=start]').waitFor();const previewMaps=await p.evaluate(()=>mapInstances);await p.locator('[data-mine=start]').click();await p.waitForSelector('.smart-start');
 const boot=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));const initialIds=boot.trip.active_route.ordered_pois.map(x=>x.poi_id);
 assert.equal(await p.locator('[data-action=nav-heading]').count(),0);assert.equal(await p.locator('[data-action=start]').count(),1);assert.equal(await p.locator('[data-action=nav-pick]').count(),0);assert.equal(await p.locator('.demo-controller').count(),0);assert.ok(await p.locator('[data-action=start]').isDisabled());assert.equal(await p.locator('.start-location-note').count(),1);assert.equal(await p.locator('[data-action=arrive-manual],[data-action=manual-start]').count(),0);
 await p.evaluate(()=>emitGps(31.3,121.5));await p.waitForFunction(()=>document.querySelector('.smart-start a')?.href.includes('from='));
 assert.equal(await p.locator('.transport-option,[data-action=nav-direction],.route-warnings').count(),0);
 assert.equal(await p.evaluate(()=>mapInstances),previewMaps+1);assert.equal(await p.evaluate(()=>gpsWatches),1);
 assert.equal(await p.locator('.workspace-divider').isVisible(),true);
 assert.equal(await p.locator('.walk-workspace > #route-itinerary').count(),1);
 assert.equal(await p.locator('.walk-workspace > #route-map').count(),1);
 assert.equal(await p.locator('.itinerary-list .walking-segment').count(),initialIds.length-1);
 await p.locator('#route-map .mine-chat-launcher').click();
 await p.locator('#mine-chat #mine-chat-form').waitFor();
 await p.locator('#mine-chat .mine-chat-grip').press('Escape');
 assert.equal(await p.locator('#mine-chat').count(),0);

 await p.route('**/api/guidance/search',r=>r.fulfill({json:{results:[{name:'Cloud Nine (Zhongshan Park)',name_en:'Cloud Nine (Zhongshan Park)',address:'1018 Changning Road, Changning, Shanghai',address_en:'1018 Changning Road, Changning, Shanghai',location:{lat:31.22,lng:121.42,coordinate_system:'GCJ02'}}]}}));
 await p.locator('[data-action=nav-search-toggle]').click();await p.locator('#origin-query').evaluate(el=>{el.value='Cloud Nine';el.form.requestSubmit();});await p.waitForSelector('.origin-result');assert.match(await p.locator('.origin-result').innerText(),/1018 Changning/);assert.doesNotMatch(await p.locator('.origin-result').innerText(),/121\.42|31\.22/);
 let firstDestination;
 await p.route('**/api/guidance/route',r=>{const q=r.request().postDataJSON(),key=JSON.stringify(q.destination);firstDestination??=key;const original=key===firstDestination;return r.fulfill({json:{...q,availability:'AVAILABLE',duration_s:original?{walking:4000,transit:2400,taxi:300,bicycle:2000}[q.mode]:{walking:2000,transit:900,taxi:200,bicycle:1000}[q.mode],distance_m:1200,segments:[{kind:q.mode,polyline:[[q.origin.lng,q.origin.lat],[q.destination.lng,q.destination.lat]]}],steps:[]}});});
 await p.locator('.origin-result').click();await p.waitForFunction(async id=>(await (await fetch('/api/bootstrap')).json()).trip.active_route.ordered_pois[0].poi_id===id,initialIds.at(-1));
 await p.waitForFunction(()=>document.querySelector('.smart-start a').href.includes('from=121.42%2C31.22'));
 await p.waitForFunction(()=>[...testMap.objects].some(o=>o.o.strokeColor==='#79BFE8'&&o.o.isOutline===false));

 assert.equal(await p.locator('[data-action=nav-demo],[data-action=settings],.arrival-card').count(),0);
 const current=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));
 const first=current.trip.active_route.ordered_pois[0].estimated_coordinates;
 await p.evaluate(([lat,lng])=>emitGps(lat,lng),first);
 await p.waitForSelector('.start-ready');
 await p.screenshot({path:'.runtime/smart-start-desktop.png'});
 await p.locator('.smart-start [data-action=start]').click();await p.locator('.on-foot').waitFor();
 assert.equal(await p.locator('.smart-start').count(),0);
 await p.evaluate(([lat,lng])=>emitGps(lat,lng),first);
 assert.equal(await p.locator('[data-mine=arrive-classic],[data-mine=complete-classic]').count(),0);
 await p.waitForFunction(async()=>(await(await fetch('/api/bootstrap')).json()).trip.visited_poi_ids.length===1);
 assert.equal(await p.locator('.arrival-card,.itinerary-panel .walk-controls,#walk-action-picker').count(),0);
 await p.setViewportSize({width:390,height:844});await p.screenshot({path:'.runtime/smart-start-mobile.png'});
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);
 console.log('PASS browser guidance: SDK reuse, GPS start, fastest direction, Amap link, GPS arrival and automatic progress, mobile sizing');

}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
"""
env=os.environ.copy();env['NODE_PATH']=str(Path(__file__).resolve().parents[1]/'research'/'node_modules')
try:
 result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=60)
 if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join()
