"""Offline browser acceptance using an explicit fake SDK and guidance fixtures. Requires Playwright + Edge."""
import os,subprocess,threading,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='',TRACEMATE_ENABLE_DEMO_MODE='1')
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
from src.web_app import WebApplication
server=ThreadingHTTPServer(('127.0.0.1',8826),handler_for(WebApplication()))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r"""
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{
 const p=await b.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});const errors=[];p.on('pageerror',e=>errors.push(e.message));await p.route('https://**/*',r=>r.abort());
 await p.addInitScript(()=>{window.gpsWatches=0;window.gpsClears=0;Object.defineProperty(navigator,'geolocation',{value:{watchPosition(ok){window.gpsWatches++;window.emitGps=(lat,lng)=>ok({coords:{latitude:lat,longitude:lng,accuracy:5},timestamp:Date.now()});return window.gpsWatches;},clearWatch(){window.gpsClears++;}}});window.mapInstances=0;class Overlay{constructor(o){this.o=o;}getPosition(){return this.o.position;}}window.AMap={Polyline:Overlay,Marker:Overlay,Circle:Overlay,Map:class{constructor(host,o){window.mapInstances++;window.testMap=this;this.host=host;this.options=o;this.objects=new Set();this.events={};host.innerHTML='<div style="position:absolute;inset:0;background:#e8ece4"></div>';host.onclick=()=>this.events.click?.({lnglat:{getLat:()=>31.21,getLng:()=>121.45}});}on(n,fn){this.events[n]=fn;if(n==='complete')setTimeout(fn,10);}add(xs){for(const x of Array.isArray(xs)?xs:[xs])this.objects.add(x);}remove(xs){for(const x of xs)this.objects.delete(x);}setFitView(){}getCenter(){return {lng:121.45,lat:31.21};}getZoom(){return 14;}setZoom(){}setZoomAndCenter(){}destroy(){}}};});
 await p.route('**/api/bootstrap',async r=>{const res=await r.fetch(),d=await res.json();d.capabilities.map_js_key='TEST';await r.fulfill({json:d});});
 await p.route('**/api/guidance/route',async r=>{const q=r.request().postDataJSON();await r.fulfill({json:{...q,availability:'AVAILABLE',duration_s:{walking:700,transit:450,taxi:300,bicycle:400}[q.mode],distance_m:1200,segments:[{kind:q.mode,polyline:[[q.origin.lng,q.origin.lat],[q.destination.lng,q.destination.lat]]}],steps:[]}});});
 await p.route('**/api/guidance/location',r=>r.fulfill({json:{location:{...r.request().postDataJSON().location,coordinate_system:'GCJ02'}}}));
 await p.route('**/api/nearby',r=>r.fulfill({json:{status:'AVAILABLE',results:[{service_poi_id:'amap:test',name:'Test Cafe',name_en:'Test Cafe',primary_category:'CAFE',distance_m:100,location:{lat:31.21,lng:121.455,coordinate_system:'GCJ02'}}]}}));

 await p.addInitScript(()=>{Object.defineProperty(DeviceOrientationEvent,'requestPermission',{value:async()=> 'granted'});AMap.Marker.prototype.setPosition=function(p){this.o.position=p;};AMap.Circle.prototype.setCenter=function(p){this.o.center=p;};AMap.Circle.prototype.setRadius=function(r){this.o.radius=r;};});
 await p.goto('http://127.0.0.1:8826/#plan');await p.waitForSelector('#setup-form');await p.locator('[data-action=interest][data-value=architecture]').click();await p.locator('[data-action=interest][data-value=local_life]').click();await p.locator('.setup-more summary').click();await p.locator('[data-input=zone]').selectOption('wukang_fuxing_xujiahui');await p.locator('#setup-form button[type=submit]').click();await p.waitForSelector('.smart-start');
 await p.evaluate(()=>emitGps(31.3,121.5));await p.waitForSelector('.transport-option');
 assert.equal(await p.locator('[data-action=enable-heading]').count(),0);
 await p.evaluate(()=>{const marker=[...testMap.objects].find(o=>o.o.content?.dataset?.marker==='__user__');window.userTest={marker,button:marker.o.content,dot:marker.o.content.querySelector('.location-dot'),circle:[...testMap.objects].find(o=>o.o.radius),count:testMap.objects.size};});
 for(const heading of [350,355,2,10,30,60]){await p.evaluate(heading=>{const event=new Event('deviceorientation');Object.defineProperties(event,{webkitCompassHeading:{value:heading},webkitCompassAccuracy:{value:5}});window.dispatchEvent(event);},heading);await p.waitForTimeout(180);}
 const steady=await p.evaluate(()=>{const marker=[...testMap.objects].find(o=>o.o.content?.dataset?.marker==='__user__'),bearing=marker.o.content.querySelector('.location-bearing');return {same:marker===userTest.marker&&marker.o.content===userTest.button&&marker.o.content.querySelector('.location-dot')===userTest.dot,circle:testMap.objects.has(userTest.circle),count:testMap.objects.size===userTest.count,heading:!bearing.hidden,arrow:marker.o.content.innerHTML.includes('↑'),angle:Number(bearing.dataset.angle)};});
 assert.ok(steady.same,'heading must never recreate the marker/button/dot');assert.ok(steady.circle);assert.ok(steady.count);assert.ok(steady.heading);assert.equal(steady.arrow,false);assert.ok(Number.isFinite(steady.angle));
 await p.evaluate(()=>emitGps(31.3001,121.5001));await p.waitForTimeout(300);assert.ok(await p.evaluate(()=>testMap.objects.has(userTest.marker)&&userTest.marker.o.position[0]===121.5001),'GPS moves the same native marker');
 // Exercise the same stable symbols in the schematic fallback too.
 const fallback=await p.evaluate(async()=>{const {MapController}=await import('/map-controller.js');const host=document.createElement('div');host.style='position:fixed;width:400px;height:300px';document.body.append(host);const m=new MapController(host,{stops:[],legs:[],catalogue:[],lang:'en',t:k=>k,userLocation:{lng:121.5,lat:31.3},heading:359});m.measure();m.draw();const dot=host.querySelector('.location-dot'),button=host.querySelector('.user-marker');m.update({userLocation:{lng:121.5001,lat:31.3001},heading:1});const same=host.querySelector('.location-dot')===dot&&host.querySelector('.user-marker')===button;const angle=Number(host.querySelector('.location-bearing').dataset.angle);m.destroy();host.remove();return {same,angle};});assert.equal(fallback.same,true);assert.equal(fallback.angle,361);
 assert.deepEqual(errors,[]);console.log('PASS heading: automatic permission through normal walk interaction, native marker/dot/accuracy circle retained over sensor updates; GPS updates same marker; no inner arrow; shortest rotation and fallback DOM retention.');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
"""
env=os.environ.copy();env['NODE_PATH']=r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules'
try:
 result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=60)
 if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join()
