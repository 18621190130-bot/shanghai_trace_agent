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
(async()=>{const b=await chromium.launch({channel:process.env.PREVIEW_BROWSER||'msedge',headless:true});try{
 const p=await b.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,reducedMotion:'reduce'});const errors=[];p.on('pageerror',e=>errors.push(e.message));await p.route('https://**/*',r=>r.abort());
 await p.addInitScript(()=>{window.gpsWatches=0;window.gpsClears=0;Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok){window.gpsWatches++;window.emitGps=(lat,lng)=>ok({coords:{latitude:lat,longitude:lng,accuracy:5},timestamp:Date.now()});return window.gpsWatches;},clearWatch(){window.gpsClears++;}}});window.mapInstances=0;class Overlay{constructor(o){this.o=o;}getPosition(){return this.o.position;}}window.AMap={Polyline:Overlay,Marker:Overlay,Circle:Overlay,Map:class{constructor(host,o){window.mapInstances++;window.testMap=this;this.host=host;this.options=o;this.objects=new Set();this.events={};host.innerHTML='<div style="position:absolute;inset:0;background:#e8ece4"></div>';host.onclick=()=>this.events.click?.({lnglat:{getLat:()=>31.21,getLng:()=>121.45}});}on(n,fn){this.events[n]=fn;if(n==='complete')setTimeout(fn,10);}add(xs){for(const x of Array.isArray(xs)?xs:[xs])this.objects.add(x);}remove(xs){for(const x of xs)this.objects.delete(x);}setFitView(){}setRotation(r){this.rotation=r;}getRotation(){return this.rotation||0;}getCenter(){const [lng,lat]=this.follow?.center||[121.45,31.21];return {lng,lat};}getZoom(){return this.zoom??14;}setZoom(z){this.zoom=z;}setZoomAndCenter(zoom,center){this.zoom=zoom;this.follow={zoom,center}}destroy(){}}};});
 await p.route('**/api/bootstrap',async r=>{const res=await r.fetch(),d=await res.json();d.capabilities.map_js_key='TEST';await r.fulfill({json:d});});
 await p.route('**/api/guidance/route',async r=>{const q=r.request().postDataJSON();await r.fulfill({json:{...q,availability:'AVAILABLE',duration_s:{walking:700,transit:450,taxi:300,bicycle:400}[q.mode],distance_m:1200,segments:[{kind:q.mode,polyline:[[q.origin.lng,q.origin.lat],[q.destination.lng,q.destination.lat]]}],steps:[]}});});
 await p.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
 await p.route('**/api/mine/tasks/*/position',r=>{const fix=r.request().postDataJSON();return r.continue({postData:JSON.stringify({...fix,location:{...fix.location,coordinate_system:'GCJ02'}})});});
 await p.route('**/api/nearby',r=>r.fulfill({json:{status:'AVAILABLE',results:[{service_poi_id:'amap:test',name:'Test Cafe',name_en:'Test Cafe',primary_category:'CAFE',distance_m:100,location:{lat:31.21,lng:121.455,coordinate_system:'GCJ02'}}]}}));

 await p.addInitScript(()=>{if(!localStorage.getItem('tracemate-language'))localStorage.setItem('tracemate-language','en');});
 await p.goto('http://127.0.0.1:8825/#home');
 await p.locator('.journal-cover').waitFor();
 for(const width of [320,375,390,430,440]){
  await p.setViewportSize({width,height:width===320?568:760});await p.waitForTimeout(100);
  assert.ok(await p.evaluate(()=>document.querySelector('.journal-cover .story-down').getBoundingClientRect().bottom<=document.querySelector('.site-header nav').getBoundingClientRect().top));
 }
 await p.screenshot({path:'.runtime/mobile-home.png'});
 await p.goto('http://127.0.0.1:8825/#plan');await p.waitForSelector('#setup-form');
 for(const width of [320,375,390,430,440,760]){await p.setViewportSize({width,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`setup overflow ${width}`);}
 await p.setViewportSize({width:390,height:844});await p.screenshot({path:'.runtime/mobile-setup.png',fullPage:true});
 await p.locator('[data-action=interest][data-value=architecture]').click();await p.locator('[data-action=interest][data-value=local_life]').click();await p.locator('.setup-more summary').click();await p.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await p.locator('#setup-form button[type=submit]').click();await p.locator('[data-mine=start]').click();await p.waitForSelector('#mine-map');
 await p.waitForSelector('.before-walk #mine-map');
 const initialIds=await p.locator('.stop-button').evaluateAll(es=>es.map(e=>e.closest('[data-stop]').dataset.stop));
 await p.waitForFunction(()=>document.querySelector('.before-walk #mine-map')?.dataset.mapReady==='true');
 assert.deepEqual(await p.locator('.site-header nav a:visible .nav-label-mobile').allTextContents(),['Explore','Plan','Walk','My']);
 const clearNavigation=async()=>assert.ok(await p.evaluate(()=>document.querySelector('.itinerary-panel').getBoundingClientRect().bottom<=document.querySelector('.site-header nav').getBoundingClientRect().top+1),'bottom navigation must not cover itinerary');
 await clearNavigation();
 assert.ok(await p.locator('.smart-start').isVisible());
 assert.equal(await p.locator('.mate-welcome').count(),0);
 await p.screenshot({path:'.runtime/mobile-before.png'});

 await p.locator('[data-action=nav-search-toggle]').click();await p.locator('#origin-query').fill('Test origin');
 await p.evaluate(()=>emitGps(31.3,121.5));await p.waitForFunction(()=>document.querySelector('.smart-start a')?.href.includes('from='));
 assert.equal(await p.locator('#origin-query').inputValue(),'Test origin');assert.equal(await p.evaluate(()=>document.activeElement.id),'origin-query');

 const count=await p.evaluate(()=>mapInstances);
 await p.locator('a[href="#explore"]').first().click();await p.waitForSelector('.gallery-page');
 await p.locator('a[href="#route"]').click();await p.waitForSelector('#mine-map');
 assert.equal(await p.evaluate(()=>mapInstances),count,'map instance retained across pages');
 assert.ok(await p.evaluate(()=>[...testMap.objects].some(o=>o.o.strokeColor==='#79BFE8')),'access line retained');
 assert.deepEqual(await p.locator('.stop-button').evaluateAll(es=>es.map(e=>e.closest('[data-stop]').dataset.stop)),initialIds);
 await p.locator('[data-mine=panel-list]').click();assert.ok(await p.locator('.itinerary-list').isVisible());
 await p.locator('[data-mine=panel-close]').click();
 for(const width of [320,375,390,430,440,760]){await p.setViewportSize({width,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`route overflow ${width}`);}
 await p.setViewportSize({width:844,height:390});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'landscape');
 await p.setViewportSize({width:390,height:844});
 await p.locator('[data-action=language]').click();await p.waitForFunction(()=>document.documentElement.lang==='zh-CN');assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await p.screenshot({path:'.runtime/mobile-smart-start-zh.png'});
 const boot=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));const point=boot.trip.active_route.ordered_pois[0].estimated_coordinates;

 await p.evaluate(([lat,lng])=>emitGps(lat,lng),point);await p.waitForSelector('.start-ready');
 await p.locator('.smart-start [data-action=start]').click();await p.locator('.on-foot').waitFor();

 await p.evaluate(([lat,lng])=>emitGps(lat,lng),point);
 await p.waitForFunction(()=>document.querySelector('.itinerary-stop.past'));
 assert.ok(!await p.locator('.site-header nav').isVisible());
 await p.waitForFunction(()=>window.testMap.follow?.zoom===18);
 assert.ok(await p.locator('.mate-welcome').isVisible());
 assert.match(await p.locator('.mate-welcome').innerText(),/小迹/);
 await p.screenshot({path:'.runtime/mobile-mate-zh.png'});
 await p.locator('[data-mine=hide-welcome]').click();
 assert.equal(await p.locator('.map-controls:visible').count(),0);
 await p.evaluate(()=>testMap.setZoom(16));
 await p.evaluate(()=>testMap.events.dragstart());
 assert.equal(await p.locator('[data-map=location]').getAttribute('aria-pressed'),'false');
 await p.locator('.resume-map').click();
 assert.equal(await p.locator('[data-map=location]').getAttribute('aria-pressed'),'true');
 assert.equal(await p.evaluate(()=>testMap.follow.zoom),16);
 const button=p.locator('.walk-tools .discovery-switch');
 const initial=await button.getAttribute('aria-pressed');
 for(const expected of [String(initial!=='true'),initial]){
  await button.click();
  await p.waitForFunction(value=>document.querySelector('.walk-tools .discovery-switch')?.getAttribute('aria-pressed')===value,expected,{timeout:6000});
  await p.locator('.discovery-toast').filter({hasText:expected==='true'?'您已开启沿途发现':'您已关闭沿途发现'}).waitFor({timeout:4000});
  assert.equal(await p.locator('.panel-discover').count(),0);
 }
 assert.equal(await p.locator('.arrival-card,[data-action=nav-demo],[data-mine=complete-classic]').count(),0);
 await p.screenshot({path:'.runtime/mobile-arrival.png'});
 await p.locator('[data-mine=panel-more]').click();
 assert.ok(await p.locator('[data-mine=end]').isVisible());
 await p.locator('[data-mine=panel-close]').click();
 await p.locator('[data-mine=leave-map]').click();
 await p.locator('.journal-cover').waitFor();
 assert.ok(await p.locator('.site-header nav').isVisible());
 await p.locator('a[href="#route"]').click();
 await p.locator('.on-foot').waitFor();
 assert.equal(await p.locator('.mate-welcome').count(),0);
 assert.ok(await p.evaluate(()=>testMap.options.rotateEnable && testMap.options.touchZoom && testMap.options.dragEnable));
 await p.locator('.tools-trigger').click();
 await p.locator('.mobile-tools [data-mine=simulation]').click();
 await p.locator('.mine-sim-badge').waitFor();
 await p.locator('.tools-trigger').click();
 await p.locator('.mobile-tools summary').filter({hasText:'模拟定位到节点'}).click();
 await p.locator('.mobile-tools details').nth(1).locator('button').nth(1).click();
 await p.waitForFunction(()=>testMap.follow?.zoom===18);
 const center=await p.evaluate(()=>testMap.follow.center);
 await p.locator('.tools-trigger').click();
 await p.locator('.mobile-tools summary').filter({hasText:'模拟定位到节点'}).click();
 await p.locator('.mobile-tools details').nth(1).locator('button').nth(2).click();
 await p.waitForFunction(old=>testMap.follow.center.some((v,i)=>v!==old[i]),center);
 await p.locator('.tools-trigger').click();
 await p.locator('.mobile-tools [data-mine=real]').click();
 await p.locator('.mine-sim-badge').waitFor({state:'detached'});
 const after=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));assert.equal(after.trip.visited_poi_ids.length,1);
 await p.reload();await p.waitForSelector('#mine-map');assert.equal(await p.locator('.itinerary-stop.past').count(),1,'refresh keeps progress');
 await p.setViewportSize({width:1440,height:1000});assert.ok(await p.locator('.map-panel').isVisible());assert.ok(await p.locator('.itinerary-panel').isVisible());assert.equal(await p.locator('.sheet-handle').isVisible(),false);await p.screenshot({path:'.runtime/mobile-desktop-regression.png'});

 for(const width of [390,1440])for(const kind of ['denied','timeout','coarse','far']){
   const q=await b.newPage({viewport:{width,height:900}});await q.route('https://**/*',r=>r.abort());
   const manual=[];await q.route('**/api/arrival/check',async r=>{manual.push(r.request().postDataJSON());await r.continue();});
   await q.addInitScript(kind=>{Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok,fail){queueMicrotask(()=>kind==='denied'||kind==='timeout'?fail({code:kind==='denied'?1:3}):ok({coords:{latitude:31.3,longitude:121.5,accuracy:kind==='coarse'?100:5},timestamp:Date.now()}));return 1;},clearWatch(){}}});},kind);
   await q.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
   await q.goto('http://127.0.0.1:8825/#plan');await q.waitForSelector('#setup-form');await q.locator('[data-action=interest][data-value=architecture]').click();await q.locator('[data-action=interest][data-value=local_life]').click();await q.locator('.setup-more summary').click();await q.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await q.locator('#setup-form button[type=submit]').click();await q.locator('[data-mine=start]').click();await q.waitForSelector('.before-walk #mine-map');

   assert.ok(await q.locator('.smart-start [data-action=start]').isDisabled());
   assert.equal(await q.locator('[data-action=manual-start],[data-mine=complete-classic]').count(),0);
   const snapshot=await q.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));
   assert.equal(snapshot.trip.status,'PLANNED');assert.deepEqual(snapshot.trip.visited_poi_ids,[]);
   assert.deepEqual(manual,[]);await q.close();
 }
 console.log('PASS GPS-only progress: desktop/mobile x denied/timeout/coarse/far, no invented visits');

 const fallbackPage=await b.newPage({viewport:{width:390,height:844}});
 await fallbackPage.route('**/api/bootstrap',async r=>{const response=await r.fetch(),data=await response.json();data.capabilities.map_js_key='TEST';await r.fulfill({json:data});});
 await fallbackPage.route('https://**/*',()=>{});
 await fallbackPage.addInitScript(()=>{const original=setTimeout;window.setTimeout=(fn,delay,...args)=>original(fn,delay===15000?30:delay,...args);});
 await fallbackPage.goto('http://127.0.0.1:8825/#plan');await fallbackPage.waitForSelector('#setup-form');await fallbackPage.locator('[data-action=interest][data-value=architecture]').click();await fallbackPage.locator('[data-action=interest][data-value=local_life]').click();await fallbackPage.locator('.setup-more summary').click();await fallbackPage.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await fallbackPage.locator('#setup-form button[type=submit]').click();await fallbackPage.locator('[data-mine=start]').click();
 await fallbackPage.waitForSelector('[data-map-ready=fallback]');assert.ok(await fallbackPage.locator('.map-surface').isVisible());assert.ok(await fallbackPage.locator('.route-marker').count()>0);assert.equal(await fallbackPage.locator('.map-arrival-history').count(),0);
 assert.ok(await fallbackPage.locator('.smart-start [data-action=start]').isDisabled());
 const tools=fallbackPage.locator('.tools-trigger');
 await tools.click();
 await fallbackPage.locator('[data-mine=simulate-arrival]').click();
 await fallbackPage.locator('.before-walk .mine-sim-badge').waitFor({timeout:8000});
 await fallbackPage.locator('[data-mine=start-walking]').click();
 await fallbackPage.locator('.on-foot').waitFor({timeout:8000});
 await tools.click();
 const sheet=fallbackPage.locator('.mobile-tools[open]');
 await sheet.locator('#mine-speed').selectOption('5');
 await sheet.locator('summary').filter({hasText:'模拟定位到节点'}).click();
 await sheet.locator('details').nth(1).locator('button').nth(1).click();
 await sheet.waitFor({state:'hidden'});
 await tools.click();
 assert.equal(await sheet.locator('#mine-speed').inputValue(),'5');
 await sheet.locator('[data-mine=real]').click();
 await fallbackPage.locator('.before-walk').waitFor({timeout:8000});
 assert.equal(await fallbackPage.locator('.mine-sim-badge').count(),0);
 assert.equal((await fallbackPage.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()))).trip.visited_poi_ids.length,0);await fallbackPage.close();
 console.log('PASS SDK timeout: schematic route remains available without the removed arrival overlay');
 assert.deepEqual(errors,[]);console.log('PASS mobile browser: 320/375/390/430/440/760, landscape, EN/ZH, walk panels and map follow, form focus, retained map/navigation/order, arrival/visit/refresh, desktop dual panel. Emulation only; real device acceptance pending.');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
"""
env=os.environ.copy();env['NODE_PATH']=str(Path(__file__).resolve().parents[1]/'research'/'node_modules')
try:
 result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=120)
 if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join()
