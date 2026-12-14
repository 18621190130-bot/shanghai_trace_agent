import test from 'node:test';
import assert from 'node:assert/strict';
import {mineView} from '../mine-view.js';
import {MineController} from '../mine-controller.js';
import {fitRouteViewport,routeFitPoints} from '../map-fit.js';
import {project} from '../lib.js';
import {generationView} from '../generation-view.js';
import {translator} from '../i18n.js';
import {previewDepartureNotice} from '../route-preview.js';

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
  assert.doesNotMatch(html,/preview-your-route|preview-theme|Your route|你的路线/);
  assert.doesNotMatch(html,/These interests shape discoveries/);
  assert.equal((html.match(/data-preview-stop=/g)||[]).length,3);
  assert.match(html,/preview-timeline-stop is-first/);assert.match(html,/preview-timeline-stop\s+is-last/);
  assert.match(html,/stroke-dasharray="3 2"/);assert.match(html,/M5 15l4-9/);
  assert.match(html,/name="mine-interest" value="cafe" checked/);assert.match(html,/id="mine-active" checked/);
  assert.match(html,/id="route-preview-adjust"/);assert.doesNotMatch(html,/<details id="route-preview-adjust"[^>]*\bopen\b/);
  assert.equal((html.match(/data-mine="start"/g)||[]).length,1);
  assert.match(html,mode==='make_it_mine'?/data-mine="new"/:/data-mine="back-planning"/);
  if(lang==='en'){
   assert.match(html,new RegExp(`aria-current="true">${names[i]}`));assert.match(html,/Route Preview/);assert.match(html,/preview-node-title">Wukang Road</);
   assert.match(html,/Let TraceMate surprise you with hidden gems and interesting places along your walk, tailored to your interests\./);
   assert.match(html,/Start · Point/);assert.match(html,/Finish · Area/);
  }else{assert.match(html,/路线预览/);assert.match(html,/preview-node-title">武康路</);assert.match(html,/选几样你喜欢的。路过合适的地方，小迹会提醒你。/);assert.match(html,/起点 · 地点/);}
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

test('Shanghai Now warns about opening and closing conflicts using verified Shanghai departure windows',()=>{
 const date='2026-12-12',tomorrow='2026-12-13';
 const slot={date,start_earliest:'11:40',start_latest:'17:45',event_opens:'12:00',event_closes:'18:00'};
 const next={...slot,date:tomorrow,suggested_start:'13:30'};
 const story={theme:'festival',availability:{activity_from:date,activity_through:tomorrow,next_slot:slot},
  slots:[slot,next],home_calendar:{days:{[date]:[['12:00','18:00']],[tomorrow]:[['12:00','18:00']]}}};
 const notice=(at,walk=story)=>previewDepartureNotice(walk,new Date(at),(_,en)=>en);
 assert.equal(notice(date+'T03:00:00Z'),'The event opens at 12:00. Try leaving at 11:40.');
 assert.equal(notice(date+'T03:50:00Z'),'');
 assert.equal(notice(date+'T09:40:00Z'),'The event closes at 18:00. Try to leave by 17:45.');
 assert.equal(notice(date+'T09:20:00Z',{...story,slots:[{...slot,start_latest:'17:28',event_last_entry:'17:45'},next]}),
  'Last entry is at 17:45. Try to leave by 17:28.');
 assert.match(notice(date+'T09:52:00Z',{...story,slots:[next]}),/leaving now won’t give you enough time.*13:30 on Dec 13/i);
 assert.match(notice(date+'T10:10:00Z'),/miss today’s event window.*13:30 on Dec 13/);
 assert.match(notice(date+'T06:00:00Z',{...story,slots:[next],home_calendar:{days:{[date]:[]}}}),/The event is closed today.*Dec 13/);
 assert.equal(notice(date+'T06:00:00Z',{...story,slots:[next]}),'');
 assert.equal(notice(date+'T06:00:00Z',{...story,slots:[next],home_calendar:null}),'');
 assert.match(notice('2026-12-11T09:00:00Z'),/hasn’t started yet.*Dec 12/);
 assert.match(notice(date+'T06:00:00Z',{...story,availability:{...story.availability,evidence_expires_at:date+'T05:00:00Z'}}),
  /Check the latest opening hours/);
 const session={...story,slots:[{...slot,start_earliest:'11:40',start_latest:'11:40'}],
  home_calendar:{...story.home_calendar,session_start:date+'T12:00:00+08:00'}};
 assert.match(notice(date+'T03:39:50Z',session),/Try leaving at 11:40/);
 assert.equal(notice(date+'T03:40:15Z',session),'');
});

test('Shanghai Now advisories leave route confirmation available and skip detached or pending routes',()=>{
 const s=task('make_it_mine');
 s.published_walk={node_id:'b',theme:'seasonal',availability:{next_slot:{date:'2026-12-12',start_earliest:'13:31',start_latest:'15:36'}}};
 const c={task:s,state:{screen:'preview',lang:'zh',data:{pois:[]}}};
 assert.match(mineView(c),/data-preview-time-note role="status"><\/p>/);
 assert.match(mineView(c),/data-mine="start"/);
 assert.doesNotMatch(mineView(c),/published-walk-note/);
 // Existing drafts carry only one slot. Its earliest departure may have been rounded up by the server.
 const now=new Date('2026-12-12T13:30:15+08:00');
 assert.equal(previewDepartureNotice(s.published_walk,now,(zh)=>zh),'');
 assert.equal(previewDepartureNotice(s.published_walk,new Date('2026-12-12T16:00:00+08:00'),(zh)=>zh),'');
 s.assistant_proposal='p';
 s.proposals.p={id:'p',stops:[s.original[0]],validation:{passed:true,legs:[]}};
 assert.doesNotMatch(mineView(c),/data-preview-time-note/);
 assert.match(mineView(c),/去掉这一站，路线就不再包含原来的主题体验/);
 s.published_walk.theme_detached=true;
 s.assistant_proposal=null;
 s.proposals={};
 assert.doesNotMatch(mineView(c),/data-preview-time-note/);
 assert.equal(previewDepartureNotice(s.published_walk,new Date('2026-12-12T18:00:00+08:00'),(zh)=>zh),'');
 assert.match(mineView(c),/data-mine="start"/);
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
 const trace=[];c.state={screen:'preview',lang:'en',trip:{trip_id:'classic',status:'PLANNED',state_revision:1},form:{mode:'plan_for_me'}};
 c.previewKind='classic';c.classicWalk=s;c.prefEdit={id:s.id,include:[],enabled:false};
 c.saveInterests=async()=>{trace.push('save interests');s.preferences.include=[];s.active_discovery=false;c.prefEdit=null;};
 c.action=async a=>{trace.push(a);s.preview_confirmed_version=s.active_version;return s;};
 c.navigate=page=>{trace.push(page);c.state.screen=page;};
 assert.equal(c.needsClassicPreview,true);await c.click('start');
 assert.deepEqual(trace,['save interests','prepare_walk','route']);assert.equal(c.needsClassicPreview,false);
 assert.equal(c.task,s);assert.equal(c.task.active_discovery,false);
});

test('GPS and direction synchronization never use an outdated mirror to redirect Smart Start',()=>{
 const c=Object.create(MineController.prototype);
 const s=task('plan_for_me');c.classicWalk=s;
 c.state={screen:'route',trip:{trip_id:'classic',status:'PLANNED',state_revision:1}};
 assert.equal(c.needsClassicPreview,true);
 s.preview_confirmed_version=s.active_version;
 assert.equal(c.needsClassicPreview,false);
 c.state.trip.state_revision=2;
 // A mirror from before Smart Start's canonical reversal is not evidence
 // that the new route needs approval. Also do not post GPS to that revision.
 s.active_version='stale-version';
 assert.equal(c.classicSynchronized,false);assert.equal(c.needsClassicPreview,false);
 c.action=()=>assert.fail('must not submit position against a stale revision');
 c.classicPosition({timestamp:Date.now(),lat:31.2,lng:121.4});
 s.classic_revision=2;s.active_version='reverse';s.preview_confirmed_version='reverse';
 assert.equal(c.classicSynchronized,true);assert.equal(c.needsClassicPreview,false);
 s.assistant_proposal='real-edit';assert.equal(c.needsClassicPreview,true);
 s.assistant_proposal=null;s.active_version='unconfirmed-edit';assert.equal(c.needsClassicPreview,true);
});

test('a delayed attach response cannot replace a newer prepared task',async()=>{
 const c=Object.create(MineController.prototype);
 const s={...task('plan_for_me'),revision:4};
 c.state={screen:'route',trip:{trip_id:'classic',status:'PLANNED',state_revision:2}};
 c.classicWalk=s;c.restoreSimulation=async data=>data;
 c.request=async()=>({...s,classic_revision:2,revision:3});
 c.renderApp=()=>assert.fail('must not render the older task');
 await c.attachClassic();
 assert.equal(c.classicWalk,s);
});

test('Smart Start retries synchronization even with a single GPS fix and unchanged task revision',async()=>{
 const c=Object.create(MineController.prototype);
 const s={...task('plan_for_me'),revision:3,current_classic_trip:'classic'};
 c.classicWalk=s;c.state={screen:'route',trip:{trip_id:'classic',status:'PLANNED',state_revision:2}};
 c.visible=true;c.syncDiscoveryPause=()=>{};c.decorateMap=()=>{};
 c.request=async()=>({...s});
 let syncs=0;c.attachClassic=async()=>{syncs++;assert.equal(c.classicUnavailable,null);};
 c.classicUnavailable='classic:2';c.classicRetryAfter=Date.now()-1;
 await c.poll();assert.equal(syncs,1);assert.equal(c.needsClassicPreview,false);
});

test('the common animated generation surface covers route creation and guide verification in EN/ZH',()=>{
 for(const lang of ['en','zh']){
  const t=translator(lang),state={screen:'preview',lang,data:{pois:[]}};
  const normal=generationView(t),guide=generationView(t,'make_it_mine');
  assert.match(normal,/class="generation-page" aria-busy="true"/);
  for(const html of [normal,guide]){
   assert.match(html,/route-loader/);assert.match(html,/loading-line/);assert.match(html,/role="status"/);
  }
  assert.match(guide,lang==='en'?/Extracting and verifying your guide/:/提取并核验攻略/);
  assert.equal(mineView({state,previewKind:'classic'}),normal);
  const s={...task('make_it_mine'),mine_status:'importing',original:[],versions:[],active_version:null,job:{action:'import',status:'queued'}};
  assert.equal(mineView({state:{...state,screen:'plan'},importingGuide:true}),guide);
  assert.equal(mineView({state,task:s}),guide);
  s.job.status='running';assert.equal(mineView({state,task:s}),guide);
  for(const status of ['partial','interrupted']){
   s.job.status=status;const html=mineView({state,task:s});
   assert.doesNotMatch(html,/generation-page/);assert.match(html,/role="alert"/);assert.match(html,/data-mine="new"/);
  }
  const failed=mineView({state,previewError:true,previewKind:'classic'});
  assert.doesNotMatch(failed,/generation-page/);assert.match(failed,/data-mine="retry-preview"/);
  const input=mineView({state:{...state,screen:'plan'},importSource:{share:'original link <text>',text:'original guide',expanded:true}});
  assert.match(input,/original link &lt;text&gt;/);assert.match(input,/original guide/);
 }
});

test('import draft restoration is independent of the current canonical trip and rejects started tasks',async()=>{
 const c=Object.create(MineController.prototype);c.state={screen:'preview',trip:{trip_id:'other',status:'ACTIVE'}};
 c.previewKind='mine';c.previewId='draft';
 c.request=async path=>{assert.equal(path,'/tasks/draft');return {...task('make_it_mine'),id:'draft'};};
 assert.equal(await c.restorePreview(),true);assert.equal(c.task.id,'draft');assert.equal(c.state.trip.trip_id,'other');
 c.draft={...c.draft,mine_status:'walking'};assert.equal(await c.restorePreview(),false);assert.equal(c.previewError,true);
});

test('a disconnected guide offers a single automatic retry, never manual entrance checks',()=>{
 const s=task('make_it_mine');
 s.mine_status='review';s.active_version=null;s.nodes.a.status='ambiguous';s.nodes.b.status='unresolved';
 s.proposals.review={stops:s.original,validation:{passed:false,legs:[]}};
 for(const lang of ['zh','en']){
  const html=mineView({task:s,state:{screen:'preview',lang,data:{pois:[]}}});
  assert.ok(html.includes(lang==='zh'?'重新自动匹配':'Retry automatic matching'));
  assert.doesNotMatch(html,/mine-entry-|mine-match-|data-mine="confirm"/);
 }
});

test('guide quota and link budget show different actions and preserve the paste',()=>{
 const s=task('make_it_mine');
 Object.assign(s,{mine_status:'importing',original:[],versions:[],active_version:null});
 for(const lang of ['zh','en']){
  const view=error=>{
   s.job={action:'import',status:'partial',error};
   return mineView({task:s,state:{screen:'preview',lang},importSource:{share:'existing guide'}});
  };
  const limit=view('guide_daily_limit');
  assert.ok(limit.includes(lang==='zh'?'今天的 3 次机会':'all 3 guides'));
  assert.ok(limit.includes('existing guide'));
  assert.ok(view('import_budget_exceeded').includes(lang==='zh'?'新链接导入额度':'new link allowance'));
 }
});
