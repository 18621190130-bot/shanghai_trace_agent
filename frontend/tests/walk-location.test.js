import test from 'node:test';
import assert from 'node:assert/strict';
import {startProximity,WalkLocationController} from '../walk-location.js';
const point={lat:31.2,lng:121.4,coordinate_system:'GCJ02'},fix=()=>({...point,accuracy:5,timestamp:Date.now()});
test('start requires real recent precise position at selected first stop, not a search origin',()=>{assert.equal(startProximity(fix(),point),'readyToStart');assert.equal(startProximity({...fix(),lat:31.21},point),'startNotThere');for(const p of [null,{...fix(),accuracy:51},{...fix(),timestamp:Date.now()-31000},{...fix(),timestamp:Date.now()+6000},{...fix(),coordinate_system:'WGS84'}])assert.equal(startProximity(p,point),'startNeedsLocation');assert.equal(startProximity(fix(),{...point,lat:31.3}),'startNotThere');});
function harness(){const nav={point:()=>point,epoch:0},arrivals={context:{demo_enabled:true},epoch:0},state={screen:'route',trip:{trip_id:'t',status:'PLANNED',active_route:{ordered_pois:[{poi_id:'p'}]}}};const c=new WalkLocationController({state,navigation:nav,arrivals,render(){},focus(){},t:x=>x});return c;}
test('a simulated fix cannot start or move the live walk',async()=>{
 const c=harness();c.state.userLocation=fix();
 const old=c.state.userLocation,epoch=c.epoch;
 await c.receive({latitude:31.3,longitude:121.45,accuracy:5,timestamp:Date.now(),source:'DEMO'},epoch);
 assert.equal(c.state.userLocation,old);
 assert.doesNotMatch(c.panel(),/nav-demo/);
});
test('an old GPS callback cannot restart the watch after leaving the route',async()=>{
 const c=harness();const old=c.epoch;c.watching=true;
 let stopped=0;c.browser.stop=()=>stopped++;
 c.state.screen='home';c.sync();
 await c.receive({latitude:31.2,longitude:121.4,accuracy:5,timestamp:Date.now(),source:'GPS'},old);
 assert.equal(c.watching,false);assert.equal(stopped,1);assert.equal(c.entry,null);
 assert.equal(c.state.userLocation,undefined);
});
test('only one real watch starts across rerenders and resumes after leaving',async()=>{const c=harness();let starts=0,stops=0;c.browser={start(){starts++;},stop(){stops++;}};c.sync();c.sync();await Promise.resolve();assert.equal(starts,1);c.state.screen='home';c.sync();c.state.screen='route';c.sync();await Promise.resolve();assert.equal(starts,2);assert.ok(stops>=2);c.stop();});

test('initial GPS near reverse endpoint selects it without transport requests',async()=>{const c=harness(),a={...point,lat:31.3},b=point;c.state.trip.original_route={ordered_pois:[{poi_id:'a'},{poi_id:'b'}]};c.state.trip.active_route=c.state.trip.original_route;c.navigation.point=id=>id==='a'?a:b;let chosen;c.navigation.applyDirection=async d=>{chosen=d;};await c.receive({latitude:point.lat,longitude:point.lng,coordinate_system:'GCJ02',accuracy:5,timestamp:Date.now(),source:'GPS'});assert.equal(chosen,'reverse');c.stop();});
