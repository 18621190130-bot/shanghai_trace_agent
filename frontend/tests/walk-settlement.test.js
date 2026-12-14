import test from 'node:test';
import assert from 'node:assert/strict';
import {settlementPage} from '../walk-controls.js';
import {translator} from '../i18n.js';
import {accountView} from '../account-view.js';
import {MineController} from '../mine-controller.js';

function record(kind='simulation'){
 return {id:'simulation:walk1',kind,mode:'plan_for_me',status:'ABANDONED',started_at:1796880000,ended_at:1796884350,
  elapsed_seconds:4350,distance_m:1260,walking_seconds:1010,visited_count:1,total_stops:3,completion_rate:33,
  core_visited:kind==='simulation'?[]:['p28'],discoveries:1,
  route_snapshot:{version_id:'v2',stops:[{id:'a',name_en:'First place',name_zh:'第一站',visit_status:'visited'},
   {id:'b',name_en:'Second place',name_zh:'第二站',visit_status:'skipped'},
   {id:'c',name_en:'Added stop',name_zh:'新增地点',visit_status:'not_visited'}]},
  discovery_records:{d:{node_id:'d',status:'later',bundle_id:'bundle',at:1796880010,
   snapshot:{place:{name:'测试书店',category:'bookshop',rating:4.8,photo:'https://photos.amap.com/book.jpg'},
    reason:{en:'Your reading interest',zh:'符合阅读兴趣'},extra_minutes:5}}}};
}

test('the historical three-card settlement layout is shared and keeps actual statistics and navigation',()=>{
 const r=record(),html=settlementPage({record:r,t:translator('en'),lang:'en',explored:['p4']});
 assert.match(html,/class="settlement-page"/);
 assert.match(html,/Your walk, in moments\./);
 assert.match(html,/1h 12m 30s/);
 assert.match(html,/33%/);assert.match(html,/1 \/ 3/);
 assert.equal((html.match(/<section><strong>/g)||[]).length,3);
 assert.match(html,/SIMULATION/);assert.match(html,/1\.3 km/);
 assert.match(html,/Added stop/);assert.match(html,/Not visited/);
 assert.match(html,/Your reading interest/);assert.match(html,/4\.8/);
 assert.doesNotMatch(html,/data-mine="history-explore"|data-mine="history-place"/);
 assert.match(html,/data-action="plan"/);assert.match(html,/href="#me"/);assert.match(html,/href="#home"/);
 // Simulated visits never pollute the original browser's Core POI count.
 assert.match(html,/<section><strong>1<\/strong><span>Core POIs explored in total/);
 const real=settlementPage({record:record('classic'),t:translator('zh'),lang:'zh',explored:['p4']});
 assert.match(real,/把这段漫游，留作回忆。/);assert.match(real,/<section><strong>2<\/strong>/);
});

test('unknown walking measurements do not masquerade as planned or measured zero',()=>{
 const r=record();r.distance_m=null;r.walking_seconds=null;r.elapsed_seconds=null;
 const html=settlementPage({record:r,t:translator('en'),lang:'en'});
 assert.match(html,/<section><strong>—<\/strong>/);
 assert.match(html,/Measured walking distance · —/);
});

test('a saved simulated or imported walk belongs to guest history, not Current Walk',()=>{
 const r=record(),state={lang:'en',data:{pois:[]},trip:null,mineCurrent:null,
  settlement:r,mineHistory:[{id:r.id,kind:r.kind,status:r.status,stops:['First place','Added stop'],
   total_stops:3,visited_count:1,elapsed_minutes:73,ended_at:r.ended_at}],account:{user:null,history:[],favorites:[]}};
 const html=accountView(state);
 assert.match(html,/Your next walk starts here/);assert.doesNotMatch(html,/class="account-current-card/);
 assert.match(html,/data-action="account-record" data-value="simulation:walk1"/);
 assert.match(html,/Simulation · Ended/);assert.match(html,/Walk history/);
});

test('opening a history record does not make an actually active real walk disappear',()=>{
 const state={lang:'en',data:{pois:[]},trip:{trip_id:'real',status:'ACTIVE',created_at:'2026-12-10',visited_poi_ids:[],active_route:{ordered_pois:[{poi_id:'p1'}]}},
  settlement:record(),mineHistory:[],account:{history:[],favorites:[]}};
 const html=accountView(state);
 assert.match(html,/class="account-current-card/);assert.match(html,/data-value="real"/);
 const c=Object.create(MineController.prototype);Object.assign(c,{state:{...state,screen:'route',form:{mode:'plan_for_me'}},
  classicWalk:{classic_trip_id:'real'}});
 assert.equal(c.isActive(),false); // the selected record is read-only
 c.state.settlement=null;assert.equal(c.isActive(),true);
});

test('terminal server response hands immutable record to settlement instead of persisting stale Current Walk',async()=>{
 const c=Object.create(MineController.prototype),r=record('mine'),source={id:'walk1',revision:1,mine_status:'walking'};
 Object.assign(c,{state:{screen:'route',lang:'en',form:{mode:'make_it_mine'},mineCurrent:source},walk:source,active:true,
  request:async()=>({...source,revision:2,mine_status:'ended',settlement:r,current_mine_task:null,job:{action:'end',status:'done'}}),
  onSettled:async(received,task)=>{assert.equal(received,r);assert.equal(task.current_mine_task,null);c.state.settlement=received;c.state.mineCurrent=null;},
  refresh(){},persist(){assert.fail('ended task cannot be persisted as active');}});
 await c.action('end');assert.equal(c.state.settlement,r);assert.equal(c.state.mineCurrent,null);assert.equal(c.isActive(),false);
});

test('refresh preserves selected settlement without using a finished task as the active walk',async()=>{
 const c=Object.create(MineController.prototype),r=record();
 Object.assign(c,{state:{screen:'route',form:{mode:'plan_for_me'},data:{mine_task:null,walk_history:[{id:r.id}]},settlement:r},
  active:true,walk:{id:'old',mine_status:'ended'}});
 await c.restore();assert.equal(c.state.settlement,r);assert.equal(c.state.mineCurrent,null);assert.equal(c.active,false);
 assert.equal(c.state.mineHistory[0].id,r.id);assert.equal(c.task,null);
});
