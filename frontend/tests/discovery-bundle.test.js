import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView} from '../mine-view.js';
import {MineController} from '../mine-controller.js';
import {discoveryResearchReport} from '../discovery-research.js';

function fixture(){
 const nodes=Object.fromEntries(['a','b','c'].map((nid,i)=>[nid,{
  node_id:nid,kind:'point',status:'verified',name:'Discovery '+nid,
  attributes:{name:{value:'Discovery '+nid},category:{value:['cafe','bookshop','craft'][i]}},
  spatial:{entry:{lng:121.4+i*.001,lat:31.2,coordinate_system:'GCJ02'}}
 }]));
 const items=Object.values(nodes).map((n,i)=>({
  node_id:n.node_id,poi_id:'poi_'+n.node_id,category:n.attributes.category.value,
  row:{name:n.name,rating:4.8,cost:20,opening_hours:'10:00-22:00'},
  detour:{extra_minutes:5+i,legs:[{polyline:[[121.401,31.2],[n.spatial.entry.lng,31.2]]}]},
  time_context:{open_at_arrival:'open'}
 }));
 const event={id:'bundle_test',initial_count:3,status:'expanded',required_ms:25000,member_ids:items.map(x=>x.node_id)};
 const task={id:'walk',mine_status:'walking',versions:[],proposals:{},original:[],roles:[],nodes,progress:[],
  preferences:{include:['cafe','bookshop','craft'],text:''},recommendations:items,discovery_bundle:event,
  active_discovery:true,chat:[],clock:{mode:'real'}};
 return {task,items,event};
}

test('one horizontal container has three separate members, controls and independently updated costs',()=>{
 const {task,items,event}=fixture();
 items[0].off_route={reason:'passed_departure_after_consistent_fixes',extra_minutes:5};
 items[1].off_route={reason:'known_closed_at_arrival',extra_minutes:null};
 const c={task,state:{screen:'route',lang:'zh'},discoveryCard:{expanded:true,memberId:'c'},
  discoveryPresentation:{event,items,item:items[2]}};
 const html=mineView(c);
 assert.equal((html.match(/data-discovery-id=/g)||[]).length,1);
 assert.equal((html.match(/data-discovery-member=/g)||[]).length,3);
 assert.match(html,/data-discovery-rail/);assert.match(html,/data-discovery-index aria-live="polite">3 \/ 3/);
 assert.match(html,/返回约需额外步行 5 分钟/);assert.match(html,/预计到达时不营业/);
 assert.equal((html.match(/data-mine="branch"/g)||[]).length,2);
 assert.match(html,/data-id="c"/);
 c.discoveryCard.expanded=false;
 const collapsed=mineView(c);assert.match(collapsed,/data-mine="expand-discovery"/);
 assert.doesNotMatch(collapsed,/data-discovery-member=/);
});

test('selecting a slide updates the active marker and verified path without replacing navigation',()=>{
 const {task,items,event}=fixture();
 const c=Object.create(MineController.prototype);
 const rail={clientWidth:300,scrollTo(opts){this.offset=opts.left;}};
 const controls={prev:{},next:{},counter:{}};
 const card={querySelector(s){return s==='[data-discovery-rail]'?rail:s==='[data-discovery-index]'?controls.counter:s.includes('prev')?controls.prev:controls.next;}};
 const discoveryCard={expanded:true,memberId:'a',card,select(id){this.memberId=id;}};
 Object.assign(c,{state:{screen:'route',lang:'zh',data:{capabilities:{},pois:[]}},walk:task,discoveryCard,
  discoveryPresentation:{event,items,item:items[0]},map:{focus(id){this.focused=id;}},updateMap(){this.updated=this.options();}});
 c.stepDiscovery(1);
 assert.equal(discoveryCard.memberId,'b');assert.equal(rail.offset,300);
 assert.equal(c.selected,'b');assert.equal(c.map.focused,'b');
 assert.deepEqual(c.updated.discoveryPreview,items[1].detour.legs);
 assert.equal(c.updated.nearby.length,3);
 assert.equal(controls.counter.textContent,'2 / 3');assert.equal(controls.next.disabled,false);
 c.stepDiscovery(1);assert.equal(c.selected,'c');assert.equal(controls.next.disabled,true);
 items[2].off_route={reason:'passed_departure',extra_minutes:9};
 assert.deepEqual(c.options().discoveryPreview,[]);
});

test('research report exposes rolling coverage, bundle members and real exposure',()=>{
 const {task,items,event}=fixture();
 const report=discoveryResearchReport({...task,lookahead:{rolling_version:3,coverage:{tile:{width_m:400}},
  catalog:{a:{}},candidates:{b:items[1]},missed_windows:[{reason:'decision_window_passed'}]},
  discovery_events:{[event.id]:event},bundle_exposure_ms:{[event.id]:25000},card_exposure_ms:{a:9000}});
 assert.equal(report.rolling_search.coverage.tile.width_m,400);
 assert.equal(report.rolling_search.raw_candidates,1);
 assert.equal(report.rolling_search.pool[0].poi_id,'poi_b');
 assert.equal(report.bundle_events[0].initial_count,3);
 assert.equal(report.bundle_exposure[event.id],25000);assert.equal(report.member_exposure.a,9000);
});
