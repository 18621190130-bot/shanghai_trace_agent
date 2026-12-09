"""Offline browser acceptance using an explicit fake SDK and guidance fixtures. Requires Playwright + Edge."""
import os,subprocess,threading,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='',TRACEMATE_ENABLE_DEMO_MODE='1')
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
from src.web_app import WebApplication
server=ThreadingHTTPServer(('127.0.0.1',8825),handler_for(WebApplication()))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r"""
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{
 const p=await b.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,reducedMotion:'reduce'});const errors=[];p.on('pageerror',e=>errors.push(e.message));await p.route('https://**/*',r=>r.abort());
 await p.addInitScript(()=>{window.gpsWatches=0;window.gpsClears=0;Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok){window.gpsWatches++;window.emitGps=(lat,lng)=>ok({coords:{latitude:lat,longitude:lng,accuracy:5},timestamp:Date.now()});return window.gpsWatches;},clearWatch(){window.gpsClears++;}}});window.mapInstances=0;class Overlay{constructor(o){this.o=o;}getPosition(){return this.o.position;}}window.AMap={Polyline:Overlay,Marker:Overlay,Circle:Overlay,Map:class{constructor(host,o){window.mapInstances++;window.testMap=this;this.host=host;this.options=o;this.objects=new Set();this.events={};host.innerHTML='<div style="position:absolute;inset:0;background:#e8ece4"></div>';host.onclick=()=>this.events.click?.({lnglat:{getLat:()=>31.21,getLng:()=>121.45}});}on(n,fn){this.events[n]=fn;if(n==='complete')setTimeout(fn,10);}add(xs){for(const x of Array.isArray(xs)?xs:[xs])this.objects.add(x);}remove(xs){for(const x of xs)this.objects.delete(x);}setFitView(){}getCenter(){return {lng:121.45,lat:31.21};}getZoom(){return 14;}setZoom(){}setZoomAndCenter(){}destroy(){}}};});
 await p.route('**/api/bootstrap',async r=>{const res=await r.fetch(),d=await res.json();d.capabilities.map_js_key='TEST';await r.fulfill({json:d});});
 await p.route('**/api/guidance/route',async r=>{const q=r.request().postDataJSON();await r.fulfill({json:{...q,availability:'AVAILABLE',duration_s:{walking:700,transit:450,taxi:300,bicycle:400}[q.mode],distance_m:1200,segments:[{kind:q.mode,polyline:[[q.origin.lng,q.origin.lat],[q.destination.lng,q.destination.lat]]}],steps:[]}});});
 await p.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
 await p.route('**/api/nearby',r=>r.fulfill({json:{status:'AVAILABLE',results:[{service_poi_id:'amap:test',name:'Test Cafe',name_en:'Test Cafe',primary_category:'CAFE',distance_m:100,location:{lat:31.21,lng:121.455,coordinate_system:'GCJ02'}}]}}));

 await p.goto('http://127.0.0.1:8825/#plan');await p.waitForSelector('#setup-form');
 for(const width of [320,390,430,760]){await p.setViewportSize({width,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`setup overflow ${width}`);}
 await p.setViewportSize({width:390,height:844});await p.screenshot({path:'.runtime/mobile-setup.png',fullPage:true});
 await p.locator('[data-action=interest][data-value=architecture]').click();await p.locator('[data-action=interest][data-value=local_life]').click();await p.locator('.setup-more summary').click();await p.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await p.locator('#setup-form button[type=submit]').click();await p.waitForSelector('#mine-map');
 const initialIds=await p.locator('.stop-button').evaluateAll(es=>es.map(e=>e.closest('[data-stop]').dataset.stop));
 await p.waitForFunction(()=>window.mapInstances===1);
 assert.deepEqual(await p.locator('.site-header nav a:visible .nav-label-mobile').allTextContents(),['Explore','Plan','Walk','My']);
 const clearNavigation=async()=>assert.ok(await p.evaluate(()=>document.querySelector('.itinerary-panel').getBoundingClientRect().bottom<=document.querySelector('.site-header nav').getBoundingClientRect().top+1),'bottom navigation must not cover itinerary');
 await clearNavigation();
 await p.locator('[data-mine=sheet-map]').click();assert.equal(await p.locator('.sheet-handle').getAttribute('aria-valuenow'),'22');
 const handle=p.locator('.sheet-handle');let box=await handle.boundingBox();
 const touch=await p.context().newCDPSession(p);await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:box.x+box.width/2,y:box.y+14}]});await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:box.x+box.width/2,y:150}]});await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
 assert.equal(await handle.getAttribute('aria-valuenow'),'88');
 await handle.focus();await p.keyboard.press('ArrowDown');assert.equal(await handle.getAttribute('aria-valuenow'),'52');
 await p.locator('[data-mine=sheet-plan]').click();await p.locator('[data-action=nav-search-toggle]').click();await p.locator('#origin-query').fill('Test origin');
 await p.evaluate(()=>emitGps(31.3,121.5));await p.waitForFunction(()=>document.querySelector('.smart-start a')?.href.includes('from='));
 assert.equal(await p.locator('#origin-query').inputValue(),'Test origin');assert.equal(await p.evaluate(()=>document.activeElement.id),'origin-query');

 const count=await p.evaluate(()=>mapInstances);
 await p.locator('a[href="#explore"]').first().click();await p.waitForSelector('.gallery-page');
 await p.locator('a[href="#route"]').click();await p.waitForSelector('#mine-map');
 assert.equal(await p.evaluate(()=>mapInstances),count,'map instance retained across pages');
 assert.ok(await p.evaluate(()=>[...testMap.objects].some(o=>o.o.strokeColor==='#79BFE8')),'access line retained');
 assert.deepEqual(await p.locator('.stop-button').evaluateAll(es=>es.map(e=>e.closest('[data-stop]').dataset.stop)),initialIds);
 await p.locator('[data-mine=sheet-list]').click();assert.ok(await p.locator('.itinerary-title').isVisible());
 await p.locator('[data-mine=sheet-map]').click();
 for(const width of [320,390,430,760]){await p.setViewportSize({width,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`route overflow ${width}`);}
 await p.setViewportSize({width:844,height:390});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'landscape');
 await p.setViewportSize({width:390,height:844});
 await p.locator('[data-action=language]').click();await p.waitForFunction(()=>document.documentElement.lang==='zh-CN');assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await p.locator('[data-mine=sheet-plan]').click();await p.screenshot({path:'.runtime/mobile-smart-start-zh.png'});
 await p.locator('[data-action=language]').click();
 const boot=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));const point=boot.trip.active_route.ordered_pois[0].estimated_coordinates;

 await p.evaluate(([lat,lng])=>emitGps(lat,lng),point);await p.waitForSelector('.start-ready');
 await p.locator('.smart-start [data-action=start]').click();await p.locator('.mine-findings').waitFor();
 await p.locator('[data-mine=sheet-plan]').click();await p.locator('[data-mine=arrive-classic]').click();
 await p.locator('[data-mine=complete-classic]').waitFor();await clearNavigation();
 assert.equal(await p.locator('.arrival-card,[data-action=nav-demo]').count(),0);
 await p.screenshot({path:'.runtime/mobile-arrival.png'});
 await p.locator('[data-mine=complete-classic]').click();await p.waitForFunction(()=>document.querySelector('.itinerary-stop.past'));
 const after=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));assert.equal(after.trip.visited_poi_ids.length,1);
 await p.reload();await p.waitForSelector('#mine-map');assert.equal(await p.locator('.itinerary-stop.past').count(),1,'refresh keeps progress');
 await p.setViewportSize({width:1440,height:1000});assert.ok(await p.locator('.map-panel').isVisible());assert.ok(await p.locator('.itinerary-panel').isVisible());assert.equal(await p.locator('.sheet-handle').isVisible(),false);await p.screenshot({path:'.runtime/mobile-desktop-regression.png'});

 for(const width of [390,1440])for(const kind of ['denied','timeout','coarse','far']){
   const q=await b.newPage({viewport:{width,height:900}});await q.route('https://**/*',r=>r.abort());
   const manual=[];await q.route('**/api/arrival/check',async r=>{manual.push(r.request().postDataJSON());await r.continue();});
   await q.addInitScript(kind=>{Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok,fail){queueMicrotask(()=>kind==='denied'||kind==='timeout'?fail({code:kind==='denied'?1:3}):ok({coords:{latitude:31.3,longitude:121.5,accuracy:kind==='coarse'?100:5},timestamp:Date.now()}));return 1;},clearWatch(){}}});},kind);
   await q.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
   await q.goto('http://127.0.0.1:8825/#plan');await q.waitForSelector('#setup-form');await q.locator('[data-action=interest][data-value=architecture]').click();await q.locator('[data-action=interest][data-value=local_life]').click();await q.locator('.setup-more summary').click();await q.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await q.locator('#setup-form button[type=submit]').click();await q.waitForSelector('#mine-map');
   if(width<760)await q.locator('[data-mine=sheet-plan]').click();
   await q.locator('.smart-start [data-action=manual-start]').click();await q.locator('[data-action=close-modal]').last().click();
   assert.equal((await q.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()))).trip.status,'PLANNED','cancel preserves planned state');
   await q.locator('.smart-start [data-action=manual-start]').click();await q.locator('[data-action=manual-start-confirm]').click();await q.waitForSelector('[data-mine=complete-classic]');
   const snapshot=await q.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));assert.equal(snapshot.trip.status,'ACTIVE');assert.deepEqual(snapshot.trip.visited_poi_ids,[]);
   assert.ok(manual.some(r=>r.source==='MANUAL'&&r.position===null),'manual arrival without fake coordinates');
   if(kind==='denied'){
     await q.context().setOffline(true);await q.locator('[data-mine=complete-classic]').click();await q.waitForSelector('.error-banner');assert.equal(await q.locator('.itinerary-stop.past').count(),0,'offline failed save never invents progress');
     await q.context().setOffline(false);
   }
   await q.locator('[data-mine=complete-classic]').click();await q.waitForSelector('.itinerary-stop.past');
   const saved=await q.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));assert.equal(saved.trip.visited_poi_ids.length,1);await q.close();
 }
 console.log('PASS manual arrival: desktop/mobile x denied/timeout/coarse/far, cancellation, no fabricated GPS, arrival separate from visit, offline save error and recovery');

 const fallbackPage=await b.newPage({viewport:{width:390,height:844}});
 await fallbackPage.route('**/api/bootstrap',async r=>{const response=await r.fetch(),data=await response.json();data.capabilities.map_js_key='TEST';await r.fulfill({json:data});});
 await fallbackPage.route('https://**/*',()=>{});
 await fallbackPage.addInitScript(()=>{const original=setTimeout;window.setTimeout=(fn,delay,...args)=>original(fn,delay===15000?30:delay,...args);});
 await fallbackPage.goto('http://127.0.0.1:8825/#plan');await fallbackPage.waitForSelector('#setup-form');await fallbackPage.locator('[data-action=interest][data-value=architecture]').click();await fallbackPage.locator('[data-action=interest][data-value=local_life]').click();await fallbackPage.locator('.setup-more summary').click();await fallbackPage.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await fallbackPage.locator('#setup-form button[type=submit]').click();
 await fallbackPage.waitForSelector('[data-map-ready=fallback]');assert.ok(await fallbackPage.locator('.map-surface').isVisible());assert.ok(await fallbackPage.locator('.route-marker').count()>0);assert.equal(await fallbackPage.locator('.map-arrival-history').count(),1);
 await fallbackPage.locator('.smart-start [data-action=manual-start]').click();await fallbackPage.locator('[data-action=manual-start-confirm]').click();await fallbackPage.waitForSelector('[data-mine=complete-classic]');
 assert.equal((await fallbackPage.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()))).trip.visited_poi_ids.length,0);await fallbackPage.close();
 console.log('PASS SDK timeout: schematic route/POIs, archive and manual arrival remain usable');
 assert.deepEqual(errors,[]);console.log('PASS mobile browser: 320/390/430/760, landscape, EN/ZH, drag and keyboard sheet, form focus, retained map/navigation/order, arrival/visit/refresh, desktop dual panel. Emulation only; real device acceptance pending.');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
"""
env=os.environ.copy();env['NODE_PATH']=str(Path(__file__).resolve().parents[1]/'research'/'node_modules')
try:
 result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=120)
 if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join()
