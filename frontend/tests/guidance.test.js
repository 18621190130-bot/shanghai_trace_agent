import test from 'node:test';
import assert from 'node:assert/strict';
import {MapLayers} from '../map-layers.js';
import {namedNavigation,recommendDirection,NavigationController} from '../navigation-controller.js';
import {movementHeading,absoluteHeading} from '../location-heading.js';

test('replacing detour preserves main and access; no clearMap',()=>{const visible=new Set(),map={add:items=>items.forEach(x=>visible.add(x)),remove:items=>items.forEach(x=>visible.delete(x))},layers=new MapLayers(map);layers.replace('main','1',()=>['m']);layers.replace('start','1',()=>['s']);layers.replace('detour','1',()=>['d']);layers.replace('detour','2',()=>['d2']);assert.deepEqual([...visible],['m','s','d2']);layers.clear('detour');assert.deepEqual([...visible],['m','s']);assert.equal(layers.replace('main','1',()=>{throw Error('duplicate')}),false);layers.destroy();assert.equal(visible.size,0);});
test('direction uses fastest of all modes with no hidden saving threshold',()=>{const r=(mode,s)=>({mode,availability:'AVAILABLE',duration_s:s});assert.equal(recommendDirection(r('walking',1000),r('walking',950)).direction,'reverse');assert.equal(recommendDirection(r('walking',300),r('walking',130)).direction,'reverse');const c=recommendDirection([r('taxi',300),r('transit',2400)],[r('taxi',400),r('transit',900)]);assert.equal(c.direction,'original');assert.deepEqual(c.alternatives,[{mode:'transit',direction:'reverse',saved:1500}]);assert.equal(recommendDirection(r('walking',1000),{availability:'UNAVAILABLE'}).reason,'comparisonUnavailable');});
test('device heading and GPS movement are distinct, no fabricated north',()=>{assert.equal(absoluteHeading({alpha:20,absolute:false}),null);assert.equal(absoluteHeading({alpha:20,absolute:true},90),70);assert.equal(absoluteHeading({webkitCompassHeading:100,webkitCompassAccuracy:80}),null);assert.equal(movementHeading({heading:0,speed:0,accuracy:5}),null);assert.equal(movementHeading({heading:0,speed:1,accuracy:5}),0);assert.equal(movementHeading({heading:90,speed:1,accuracy:80}),null);});
test('old detour results cannot revive a closed layer',async()=>{let finish;const n=new NavigationController({state:{},render(){},fit(){}});n.route=()=>new Promise(r=>finish=r);const job=n.detour({},{} ,'nearby_detour');await n.action('nav-back');finish({availability:'AVAILABLE',segments:[{}]});await job;assert.equal(n.guidance,null);assert.equal(n.busy,false);});
test('changing route revision clears auxiliary navigation and pending requests',()=>{const n=new NavigationController({state:{screen:'route',trip:{trip_id:'t',state_revision:1,status:'PLANNED'}},render(){}});n.sync();n.guidance={kind:'nearby_detour'};const old=n.epoch;n.state.trip.state_revision++;n.sync();assert.equal(n.guidance,null);assert.ok(n.epoch>old);});
test('device heading expires, stale fixes never show heading',()=>{const n=new NavigationController({state:{userLocation:{timestamp:Date.now()-40000,heading:90}}});assert.equal(n.heading(),null);n.state.userLocation.timestamp=Date.now();assert.equal(n.heading(),90);n.deviceHeading={angle:40,timestamp:Date.now()};assert.equal(n.heading(),40);});

test('incomplete options are explicit, invalid durations excluded, ties preserve original',()=>{const r=s=>({mode:'walking',availability:'AVAILABLE',duration_s:s});assert.equal(recommendDirection(r(20),r(20)).direction,'original');assert.equal(recommendDirection(r(20),r(NaN)).reason,'comparisonUnavailable');assert.equal(recommendDirection(r(20),r(10)).partial,true);});


test('explicit navigation extracts a named place and keeps ordinary itinerary edits with the assistant',()=>{
 assert.equal(namedNavigation('现在去下一个POI之前先导航到武康大楼。'),'武康大楼');
 assert.equal(namedNavigation('Navigate to Cloud Nine (Zhongshan Park) before the next stop'),'Cloud Nine (Zhongshan Park)');
 assert.equal(namedNavigation('先去武康大楼，再去下一站'),'武康大楼');
 assert.equal(namedNavigation('Go to the next stop'),'');
 assert.equal(namedNavigation('在下一站前加一家咖啡店'),'');
 assert.equal(namedNavigation('Remove the last stop'),'');
});
