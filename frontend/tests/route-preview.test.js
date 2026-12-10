import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView} from '../mine-view.js';
import {MineController} from '../mine-controller.js';
import {fitRouteViewport,routeFitPoints} from '../map-fit.js';
import {project} from '../lib.js';

const names=['Plan for me','Places in mind','Make it mine'];
const modes=['plan_for_me','places_in_mind','make_it_mine'];
function task(mode){
 const nodes=Object.fromEntries(['a','b','c'].map((id,i)=>[id,{node_id:id,name:['上海起点','武康路','测试区域'][i],kind:['point','segment','area'][i],status:'verified',attributes:{official_name_en:{status:'known',value:['Start location','Wukang Road','Test area'][i]}},spatial:{entry:{lat:31.2+i*.002,lng:121.4,coordinate_system:'GCJ02'}}}]));
 const stops=Object.keys(nodes).map(node_id=>({node_id,extra_stay_minutes:0}));
 const validation={passed:true,distance_m:1000,walking_minutes:15,total_minutes:15,legs:[]};
 return {id:mode,planning_mode:mode,classic_trip_id:mode==='make_it_mine'?null:'classic',classic_revision:1,mine_status:'ready',
  nodes,original:stops,versions:[{id:'v1',stops,validation}],active_version:'v1',proposals:{},roles:[],progress:[],
  preferences:{include:['cafe'],exclude:[],adjacent:true},planning_interests:['architecture'],active_discovery:true,clock:{mode:'real'}};
}

test('all planning modes share source chips, localized timeline, collapsed AI and discovery controls',()=>{
 for(const [i,mode] of modes.entries())for(const lang of ['en','zh']){
  const s=task(mode),html=mineView({task:s,state:{screen:'preview',lang,data:{pois:[]}}});
  assert.match(html,/route-preview-page/);assert.match(html,/id="mine-map"/);
  assert.equal((html.match(/data-preview-stop=/g)||[]).length,3);
  assert.match(html,/preview-timeline-stop is-first/);assert.match(html,/preview-timeline-stop\s+is-last/);
  assert.match(html,/stroke-dasharray="3 2"/);assert.match(html,/M5 15l4-9/);
  assert.match(html,/name="mine-interest" value="cafe" checked/);assert.match(html,/id="mine-active" checked/);
  assert.match(html,/id="route-preview-adjust"/);assert.doesNotMatch(html,/<details id="route-preview-adjust"[^>]*\bopen\b/);
  assert.equal((html.match(/data-mine="start"/g)||[]).length,1);
  assert.match(html,mode==='make_it_mine'?/data-mine="new"/:/data-mine="back-planning"/);
  if(lang==='en'){
   assert.match(html,new RegExp(`aria-current="true">${names[i]}`));assert.match(html,/Route Preview/);assert.match(html,/Wukang Road · Street wander/);
   assert.match(html,/Start · Point/);assert.match(html,/Finish · Area/);
  }else{assert.match(html,/路线预览/);assert.match(html,/武康路 · 街巷漫游/);assert.match(html,/起点 · 地点/);}
 }
});

test('pending changes update the actual preview sequence and stats, but do not expose start until confirmed',()=>{
 const s=task('places_in_mind');s.assistant_proposal='p';s.proposals.p={id:'p',origin:'walk_assistant_request',stops:s.original.slice(1).reverse(),validation:{passed:true,distance_m:300,walking_minutes:5,legs:[]}};
 const html=mineView({task:s,state:{screen:'preview',lang:'en',data:{pois:[]}}});
 assert.equal((html.match(/data-preview-stop=/g)||[]).length,2);
 assert.ok(html.indexOf('data-preview-stop="c"')<html.indexOf('data-preview-stop="b"'));
 assert.match(html,/300 m/);assert.match(html,/data-mine="confirm" data-id="p"/);
 assert.match(html,/data-mine="discard-preview"/);assert.doesNotMatch(html,/data-mine="start"/);
 assert.match(html,/saved route is unchanged until confirmed/);
});

test('route fit uses complete geometry instead of only node pins and clamps distant routes',()=>{
 const points=routeFitPoints([{poi_id:'a',estimated_coordinates:[31.2,121.4]},{poi_id:'b',estimated_coordinates:[31.2,121.401]}],[],[{polyline:[[121.4,31.2],[121.42,31.23],[121.401,31.2]]}]);
 assert.equal(points.length,5);
 for(const [w,h] of [[900,530],[320,300]]){
  const view=fitRouteViewport(points,w,h);
  const center=project(...view.center,view.zoom);
  for(const p of points){const xy=project(...p,view.zoom);assert.ok(Math.abs(xy[0]-center[0])<=w*.37);assert.ok(Math.abs(xy[1]-center[1])<=h*.37);}
 }
 assert.equal(fitRouteViewport([[80,0],[150,60]],200,200).zoom,10);
 assert.equal(fitRouteViewport([[121.4,31.2]],320,300).zoom,17);
});

test('preview fitting is triggered by a new route version, not by interest edits',()=>{
 const c=Object.create(MineController.prototype);const s=task('plan_for_me');
 c.state={screen:'preview',lang:'en',trip:{trip_id:'classic',status:'PLANNED'}};c.previewKind='classic';c.classicWalk=s;
 let fits=0;c.map={fit:()=>fits++};
 const options={routePreview:true,stops:s.original,legs:[]};
 c.fitPreview(options);s.preferences.include=['bookshop'];c.fitPreview(options);assert.equal(fits,1);
 s.proposals.p={id:'p',stops:s.original.slice(1),validation:{passed:true,legs:[]}};c.fitPreview({...options,stops:s.proposals.p.stops});assert.equal(fits,2);
});

test('classic preview waits for saved discovery preferences, then continues to the same canonical walk',async()=>{
 const c=Object.create(MineController.prototype);const s=task('plan_for_me');
 const trace=[];c.state={screen:'preview',lang:'en',trip:{trip_id:'classic',status:'PLANNED'},form:{mode:'plan_for_me'}};
 c.previewKind='classic';c.classicWalk=s;c.prefEdit={id:s.id,include:[],enabled:false};
 c.saveInterests=async()=>{trace.push('save interests');s.preferences.include=[];s.active_discovery=false;c.prefEdit=null;};
 c.action=async a=>{trace.push(a);s.preview_confirmed_version=s.active_version;return s;};
 c.navigate=page=>{trace.push(page);c.state.screen=page;};
 assert.equal(c.needsClassicPreview,true);await c.click('start');
 assert.deepEqual(trace,['save interests','prepare_walk','route']);assert.equal(c.needsClassicPreview,false);
 assert.equal(c.task,s);assert.equal(c.task.active_discovery,false);
});

test('import draft restoration is independent of the current canonical trip and rejects started tasks',async()=>{
 const c=Object.create(MineController.prototype);c.state={screen:'preview',trip:{trip_id:'other',status:'ACTIVE'}};
 c.previewKind='mine';c.previewId='draft';
 c.request=async path=>{assert.equal(path,'/tasks/draft');return {...task('make_it_mine'),id:'draft'};};
 assert.equal(await c.restorePreview(),true);assert.equal(c.task.id,'draft');assert.equal(c.state.trip.trip_id,'other');
 c.draft={...c.draft,mine_status:'walking'};assert.equal(await c.restorePreview(),false);assert.equal(c.previewError,true);
});
