import {bindChatWindow} from './walk-layout.js';
import {DiscoveryCard} from './discovery-card.js';
import {acquirePlanningLocation} from './planning-location.js';
import {mineView,mineInterests,placeName} from './mine-view.js';
import {MapController} from './map-controller.js';
import {bindMobileSheet} from './mobile-sheet.js';
import {HeadingTracker} from './location-heading.js';
import {WalkSimulator,samplePath,meters} from './walk-simulator.js';
import {discoveryResearchReport} from './discovery-research.js';
const independentActions=new Set(['focus','fit','chat-toggle','sheet-map','sheet-plan','sheet-list','expand-discovery','discovery-prev','discovery-next','discovery-history','history-place','branch','reject','later','simulation']);
function markerCategory(n){
 const code=String(n.attributes.typecode?.value||'');
 if(/^0611/.test(code)&&!code.includes('|'))return 'FASHION';
 if(/^0612/.test(code)&&!n.attributes.category?.value)return 'BOUTIQUE';
 if(/^05(03|04)/.test(code)&&!code.includes('|'))return 'SNACK';
 const category=n.attributes.category?.value;
 if(category)return category.toUpperCase();
 if(/^06/.test(code))return 'MALL';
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
  this.draft=null;this.walk=null;this.message='';this.screen='plan';this.sheet={lang:'zh',sheetStop:52};
  this.watch=null;this.heading=null;this.headingTracker=new HeadingTracker(h=>{this.heading=h;this.updateMap();});
  this.sim=new WalkSimulator(p=>this.action('position',p).catch(e=>this.showError(e)),()=>!this.busy()&&!this.pendingChat&&!this.priorityPending&&this.visible);
  this.active=localStorage.getItem('tracemate-active-walk')==='mine';setInterval(()=>this.poll(),1200);
 }
 async request(path,body){const r=await fetch('/api/mine'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||data.detail||'暂时无法完成，请稍后重试');return data;}
 get classic(){return this.classicWalk?.classic_trip_id&&this.classicWalk.classic_trip_id===this.state.trip?.trip_id&&['ACTIVE','PLANNED'].includes(this.state.trip.status);}
 get slot(){return this.state.screen!=='route'?'draft':this.classic?'classicWalk':'walk';}
 get task(){return this[this.slot];}
 set task(value){this[this.slot]=value;}
 async attachClassic(){
  const trip=this.state.trip;
  if(this.state.screen!=='route'||!['ACTIVE','PLANNED'].includes(trip?.status))return;
  const key=trip.trip_id+':'+trip.state_revision;
  if(this.classicFlight===key||this.classicUnavailable===key||this.classic&&this.classicWalk.simulation_of||this.classic&&this.classicWalk.classic_revision===trip.state_revision)return;
  this.classicFlight=key;
  try{
   const data=await this.request('/classic',{trip_id:trip.trip_id});
   if(this.state.trip?.trip_id!==trip.trip_id||this.state.trip.state_revision!==trip.state_revision)return;
   if(!this.classic){this.chatOpen=false;this.pendingChat=null;this.failedChat=null;this.message='';}
   const changed=this.classicWalk?.revision!==data.revision||this.classicWalk?.id!==data.id;
   this.classicWalk=data;
   if(changed)this.renderApp();
  }catch{
   this.classicUnavailable=key;
   if(this.classicFlight===key)this.classicFlight=null;
   if(this.state.screen==='route'&&this.state.trip?.trip_id===trip.trip_id)this.renderApp();
  }
  finally{if(this.classicFlight===key)this.classicFlight=null;}
 }
 classicPosition(pos){
  if(!this.classic||this.classicWalk.simulation_of||this.task!==this.classicWalk||this.busy()||this.priorityPending||
     !pos||pos.timestamp===this.classicFixAt||Date.now()-pos.timestamp>30000)return;
  this.classicFixAt=pos.timestamp;
  this.action('position',{location:{lat:pos.lat,lng:pos.lng,coordinate_system:pos.coordinate_system},
     accuracy:pos.accuracy,mode:'gps',elapsed:0}).catch(()=>{});
 }
 async restore(){
  try{
   this.draft=null;this.prefEdit=null;this.walk=null;this.classicWalk=null;this.closeChatStream();this.pendingChat=null;this.chatOpen=false;this.state.mineHistory=[];
   const id=this.state.data?.mine_task;
   if(!id){this.useClassic();return;}
   const saved=await this.request('/tasks/'+id);
   this.walk=saved;this.state.mineCurrent=saved;this.active=true;this.state.minePresent=true;
  }catch{/* The planner remains available offline. */}
 }
 isActive(){return (this.state.screen==='plan'&&this.state.form.mode==='make_it_mine')||(this.state.screen==='route'&&(this.classic||this.active&&['ready','walking','ended'].includes(this.walk?.mine_status)));}
 activateWalk(task){
  this.walk=task;if(!task.simulation_of){this.draft=task;this.state.mineCurrent=task;}this.message='';this.active=true;this.state.minePresent=true;
  localStorage.setItem('tracemate-active-walk','mine');localStorage.setItem('tracemate-mine-task',task.id);
 }
 useClassic(){this.walk=null;this.classicWalk=null;this.closeChatStream();this.state.mineCurrent=null;this.active=false;this.state.minePresent=false;if(this.state.data)this.state.data.mine_task=null;if(typeof localStorage!=='undefined')localStorage.setItem('tracemate-active-walk','classic');}
 label(zh,en){return this.state.lang==='en'?en:zh;}
 busy(){return this.sending||['running','queued'].includes(this.task?.job?.status);}
 showError(e){this.message=e.message;this.refresh();}
 refresh(){if(this.visible)this.renderApp();}
 importStartReady(){
  const s=this.task,version=s?.versions.find(v=>v.id===s.active_version),first=version?.stops[0];
  const node=s?.nodes[first?.node_id];
  const target=node?.spatial[first?.direction==='reverse'&&node?.kind==='segment'?'exit':'entry'];
  const fix=s?.position;
  return !!(target&&fix?.accuracy<=50&&(!fix.at||Date.now()-Date.parse(fix.at)<=45000)&&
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
  if(this.state.screen!=='route'||this.classic)return;
  this.state.minePresent=!!this.walk;
  if(this.walk&&!this.walk.simulation_of)this.state.mineCurrent=this.walk;if(this.draft?.id===this.walk?.id)this.draft=this.walk;
  if(this.state.minePresent)localStorage.setItem('tracemate-mine-task',this.walk.id);
 }
 async poll(){if(!this.task||this.sending||!this.visible)return;if(this.discoveryCard?.expanded===false)this.discoveryCard.record();this.syncDiscoveryPause();this.decorateMap();const id=this.task.id;try{const fresh=await this.request('/tasks/'+id);if(this.task?.id!==id)return;
 const inactive=fresh.classic_trip_id?fresh.current_classic_trip!==fresh.classic_trip_id:
  Object.hasOwn(fresh,'current_mine_task')&&fresh.current_mine_task!==(fresh.simulation_of||id);
 if(this.state.screen==='route'&&inactive){
  const response=await fetch('/api/bootstrap');if(!response.ok)return;
  const data=await response.json();if(this.task?.id!==id)return;
  this.state.data=data;this.state.trip=data.trip;this.state.account=data.account;await this.restore();this.refresh();return;
 }
 if(fresh.revision<=this.task.revision)return;this.task=fresh;if(this.state.screen==='plan'&&this.walk?.id===id)this.walk=fresh;this.persist();
 if(fresh.classic_trip_id&&!fresh.simulation_of&&fresh.classic_revision!==this.state.trip?.state_revision){
  await this.syncClassicTrip?.();
  if(this.state.trip?.status==='COMPLETED'){this.refresh();return;}
 }
 if(fresh.job?.action==='chat'&&['partial','done','interrupted'].includes(fresh.job.status)){
  this.failedChat=fresh.job.status!=='done'?this.pendingChat:null;this.pendingChat=null;this.message='';this.closeChatStream();
 }else if(fresh.job?.status==='partial')this.message=this.actionMessage(fresh.job.error);
 else if(fresh.job?.status==='done')this.message='';
 if(fresh.job?.action==='position'&&this.visible){this.positionFrame();return;}this.refresh();}catch{/* Keep saved route visible offline. */}}
 actionMessage(code){
  if(['guidanceUnavailable','gpsLowQuality','locationOutside','startNeedsLocation'].includes(code))return this.t(code);
  if(code==='walking_unavailable')return this.label('这段步行路线暂不可用。可以稍后再试。','A walking route isn’t available right now. Try again later.');
  if(code==='detour_budget')return this.label('支线可能超出剩余时间。可以请助手调整时间。','This detour may exceed your remaining time. Ask the assistant to change the budget.');
  if(code==='stale_proposal_revalidate'||code==='stale_task_revision')return this.label('路线有了变化，请让助手重新预览。','Your walk has changed. Ask for a fresh preview.');
  if(code==='discovery_passed')return this.label('这处已走过，可以在助手的发现记录中查看。','You’ve passed this spot. It’s in your discovery history.');
  return this.label('这次没完成，请再试一次。','That didn’t go through. Please try again.');
 }
 async action(action,args={}){if(!this.task||this.busy())return;
  const slot=this.slot,source=this[slot];
  this.sending=true;try{const task=await this.request(`/tasks/${source.id}/${action}`,{revision:source.revision,...args});
  if(this[slot]?.id!==source.id)return;
  this[slot]=task;if(slot==='walk')this.persist();
  if(action==='simulation'){this.stopGps();this.sim.reset();this.sim.setPath(this.path());this.chatOpen=false;this.pendingChat=null;this.failedChat=null;this.closeChatStream();}
  if(action==='confirm'&&task.classic_trip_id&&!task.simulation_of)await this.syncClassicTrip?.();
  this.message=!['position','chat'].includes(action)&&['running','queued'].includes(task.job?.status)?this.label('正在处理…','Working…'):'';
  }finally{this.sending=false;}if(!['position','preferences'].includes(action))this.refresh();}
 stopGps(){if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}this.headingTracker.stop();}
 suspend(){this.visible=false;this.syncDiscoveryPause();this.autoWatch=null;this.discoveryCard.bind(null,this.discoveryCard.id);this.sim.pause();if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}this.headingTracker.stop();this.map?.host.remove();}
 mount(root,header,modes){this.visible=true;this.screen=this.state.screen;const saved=this.map?.host;const scroll=root.querySelector('.itinerary-panel')?.scrollTop||0;const sameSurface=this.lastSurface===this.screen;this.lastSurface=this.screen;const focused=document.activeElement;const focus=focused?.id,selection=focused?.selectionStart;const drafts={};root.querySelectorAll('.workspace textarea,.workspace input:not([type=file]),.workspace select,.mine-page textarea,.mine-page input:not([type=file]),.mine-page select').forEach(el=>{if(el.id)drafts[el.id]={value:el.value,checked:el.checked};});
 const open=[...root.querySelectorAll('.mine-page details[open],.walk-workspace details[open]')].map(x=>x.querySelector('summary')?.textContent);
 if(saved)saved.remove();
 const plan=this.screen==='plan';
 if(plan){
  this.autoWatch=null;this.sim.pause();
  if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}
  this.headingTracker.stop();
 }
 document.documentElement.lang=this.state.lang==='en'?'en':'zh-CN';
 this.prepareDiscovery();
 root.innerHTML=header+(plan?`<div class="setup-page"><div class="setup-heading"><span class="eyebrow">${this.t('setupEyebrow')}</span><h1>${this.t('setupTitle')}</h1></div>${modes}${mineView(this)}</div>`:mineView(this));
 root.querySelectorAll('.mine-page details,.walk-workspace details').forEach(x=>{if(open.includes(x.querySelector('summary')?.textContent))x.open=true;});
 for(const [id,d]of Object.entries(drafts)){const el=document.getElementById(id);if(el&&id!=='mine-active'){el.value=d.value;if(el.type==='checkbox')el.checked=d.checked;}}
 const host=root.querySelector('#mine-map');if(host){if(saved){host.replaceWith(saved);this.updateMap();}else this.map=new MapController(host,this.options());}
 const panel=root.querySelector('.itinerary-panel');if(panel)panel.scrollTop=sameSurface?scroll:0;this.sheet.lang=this.state.lang;bindMobileSheet({state:this.sheet,onResize:()=>this.map?.map?.resize?.()});
 root.querySelectorAll('[data-mine]').forEach(el=>this.bindAction(el));
 this.bindDiscovery();bindChatWindow(root,this,()=>this.click('chat-toggle'));
  if(this.screen==='route'&&this.task?.active_version)queueMicrotask(()=>this.loadWeather());
  if(this.screen==='route'&&this.task&&!this.task.simulation_of&&this.autoWatch!==this.task.id&&
    (this.task.mine_status==='walking'||!this.classic&&this.task.mine_status==='ready')){
  this.autoWatch=this.task.id;queueMicrotask(()=>{if(this.visible&&this.state.screen==='route')this.gps().catch(err=>this.showError(err));});
 }
 const files=root.querySelector('#mine-files');if(files)files.onchange=()=>{
  root.querySelector('#mine-file-count').textContent=[...files.files].map(f=>f.name).join(', ')||this.label('未选择文件','No files selected');
 };
 if(this.screen==='route'&&this.walk?.mine_status==='ready'&&!this.classic&&!this.walk.simulation_of&&!this.walk.start_origin&&this.autoAccess!==this.walk.id){
  this.autoAccess=this.walk.id;
  queueMicrotask(()=>{if(this.state.screen==='route'&&this.visible)this.click('access').catch(err=>this.showError(err));});
 }
 const inputs=root.querySelectorAll('[name=mine-interest],#mine-active,#mine-willing');
 for(const el of inputs)el.onchange=()=>{
  const include=[...root.querySelectorAll('[name=mine-interest]:checked')].map(x=>x.value);
  this.prefEdit={id:this.task.id,include,enabled:root.querySelector('#mine-active').checked,
   willing:root.querySelector('#mine-willing')?.checked??!!this.task.preferences.willing_detour};
  this.saveInterests().catch(err=>this.showError(err));
 };
 if(this.prefEdit?.id===this.task?.id&&this.prefEdit)for(const el of inputs)el.checked=el.id==='mine-active'?this.prefEdit.enabled:el.id==='mine-willing'?this.prefEdit.willing:this.prefEdit.include.includes(el.value);
 root.querySelector('#mine-chat-form')?.addEventListener('submit',e=>{e.preventDefault();const input=document.getElementById('mine-chat-text');const text=input.value.trim();if(text&&!this.pendingChat){input.value='';this.sendChat(text);}});
 root.querySelector('#mine-click-mode')?.addEventListener('change',e=>{this.clickMode=e.target.checked;this.updateMap()});this.simControls(root);const history=root.querySelector('.mine-chat-history');if(history)history.scrollTop=history.scrollHeight;if(focus){const el=document.getElementById(focus);el?.focus({preventScroll:true});if(selection!=null)try{el.setSelectionRange(selection,selection)}catch{}}
 }
 bindAction(el){
  const action=el.dataset.mine;
  el.disabled=(this.busy()&&!independentActions.has(action))||(action==='start-walking'&&!this.importStartReady())||
   (['branch','later','reject'].includes(action)&&!!this.discoveryAction);
  el.onclick=()=>this.click(el.dataset.mine,el.dataset.id).catch(e=>this.showError(e));
 }
 async saveInterests(){
  if(this.savingInterests)return;
  this.savingInterests=true;
  try{while(this.prefEdit){
   const edit=this.prefEdit;
   if(this.task?.id!==edit.id){this.prefEdit=null;break;}
   if(this.busy()){await new Promise(r=>setTimeout(r,150));continue;}
   await this.action('preferences',{text:'',include:edit.include,exclude:this.task.preferences.exclude||[],adjacent:true,willing_detour:!!edit.willing,enabled:edit.enabled});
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
  }}finally{this.savingInterests=false;}
 }
 path(){const v=this.task?.versions.find(v=>v.id===this.task.active_version);return (v?.validation.legs||[]).flatMap(x=>x.polyline||[]);}
 options(){const s=this.task;if(!s)return {};const v=(this.state.screen==='plan'&&Object.values(s.proposals).at(-1))||s.versions.find(x=>x.id===s.active_version);const stops=(v?.stops||s.original).map(x=>{const n=s.nodes[x.node_id],p=n.spatial[x.direction==='reverse'&&n.kind==='segment'?'exit':'entry'];const line=n.spatial.route?.polyline,mid=n.kind==='segment'&&line?.length?samplePath(line,line.slice(1).reduce((d,pt,i)=>d+meters(line[i],pt),0)/2):null;return {poi_id:x.node_id,estimated_coordinates:mid?[mid[1],mid[0]]:p?[p.lat,p.lng]:null}});const catalogue=Object.values(s.nodes).map(n=>({id:n.node_id,name_zh:placeName(n,'zh'),name_en:placeName(n,'en',this.state.data?.pois||[]),coordinates:n.spatial.entry?[n.spatial.entry.lat,n.spatial.entry.lng]:null}));
  const classicPlan=s.classic_trip_id&&!s.simulation_of&&s.mine_status==='ready'?this.classicMap?.():null;
  const preview=this.pendingChat?null:s.proposals[this.previewProposal||s.assistant_proposal];
  const extraRows=[...(s.roles||[]).filter(r=>r.role==='optional_experience'),...(s.active_discovery&&!s.branch?(s.recommendations||[]).filter(r=>r.node_id!==this.hiddenDiscovery):[]),
   ...(this.pendingChat?[]:[...(s.assistant_places||[]),...(s.assistant_choices||[])]),
   ...(this.historyPlace?.task===s.id?[{node_id:this.historyPlace.id}]:[]),
   ...(preview?.stops||[]).filter(x=>!stops.some(stop=>stop.poi_id===x.node_id))];
  const extras=[...new Set(extraRows.map(r=>s.nodes[r.node_id]))].filter(n=>n?.status==='verified'&&n.spatial.entry)
   .map(n=>({service_poi_id:n.node_id,name:placeName(n,this.state.lang,this.state.data?.pois||[]),location:n.spatial.entry,primary_category:markerCategory(n)}));
  const previewLine=!this.pendingChat&&s.branch_preview?{kind:'nearby_detour',availability:'AVAILABLE',origin:s.branch_preview.origin,
   destination:s.nodes[s.branch_preview.node_id]?.spatial.entry,segments:s.branch_preview.legs}:null;
  const legs=(v?.validation?.legs||[]).filter(x=>x.polyline?.length&&['verified','estimate'].includes(x.status)).map(x=>{
   const [lng,lat]=x.polyline[0],[endLng,endLat]=x.polyline.at(-1);
   return {...x,status:x.status==='verified'?'AVAILABLE':'FALLBACK_ESTIMATE',to_poi_id:x.to_node,
    origin:{lng,lat},destination:{lng:endLng,lat:endLat}};
  });
  const selectedDiscovery=this.discoveryPresentation?.items?.find(x=>x.node_id===this.discoveryCard?.memberId);
  const discoveryPreview=!s.branch&&!preview&&!previewLine&&!this.chatOpen&&this.discoveryCard?.expanded!==false&&!selectedDiscovery?.off_route?
   (selectedDiscovery?.detour?.legs||[]).filter(x=>x.polyline?.length):[];
  return {stops,catalogue,legs,discoveryPreview,
   nearby:extras,lang:this.state.lang,t:this.t,live:this.state.data?.capabilities.live_world,jsKey:this.state.data?.capabilities.map_js_key,
   userLocation:classicPlan?.userLocation||(s.position?{...s.position.location,accuracy:s.position.accuracy}:null),
   heading:classicPlan?.heading??this.heading,
   guidance:(s.branch?.kind!=='start_access'?s.branch:null)||(preview?{kind:'route_proposal',availability:'AVAILABLE',segments:preview.validation.legs}:previewLine)||s.branch||classicPlan?.guidance,
   pickPoint:this.clickMode&&s.clock?.mode==='simulation',onPoint:p=>this.action('position',{location:p,accuracy:this.sim.accuracy,mode:'simulation',elapsed:0}),
   onSelect:id=>this.focusPlace(id),onLocate:()=>classicPlan?classicPlan.onLocate():this.task?.mine_status==='ready'?this.click('access').catch(err=>this.showError(err)):this.gps(),selected:this.selected};}
 focusPlace(id){
  if(this.discoveryPresentation?.items?.some(x=>x.node_id===id))this.selectDiscoveryMember(id,{scroll:true,focus:false});
  this.selected=id;this.updateMap();this.map?.focus(id);
  document.querySelectorAll('.walk-workspace .itinerary-stop').forEach(row=>{
   const selected=row.dataset.stop===id;
   row.classList.toggle('selected',selected);
   row.querySelector('button').setAttribute('aria-pressed',String(selected));
  });
 }
 updateMap(){if(this.map&&this.task){
  const options=this.options(),key=options.guidance?.kind==='start_access'?JSON.stringify(options.guidance.origin):null;
  this.map.update(options);this.decorateMap();
  if(key&&key!==this.accessFitKey)this.map.fit();
  this.accessFitKey=key;
 }}
 syncDiscoveryPause(){
  if(typeof document==='undefined'||!this.pauseRequests)return;
  const task=this.task,walking=this.state.screen==='route'&&task?.mine_status==='walking';
  const paused=!this.visible||document.hidden||!walking||!!(this.chatOpen||this.pendingChat||this.discoveryAction||this.discoveryCard?.interacting||task.branch);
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
  if(focus){this.updateMap();this.map?.focus(id);}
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

 decorateMap(){if(!this.map||!this.task||!this.visible)return;const mobile=matchMedia('(max-width:760px)').matches;if(this.map.host.dataset.mapReady==='true'&&this.lastMapMobile!==mobile){this.lastMapMobile=mobile;this.map.fit();}const roles=new Map((this.task.roles||[]).map(r=>[r.node_id,r.role]));for(const d of this.task.recommendations||[])roles.set(d.node_id,'discovery');this.map.host.querySelectorAll('[data-marker]').forEach(x=>{x.classList.toggle('mine-optional-marker',roles.get(x.dataset.marker)==='optional_experience');x.classList.toggle('mine-discovery-marker',roles.get(x.dataset.marker)==='discovery');});
 const full=this.path(),path=[];let length=0;for(let i=0;i<full.length;i++){if(i)length+=meters(full[i-1],full[i]);if(length>(this.task.spine_progress_m||0)){const end=samplePath(full,this.task.spine_progress_m||0);if(end)path.push(end);break;}path.push(full[i]);}const sdk=this.map;if(sdk.layers&&sdk.AMap)sdk.layers.replace('mine-progress',JSON.stringify(path),()=>path.length>1?[new sdk.AMap.Polyline({path:path.map(p=>[...p]),strokeColor:'#A99CAE',strokeWeight:7,zIndex:47})]:[]);
 const fallback=this.map.fallback||this.map;if(fallback.lines&&fallback.pos){fallback.lines.querySelector('[data-mine-progress]')?.remove();if(path.length>1){const line=document.createElementNS('http://www.w3.org/2000/svg','polyline');line.dataset.mineProgress='true';line.setAttribute('points',path.map(p=>fallback.pos(p).join(',')).join(' '));line.setAttribute('fill','none');line.setAttribute('stroke','#A99CAE');line.setAttribute('stroke-width','6');fallback.lines.append(line);}}
 }
 async gps(){if(this.task?.clock?.mode==='simulation'){this.message=this.label('当前为模拟会话，请先返回真实会话。','Return to your real walk to use GPS.');return this.refresh();}if(!navigator.geolocation)throw Error(this.t('gpsUnavailable'));this.headingTracker.enable();if(this.watch!==null)navigator.geolocation.clearWatch(this.watch);let last=0;this.watch=navigator.geolocation.watchPosition(p=>{if(this.busy()||this.priorityPending||this.locating||Date.now()-last<8000)return;last=Date.now();this.action('position',{location:{lat:p.coords.latitude,lng:p.coords.longitude,coordinate_system:'WGS84'},accuracy:p.coords.accuracy,mode:'gps',elapsed:0}).catch(()=>{});},error=>{this.message=this.t(error.code===1?'walkGpsDenied':error.code===3?'walkGpsTimeout':'walkGpsUnavailable');this.refresh();},{enableHighAccuracy:true,timeout:15000,maximumAge:10000});}
 async sendChat(text,retry=false){
  this.closeChatStream();this.previewProposal=null;
  if(!retry)this.chatRequest=crypto.randomUUID();
  this.pendingChat=text;this.failedChat=null;this.refresh();
  try{
   const id=this.task.id;
   while(this.busy()){await new Promise(resolve=>setTimeout(resolve,120));if(this.task?.id!==id)throw Error(this.label('会话已切换','Walk changed'));}
   await this.action('chat',{text,language:this.state.lang,request_id:this.chatRequest});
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
  for(const selector of ['.sheet-summary','.walk-heading-title','.route-metrics','.arrived-history','.mine-workspace .start-location-note','.mine-findings']){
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
   else {if(selector==='.arrived-history')next.open=old.open;old.replaceWith(next);}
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
  const sim=document.querySelector('.mine-simulator');
  if(sim){sim.querySelector('progress').value=this.sim.at;sim.querySelector('p').textContent=Math.round(this.sim.elapsed)+' s · '+Math.round(this.sim.at)+' / '+Math.round(this.sim.total)+' m';}
 }
 async submitPriority(action,args,settle=false){
  if(this.priorityPending||!this.task)return;
  const tid=this.task.id,deadline=Date.now()+45000;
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
     return;
    }catch(error){
     if(!['task_busy','stale_task_revision'].includes(error.message))throw error;
     if(error.message==='stale_task_revision'&&this.classic&&!this.task.simulation_of){
      await this.syncClassicTrip?.();await this.attachClassic();
     }
     await this.poll();
    }
   }
   if(this.task?.id===tid)this.message=this.actionMessage('task_busy');
  }finally{this.priorityPending=false;}
 }
 async sendDiscoveryAction(action,id){
  if(this.discoveryAction||this.priorityPending||!this.task)return;
  this.discoveryAction={action,id};
  if(action!=='branch')this.hiddenDiscovery=id;
  this.positionFrame();
  try{
   if(action==='branch')await this.submitPriority('branch',{node_id:id},true);
   else await this.submitPriority('feedback',{node_id:id,feedback:action},true);
  }catch(error){this.message=this.actionMessage(error.message);}
  finally{this.discoveryAction=null;this.hiddenDiscovery=null;this.refresh();}
 }
 async click(action,id){
 if(action==='sheet-map'||action==='sheet-list'||action==='sheet-plan'){
  this.sheet.sheetStop=action==='sheet-map'?22:88;
  this.refresh();
  if(action!=='sheet-map')document.querySelector(action==='sheet-list'?'.itinerary-title':this.task?.mine_status==='walking'?'.route-heading':'.smart-start')?.scrollIntoView({block:'nearest'});
  return;
 }
 if(action==='expand-discovery')return this.discoveryCard.reopen();
 if(action==='discovery-prev'||action==='discovery-next')return this.stepDiscovery(action==='discovery-prev'?-1:1);
 if(action==='discovery-history'){
  this.chatOpen=true;this.historyOpen=true;this.refresh();
  document.querySelector('.mine-discovery-log summary')?.focus();return;
 }
 if(action==='history-place'){
  this.historyPlace={task:this.task.id,id};this.chatOpen=false;this.refresh();return this.focusPlace(id);
 }
 if(action==='start-search-toggle'){this.startSearchOpen=!this.startSearchOpen;return this.refresh();}
 if(action==='retry-chat')return this.sendChat(this.failedChat,true);
 if(action==='choose-place'){
  const choice=this.task.assistant_choices?.find(x=>x.node_id===id);
  if(choice)return this.sendChat(this.label('就选'+choice.name, 'Choose '+(choice.english_name||choice.name)));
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
if(action==='focus')return this.focusPlace(id);if(action==='fit')return this.map?.fit();if(action==='chat-toggle'){this.chatOpen=!this.chatOpen;this.refresh();document.querySelector(this.chatOpen?'.mine-chat-grip':'.mine-chat-launcher')?.focus({preventScroll:true});return;}if(action==='gps')return this.task?.mine_status==='ready'?this.click('access'):this.gps();if(action==='new'){this.sim.pause();this.draft=null;this.state.form.mode='make_it_mine';this.navigate('plan');return this.refresh();}
 if(['debug','ocr-view','discovery-debug'].includes(action)){
  const taskId=this.task.id,data=await this.request('/tasks/'+taskId+'?debug=1');
  if(this.task?.id!==taskId)return;
  const output=JSON.stringify(action==='ocr-view'?Object.values(data.evidence).filter(x=>x.source==='ocr'):action==='discovery-debug'?discoveryResearchReport(data):data,null,2);
  this.debugOutput={taskId,text:output};
  const target=document.getElementById('mine-debug-output');if(target){target.textContent=output;target.closest('details').open=true;}return;
 }
 if(action==='real'){this.sim.pause();this.stopGps();this.autoWatch=null;this.closeChatStream();this.pendingChat=null;this.chatOpen=false;this.task=await this.request('/tasks/'+this.task.simulation_of);this.message='';this.persist();return this.refresh();}
 if(action==='import'){if(this.sending)return;const files=[...document.getElementById('mine-files').files];if(files.length>9||files.reduce((n,f)=>n+f.size,0)>12000000)throw Error('截图最多9张，总计12MB');const share=document.getElementById('mine-share').value,text=document.getElementById('mine-text').value;if(!share.trim()&&!text.trim()&&!files.length)throw Error('请提供攻略内容');const images=await Promise.all(files.map(f=>new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(f)})));this.task=await this.request('/tasks',{});await this.action('import',{share,text,images});return;}
 if(action==='match')return this.action('select_point',{node_id:id,poi_id:document.getElementById('mine-match-'+id).value,entry_confirmed:document.getElementById('mine-entry-'+id).checked});
 if(action==='confirm'){this.previewProposal=null;return this.action('confirm',{proposal_id:id}).catch(e=>{this.message=this.actionMessage(e.message);this.refresh();});}if(action==='ocr')return this.action('review_ocr',{text:''});if(action==='improve')return this.action('improve',{text:document.getElementById('mine-adjust').value});
 if(action==='back-preview'){this.draft=this.walk.simulation_of?await this.request('/tasks/'+this.walk.simulation_of):this.walk;this.state.form.mode='make_it_mine';return this.navigate('plan');}
 if(action==='start'){
  if(this.savingInterests||this.busy())return;
  const task=this.draft;
  if(this.state.trip||this.state.data.mine_task&&this.state.data.mine_task!==task.id){
   if(!confirm(this.label('切换到这条漫游路线？','Switch your current walk to this route?')))return;
  }
  await this.request('/tasks/'+task.id+'/activate',{classic:this.state.trip?.trip_id||null,mine:this.state.data.mine_task||null});
  this.state.trip=null;this.state.data.mine_task=task.id;this.activateWalk(task);this.navigate('route');return;
 }
 if(action==='start_search')return this.action('start_search',{query:document.querySelector('#mine-origin').value.trim()});
 if(action==='start_place')return this.action('start_place',{poi_id:id});
 if(action==='start-walking'&&this.importStartReady())return this.action('start');
 if(['branch','later','reject'].includes(action))return this.sendDiscoveryAction(action,id);
 if(action.startsWith('compare-'))return this.action('compare',{manual:true,mode:'hybrid',suite:'serendipity',cache_mode:action.endsWith('cold')?'cold':'warm'});
 if(action==='toggle-discovery')return this.action('state',{state:this.task.visit_state,enabled:!this.task.active_discovery});
 if(action==='discover')return this.action('discover',{manual:true,mode:'hybrid'});if(action==='simulation'){this.sim.pause();await this.submitPriority('simulation',{operation:'fork'});return;}
 if(action==='end'&&this.classic&&!this.task.simulation_of)return this.classicEnd?.();
 if(action==='end'){if(!confirm(this.label('结束本次自由漫游？','End this walk?')))return;this.sim.pause();
  if(this.watch!==null){navigator.geolocation.clearWatch(this.watch);this.watch=null;}this.headingTracker.stop();
  const id=this.task.id,deadline=Date.now()+20000;
  while(this.task?.id===id&&this.busy()&&Date.now()<deadline)await new Promise(r=>setTimeout(r,150));
  if(this.task?.id!==id)return;
  if(this.busy())throw Error(this.label('仍在更新位置，请重试结束漫游。','Location is still updating. Try ending the walk again.'));
 }

 return this.action(action);
 }
 simControls(root){const host=root.querySelector('#mine-simulator');if(!host||this.task?.clock?.mode!=='simulation')return;host.innerHTML=`<div class="mine-simulator"><p>${this.label('虚拟时间','Simulated time')} ${Math.round(this.sim.elapsed)}${this.label(' 秒 · ',' s · ')}${Math.round(this.sim.at)} / ${Math.round(this.sim.total||0)} m</p><progress aria-label="${this.label('模拟路线进度','Walk progress')}" max="${this.sim.total||1}" value="${this.sim.at}"></progress><button id="mine-play" class="button secondary">${this.sim.running?this.label('暂停','Pause'):this.label('播放／继续','Play / resume')}</button><button id="mine-reset" class="button secondary">${this.label('重置为新模拟会话','Reset simulation')}</button><label>${this.label('倍速','Playback speed')}<select id="mine-speed">${[1,5,10,20].map(x=>`<option ${x===this.sim.speed?'selected':''}>${x}</option>`).join('')}</select></label><label>${this.label('步速 km/h','Walking speed (km/h)')}<input id="mine-kmh" type="number" min=".5" max="8" step=".5" value="${this.sim.kmh}"></label><label>${this.label('漂移／偏离 米','GPS drift (m)')}<input id="mine-drift" type="number" min="0" max="300" value="${this.sim.drift}"></label><label>${this.label('GPS精度 米','GPS accuracy (m)')}<input id="mine-accuracy" type="number" min="1" max="200" value="${this.sim.accuracy}"></label><label><input id="mine-hold" type="checkbox" ${this.sim.hold?'checked':''}>${this.label('停留（虚拟时间继续）','Hold position')}</label></div>`;
 const branch=this.task.branch;const key=branch?branch.kind+branch.node_id+branch.phase:'main';if(this.simKey!==key||!this.sim.path.length){this.simKey=key;this.sim.setPath(branch?branch.segments.flatMap(x=>x.polyline):this.path(),!!branch);if(!branch)this.sim.at=this.task.spine_progress_m||0;}
 root.querySelector('#mine-play').onclick=()=>{this.sim.running?this.sim.pause():this.sim.play();this.refresh();};root.querySelector('#mine-reset').onclick=()=>this.click('simulation').catch(e=>this.showError(e));root.querySelector('#mine-speed').onchange=e=>this.sim.speed=Number(e.target.value);for(const key of ['kmh','drift','accuracy'])root.querySelector('#mine-'+key).onchange=e=>{const limits={kmh:[.5,8],drift:[0,300],accuracy:[1,200]}[key];this.sim[key]=Math.max(limits[0],Math.min(limits[1],Number(e.target.value)||limits[0]));};root.querySelector('#mine-hold').onchange=e=>this.sim.hold=e.target.checked;
 }
}
