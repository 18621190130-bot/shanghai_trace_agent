import {bindChatWindow} from './walk-layout.js';
import {DiscoveryCard} from './discovery-card.js';
import {acquirePlanningLocation} from './planning-location.js';
import {mineView,mineInterests,placeName} from './mine-view.js';
import {MapController} from './map-controller.js';
const mobileQuery='(max-width:760px), (max-width:1024px) and (pointer:coarse)';
const smallScreen=()=>globalThis.matchMedia?.(mobileQuery).matches;
import {HeadingTracker} from './location-heading.js';
import {routeBearing} from './walk-camera.js';
import {WalkSimulator,samplePath,meters} from './walk-simulator.js';
import {discoveryResearchReport} from './discovery-research.js';
import {previewVersion,previewMode,bindPreviewTimeline,previewDepartureNotice} from './route-preview.js';
const independentActions=new Set(['focus','fit','chat-toggle','chat-tab','panel-list','panel-more','toggle-discovery','panel-discover','panel-close','leave-map','expand-map','hide-welcome','collapse-card','expand-discovery','discovery-prev','discovery-next','discovery-history','history-place','history-explore','branch','reject','later','simulation','end','dismiss-completion','end-from-completion']);
function markerCategory(n){
 const code=String(n.attributes.typecode?.value||'');
 if(/^0611/.test(code)&&!code.includes('|'))return 'FASHION';
 if(/^0612/.test(code)&&!n.attributes.category?.value)return 'BOUTIQUE';
 if(/^05(03|04)/.test(code)&&!code.includes('|'))return 'SNACK';
 const category=n.attributes.category?.value;
 if(category)return category.toUpperCase();
 return 'PLACE';
}
export class MineController{
 constructor({state,render,t,navigate,placePhoto}){
  Object.assign(this,{state,renderApp:render,t,navigate,placePhoto});
  this.discoveryCard=new DiscoveryCard(()=>this.positionFrame(),15000,(id,nodeId,milliseconds,members,bundle)=>{
   return fetch('/api/mine/tasks/'+id+'/exposure',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},
    body:JSON.stringify(bundle?{bundle_id:nodeId,milliseconds,members}:{node_id:nodeId,milliseconds})}).then(r=>{if(!r.ok)throw Error('exposure update failed');this.poll();});
  },()=>this.syncDiscoveryPause());
  this.pauseRequests=new Map();
  this.draft=null;this.walk=null;this.message='';this.screen='plan';
  this.watch=null;this.heading=null;this.headingTracker=new HeadingTracker(h=>{this.heading=h;this.updateMap();});
   this.chatTab='chat';this.expandedHistory=new Set();this.completionDismissals=new Set();
   this.sim=new WalkSimulator(p=>this.submitPriority('position',p,true).catch(error=>{this.showError(error);throw error;}),
    ()=>!this.busy()&&!this.pendingChat&&!this.priorityPending&&!this.discoveryAction&&!this.endingWalk&&this.visible&&(!this.task?.route_completion||!!this.task.branch));
  this.active=localStorage.getItem('tracemate-active-walk')==='mine';setInterval(()=>this.poll(),1200);
 }
 async request(path,body){const r=await fetch('/api/mine'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||data.detail||'暂时无法完成，请稍后重试');return data;}
 get classic(){return this.classicWalk?.classic_trip_id&&this.classicWalk.classic_trip_id===this.state.trip?.trip_id&&['ACTIVE','PLANNED'].includes(this.state.trip.status);}
 get slot(){return this.state.screen==='preview'&&this.previewKind==='classic'?'classicWalk':this.state.screen!=='route'?'draft':this.classic?'classicWalk':'walk';}
 get task(){return this[this.slot];}
 set task(value){this[this.slot]=value;}
 rememberPreview(kind,id){
  if(this.previewKind!==kind||this.previewId!==id){this.selected=null;this.previewFitKey=null;this.message='';this.prefEdit=null;this.previewError=false;}
  this.previewKind=kind;this.previewId=id;
  if(typeof sessionStorage!=='undefined')sessionStorage.setItem('tracemate-route-preview',JSON.stringify({kind,id}));
 }
 openClassicPreview(trip){this.rememberPreview('classic',trip.trip_id);if(this.classicWalk?.classic_trip_id!==trip.trip_id||this.classicWalk?.simulation_of)this.classicWalk=null;this.navigate('preview');}
 openImportedPreview(task){this.draft=task;this.rememberPreview('mine',task.id);this.navigate('preview');}
 async restorePreview(){
  let saved;
  if(this.previewKind&&this.previewId)saved={kind:this.previewKind,id:this.previewId};
  else if(typeof sessionStorage!=='undefined')try{saved=JSON.parse(sessionStorage.getItem('tracemate-route-preview')||'null');}catch{}
  if(!saved&&this.state.trip?.status==='PLANNED')saved={kind:'classic',id:this.state.trip.trip_id};
  // Never restore a different account's draft or an already-started walk.
  if(saved?.kind==='classic'&&this.state.trip?.status==='PLANNED'&&this.state.trip.trip_id===saved.id){
   this.rememberPreview('classic',saved.id);
   if(this.classicUnavailable===saved.id+':'+this.state.trip.state_revision)this.previewError=true;
   return true;
  }
  if(saved?.kind==='mine'){
   this.rememberPreview('mine',saved.id);
   try{
    if(this.draft?.id!==saved.id)this.draft=null;
    const task=this.draft?.id===saved.id?this.draft:await this.request('/tasks/'+saved.id);
    if(!task.classic_trip_id&&!task.simulation_of&&['importing','review','ready'].includes(task.mine_status)){
     this.draft=task;return true;
    }
   }catch{this.previewError=true;return true;}
  }
  this.previewKind=null;this.previewId=null;this.draft=null;this.previewError=true;return false;
 }
 get classicSynchronized(){return this.classic&&this.classicWalk.classic_revision===this.state.trip.state_revision;}
 get needsClassicPreview(){return this.state.trip?.status==='PLANNED'&&this.classicSynchronized&&!this.classicWalk.simulation_of&&(this.classicWalk.preview_confirmed_version!==this.classicWalk.active_version||!!this.classicWalk.assistant_proposal||!!Object.keys(this.classicWalk.proposals||{}).length);}
 async attachClassic(){
  const trip=this.state.trip;
  const preview=this.state.screen==='preview'&&this.previewKind==='classic';
  if((!preview&&(this.state.screen!=='route'||this.state.settlement))||!['ACTIVE','PLANNED'].includes(trip?.status)||(preview&&trip.status!=='PLANNED'))return;
  const key=trip.trip_id+':'+trip.state_revision;
  if(this.classicFlight===key||this.classicUnavailable===key||this.classic&&(!preview&&this.classicWalk.simulation_of||!this.classicWalk.simulation_of&&this.classicWalk.classic_revision===trip.state_revision))return;
  this.classicFlight=key;
  try{
   const data=await this.request('/classic',{trip_id:trip.trip_id});
   if(this.state.trip?.trip_id!==trip.trip_id||this.state.trip.state_revision!==trip.state_revision)return;
   if(!this.classic){this.chatOpen=false;this.pendingChat=null;this.failedChat=null;this.message='';}
   const changed=this.classicWalk?.revision!==data.revision||this.classicWalk?.id!==data.id;
    const restored=preview?data:await this.restoreSimulation(data);
    if(this.state.trip?.trip_id!==trip.trip_id||this.state.trip.state_revision!==trip.state_revision)return;
    // A slow bridge read must not replace a newer, already prepared task.
    if(this.classicWalk?.id===restored.id&&this.classicWalk.revision>restored.revision)return;
    this.classicWalk=restored;this.previewError=false;
   if(changed||restored.id!==data.id)this.renderApp();
  }catch{
   this.classicUnavailable=key;if(preview)this.previewError=true;
   this.classicRetryAfter=Date.now()+4000;
   if(this.classicFlight===key)this.classicFlight=null;
   if(['preview','route'].includes(this.state.screen)&&this.state.trip?.trip_id===trip.trip_id)this.renderApp();
  }
  finally{if(this.classicFlight===key)this.classicFlight=null;}
 }
 classicPosition(pos){
  if(!this.classicSynchronized||this.classicWalk.simulation_of||this.task!==this.classicWalk||this.busy()||this.priorityPending||
     !pos||pos.timestamp===this.classicFixAt||Date.now()-pos.timestamp>30000)return;
  this.classicFixAt=pos.timestamp;
  this.action('position',{location:{lat:pos.lat,lng:pos.lng,coordinate_system:pos.coordinate_system},
     accuracy:pos.accuracy,mode:'gps',elapsed:0}).catch(()=>{});
 }
 async restore(){
  try{
   this.draft=null;this.prefEdit=null;this.importSource=null;this.walk=null;this.classicWalk=null;this.previewKind=null;this.previewId=null;this.closeChatStream();this.pendingChat=null;this.chatOpen=false;this.state.mineHistory=this.state.data?.walk_history||[];
   this.state.mineCurrent=null;this.active=false;this.state.minePresent=false;
   const id=this.state.data?.mine_task;
   if(!id){this.useClassic();return;}
   const saved=await this.request('/tasks/'+id);
   if(!['ready','walking'].includes(saved.mine_status)){
    if(saved.mine_status==='ended'&&saved.settlement&&!this.state.settlement)this.state.settlement=saved.settlement;
    this.useClassic();return;
   }
    this.walk=this.state.settlement?saved:await this.restoreSimulation(saved);this.state.mineCurrent=saved;this.active=true;this.state.minePresent=true;
  }catch{/* The planner remains available offline. */}
 }
 isActive(){return this.state.screen==='preview'||(this.state.screen==='plan'&&this.state.form.mode==='make_it_mine')||(this.state.screen==='route'&&!this.state.settlement&&(this.classic||this.active&&['ready','walking','ended'].includes(this.walk?.mine_status)));}
 activateWalk(task){
  this.walk=task;if(!task.simulation_of){this.draft=task;this.state.mineCurrent=task;}this.state.settlement=null;this.message='';this.active=true;this.state.minePresent=true;
  localStorage.setItem('tracemate-active-walk','mine');localStorage.setItem('tracemate-mine-task',task.id);
 }
  useClassic(){this.walk=null;this.classicWalk=null;this.closeChatStream();this.state.mineCurrent=null;this.active=false;this.state.minePresent=false;if(this.state.data)this.state.data.mine_task=null;if(typeof localStorage!=='undefined')localStorage.setItem('tracemate-active-walk','classic');if(typeof sessionStorage!=='undefined')sessionStorage.removeItem('tracemate-simulation-task');}
  async restoreSimulation(base){
   if(typeof sessionStorage==='undefined')return base;
   try{
    const saved=JSON.parse(sessionStorage.getItem('tracemate-simulation-task')||'null');
    if(saved?.base!==base.id)return base;
    const sim=await this.request('/tasks/'+saved.id);
    if(sim.simulation_of===base.id&&['ready','walking'].includes(sim.mine_status))return sim;
    if(sim.simulation_of===base.id&&sim.mine_status==='ended')sessionStorage.removeItem('tracemate-simulation-task');
   }catch{/* A simulation must still belong to the active base walk. */}
   return base;
  }
 label(zh,en){return this.state.lang==='en'?en:zh;}
 busy(){return this.sending||['running','queued'].includes(this.task?.job?.status);}
 showError(e){this.message=e.message;this.refresh();}
 refresh(){if(this.visible)this.renderApp();}
 importStartReady(){
  const s=this.task,version=s?.versions.find(v=>v.id===s.active_version),first=version?.stops[0];
  const node=s?.nodes[first?.node_id];
  const target=node?.spatial[first?.direction==='reverse'&&node?.kind==='segment'?'exit':'entry'];
  const fix=s?.position;
  return !!(target&&fix?.accuracy<=50&&(s.simulation_of||!fix.at||Date.now()-Date.parse(fix.at)<=45000)&&
   meters([target.lng,target.lat],[fix.location.lng,fix.location.lat])<=100);
 }
 async loadWeather(){
  const id=this.task?.id;if(!id||this.weatherLoading===id||this.weatherData?.id===id&&Date.now()-this.weatherData.at<600000)return;
  this.weatherLoading=id;
  try{const data=await this.request(`/tasks/${id}/weather`);if(this.task?.id===id)this.weatherData={id,data,at:Date.now()};}
  catch{this.weatherData={id,data:null,at:Date.now()};}
  finally{if(this.weatherLoading===id)this.weatherLoading=null;}
  if(this.task?.id===id&&this.visible&&this.state.screen==='route'){
   const old=document.querySelector('.route-eyebrow .weather-context');
   if(old)old.outerHTML=this.walkWeather?.()||'';
  }
 }
 async toggleFavorite(id){
  if(this.savingFavorite)return;
  const entries=this.state.account?.favorites||[];
  const saved=!entries.some(f=>f.kind==='mine'&&f.target===id);
  this.savingFavorite=true;
  try{
   await this.request(`/tasks/${id}/favorite`,{saved});
   const current=this.state.account?.favorites||[];
   if(this.state.account){
    this.state.account.favorites=saved?[{kind:'mine',target:id},...current]:current.filter(f=>f.kind!=='mine'||f.target!==id);
    if(this.state.account.stats)this.state.account.stats.saved_routes=this.state.account.favorites.filter(f=>f.kind!=='poi').length;
   }
   this.renderApp();
  }catch(error){this.showError(error);}
  finally{this.savingFavorite=false;}
 }
 persist(){
   if(this.state.screen!=='route')return;
   if(typeof sessionStorage!=='undefined'){
    const task=this.task;
    if(task?.simulation_of)sessionStorage.setItem('tracemate-simulation-task',JSON.stringify({base:task.simulation_of,id:task.id}));
   }
   if(this.classic)return;
  this.state.minePresent=['ready','walking'].includes(this.walk?.mine_status);
  if(this.walk&&!this.walk.simulation_of)this.state.mineCurrent=this.state.minePresent?this.walk:null;if(this.draft?.id===this.walk?.id)this.draft=this.walk;
  if(this.state.minePresent)localStorage.setItem('tracemate-mine-task',this.walk.id);
 }
 updatePreviewTiming(){
  const note=this.previewTimeNote;
  if(!note?.isConnected)return;
  const story=this.task?.published_walk;
  const subject=this.state.nowWalks?.find(w=>w.id===story?.id)?.subject;
  const title=this.state.content?.walk_details?.[story?.id]?.subject?.[this.state.lang]
   ||this.label(subject?.name,subject?.name_en)||story?.title?.[this.state.lang];
  const warning=previewDepartureNotice(story,this.shanghaiClock?.()??new Date(),(zh,en)=>this.label(zh,en));
  const message=warning&&title?title+this.label('：',' — ')+warning:warning;
  if(note.textContent!==message)note.textContent=message;
 }
 async poll(){
 if(!this.task||this.sending||!this.visible)return;
 this.updatePreviewTiming();
 if(this.discoveryCard?.expanded===false)this.discoveryCard.record();this.syncDiscoveryPause();this.decorateMap();const id=this.task.id;try{const fresh=await this.request('/tasks/'+id);if(this.task?.id!==id)return;
 if(this.state.screen==='route'&&fresh.mine_status==='ended'&&fresh.settlement&&this.onSettled){
  if(this.state.settlement?.id===fresh.settlement.id)return;
  this.task=fresh;await this.onSettled(fresh.settlement,fresh);return;
 }
 const inactive=fresh.classic_trip_id?fresh.current_classic_trip!==fresh.classic_trip_id:
  Object.hasOwn(fresh,'current_mine_task')&&fresh.current_mine_task!==(fresh.simulation_of||id);
 if(this.state.screen==='route'&&inactive){
  const response=await fetch('/api/bootstrap');if(!response.ok)return;
  const data=await response.json();if(this.task?.id!==id)return;
  this.state.data=data;this.state.trip=data.trip;this.state.account=data.account;await this.restore();this.refresh();return;
 }
 if(this.state.screen==='preview'&&fresh.classic_trip_id&&inactive){this.previewError=true;this.message=this.label('账户中的路线已变化，请返回规划。','Your current route has changed. Return to planning.');this.refresh();return;}
 if(fresh.revision<=this.task.revision){
  // Smart Start may have changed the canonical route while the last GPS
  // command was still running. Retry the bridge even if the task itself has
  // not changed and no second GPS fix arrives. This is a local DB sync.
  if(this.state.screen==='route'&&this.state.trip?.status==='PLANNED'&&this.classic&&!this.classicWalk.simulation_of&&!this.classicSynchronized){
   if(this.classicWalk.classic_revision>this.state.trip.state_revision)await this.syncClassicTrip?.();
   else{
    const key=this.state.trip.trip_id+':'+this.state.trip.state_revision;
    if(this.classicUnavailable===key&&Date.now()>=this.classicRetryAfter)this.classicUnavailable=null;
    await this.attachClassic();
   }
  }
  return;
 }
 this.task=fresh;if(this.state.screen!=='route'&&this.walk?.id===id)this.walk=fresh;this.persist();
 if(fresh.classic_trip_id&&!fresh.simulation_of&&fresh.classic_revision!==this.state.trip?.state_revision){
  await this.syncClassicTrip?.();
  if(this.state.trip?.status==='COMPLETED'){this.refresh();return;}
 }
 if(fresh.job?.action==='import'&&fresh.job.status==='done')this.importSource=null;
 if(fresh.job?.action==='chat'&&['partial','done','interrupted'].includes(fresh.job.status)){
  this.failedChat=fresh.job.status!=='done'?this.pendingChat:null;this.pendingChat=null;this.message='';this.closeChatStream();
 }else if(fresh.job?.status==='partial')this.message=this.actionMessage(fresh.job.error);
 else if(fresh.job?.status==='done')this.message='';
 if(fresh.job?.action==='position'&&this.visible){this.positionFrame();return;}this.refresh();}catch{/* Keep saved route visible offline. */}}
 actionMessage(code){
  if(code==='shanghai_now_unavailable')return this.label('暂时无法确认这条路线的出发时间。','This themed walk has no currently verified departure.');
  if(code==='shanghai_now_arrival_outside_window')return this.label('现在出发，预计赶不上开放时间。建议换个时间出发。','Starting now would miss the anchor’s opening window. Try the suggested departure time.');
  if(['guidanceUnavailable','gpsLowQuality','locationOutside','startNeedsLocation'].includes(code))return this.t(code);
  if(code==='walking_unavailable')return this.label('这段步行路线暂不可用。可以稍后再试。','A walking route isn’t available right now. Try again later.');
  if(code==='detour_budget')return this.label('绕过去可能会超时，可以让小迹帮你调整。','This detour may exceed your remaining time. Ask the assistant to change the budget.');
   if(code==='known_closed_at_arrival')return this.label('预计到达时已打烊。','This place is expected to be closed on arrival.');
   if(code==='place_revalidation_required')return this.label('暂时无法重新核验这个地点和入口。','This place or its entrance could not be rechecked.');
   if(code==='location_needed')return this.label('请先确认定位准确。','A reliable current location is needed.');
   if(code==='stale_simulation_route')return this.label('路线已更新，请沿新路线继续模拟。','The route has changed. Resume on the new route.');
  if(code==='stale_proposal_revalidate'||code==='stale_task_revision')return this.label('路线有了变化，请让助手重新预览。','Your walk has changed. Ask for a fresh preview.');
  if(code==='discovery_passed')return this.label('这处已走过，可以在助手的发现记录中查看。','You’ve passed this spot. It’s in your discovery history.');
  if(code==='route_not_ready')return this.label('请先确认路线，并处理尚未确认的调整。','Confirm the route and resolve any pending changes first.');
  return this.label('这次没完成，请再试一次。','That didn’t go through. Please try again.');
 }
 async action(action,args={}){if(!this.task||this.busy())return;
  const slot=this.slot,source=this[slot];
  let result;
  this.sending=true;try{const task=await this.request(`/tasks/${source.id}/${action}`,{revision:source.revision,...args});
  if(this[slot]?.id!==source.id)return;
   if(this[slot].id!==task.id||task.revision>=this[slot].revision)this[slot]=task;
   result=this[slot];
   if(action==='end'&&task.mine_status==='ended'&&task.settlement&&this.onSettled){
    await this.onSettled(task.settlement,task);return task;
   }
   if(this.state.screen==='route'&&slot!=='draft')this.persist();
   if(action==='simulation'){this.stopGps();this.sim.reset();this.simKey=null;this.syncSimulatorPath();this.chatOpen=false;this.pendingChat=null;this.failedChat=null;this.closeChatStream();}
  if(action==='confirm'&&task.classic_trip_id&&!task.simulation_of)await this.syncClassicTrip?.();
  this.message=!['position','chat'].includes(action)&&['running','queued'].includes(task.job?.status)?this.label('正在处理…','Working…'):'';
  }finally{this.sending=false;}if(!['position','preferences'].includes(action))this.refresh();return result;}
 stopGps(){if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}this.headingTracker.stop();}
 suspend(){document.querySelector('.discovery-toast')?.remove();this.visible=false;this.greetUntil=0;this.walkPanel=null;this.chatViewportCleanup?.();this.syncDiscoveryPause();this.autoWatch=null;this.discoveryCard.bind(null,this.discoveryCard.id);this.sim.pause();if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}this.headingTracker.stop();this.map?.host.remove();this.timelineCleanup?.();this.timelineCleanup=null;this.previewTimeNote=null;}
  mount(root,header,modes){this.visible=true;this.screen=this.state.screen;let saved=this.map?.host;const scroll=root.querySelector('.itinerary-panel')?.scrollTop||0;const sameSurface=this.lastSurface===this.screen;this.lastSurface=this.screen;const focused=document.activeElement;const focus=focused?.id,selection=focused?.selectionStart;const drafts={};root.querySelectorAll('.workspace textarea,.workspace input:not([type=file]),.workspace select,.mine-page textarea,.mine-page input:not([type=file]),.mine-page select').forEach(el=>{if(el.id)drafts[el.id]={value:el.value,checked:el.checked};});
  const surfaceId=this.task?.id;
  const sameTask=this.chatTaskId===surfaceId;
  if(!sameTask){this.chatTaskId=surfaceId;this.chatTab='chat';this.expandedHistory=new Set();this.historyMessage=null;this.historyScroll=0;this.selected=null;}
  if(!sameTask||!sameSurface||this.screen==='preview'&&this.previewMapLang!==this.state.lang){this.map?.destroy();this.map?.host.remove();this.map=null;saved=null;this.previewFitKey=null;}
  this.previewMapLang=this.state.lang;
  const timelineScroll=sameTask&&sameSurface?root.querySelector('[data-preview-timeline]')?.scrollLeft||0:0;
  const oldAdjust=sameTask&&sameSurface?root.querySelector('#route-preview-adjust'):null;
  const historyPanel=root.querySelector('.mine-discovery-history');
  if(sameTask&&historyPanel&&historyPanel.offsetHeight)this.historyScroll=historyPanel.scrollTop;
 const open=[...root.querySelectorAll('.mine-page details[open],.walk-workspace details[open]')].map(x=>x.querySelector('summary')?.textContent);
 if(saved)saved.remove();
 const plan=this.screen==='plan';
 if(this.screen!=='route'){
  this.autoWatch=null;this.sim.pause();
  if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}
  this.headingTracker.stop();
 }
 document.documentElement.lang=this.state.lang==='en'?'en':'zh-CN';
 this.prepareDiscovery();
 const phase=this.screen==='route'?this.task?.mine_status:null;
 if(!sameTask||!sameSurface||phase!==this.walkPhase||!saved){
  this.walkPanel=null;this.walkPhase=phase;this.following=phase==='walking';
  this.lastFollow=null;this.routeHeading=null;this.followZoomSet=false;this.greetUntil=0;
  if(phase==='walking'&&this.task?.id){
   const key='tracemate-mate-walking-'+this.task.id;
   if(!sessionStorage.getItem(key)){
    sessionStorage.setItem(key,'seen');const welcomeDuration=8000;
    this.greetUntil=Date.now()+welcomeDuration;
    clearTimeout(this.welcomeTimer);
    this.welcomeTimer=setTimeout(()=>root.querySelector('.mate-welcome')?.remove(),welcomeDuration);
   }
  }
 }
 const view=mineView(this);
 root.innerHTML=header+(plan&&!this.importingGuide?`<div class="setup-page"><div class="setup-heading"><span class="eyebrow">${this.t('setupEyebrow')}</span><h1>${this.t('setupTitle')}</h1></div>${modes}${view}</div>`:view);
 root.querySelectorAll('.mine-page details,.walk-workspace details').forEach(x=>{if(open.includes(x.querySelector('summary')?.textContent))x.open=true;});
 this.previewTimeNote=root.querySelector('[data-preview-time-note]');
 this.updatePreviewTiming();this.revealChange();
 const adjustPanel=root.querySelector('#route-preview-adjust');if(adjustPanel)adjustPanel.open=oldAdjust?oldAdjust.open:smallScreen()||!!this.task?.assistant_proposal||!!this.task?.assistant_choices?.length;
 if(sameTask&&sameSurface)for(const [id,d]of Object.entries(drafts)){const el=document.getElementById(id);if(el&&!['mine-active','mine-willing'].includes(id)){el.value=d.value;if(el.type==='checkbox')el.checked=d.checked;}}
 const host=root.querySelector('#mine-map');if(host){if(saved){host.replaceWith(saved);this.updateMap();}else {this.map=new MapController(host,this.options());if(this.screen==='route')this.map.fit();else this.fitPreview(this.options());}}
 this.timelineCleanup?.();const rail=root.querySelector('[data-preview-timeline]');if(rail)rail.scrollLeft=timelineScroll;this.timelineCleanup=bindPreviewTimeline(root);
 if(adjustPanel){
  const media=matchMedia(mobileQuery);
  const openMobile=()=>{
   if(media.matches)adjustPanel.open=true;
   else root.querySelector('.is-full .preview-expand')?.click();
  };
  media.addEventListener('change',openMobile);
  const clearRail=this.timelineCleanup;
  this.timelineCleanup=()=>{clearRail?.();media.removeEventListener('change',openMobile);};
 }
 const panel=root.querySelector('.itinerary-panel');if(panel)panel.scrollTop=sameSurface?scroll:0;this.bindWalkMap();
 root.querySelectorAll('[data-mine]').forEach(el=>this.bindAction(el));
 this.bindDiscovery();bindChatWindow(root,this,()=>this.click('chat-toggle'));
  this.bindHistory(root);
  this.bindCompletion(root);
  if(this.screen==='route'&&this.task?.active_version)queueMicrotask(()=>this.loadWeather());
  if(this.screen==='route'&&this.task&&!this.task.simulation_of&&this.autoWatch!==this.task.id&&
    (this.task.mine_status==='walking'||!this.classic&&this.task.mine_status==='ready')){
  this.autoWatch=this.task.id;queueMicrotask(()=>{if(this.visible&&this.state.screen==='route')this.gps().catch(err=>this.showError(err));});
 }
 const files=root.querySelector('#mine-files');if(files){
  if(this.importSource?.files?.length&&typeof DataTransfer!=='undefined'){
   const transfer=new DataTransfer();this.importSource.files.forEach(file=>transfer.items.add(file));files.files=transfer.files;
  }
  const showFiles=()=>{root.querySelector('#mine-file-count').textContent=[...files.files].map(f=>f.name).join(', ')||this.label('未选择文件','No files selected');};
  showFiles();
  files.onchange=()=>{if(this.importSource)this.importSource.files=[...files.files];showFiles();};
 }
 if(this.screen==='route'&&this.walk?.mine_status==='ready'&&!this.classic&&!this.walk.simulation_of&&!this.walk.start_origin&&this.autoAccess!==this.walk.id){
  this.autoAccess=this.walk.id;
  queueMicrotask(()=>{if(this.state.screen==='route'&&this.visible)this.click('access').catch(err=>this.showError(err));});
 }
 const inputs=root.querySelectorAll('[name=mine-interest],#mine-active,#mine-willing');
 if(this.preparingPreview)for(const input of inputs)input.disabled=true;
 for(const el of inputs)el.onchange=()=>{
  const include=[...root.querySelectorAll('[name=mine-interest]:checked')].map(x=>x.value);
  this.prefEdit={id:this.task.id,include,enabled:root.querySelector('#mine-active').checked,
   willing:root.querySelector('#mine-willing')?.checked??!!this.task.preferences.willing_detour};
  this.saveInterests().catch(err=>this.showError(err));
 };
 if(this.prefEdit?.id===this.task?.id&&this.prefEdit)for(const el of inputs)el.checked=el.id==='mine-active'?this.prefEdit.enabled:el.id==='mine-willing'?this.prefEdit.willing:this.prefEdit.include.includes(el.value);
 root.querySelector('#mine-chat-form')?.addEventListener('submit',e=>{e.preventDefault();const input=document.getElementById('mine-chat-text');const text=input.value.trim();if(text&&!this.pendingChat){input.value='';this.sendChat(text);}});
  root.querySelector('#mine-click-mode')?.addEventListener('change',e=>{this.clickMode=e.target.checked;this.updateMap()});this.simControls(root);const history=root.querySelector('.mine-chat-history');if(history)history.scrollTop=history.scrollHeight;if(focus&&!root.querySelector('#mine-end-dialog[open]')){const el=document.getElementById(focus);el?.focus({preventScroll:true});if(selection!=null)try{el.setSelectionRange(selection,selection)}catch{}}
 }
 bindAction(el){
  const action=el.dataset.mine;
  el.disabled=((this.busy()||this.preparingPreview)&&!independentActions.has(action))||(action==='start-walking'&&!this.importStartReady())||
    (this.state.screen==='preview'&&this.previewError&&['start','confirm','improve','choose-preview-place'].includes(action))||
    (['branch','later','reject','history-explore'].includes(action)&&!!this.discoveryAction);
  el.onclick=()=>this.click(el.dataset.mine,el.dataset.id).catch(e=>this.showError(e));
 }
  bindHistory(root){
   const panel=root.querySelector('.mine-discovery-history');
   if(panel){
    panel.scrollTop=this.historyScroll||0;
    panel.onscroll=()=>{if(panel.isConnected&&panel.offsetHeight)this.historyScroll=panel.scrollTop;};
    panel.querySelectorAll('[data-discovery-record]').forEach(details=>{details.ontoggle=()=>{
     if(!details.isConnected)return;
     if(details.open)this.expandedHistory.add(details.dataset.discoveryRecord);else this.expandedHistory.delete(details.dataset.discoveryRecord);
    };});
   }
   const tabs=root.querySelector('.mine-chat-tabs');
   if(tabs)tabs.onkeydown=event=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();
    this.click('chat-tab',event.key==='Home'?'chat':event.key==='End'?'discoveries':this.chatTab==='chat'?'discoveries':'chat');
   };
  }
  completionKey(s){return s?.route_completion?.id? s.id+':'+s.route_completion.id:null;}
  shouldShowCompletion(s){
   const key=this.completionKey(s);
   return !!key&&!s.branch&&!this.state.modal&&!this.completionDismissals?.has(key)&&
    (typeof sessionStorage==='undefined'||sessionStorage.getItem('tracemate-end-dismissed:'+key)!=='1');
  }
  bindCompletion(root){
   const dialog=root.querySelector('#mine-end-dialog');
   if(!dialog)return;
   dialog.oncancel=event=>{event.preventDefault();this.dismissCompletion();};
   if(!dialog.open&&!this.state.modal)dialog.showModal();
  }
  dismissCompletion(){
   const key=this.completionKey(this.task);
   if(key){
    (this.completionDismissals||=new Set()).add(key);
    if(typeof sessionStorage!=='undefined')sessionStorage.setItem('tracemate-end-dismissed:'+key,'1');
   }
   const dialog=document.querySelector('#mine-end-dialog');
   dialog?.close();dialog?.remove();
   document.querySelector(this.chatOpen?'#mine-tab-chat':'.mine-chat-launcher')?.focus({preventScroll:true});
  }
  async previewHistory(id){
   if(this.discoveryAction||!this.task||this.task.branch)return;
   this.expandedHistory.add(id);this.historyMessage=null;this.chatTab='discoveries';
   this.historyPlace={task:this.task.id,id};this.discoveryAction={action:'history-explore',id};
   this.refresh();
   try{
    await this.submitPriority('preview',{node_id:id},true);
    if(this.task.branch_preview?.node_id===id){
     if(this.task.branch_preview.preview_only)this.historyMessage={id,text:this.label('已显示步行路径，完整探索支线暂不可用。','Walking path shown; a full detour is unavailable.')};
     this.focusPlace(id);
    }
   }catch(error){this.historyMessage={id,text:this.actionMessage(error.message)};}
   finally{this.discoveryAction=null;this.refresh();}
  }
  async endWalk(confirmed){
   if(this.endingWalk)return;
   if(this.classic&&!this.task.simulation_of&&!confirmed)return this.classicEnd?.(false);
   if(!confirmed&&!confirm(this.label('结束本次自由漫游？','End this walk?')))return;
   this.endingWalk=true;this.sim.pause();this.stopGps();
   try{await this.submitPriority('end',{},true);}
   finally{this.endingWalk=false;this.autoWatch=null;this.refresh();}
  }
  syncSimulatorPath(){
   const task=this.task;if(task?.clock?.mode!=='simulation')return;
   const branch=task.branch;
   if(task.route_completion&&!branch)this.sim.pause();
   const path=branch?branch.segments.flatMap(x=>x.polyline||[]):this.path();
   const key=JSON.stringify([task.id,task.active_version,branch?.kind,branch?.node_id,branch?.phase,path]);
   if(key===this.simKey)return;
   this.simKey=key;this.sim.setPath(path,true,branch?null:task.active_version);
   if(!branch)this.sim.at=Math.min(this.sim.total,task.projection?.gap<=60?task.projection.along:task.spine_progress_m||0);
  }
  async pickSimulationPoint(location){
   this.sim.pause();
   try{
    if(smallScreen()&&!this.clickMode)this.following=true;
    await this.submitPriority('position',{location,accuracy:this.sim.accuracy,mode:'simulation',elapsed:0},true);
    if(this.task.projection?.gap<=60)this.sim.at=Math.min(this.sim.total,this.task.projection.along);
    this.positionFrame();
   }catch(error){this.showError(error);}
  }
 saveInterests(){
  if(this.interestSavePromise)return this.interestSavePromise;
  this.savingInterests=true;
  this.interestSavePromise=(async()=>{try{while(this.prefEdit){
   const edit=this.prefEdit;
   if(this.task?.id!==edit.id){this.prefEdit=null;break;}
   if(this.busy()){await new Promise(r=>setTimeout(r,150));continue;}
   const result=await this.action('preferences',{text:'',include:edit.include,exclude:this.task.preferences.exclude||[],adjacent:this.task.preferences.adjacent!==false,willing_detour:!!edit.willing,enabled:edit.enabled});
   if(!result)throw Error(this.label('兴趣尚未保存，请重试。','Interests have not been saved. Please retry.'));
   while(this.task?.id===edit.id&&this.busy()){
    await new Promise(r=>setTimeout(r,160));
    const fresh=await this.request('/tasks/'+edit.id);
    if(this.task?.id===edit.id&&fresh.revision>=this.task.revision)this.task=fresh;
   }
   if(this.prefEdit===edit)this.prefEdit=null;
   if(this.task?.id===edit.id){
    this.message=this.task.job?.status==='partial'?this.task.job.error:'';
    this.refresh();
   }
  }}finally{this.savingInterests=false;}})().finally(()=>{this.interestSavePromise=null;});
  return this.interestSavePromise;
 }
  path(){const v=this.task?.versions.find(v=>v.id===this.task.active_version);const line=(v?.validation.legs||[]).flatMap(x=>x.polyline||[]);
   if(!line.length){const first=this.task?.nodes[v?.stops?.[0]?.node_id]?.spatial?.entry;if(first)return [[first.lng,first.lat]];}return line;}
 options(){const s=this.task;if(!s)return {};const planning=this.state.screen!=='route';const v=planning?previewVersion(s):s.versions.find(x=>x.id===s.active_version);const stops=(v?.stops||s.original).map(x=>{const n=s.nodes[x.node_id],p=n.spatial[x.direction==='reverse'&&n.kind==='segment'?'exit':'entry'];const line=n.spatial.route?.polyline,mid=n.kind==='segment'&&line?.length?samplePath(line,line.slice(1).reduce((d,pt,i)=>d+meters(line[i],pt),0)/2):null;return {poi_id:x.node_id,estimated_coordinates:mid?[mid[1],mid[0]]:p?[p.lat,p.lng]:null}});const catalogue=Object.values(s.nodes).map(n=>({id:n.node_id,name_zh:placeName(n,'zh'),name_en:placeName(n,'en',this.state.data?.pois||[]),coordinates:n.spatial.entry?[n.spatial.entry.lat,n.spatial.entry.lng]:null}));
  const classicPlan=!planning&&s.classic_trip_id&&!s.simulation_of&&s.mine_status==='ready'?this.classicMap?.():null;
  const preview=planning||this.pendingChat?null:s.proposals[this.previewProposal||s.assistant_proposal];
  const extraRows=[...(s.roles||[]).filter(r=>r.role==='optional_experience'),...(s.active_discovery&&!s.branch?(s.recommendations||[]).filter(r=>r.node_id!==this.hiddenDiscovery):[]),
   ...(this.pendingChat?[]:[...(s.assistant_places||[]),...(s.assistant_choices||[])]),
   ...(this.historyPlace?.task===s.id?[{node_id:this.historyPlace.id}]:[]),
   ...(preview?.stops||[]).filter(x=>!stops.some(stop=>stop.poi_id===x.node_id))];
  const extras=[...new Set(extraRows.map(r=>s.nodes[r.node_id]))].filter(n=>n?.status==='verified'&&n.spatial.entry)
   .map(n=>({service_poi_id:n.node_id,name:placeName(n,this.state.lang,this.state.data?.pois||[]),location:n.spatial.entry,primary_category:markerCategory(n)}));
  const previewLine=!planning&&!this.pendingChat&&s.branch_preview?{kind:'nearby_detour',availability:'AVAILABLE',origin:s.branch_preview.origin,
   destination:s.nodes[s.branch_preview.node_id]?.spatial.entry,segments:s.branch_preview.legs}:null;
  const legs=(v?.validation?.legs||[]).filter(x=>x.polyline?.length&&['verified','estimate'].includes(x.status)).map(x=>{
   const [lng,lat]=x.polyline[0],[endLng,endLat]=x.polyline.at(-1);
   return {...x,status:x.status==='verified'?'AVAILABLE':'FALLBACK_ESTIMATE',to_poi_id:x.to_node,
    origin:{lng,lat},destination:{lng:endLng,lat:endLat}};
  });
  const selectedDiscovery=this.discoveryPresentation?.items?.find(x=>x.node_id===this.discoveryCard?.memberId);
  const discoveryPreview=!s.branch&&!preview&&!previewLine&&!this.chatOpen&&this.discoveryCard?.expanded!==false&&!selectedDiscovery?.off_route?
   (selectedDiscovery?.detour?.legs||[]).filter(x=>x.polyline?.length):[];
  return {stops,catalogue,legs,mobileWalk:!planning&&smallScreen(),walkingMap:!planning&&s.mine_status==='walking'&&smallScreen(),discoveryPreview:planning?[]:discoveryPreview,routePreview:planning,
   nearby:extras,lang:this.state.lang,t:this.t,live:this.state.data?.capabilities.live_world,jsKey:this.state.data?.capabilities.map_js_key,
   userLocation:planning?null:classicPlan?.userLocation||(s.position?{...s.position.location,accuracy:s.position.accuracy}:null),
   heading:planning?null:classicPlan?.heading??this.heading,
   guidance:planning?null:(s.branch?.kind!=='start_access'?s.branch:null)||(preview?{kind:'route_proposal',availability:'AVAILABLE',segments:preview.validation.legs}:previewLine)||s.branch||classicPlan?.guidance,
    pickPoint:!planning&&this.clickMode&&s.clock?.mode==='simulation',onPoint:p=>this.pickSimulationPoint(p),
   onSelect:id=>this.focusPlace(id),onLocate:()=>planning?this.map?.fit():classicPlan?classicPlan.onLocate():this.task?.mine_status==='ready'?this.click('access').catch(err=>this.showError(err)):this.resumeFollow(),selected:this.selected};}
 bindWalkMap(){
  const host=this.map?.host;
  if(!host||this.screen!=='route')return;
  if(this.boundHost!==host){
   this.boundHost=host;
   host.addEventListener('click',e=>{if(e.target.closest('[data-map="fit"]'))this.pauseFollow();},true);
   let drag;
   host.addEventListener('pointerdown',e=>{drag=[e.clientX,e.clientY];},true);
   host.addEventListener('pointermove',e=>{
    if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])>6){this.pauseFollow();drag=null;}
   },true);
   for(const event of ['pointercancel','pointerup'])host.addEventListener(event,()=>{drag=null;},true);
  }
  this.map.walkingMap=smallScreen()&&this.task?.mine_status==='walking';
  this.map.onDrag=()=>this.pauseFollow();
  this.map.onReady=()=>{this.lastFollow=null;this.syncFollow();};
  this.syncFollow();
 }
 pauseFollow(){
  this.following=false;
  if(this.map?.host)this.map.host.classList.add('browsing-map');
  this.map?.host?.querySelector('[data-map=location]')?.setAttribute('aria-pressed','false');
 }
 resumeFollow(){
  this.following=true;this.lastFollow=null;this.syncFollow();
  if(!smallScreen()&&this.task.position?.location)this.map?.focus('__user__');
  if(this.task?.clock?.mode!=='simulation'&&this.watch===null)return this.gps();
 }
 syncFollow(){
  if(!this.visible||this.screen!=='route'||this.task?.mine_status!=='walking'||!this.map)return;
  const mobile=smallScreen(),fix=this.task.position;
  this.map.walkingMap=mobile;
  this.map.host.classList.toggle('browsing-map',mobile&&!this.following);
  const stale=fix&&this.task.clock?.mode!=='simulation'&&Date.now()-Date.parse(fix.at)>45000;
  const trusted=Number.isFinite(fix?.location?.lng)&&Number.isFinite(fix?.location?.lat)&&Number.isFinite(fix.accuracy)&&fix.accuracy<=50&&!stale;
  const host=this.map.host;
  host.querySelector('[data-map=location]')?.setAttribute('aria-pressed',String(!!(mobile&&trusted&&this.following)));
  let notice=host.querySelector('.fix-warning');
  if(fix&&!trusted){
   if(!notice){notice=document.createElement('span');notice.className='fix-warning';notice.role='status';host.append(notice);}
   notice.textContent=stale?this.label('定位已过期','Location out of date'):this.label('定位精度低','Low location accuracy');
   const value=document.querySelector('.on-foot .route-metrics span:first-child:not(:last-child) strong');
   if(value)value.textContent=this.label('暂不可用','Unavailable');
  }else notice?.remove();
  if(!trusted||!this.following||!mobile)return;
  const point=[fix.location.lng,fix.location.lat],branch=this.task.branch;
  const key=[...point,host.clientHeight,this.task.active_version,branch?.node_id,branch?.phase,this.task.projection?.along].join(',');
  if(key===this.lastFollow&&this.map.isCentered?.()!==false)return;
  const path=branch?(branch.segments||[]).flatMap(s=>s.polyline||[]):this.path();
  const angle=routeBearing(path,point,branch?null:this.task.projection);
  if(angle===null||this.routeHeading===null||Math.abs((angle-this.routeHeading+540)%360-180)>4)this.routeHeading=angle;
  if(this.map.followPoint(point,!this.followZoomSet,this.routeHeading)){this.lastFollow=key;this.followZoomSet=true;}
 }
 focusPlace(id){
  this.pauseFollow();
  if(this.walkPanel&&smallScreen()){this.walkPanel=null;this.refresh();}
  if(this.discoveryPresentation?.items?.some(x=>x.node_id===id))this.selectDiscoveryMember(id,{scroll:true,focus:false});
  this.selected=id;this.updateMap();this.map?.focus(id);
  if(this.state.screen!=='route'){
   const node=this.task?.nodes[id];
   const line=node?.kind==='segment'?node.spatial.route?.polyline:node?.kind==='area'&&node.spatial.boundary_status==='verified'?node.spatial.polygon:null;
   if(line?.length>1)this.map?.fitPoints?.(line);
   document.querySelectorAll('[data-preview-stop]').forEach(el=>{el.setAttribute('aria-pressed',String(el.dataset.previewStop===id));if(el.dataset.previewStop===id)el.scrollIntoView({block:'nearest',inline:'nearest'});});
  }
  document.querySelectorAll('.walk-workspace .itinerary-stop').forEach(row=>{
   const selected=row.dataset.stop===id;
   row.classList.toggle('selected',selected);
   row.querySelector('button').setAttribute('aria-pressed',String(selected));
  });
 }
 fitPreview(options){
  if(!options.routePreview)return;
  const key=JSON.stringify([this.task.id,previewVersion(this.task)?.id,options.stops,options.legs.map(x=>x.polyline)]);
  if(this.previewFitKey===key)return;
  this.previewFitKey=key;this.map?.fit();
 }
 updateMap(){if(this.map&&this.task){
  const options=this.options(),key=options.guidance?.kind==='start_access'?JSON.stringify(options.guidance.origin):null;
  this.map.update(options);this.fitPreview(options);this.decorateMap();
  if(key&&key!==this.accessFitKey)this.map.fit();
  this.accessFitKey=key;
 }}
 syncDiscoveryPause(){
  if(typeof document==='undefined'||!this.pauseRequests)return;
  const task=this.task,walking=this.state.screen==='route'&&task?.mine_status==='walking';
  const paused=!!(smallScreen()&&this.walkPanel&&this.walkPanel!=="discover")||!this.visible||document.hidden||!walking||!!(this.chatOpen||this.pendingChat||this.discoveryAction||this.discoveryCard?.interacting||task.branch);
  const send=(id,value)=>{
   if(!id)return;
   const previous=this.pauseRequests.get(id);
   if(previous?.paused===value)return;
   const payload={paused:value};
   const next={paused:value};
   this.pauseRequests.set(id,next);
   next.promise=(previous?.promise||Promise.resolve()).catch(()=>{}).then(()=>fetch('/api/mine/tasks/'+id+'/discovery-ui',{
    method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)
   })).then(response=>{if(!response.ok)throw Error('pause update failed');}).catch(()=>{
    if(this.pauseRequests.get(id)===next)this.pauseRequests.delete(id);
   });
  };
  if(this.pausedTask&&(!walking||this.pausedTask!==task.id))send(this.pausedTask,true);
  if(walking){this.pausedTask=task.id;send(task.id,!!paused);}else this.pausedTask=null;
 }
 prepareDiscovery(){
  const task=this.task;
  const canShow=this.state.screen==='route'&&task?.mine_status==='walking'&&task.active_discovery&&!task.branch;
  const previous=this.discoveryPresentation?.event?.id;
  if(!canShow){
   this.discoveryCard.bind(null,null);this.discoveryPresentation=null;
   this.syncDiscoveryPause();return;
  }
  const items=(task.recommendations||[]).filter(x=>x.node_id!==this.hiddenDiscovery);
  this.discoveryPresentation=task.discovery_bundle?
   this.discoveryCard.updateBundle(task.id,task.discovery_bundle,items,task.visible_bundle_ms||0,task.visible_member_ms||{}):
   this.discoveryCard.update(task.id,items[0],task.visible_card_ms||0);
  if(this.discoveryPresentation?.event?.id!==previous&&this.discoveryPresentation?.item)this.selected=this.discoveryPresentation.item.node_id;
  this.syncDiscoveryPause();
 }
 selectDiscoveryMember(id,{scroll=true,focus=true}={}){
  const items=this.discoveryPresentation?.items||[],index=items.findIndex(x=>x.node_id===id);
  if(index<0)return;
  this.discoveryCard.select(id);this.discoveryPresentation.item=items[index];
  const card=this.discoveryCard.card,rail=card?.querySelector('[data-discovery-rail]');
  if(rail&&scroll)rail.scrollTo({left:index*rail.clientWidth,behavior:'auto'});
  const counter=card?.querySelector('[data-discovery-index]');
  if(counter)counter.textContent=(index+1)+' / '+items.length;
  for(const [action,disabled] of [['discovery-prev',index===0],['discovery-next',index===items.length-1]]){
   const control=card?.querySelector('[data-mine="'+action+'"]');if(control)control.disabled=disabled;
  }
  this.selected=id;
  if(focus){this.pauseFollow();this.updateMap();this.map?.focus(id);}
 }
 stepDiscovery(delta){
  const items=this.discoveryPresentation?.items||[];
  const index=items.findIndex(x=>x.node_id===this.discoveryCard.memberId);
  const next=items[Math.max(0,Math.min(items.length-1,index+delta))];
  if(next)this.selectDiscoveryMember(next.node_id);
 }
 bindDiscovery(){
  const card=this.chatOpen?null:document.querySelector('[data-discovery-id]');
  const presentation=this.discoveryPresentation;
  this.discoveryCard.bind(card,presentation?.event?.id||presentation?.item?.node_id);
  this.syncDiscoveryPause();
  const rail=card?.querySelector('[data-discovery-rail]');
  if(!rail||!presentation?.items?.length)return;
  if(rail!==this.discoveryRail){
   this.discoveryRail=rail;
   let scrollTimer,drag=null,ignoreClick=false;
   rail.onscroll=()=>{
    if(rail!==this.discoveryRail||!rail.isConnected)return;
    this.discoveryCard.setScrolling(true);clearTimeout(scrollTimer);
    scrollTimer=setTimeout(()=>{
     if(rail!==this.discoveryRail||!rail.isConnected)return;
     const next=this.discoveryPresentation?.items?.[Math.round(rail.scrollLeft/Math.max(1,rail.clientWidth))];
     if(next&&next.node_id!==this.discoveryCard.memberId)this.selectDiscoveryMember(next.node_id,{scroll:false});
     this.discoveryCard.setScrolling(false);
    },120);
   };
   rail.addEventListener('keydown',e=>{
    if(e.target!==rail||!['ArrowLeft','ArrowRight'].includes(e.key))return;
    e.preventDefault();this.stepDiscovery(e.key==='ArrowLeft'?-1:1);
   });
   rail.addEventListener('pointerdown',e=>{
    if(e.pointerType!=='mouse'||e.button!==0||e.target.closest('button,a,input'))return;
    drag={id:e.pointerId,start:e.clientX,left:rail.scrollLeft,moved:false};
   });
   rail.addEventListener('pointermove',e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.start;
    if(!drag.moved&&Math.abs(dx)<6)return;
    if(!drag.moved){drag.moved=true;rail.setPointerCapture(e.pointerId);rail.classList.add('dragging');this.discoveryCard.setScrolling(true);}
    rail.scrollLeft=drag.left-dx;e.preventDefault();
   });
   const release=()=>{
    if(!drag)return;
    if(drag.moved){ignoreClick=true;rail.classList.remove('dragging');
     const next=this.discoveryPresentation?.items?.[Math.round(rail.scrollLeft/Math.max(1,rail.clientWidth))];
     if(next)this.selectDiscoveryMember(next.node_id);
     this.discoveryCard.setScrolling(false);setTimeout(()=>{ignoreClick=false;},0);
    }drag=null;
   };
   rail.addEventListener('pointerup',release);rail.addEventListener('pointercancel',release);rail.addEventListener('lostpointercapture',release);
   rail.addEventListener('click',e=>{if(ignoreClick){e.preventDefault();e.stopPropagation();}},true);
   this.selectDiscoveryMember(this.discoveryCard.memberId,{focus:false});
  }
  const index=presentation.items.findIndex(x=>x.node_id===this.discoveryCard.memberId);
  for(const [action,disabled] of [['discovery-prev',index===0],['discovery-next',index===presentation.items.length-1]]){
   const control=card.querySelector('[data-mine="'+action+'"]');if(control)control.disabled=disabled;
  }
 }

 decorateMap(){if(!this.map||!this.task||!this.visible)return;const mobile=smallScreen();if(this.map.host.dataset.mapReady==='true'&&this.lastMapMobile!==mobile){this.lastMapMobile=mobile;this.lastFollow=null;if(!mobile||this.task.mine_status!=='walking')this.map.fit();}this.syncFollow();const roles=new Map((this.task.roles||[]).map(r=>[r.node_id,r.role]));for(const d of this.task.recommendations||[])roles.set(d.node_id,'discovery');this.map.host.querySelectorAll('[data-marker]').forEach(x=>{x.classList.toggle('mine-optional-marker',roles.get(x.dataset.marker)==='optional_experience');x.classList.toggle('mine-discovery-marker',roles.get(x.dataset.marker)==='discovery');});
 const full=this.path(),path=[];let length=0;for(let i=0;i<full.length;i++){if(i)length+=meters(full[i-1],full[i]);if(length>(this.task.spine_progress_m||0)){const end=samplePath(full,this.task.spine_progress_m||0);if(end)path.push(end);break;}path.push(full[i]);}const sdk=this.map;if(sdk.layers&&sdk.AMap)sdk.layers.replace('mine-progress',JSON.stringify(path),()=>path.length>1?[new sdk.AMap.Polyline({path:path.map(p=>[...p]),strokeColor:'#A99CAE',strokeWeight:7,zIndex:47})]:[]);
 const fallback=this.map.fallback||this.map;if(fallback.lines&&fallback.pos){fallback.lines.querySelector('[data-mine-progress]')?.remove();if(path.length>1){const line=document.createElementNS('http://www.w3.org/2000/svg','polyline');line.dataset.mineProgress='true';line.setAttribute('points',path.map(p=>fallback.pos(p).join(',')).join(' '));line.setAttribute('fill','none');line.setAttribute('stroke','#A99CAE');line.setAttribute('stroke-width','6');fallback.lines.append(line);}}
 }
 async gps(){if(this.task?.clock?.mode==='simulation'){this.message=this.label('正在模拟漫游，请先退出模拟。','Return to your real walk to use GPS.');return this.refresh();}if(!navigator.geolocation)throw Error(this.t('gpsUnavailable'));this.headingTracker.enable();if(this.watch!==null)navigator.geolocation.clearWatch(this.watch);let last=0;this.watch=navigator.geolocation.watchPosition(p=>{if(this.busy()||this.priorityPending||this.locating||Date.now()-last<8000)return;last=Date.now();this.action('position',{location:{lat:p.coords.latitude,lng:p.coords.longitude,coordinate_system:'WGS84'},accuracy:p.coords.accuracy,mode:'gps',elapsed:0}).catch(()=>{});},error=>{if(error.code===1)this.stopGps();this.message=this.t(error.code===1?'walkGpsDenied':error.code===3?'walkGpsTimeout':'walkGpsUnavailable');this.refresh();},{enableHighAccuracy:true,timeout:15000,maximumAge:10000});}
 async sendChat(text,retry=false){
  this.closeChatStream();this.previewProposal=null;
  if(!retry)this.chatRequest=crypto.randomUUID();
  this.pendingChat=text;this.failedChat=null;this.refresh();
  try{
   const id=this.task.id;
    while(this.busy()||this.priorityPending){await new Promise(resolve=>setTimeout(resolve,120));if(this.task?.id!==id)throw Error(this.label('会话已切换','Walk changed'));}
    await this.submitPriority('chat',{text,language:this.state.lang,request_id:this.chatRequest});
   if(this.task?.id===id&&this.pendingChat)this.connectChatStream(id,this.chatRequest);
  }
  catch{this.failedChat=text;this.pendingChat=null;this.closeChatStream();this.refresh();}
 }
 connectChatStream(id,requestId){
  if(typeof EventSource==='undefined')return;
  const stream=new EventSource('/api/mine/tasks/'+id+'/chat-stream/'+requestId);
  this.chatStream=stream;
  const update=()=>{
   const target=document.querySelector('#mine-live-reply');
   if(!target||this.task?.id!==id)return;
   target.className=this.streamText?'assistant':'mine-chat-progress';
   target.textContent=this.streamText||this.streamProgress;
   const history=target.closest('.mine-chat-history');
   if(history)history.scrollTop=history.scrollHeight;
  };
  stream.addEventListener('delta',event=>{this.streamText+=JSON.parse(event.data);update();});
  stream.addEventListener('progress',event=>{
   this.streamProgress=JSON.parse(event.data)==='route'?this.label('正在对照步行路线…','Checking the walking route…'):
    this.label('正在查地图…','Checking the map…');update();
  });
  stream.addEventListener('done',()=>{stream.close();this.poll();});
  stream.onerror=()=>stream.close();
 }
 closeChatStream(){this.chatStream?.close();this.chatStream=null;this.streamText='';this.streamProgress='';}
 positionFrame(){
  if(!this.visible||this.state.screen!=='route')return;
  this.prepareDiscovery();this.updateMap();
  const template=document.createElement('template');template.innerHTML=mineView(this);
   for(const selector of ['.walk-tools','.mine-branch','.route-heading .route-eyebrow','.walk-heading-title','.route-metrics','.mine-workspace .start-location-note','.mine-findings']){
   const old=document.querySelector(selector),next=template.content.querySelector(selector);
   if(!old&&!next||old&&next&&old.innerHTML===next.innerHTML)continue;
   if(selector==='.mine-findings'&&this.discoveryCard.interacting){
    const before=old?.querySelector('[data-discovery-id]'),after=next?.querySelector('[data-discovery-id]');
    if(before?.dataset.discoveryId&&before.dataset.discoveryId===after?.dataset.discoveryId){
     const ids=element=>[...element.querySelectorAll('[data-discovery-member]')].map(x=>x.dataset.discoveryMember).join('|');
     if(ids(before)===ids(after)){
     for(const fresh of after.querySelectorAll('[data-discovery-member]')){
      const prior=before.querySelector('[data-discovery-member="'+CSS.escape(fresh.dataset.discoveryMember)+'"]');
      if(!prior)continue;
      prior.querySelector('.discovery-distance').textContent=fresh.querySelector('.discovery-distance').textContent;
      prior.querySelector('.discovery-facts').innerHTML=fresh.querySelector('.discovery-facts').innerHTML;
      const current=prior.querySelector('[data-mine="branch"]'),nextBranch=fresh.querySelector('[data-mine="branch"]');
      if(current&&!nextBranch)current.remove();
      else if(!current&&nextBranch){const button=nextBranch.cloneNode(true);prior.querySelector('.walk-section-actions').prepend(button);this.bindAction(button);}
     }
     continue;
     }
    }
   }
   if(!next){old.remove();continue;}
   if(!old){document.querySelector('.mine-findings')?.before(next);}
    else old.replaceWith(next);
   next.querySelectorAll('[data-mine]').forEach(el=>this.bindAction(el));
  }
  document.querySelectorAll('.walk-workspace [data-mine]').forEach(el=>this.bindAction(el));
  for(const row of template.content.querySelectorAll('.itinerary-stop')){
   const old=document.querySelector('.itinerary-stop[data-stop="'+CSS.escape(row.dataset.stop)+'"]');
   if(!old)continue;
   old.classList.toggle('past',row.classList.contains('past'));
   for(const selector of ['.stop-meta','.stop-number']){
    const target=old.querySelector(selector),fresh=row.querySelector(selector);
    if(target&&fresh&&target.innerHTML!==fresh.innerHTML)target.innerHTML=fresh.innerHTML;
   }
  }
  this.bindDiscovery();
   const history=document.querySelector('.mine-discovery-history'),freshHistory=template.content.querySelector('.mine-discovery-history');
   if(history&&freshHistory&&history.innerHTML!==freshHistory.innerHTML){
    this.historyScroll=history.scrollTop;history.replaceWith(freshHistory);
    freshHistory.querySelectorAll('[data-mine]').forEach(el=>this.bindAction(el));this.bindHistory(document);
   }
   const tab=document.querySelector('#mine-tab-discoveries'),freshTab=template.content.querySelector('#mine-tab-discoveries');
   if(tab&&freshTab&&tab.innerHTML!==freshTab.innerHTML)tab.innerHTML=freshTab.innerHTML;
   const dialog=document.querySelector('#mine-end-dialog'),freshDialog=template.content.querySelector('#mine-end-dialog');
   if(!dialog&&freshDialog){document.querySelector('.walk-workspace')?.append(freshDialog);freshDialog.querySelectorAll('[data-mine]').forEach(el=>this.bindAction(el));}
   if(dialog&&!freshDialog)dialog.remove();
   this.bindCompletion(document);
   this.syncSimulatorPath();
  const sim=document.querySelector('.mine-simulator');
  if(sim){sim.querySelector('progress').value=this.sim.at;sim.querySelector('p').textContent=Math.round(this.sim.elapsed)+' s · '+Math.round(this.sim.at)+' / '+Math.round(this.sim.total)+' m';}
 }
 async submitPriority(action,args,settle=false){
   if(!this.task)throw Error('task_busy');
  const tid=this.task.id,deadline=Date.now()+45000;
   while(this.priorityPending&&this.task?.id===tid&&Date.now()<deadline)await new Promise(resolve=>setTimeout(resolve,100));
   if(this.priorityPending||this.task?.id!==tid)throw Error('task_busy');
  this.priorityPending=true;
  try{
   while(this.task?.id===tid&&Date.now()<deadline){
    if(this.busy()){
     await new Promise(resolve=>setTimeout(resolve,180));await this.poll();continue;
    }
    try{
     await this.action(action,args);
     while(settle&&this.task?.id===tid&&this.busy()&&Date.now()<deadline){
      await new Promise(resolve=>setTimeout(resolve,180));await this.poll();
     }
      if(settle&&this.task?.id===tid){
       if(this.busy())throw Error('task_busy');
       if(this.task.job?.action===action&&this.task.job.status!=='done')throw Error(this.task.job.error||'task_failed');
      }
     return;
    }catch(error){
     if(!['task_busy','stale_task_revision'].includes(error.message))throw error;
     if(error.message==='stale_task_revision'&&this.classic&&!this.task.simulation_of){
      await this.syncClassicTrip?.();await this.attachClassic();
     }
     await this.poll();
    }
   }
    if(this.task?.id===tid)throw Error('task_busy');
  }finally{this.priorityPending=false;}
 }
 async sendDiscoveryAction(action,id){
   if(this.discoveryAction||!this.task)return;
  this.discoveryAction={action,id};
  if(action!=='branch')this.hiddenDiscovery=id;
  this.positionFrame();
  try{
    if(action==='branch'){
     await this.submitPriority('branch',{node_id:id},true);
     if(this.task.branch?.node_id===id){this.chatOpen=false;this.walkPanel=null;}
    }
   else await this.submitPriority('feedback',{node_id:id,feedback:action},true);
  }catch(error){this.message=this.actionMessage(error.message);}
  finally{this.discoveryAction=null;this.hiddenDiscovery=null;this.refresh();}
 }
 async importGuide(){
  if(this.sending||this.importingGuide)return;
  const files=[...document.getElementById('mine-files').files];
  if(files.length>9||files.reduce((n,f)=>n+f.size,0)>12000000)throw Error(this.label('截图最多9张，总计12MB','Choose up to 9 screenshots, 12 MB total.'));
  let share=document.getElementById('mine-share').value.trim(),text=document.getElementById('mine-text').value.trim();
  if(share&&!/https?:\/\//i.test(share.replaceAll('\\',''))){
   text=[share,text].filter(Boolean).join('\n');share='';
  }
  if(text.length>30000||share.length>3000)throw Error(this.label('链接最多 3000 字，攻略正文最多 3 万字。','Use up to 3,000 characters for the link and 30,000 for the guide.'));
  if(!share.trim()&&!text.trim()&&!files.length)throw Error(this.label('请提供攻略内容','Add a guide link, text or screenshots.'));
  const source={share,text,files,expanded:document.querySelector('.mine-import details')?.open};
  this.importSource=source;
  this.importingGuide=true;this.refresh();
  const origin=this.state.screen;
  const stillPlanning=()=>this.importSource===source&&this.state.screen===origin&&
   (origin==='preview'?this.previewKind==='mine':this.state.form.mode==='make_it_mine');
  const previous=this.draft;
  let created,opened=false;
  try{
   const images=await Promise.all(files.map(f=>new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error(this.label('无法读取截图，请重新选择。','Could not read the screenshot. Choose it again.')));r.readAsDataURL(f)})));
   if(!stillPlanning())return;
   created=await this.request('/tasks',{});
   if(!stillPlanning())return;
   this.draft=created;
   const task=await this.action('import',{share,text,images});
   if(!task)throw Error(this.label('攻略导入未能开始，请重试。','The guide import could not start. Try again.'));
   if(stillPlanning()){
    this.openImportedPreview(task);opened=origin!=='preview';
   }
   if(this.importSource===source&&task.job?.status==='done')this.importSource=null;
  }catch(error){
   if(created&&this.draft?.id===created.id)this.draft=previous;
   throw error;
  }finally{
   this.importingGuide=false;
   if(!opened)this.refresh();
  }
 }
 revealChange(){
  if(!this.scrollToChange||this.screen!=='preview')return;
  const target=document.querySelector('.preview-change-note,.preview-ai-reply,.preview-ai-place');
  if(target){
   this.scrollToChange=false;
   requestAnimationFrame(()=>target.scrollIntoView({block:'center'}));
  }
 }
 async click(action,id){
 if(action==='expand-map'){
  const map=document.querySelector('.preview-workspace .mine-map-shell');
  const full=map.classList.toggle('is-full');
  const control=map.querySelector('.preview-expand');
  control.setAttribute('aria-expanded',String(full));
  control.textContent=full?this.label('关闭地图','Close map')+' ×':this.label('全屏地图','Full map')+' ⛶';
  if(full)this.beforeMapScroll=window.scrollY;else window.scrollTo(0,this.beforeMapScroll);
  return;
 }
 if(action==='chat-toggle'||action==='hide-welcome'||action.startsWith('panel-')){
  this.greetUntil=0;document.querySelector('.mate-welcome')?.remove();
  if(action==='hide-welcome')return;
 }
 if(action==='recenter')return this.resumeFollow();
 if(action==='leave-map'){this.chatOpen=false;return this.navigate('home');}
 if(action==='collapse-card'){
  this.discoveryCard.expanded=false;this.discoveryCard.sync();this.discoveryCard.record();return this.positionFrame();
 }
 if(action.startsWith('panel-')){
  this.walkPanel=action==='panel-close'?null:action.slice(6);
  if(this.walkPanel==='discover'&&!this.discoveryCard.expanded)this.discoveryCard.reopen();
  this.refresh();document.querySelector('#route-itinerary').scrollTop=0;return;
 }
 if(action==='retry-preview'){
  this.classicUnavailable=null;this.previewError=false;
  if(this.previewKind==='mine'){await this.restorePreview();this.refresh();}else await this.attachClassic();
  return;
 }
 if(action==='back-planning'||action==='new'){
  const mode=action==='new'||this.previewKind==='mine'?'make_it_mine':previewMode(this.task||{classic_trip_id:this.previewKind==='classic'?this.previewId:null,planning_mode:this.state.trip?.current_intent?.route_mode});
  this.sim.pause();this.previewKind=null;this.previewId=null;this.prefEdit=null;this.message='';
  if(typeof sessionStorage!=='undefined')sessionStorage.removeItem('tracemate-route-preview');
  if(mode==='make_it_mine'){this.draft=null;this.importSource=null;}
  if(this.backToPlanning)this.backToPlanning(mode);else{this.state.form.mode=mode;this.navigate('plan');}
  return;
 }
 if(action==='expand-discovery')return this.discoveryCard.reopen();
 if(action==='discovery-prev'||action==='discovery-next')return this.stepDiscovery(action==='discovery-prev'?-1:1);
 if(action==='discovery-history'){
   this.chatOpen=true;this.chatTab='discoveries';this.refresh();
   document.querySelector('#mine-tab-discoveries')?.focus();return;
 }
  if(action==='chat-tab'){this.chatTab=id==='discoveries'?'discoveries':'chat';this.refresh();document.querySelector('#mine-tab-'+this.chatTab)?.focus();return;}
 if(action==='history-place'){
  this.historyPlace={task:this.task.id,id};this.chatOpen=false;this.refresh();return this.focusPlace(id);
 }
  if(action==='history-explore')return this.previewHistory(id);
  if(action==='dismiss-completion')return this.dismissCompletion();
  if(action==='end-from-completion')return this.endWalk(true);
 if(action==='start-search-toggle'){this.startSearchOpen=!this.startSearchOpen;return this.refresh();}
 if(action==='retry-chat')return this.sendChat(this.failedChat,true);
 if(action==='choose-place'){
  const choice=this.task.assistant_choices?.find(x=>x.node_id===id);
  if(choice)return this.sendChat(this.label('就选'+choice.name, 'Choose '+(choice.english_name||choice.name)));
 }
 if(action==='choose-preview-place'){
  const choice=this.task.assistant_choices?.find(x=>x.node_id===id),place=choice||this.task.assistant_places?.find(x=>x.node_id===id);
  if(!place)return;
  if(this.prefEdit)await this.saveInterests();
  return this.action('preview_adjust',{text:choice?this.label('就选'+choice.name,'Choose '+(choice.english_name||choice.name)):
   this.label('把'+place.name+'加入路线','Add '+(place.english_name||place.name)+' to the route'),language:this.state.lang});
 }
 if(action==='route-preview'){
  this.previewProposal=id;this.refresh();this.map?.fit();return;
 }
 if(action==='preview')return this.action('preview',{node_id:id});
 if(action==='access'){
  if(this.locating)return;
  this.locating=true;this.message=this.label('正在获取真实位置…','Getting your current location…');this.refresh();
  try{
   const fix=await new Promise((resolve,reject)=>acquirePlanningLocation(navigator.geolocation,{onResult:resolve,onError:key=>reject(Error(this.t(({gpsDenied:'walkGpsDenied',gpsTimeout:'walkGpsTimeout',gpsUnavailable:'walkGpsUnavailable'})[key]||key)))}));
   if(this.state.screen!=='route'||this.task?.mine_status!=='ready')return;
   this.headingTracker.enable();
   await this.action('access_fix',{location:{lat:fix.coords.latitude,lng:fix.coords.longitude,coordinate_system:'WGS84'},accuracy:fix.coords.accuracy,mode:'gps'});
  }finally{this.locating=false;}
  return;
 }
if(action==='focus')return this.focusPlace(id);if(action==='fit'){this.pauseFollow();return this.map?.fit();}if(action==='chat-toggle'){this.chatOpen=!this.chatOpen;this.refresh();document.querySelector(this.chatOpen?'.mine-chat-grip':'.mine-chat-launcher')?.focus({preventScroll:true});return;}if(action==='gps')return this.task?.mine_status==='ready'?this.click('access'):this.gps();
 if(['debug','ocr-view','discovery-debug'].includes(action)){
  const taskId=this.task.id,data=await this.request('/tasks/'+taskId+'?debug=1');
  if(this.task?.id!==taskId)return;
  const output=JSON.stringify(action==='ocr-view'?Object.values(data.evidence).filter(x=>x.source==='ocr'):action==='discovery-debug'?discoveryResearchReport(data):data,null,2);
  this.debugOutput={taskId,text:output};
  const target=document.getElementById('mine-debug-output');if(target){target.textContent=output;target.closest('details').open=true;}return;
 }
  if(action==='real'){this.clickMode=false;this.sim.pause();this.stopGps();this.autoWatch=null;this.closeChatStream();this.pendingChat=null;this.chatOpen=false;this.task=await this.request('/tasks/'+this.task.simulation_of);if(typeof sessionStorage!=='undefined')sessionStorage.removeItem('tracemate-simulation-task');this.message='';this.persist();return this.refresh();}
 if(action==='import')return this.importGuide();
 if(action==='match')return this.action('select_point',{node_id:id,poi_id:document.getElementById('mine-match-'+id).value,entry_confirmed:document.getElementById('mine-entry-'+id).checked});
 if(action==='confirm'){if(this.state.screen!=='route'&&this.prefEdit)await this.saveInterests();this.previewProposal=null;return this.action('confirm',{proposal_id:id}).catch(e=>{this.message=this.actionMessage(e.message);this.refresh();});}
 if(action==='ocr')return this.action('review_ocr',{text:''});
 if(action==='improve'){
  const text=document.getElementById('mine-adjust').value.trim();if(!text)throw Error(this.label('请先输入调整需求。','Describe the change you want first.'));
  if(this.prefEdit)await this.saveInterests();
  const result=await this.action('preview_adjust',{text,language:this.state.lang});
  if(result){this.scrollToChange=true;const input=document.getElementById('mine-adjust');if(input)input.value='';
   this.revealChange();
  }return;
 }
 if(action==='discard-preview'){if(this.prefEdit)await this.saveInterests();return this.action('discard_preview');}
 if(action==='back-walk-details'){
  const s=this.task;
  if(s?.published_walk)this.navigate('walk/now/'+encodeURIComponent(s.published_walk.id));
  else if(s?.curated_walk_id)this.navigate('walk/curated/'+encodeURIComponent(s.curated_walk_id));
  return;
 }
 if(action==='back-preview'){
  if(this.task?.mine_status!=='ready'||this.task.simulation_of)return;
  return this.classic?this.openClassicPreview(this.state.trip):this.openImportedPreview(this.task);
 }
 if(action==='start'){
  if(this.preparingPreview)return;
  this.preparingPreview=true;this.refresh();
  try{
   if(this.prefEdit)await this.saveInterests();
   if(this.busy()||!this.task)return;
   const source=this.task;
   if(source.classic_trip_id){
    const task=await this.action('prepare_walk');if(!task)return;
    this.state.settlement=null;this.navigate('route');return;
   }
   if(this.state.trip||this.state.data.mine_task&&this.state.data.mine_task!==source.id){
    if(!confirm(this.label('切换到这条漫游路线？','Switch your current walk to this route?')))return;
   }
   const prepared=await this.action('prepare_walk');if(!prepared)return;
   await this.request('/tasks/'+prepared.id+'/activate',{classic:this.state.trip?.trip_id||null,mine:this.state.data.mine_task||null});
   this.state.trip=null;this.state.data.mine_task=prepared.id;this.activateWalk(prepared);this.navigate('route');return;
  }finally{this.preparingPreview=false;this.refresh();}
 }
 if(action==='start_search')return this.action('start_search',{query:document.querySelector('#mine-origin').value.trim()});
 if(action==='start_place')return this.action('start_place',{poi_id:id});
 if(action==='simulate-arrival'&&this.task?.mine_status==='ready'&&!this.task.simulation_of){
  this.sim.pause();
  return this.submitPriority('simulation',{operation:'smart_start'});
 }
 if(action==='start-walking'&&this.importStartReady())return this.action('start');
 if(['branch','later','reject'].includes(action))return this.sendDiscoveryAction(action,id);
 if(action.startsWith('compare-'))return this.action('compare',{manual:true,mode:'hybrid',suite:'serendipity',cache_mode:action.endsWith('cold')?'cold':'warm'});
 if(action==='toggle-discovery'){
  if(this.switchingDiscovery)return;
  const {id,visit_state:state,active_discovery}=this.task;
  this.switchingDiscovery=true;
  try{
   await this.submitPriority('state',{state,enabled:!active_discovery},true);
   if(!this.visible||this.task?.id!==id||this.task.active_discovery===active_discovery)return;
   document.querySelector('.discovery-toast')?.remove();
   const toast=document.createElement('div');
   toast.className='discovery-toast';
   toast.role='status';
   toast.textContent=this.task.active_discovery?this.label('您已开启沿途发现','Discovery is on'):this.label('您已关闭沿途发现','Discovery is off');
   const hint=document.createElement('small');
   hint.textContent=this.label('在小迹中查看发现记录','View discovery history in Mate');
   toast.append(hint);
   document.body.append(toast);
   setTimeout(()=>toast.remove(),2800);
  }finally{this.switchingDiscovery=false;}
 }
 if(action==='discover')return this.action('discover',{manual:true,mode:'hybrid'});if(action==='simulation'){this.sim.pause();await this.submitPriority('simulation',{operation:'fork'});return;}
  if(action==='end')return this.endWalk(false);

 return this.action(action);
 }
 simControls(root){const host=root.querySelector('#mine-simulator');if(!host||this.task?.clock?.mode!=='simulation'||this.task.mine_status!=='walking')return;host.innerHTML=`<div class="mine-simulator"><p>${this.label('虚拟时间','Simulated time')} ${Math.round(this.sim.elapsed)}${this.label(' 秒 · ',' s · ')}${Math.round(this.sim.at)} / ${Math.round(this.sim.total||0)} m</p><progress aria-label="${this.label('模拟路线进度','Walk progress')}" max="${this.sim.total||1}" value="${this.sim.at}"></progress><button id="mine-play" class="button secondary">${this.sim.running?this.label('暂停','Pause'):this.label('播放／继续','Play / resume')}</button><button id="mine-reset" class="button secondary">${this.label('重置为新模拟会话','Reset simulation')}</button><label>${this.label('倍速','Playback speed')}<select id="mine-speed">${[1,5,10,20].map(x=>`<option ${x===this.sim.speed?'selected':''}>${x}</option>`).join('')}</select></label><label>${this.label('步速 km/h','Walking speed (km/h)')}<input id="mine-kmh" type="number" min=".5" max="8" step=".5" value="${this.sim.kmh}"></label><label>${this.label('漂移／偏离 米','GPS drift (m)')}<input id="mine-drift" type="number" min="0" max="300" value="${this.sim.drift}"></label><label>${this.label('GPS精度 米','GPS accuracy (m)')}<input id="mine-accuracy" type="number" min="1" max="200" value="${this.sim.accuracy}"></label><label><input id="mine-hold" type="checkbox" ${this.sim.hold?'checked':''}>${this.label('停留（虚拟时间继续）','Hold position')}</label></div>`;
  this.syncSimulatorPath();
 root.querySelector('#mine-play').onclick=()=>{if(this.sim.running)this.sim.pause();else{if(smallScreen())this.resumeFollow();this.sim.play();}this.refresh();};root.querySelector('#mine-reset').onclick=()=>this.click('simulation').catch(e=>this.showError(e));root.querySelector('#mine-speed').onchange=e=>this.sim.speed=Number(e.target.value);for(const key of ['kmh','drift','accuracy'])root.querySelector('#mine-'+key).onchange=e=>{const limits={kmh:[.5,8],drift:[0,300],accuracy:[1,200]}[key];this.sim[key]=Math.max(limits[0],Math.min(limits[1],Number(e.target.value)||limits[0]));};root.querySelector('#mine-hold').onchange=e=>this.sim.hold=e.target.checked;
 }
}
