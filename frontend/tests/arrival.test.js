import test from 'node:test';import assert from 'node:assert/strict';import {ArrivalHistory,DemoLocationProvider,usablePosition} from '../arrival-session.js';
import {ArrivalController} from '../arrival-controller.js';
const storage=()=>{const m=new Map();return {getItem:k=>m.get(k),setItem:(k,v)=>m.set(k,v)}};
const trip=(id='t')=>({trip_id:id,status:'ACTIVE',active_route:{ordered_pois:[{poi_id:'p2',selected_visit_mode:'walk_stop',estimated_stay_minutes:20},{poi_id:'p13'}]},route_versions:[{version_id:'v1'}],visited_poi_ids:[],skipped_poi_ids:[]});
test('Arrival and dismiss never mutate domain; repeated GPS does not reopen',()=>{const h=new ArrivalHistory(storage()),t=trip(),before=JSON.stringify(t);const r=h.arrive(t,'GPS');h.dismiss(r.event_id);assert.equal(h.arrive(t,'GPS'),null);assert.equal(h.records.length,1);assert.equal(JSON.stringify(t),before);assert.ok(h.records[0].dismissed_at);});
test('Trip isolation, refresh and backend visited authority',()=>{const s=storage(),h=new ArrivalHistory(s),t=trip();h.arrive(t,'MANUAL');h.records[0].visited_status=true;h.save();const restored=new ArrivalHistory(s);restored.sync(t);assert.equal(restored.records.length,1);assert.equal(restored.records[0].visited_status,false);restored.sync(trip('other'));assert.equal(restored.records.length,0);restored.sync({...t,visited_poi_ids:['p2']});assert.equal(restored.records[0].visited_status,true);});
test('Replan preserves history; removed and readded POI starts one new cycle',()=>{const h=new ArrivalHistory(storage()),t=trip();h.arrive(t,'DEMO');const replanned={...t,active_route:{ordered_pois:[{poi_id:'p13'}]},route_versions:[{version_id:'v1'},{version_id:'v2'}]};h.sync(replanned);assert.equal(h.records.length,1);h.sync(t);assert.ok(h.arrive(t,'GPS'));assert.equal(h.records.length,2);assert.equal(h.arrive(t,'GPS'),null);});
test('Review routes cannot arrive',()=>{const h=new ArrivalHistory(storage());assert.equal(h.arrive({...trip(),status:'PLANNED'},'MANUAL'),null);});
test('Demo generates coordinates, not hardcoded status; quality rejects stale fixes',()=>{const c={target_location:{lat:31.2,lng:121.4},arrival_threshold_m:60,near_threshold_m:200},p=new DemoLocationProvider();const far=p.position(c,'FAR'),near=p.position(c,'NEAR'),arrived=p.position(c,'ARRIVED');assert.ok(far.latitude>near.latitude&&near.latitude>arrived.latitude);assert.equal(arrived.coordinate_system,'GCJ02');assert.equal(arrived.source,'DEMO');assert.equal(arrived.status,undefined);assert.ok(usablePosition(arrived));assert.equal(usablePosition({...arrived,accuracy:90}),false);assert.equal(usablePosition({...arrived,timestamp:Date.now()-31000}),false);});
test('signing out clears visible arrival state without deleting the saved walk',()=>{
 const prior=globalThis.localStorage;globalThis.localStorage=storage();
 try{
  const state={trip:trip(),screen:'route'},c=new ArrivalController({state});
  c.openId=c.history.arrive(state.trip,'MANUAL').event_id;c.context={private:true};c.pendingId='p2';
  state.trip=null;c.sync();assert.equal(c.card(),'');assert.equal(c.context,null);assert.equal(c.pendingId,null);assert.deepEqual(c.history.records,[]);
  c.history.sync(trip());assert.equal(c.history.records.length,1);
 }finally{if(prior===undefined)delete globalThis.localStorage;else globalThis.localStorage=prior;}
});
