import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView} from '../mine-view.js';
import {groupedDiscoveries,discoveryTime} from '../discovery-history.js';
import {MineController} from '../mine-controller.js';
import {WalkSimulator} from '../walk-simulator.js';

function fixture(){
 const nodes=Object.fromEntries(['a','b'].map((id,i)=>[id,{node_id:id,kind:'point',status:'verified',
  name:i?'襄阳公园':'测试书店',attributes:{name:{value:i?'襄阳公园':'测试书店'}},
  spatial:{entry:{lng:121.4+i*.01,lat:31.2,coordinate_system:'GCJ02'}}}]));
 const stops=Object.keys(nodes).map(node_id=>({node_id,extra_stay_minutes:0}));
 const task={id:'test',mine_status:'walking',nodes,original:stops,roles:[],progress:[],proposals:{},
  versions:[{id:'v1',stops,validation:{legs:[{kind:'connector',to_node:'b',status:'verified',
    polyline:[[121.4,31.2],[121.41,31.2]],minutes:10,distance_m:950}]}}],active_version:'v1',
  preferences:{include:['bookshop'],text:''},recommendations:[],active_discovery:true,chat:[],
  clock:{mode:'simulation'},simulation_of:'base',
  discovery_log:{
   a:{node_id:'a',bundle_id:'one',bundle_index:0,status:'later',at:1796880000,
    snapshot:{place:{name:'测试书店',category:'bookshop',rating:4.8,cost:30,opening_hours:'10:00–22:00',
     photo:'https://photos.amap.com/book.jpg'},reason:{zh:'旧书收藏，符合你的阅读兴趣。',en:'Second-hand books match your interests.'},extra_minutes:6,open_at_arrival:'open'}},
   b:{node_id:'b',bundle_id:'one',bundle_index:1,status:'passed',at:1796880000,
    snapshot:{place:{name:'襄阳公园',category:'architecture'},reason:null,extra_minutes:2,legacy:true}}
  }};
 return task;
}

test('Discoveries is a separate compact tab with grouped original facts and real-photo fallback',()=>{
 const task=fixture();
 const c={task,state:{screen:'route',lang:'zh'},chatOpen:true,chatTab:'discoveries',expandedHistory:new Set(['a'])};
 const html=mineView(c);
 assert.match(html,/id="mine-tab-chat"[^>]+aria-selected="false"/);
 assert.match(html,/id="mine-tab-discoveries"[^>]+aria-selected="true"/);
 assert.match(html,/id="mine-chat-pane"[^>]+hidden/);
 assert.equal(groupedDiscoveries(task.discovery_log).length,1);
 assert.match(html,/同次发现 · 2 处/);
 assert.match(html,/旧书收藏，符合你的阅读兴趣/);
 assert.match(html,/photos\.amap\.com\/book.jpg/);
 assert.match(html,/★ 4.8/);assert.match(html,/¥30/);assert.match(html,/10:00–22:00/);
 assert.match(html,/旧记录未保存完整推荐理由/);
 assert.match(html,/data-mine="history-explore"/);
 assert.doesNotMatch(html,/map-arrival-history|walk-arrival-overlay|Arrived Places/);
 assert.ok(discoveryTime(1796880000,'en'));
});

test('historical facts remain separate from a newly calculated exploration path',async()=>{
 const task=fixture(),c=Object.create(MineController.prototype);
 Object.assign(c,{state:{screen:'route',lang:'zh'},walk:task,expandedHistory:new Set(),
  chatOpen:true,chatTab:'discoveries',refresh(){},focusPlace(id){this.focused=id;},
  async submitPriority(action,args){
   assert.equal(action,'preview');assert.equal(args.node_id,'a');
   task.branch_preview={node_id:'a',legs:[{minutes:3}]};
   task.discovery_log.a.latest_check={checked_at:1796880060,outbound_minutes:3,extra_minutes:5,open_at_arrival:'unknown',
    details_status:'refreshed',place:{rating:4.3,cost:38}};
  }});
 await c.previewHistory('a');
 assert.ok(c.expandedHistory.has('a'));assert.equal(c.focused,'a');
 const html=mineView(c);
 assert.match(html,/原额外步行/);assert.match(html,/上次主动核验/);
 assert.match(html,/★ 4.8/);assert.match(html,/★ 4.3/);assert.match(html,/核验时人均/);
 assert.match(html,/data-mine="branch" data-id="a"/);
 assert.equal(task.discovery_log.a.snapshot.extra_minutes,6);
});

test('end prompt is keyed to an actual terminal arrival and leaves End walk available',()=>{
 const task=fixture(),c=Object.create(MineController.prototype);
 Object.assign(c,{state:{screen:'route',lang:'en'},walk:task,completionDismissals:new Set()});
 task.progress=['a','b'];task.passed_unvisited=['a'];task.arrival_records=[{node_id:'b'}];
 task.route_completion={id:'arrival-1',node_id:'b'};
 let html=mineView(c);
 assert.match(html,/At the end of your route/);
 assert.match(html,/Passed · not visited/);
 assert.match(html,/id="mine-end-dialog"/);
 assert.match(html,/End & view record/);assert.match(html,/Keep walking/);assert.match(html,/data-mine="end"/);
 c.completionDismissals.add(c.completionKey(task));
 html=mineView(c);assert.doesNotMatch(html,/id="mine-end-dialog"/);
 assert.match(html,/data-mine="end"/);
 task.route_completion={id:'arrival-new',node_id:'b'};
 assert.ok(c.shouldShowCompletion(task));
});

test('simulator adopts an appended route version instead of retaining the old terminal path',()=>{
 const task=fixture(),c=Object.create(MineController.prototype);
 Object.assign(c,{state:{screen:'route',lang:'zh'},walk:task,sim:new WalkSimulator(()=>{})});
 c.syncSimulatorPath();const original=c.sim.total;
 assert.equal(c.sim.routeVersion,'v1');
 task.versions.push({id:'v2',stops:task.original,validation:{legs:[{polyline:[[121.4,31.2],[121.42,31.2]]}]}});
 task.active_version='v2';task.projection={gap:0,along:original};
 c.syncSimulatorPath();
 assert.equal(c.sim.routeVersion,'v2');
 assert.ok(c.sim.total>original);
 assert.equal(c.sim.at,original);
});
