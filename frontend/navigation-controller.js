import {amapDirections,smartStart} from './walk-layout.js';
import {acquirePlanningLocation,planningFix} from './planning-location.js';
import {request} from './api.js';
import {escapeHTML as e,remaining,hasCJK} from './lib.js';
import {button} from './components.js';
import {HeadingTracker,movementHeading} from './location-heading.js';

const MODES=['walking','transit','taxi','bicycle'];
const usable=r=>r?.availability==='AVAILABLE'&&Number.isFinite(r.duration_s)&&r.duration_s>=0;
export function recommendDirection(original,reverse){
 const a=(Array.isArray(original)?original:[original]).filter(usable).sort((x,y)=>x.duration_s-y.duration_s),b=(Array.isArray(reverse)?reverse:[reverse]).filter(usable).sort((x,y)=>x.duration_s-y.duration_s);
 if(!a.length||!b.length)return {direction:'original',reason:'comparisonUnavailable',saved:0,original:a[0],reverse:b[0],alternatives:[]};
 const direction=b[0].duration_s<a[0].duration_s?'reverse':'original';
 const alternatives=MODES.flatMap(mode=>{const x=a.find(r=>r.mode===mode),y=b.find(r=>r.mode===mode);if(!x||!y)return [];const winner=y.duration_s<x.duration_s?'reverse':'original';return winner!==direction&&x.duration_s!==y.duration_s?[{mode,direction:winner,saved:Math.abs(x.duration_s-y.duration_s)}]:[];});
 return {direction,reason:'fastestDirection',saved:Math.abs(a[0].duration_s-b[0].duration_s),original:a[0],reverse:b[0],alternatives,partial:a.length<4||b.length<4};
}
// Handle direct navigation requests via map search; other wording still goes
// to the conversational itinerary engine.
export function namedNavigation(text){
 const clean=text.trim().replace(/[。.!！?？]+$/u,'');
 const zh=clean.match(/(?:先\s*(?:导航到|导航去|去|到)|(?:导航到|导航去|带我去))\s*([^，。！？；,;]+?)(?=\s*(?:然后|再去|再回|再前往|接着|$)|[，,])/u);
 const en=clean.match(/\b(?:navigate to|take me to|head to|go to)\s+(.+?)(?=\s+(?:before|then|first)\b|$)/i);
 const query=(zh?.[1]||en?.[1]||'').trim();
 if(!query||query.length>100||/^(?:下一个|下一站|附近)|^(?:the next|next stop|a nearby)\b/i.test(query))return '';
 if(zh)return /导航|带我去|(?:下一(?:个|站)|下一个\s*POI).{0,20}之前|(?:然后|再去|再回|接着).{0,10}下一(?:个|站)/iu.test(clean)?query:'';
 return /\b(?:navigate|take me)\b/i.test(clean)||/\b(?:before|then)\b.*\bnext\b/i.test(clean)?query:'';
}

export class NavigationController {
 constructor(host){Object.assign(this,host);this.epoch=0;this.searchEpoch=0;this.headingTracker=new HeadingTracker(value=>{this.deviceHeading=value;this.refreshMap();});}
 sync(){const stamp=this.state.userLocation?.timestamp;if(stamp!==this.locationStamp){this.locationStamp=stamp;clearTimeout(this.locationExpiry);if(stamp)this.locationExpiry=setTimeout(()=>this.refreshMap(),Math.max(0,31000-(Date.now()-stamp)));}const trip=this.state.trip,key=trip?`${trip.trip_id}:${trip.state_revision}`:null;
  if(key!==this.key){this.key=key;this.epoch++;this.searchEpoch++;this.cancelGps?.();this.pendingGps=null;this.busy=false;this.searchBusy=false;this.guidance=null;this.options=[];this.endpointOptions=null;this.comparison=null;this.error=null;this.named=null;this.pickPoint=false;if(trip?.trip_id!==this.tripId){this.state.userLocation=null;this.origin=null;this.searchResults=[];this.open=false;this.tripId=trip?.trip_id;}if(trip?.status!=='PLANNED')this.open=false;}
  if(this.state.screen!=='route'||!['PLANNED','ACTIVE'].includes(trip?.status)){clearTimeout(this.locationExpiry);this.locationStamp=null;this.cancelGps?.();this.pendingGps=null;this.headingTracker.stop();this.deviceHeading=null;this.pickPoint=false;if(!['PLANNED','ACTIVE'].includes(trip?.status)){this.open=false;this.guidance=null;}this.epoch++;this.searchEpoch++;this.searchBusy=false;this.busy=false;}
 }
 heading(){const p=this.state.userLocation;if(!p||!p.timestamp||Date.now()-p.timestamp>30000)return null;return this.deviceHeading&&Date.now()-this.deviceHeading.timestamp<5000?this.deviceHeading.angle:p.heading??null;}
 point(id){const stop=this.state.trip?.active_route.ordered_pois.find(s=>s.poi_id===id),p=this.getPoi(id),c=stop?.estimated_coordinates||p?.coordinates;return c?{lat:c[0],lng:c[1],coordinate_system:'GCJ02'}:null;}
 route(origin,destination,mode){return request('/api/guidance/route',{origin,destination,mode}).catch(()=>({mode,availability:'UNAVAILABLE',segments:[]}));}
 async setOrigin(point,label=null){this.cancelGps?.();this.pendingGps=null;this.epoch++;this.origin=point;this.originLabel=label;this.searchResults=[];this.pickPoint=false;this.guidance=null;this.options=[];this.endpointOptions=null;this.comparison=null;
  if(!label)request('/api/guidance/describe',{location:point,lang:'en'}).then(result=>{if(this.origin===point){this.originLabel=result;this.render();}}).catch(()=>{});
  await this.compare();
 }
 async compare(){if(!this.origin)return;const token=++this.epoch;this.busy=true;this.error=null;this.render();const trip=this.state.trip,stops=(trip.direction_lock?trip.active_route:trip.original_route).ordered_pois;
  const plans=destination=>Promise.all(MODES.map(mode=>this.route(this.origin,this.point(destination),mode)));
  if(trip.direction_lock){this.comparison={direction:'original',reason:'direction_locked',saved:0,alternatives:[]};this.endpointOptions={original:await plans(stops[0].poi_id)};}
  else{const [a,b]=await Promise.all([plans(stops[0].poi_id),plans(stops.at(-1).poi_id)]);if(token!==this.epoch)return;this.endpointOptions={original:a,reverse:b};this.comparison=recommendDirection(a,b);}
  if(token!==this.epoch)return;
  const current=trip.active_route.ordered_pois[0].poi_id===stops[0].poi_id?'original':'reverse';
  if(!trip.direction_lock&&this.comparison.reason!=='comparisonUnavailable'&&current!==this.comparison.direction){await this.applyDirection(this.comparison.direction,token);return;}
  await this.loadOptions(token);
 }
 async applyDirection(direction,token){try{const r=await request('/api/guidance/direction',{revision:this.state.trip.state_revision,direction});if(this.state.trip.trip_id!==r.trip.trip_id)return;this.state.trip=r.trip;if(token!==this.epoch){this.sync();this.render();return;}this.key=`${r.trip.trip_id}:${r.trip.state_revision}`;this.state.realityKey=null;await this.loadOptions(token);this.refreshReality();}catch(error){if(token!==this.epoch)return;this.busy=false;this.error=error.code||'guidanceUnavailable';this.render();}}
 async loadOptions(token=++this.epoch){if(!this.origin){this.busy=false;this.render();return;}this.busy=true;this.render();const trip=this.state.trip,firstId=trip.active_route.ordered_pois[0].poi_id,direction=trip.direction_lock||firstId===trip.original_route.ordered_pois[0].poi_id?'original':'reverse';
  const results=this.endpointOptions?.[direction]||await Promise.all(MODES.map(mode=>this.route(this.origin,this.point(firstId),mode)));if(token!==this.epoch)return;
  this.options=[...results].sort((a,b)=>(usable(a)?a.duration_s:Infinity)-(usable(b)?b.duration_s:Infinity));this.busy=false;
  const first=this.options.find(usable);this.guidance=first?{...first,kind:'start_access'}:null;if(!first)this.error='guidanceUnavailable';this.render();if(first)this.fit?.();
 }
 async usePosition(p,token){if(token!==this.epoch)return;if(planningFix(p)==='invalid'){this.busy=false;this.error='gpsLowQuality';this.render();return;}
  this.busy=true;this.pendingGps=null;this.render();
  try{const result=await request('/api/guidance/location',{location:{lat:p.coords.latitude,lng:p.coords.longitude,coordinate_system:'WGS84'}});if(token!==this.epoch)return;this.state.userLocation={...result.location,accuracy:p.coords.accuracy,timestamp:p.timestamp,heading:movementHeading(p.coords)};await this.setOrigin(result.location,{name_en:this.t('yourLocation'),name:this.t('yourLocation'),kind:'gps'});}catch(error){if(token!==this.epoch)return;this.busy=false;this.error=error.code==='location_outside'?'locationOutside':'guidanceUnavailable';this.render();}
 }
 async gps(){if(!navigator.geolocation){this.error='gpsUnavailable';this.render();return;}this.cancelGps?.();const token=++this.epoch;this.busy=true;this.error=null;this.pendingGps=null;this.render();
  this.cancelGps=acquirePlanningLocation(navigator.geolocation,{onResult:p=>{if(token!==this.epoch)return;if(planningFix(p)==='approximate'){this.pendingGps=p;this.busy=false;this.render();}else this.usePosition(p,token);},onError:err=>{if(token!==this.epoch)return;this.busy=false;this.error=err;this.render();}});
 }
 async search(){const query=document.querySelector('#origin-query')?.value?.trim();if(!query)return;const token=++this.searchEpoch;this.query=query;this.searchBusy=true;this.error=null;this.render();try{const r=await request('/api/guidance/search',{query,lang:'en'});if(token!==this.searchEpoch)return;this.searchResults=r.results;if(!r.results.length)this.error='noOriginResults';}catch{if(token!==this.searchEpoch)return;this.error='guidanceUnavailable';}this.searchBusy=false;this.render();}
 async directions(id){if(!['PLANNED','ACTIVE'].includes(this.state.trip?.status)){this.state.error='planForGuidance';this.render();return;}const service=this.state.nearby?.results.find(p=>p.service_poi_id===id);if(!service?.location){this.error='noServiceLocation';this.render();return;}
  const p=this.state.userLocation,valid=p&&p.timestamp&&Date.now()-p.timestamp<=30000&&p.accuracy<=50;
  const origin=valid?p:this.origin||this.point(this.state.nearbyOrigin||this.state.selected||remaining(this.state.trip||{})[0]?.poi_id);
  if(!origin){this.error='noGuidanceOrigin';this.render();return;}
  this.returnTarget=this.point(remaining(this.state.trip||{})[0]?.poi_id)||origin;this.returnOrigin=service.location;this.originSource=valid?'nearbyGpsOrigin':this.origin?'manualOrigin':'nearbyAnchorOrigin';
  this.open=false;this.pickPoint=false;this.arrivals.openId=null;this.state.detail=null;this.state.mobileView='map';this.state.sheetStop=22;this.state.screen='route';if(location.hash!=='#route')location.hash='route';await this.detour(origin,service.location,'nearby_detour',service);
 }
 async detour(origin,destination,kind,service=null){const token=++this.epoch;this.guidance=null;this.busy=true;this.error=null;this.render();const result=await this.route(origin,destination,'walking');if(token!==this.epoch)return;this.busy=false;if(result.availability==='AVAILABLE')this.guidance={...result,kind,service};else this.error='guidanceUnavailable';this.render();}
 async namedRequest(query){
  const token=++this.epoch;this.named={status:'searching'};this.render();
  const valid=()=>token===this.epoch&&this.state.screen==='route';
  try{
   const {results}=await request('/api/guidance/search',{query,lang:'en'});
   if(!valid())return;
   const rows=results.filter(r=>r.location).slice(0,5);
   const norm=value=>String(value||'').normalize('NFKC').trim().toLowerCase();
   const exact=rows.filter(r=>[r.name,r.name_en].some(value=>norm(value)===norm(query)));
   this.named={status:rows.length?'choose':'no-results',rows};
   if(exact.length===1)return await this.previewNamedPlace(rows.indexOf(exact[0]));
   this.render();
  }catch{if(valid()){this.named={status:'error'};this.render();}}
 }
 async previewNamedPlace(i){
  const place=this.named?.rows?.[i];if(!place)return;
  const p=this.state.userLocation;
  if(!p?.timestamp||Date.now()-p.timestamp>30000||p.accuracy>50){this.named={status:'location'};this.render();return;}
  const next=remaining(this.state.trip||{})[0],target=next&&this.point(next.poi_id);
  if(!target){this.named={status:'error'};this.render();return;}
  const token=++this.epoch;
  this.named={status:'routing'};this.render();
  const [outbound,onward]=await Promise.all([this.route(p,place.location,'walking'),this.route(place.location,target,'walking')]);
  if(token!==this.epoch||this.state.screen!=='route')return;
  if(!usable(outbound)||!usable(onward)){this.named={status:'error'};this.render();return;}
  const service={...place,name:this.label(place)||place.name};
  this.named={status:'preview',place:service,outbound,target,next:next.poi_id};
  this.guidance={...outbound,segments:[...outbound.segments,...onward.segments],kind:'nearby_detour',service,namedPreview:true};
  this.render();
 }
 async confirmNamedDetour(){
  const pending=this.named;
  if(!pending||pending.status!=='preview'||remaining(this.state.trip||{})[0]?.poi_id!==pending.next)return;
  this.returnTarget=pending.target;this.returnOrigin=pending.place.location;this.originSource='nearbyGpsOrigin';
  this.named={status:'active',place:pending.place};
  this.guidance={...pending.outbound,kind:'nearby_detour',service:pending.place};
  this.render();
 }
 clearNamedRequest(){
  if(this.guidance?.namedPreview)this.guidance=null;
  this.named=null;
 }
 namedResponse(){
  if(!this.named)return '';
  const {status,rows,place}=this.named,zh=this.state.lang==='zh',L=(zhText,enText)=>zh?zhText:enText;
  if(status==='choose')return `<p>${L('请选择你想去的地点。','Which place did you mean?')}</p><div class="named-detour-options">${rows.map((row,i)=>button((this.label(row)||row.name)+(this.address(row)?' · '+this.address(row):''),'nav-named-place','secondary',`data-value="${i}"`)).join('')}</div>`;
  if(status==='preview')return `<p>${L('地图已画出两段步行路线：先去','The map shows the walk to')} <strong>${e(place.name)}</strong> ${L('，再去原来的下一站。','and then to your next stop.')}</p>${button(L('开始这段支线','Start this detour'),'nav-named-confirm','primary')}`;
  const text={searching:L('正在高德查找目的地…','Finding the place in Amap…'),routing:L('正在计算两段步行路线…','Planning both walking legs…'),location:L('取得准确定位后再试，就能从你的位置规划步行路线。','Try again after getting an accurate location.'),'no-results':L('暂时没找到地点。可以补充街道或分店名。','No place found. Try adding the street or branch name.'),error:L('暂时无法核验这段步行路线。','A walking route could not be verified.'),active:L('地图正在导航到你选择的地点。','Follow the detour on the map.')};
  return `<p role="status">${e(text[status]||'')}</p>`;
 }
 async action(action,value){switch(action){
  case 'nav-named-place':return this.previewNamedPlace(Number(value));
  case 'nav-named-confirm':return this.confirmNamedDetour();
  case 'nav-open':this.open=true;this.error=null;this.render();return;
  case 'nav-close':this.cancelGps?.();this.pendingGps=null;this.epoch++;this.searchEpoch++;this.open=false;this.busy=false;this.searchBusy=false;this.pickPoint=false;this.guidance=null;this.render();this.fit();return;
  case 'nav-search-toggle':this.searchOpen=!this.searchOpen;this.render();return;
  case 'nav-gps':return this.requestLocation?this.requestLocation():this.gps();
  case 'nav-search':return this.search();
  case 'nav-search-result':{const p=this.searchResults?.[Number(value)];if(p)return this.setOrigin(p.location,p);return;}
  case 'nav-pick':this.cancelGps?.();this.pendingGps=null;this.searchEpoch++;this.epoch++;this.busy=false;this.pickPoint=!this.pickPoint;this.state.mobileView='map';this.state.sheetStop=22;this.render();return;
  case 'nav-use-approximate':if(this.pendingGps)return this.usePosition(this.pendingGps,++this.epoch);return;
  case 'nav-direction':{if(this.busy||this.state.trip.direction_lock)return;const token=++this.epoch;this.busy=true;this.guidance=null;this.render();return this.applyDirection(value,token);}
  case 'nav-mode':{const r=this.options?.find(r=>r.mode===value&&r.availability==='AVAILABLE');if(r){this.guidance={...r,kind:'start_access'};this.state.mobileView='map';this.state.sheetStop=22;this.render();}return;}
  case 'nav-directions':return this.directions(value);
  case 'nav-back':this.clearNamedRequest();this.epoch++;this.busy=false;this.guidance=null;this.error=null;this.render();this.fit();return;
  case 'nav-return':{const p=this.state.userLocation,origin=p?.timestamp&&Date.now()-p.timestamp<30000&&p.accuracy<=50?p:this.returnOrigin;this.originSource=origin===p?'nearbyGpsOrigin':'serviceReturnOrigin';if(origin&&this.returnTarget)return this.detour(origin,this.returnTarget,'return_to_route');return;}
  case 'nav-heading':if(!await this.headingTracker.enable())this.error='headingUnavailable';this.render();return;
 }}
 metrics(r){return `${Math.ceil(r.duration_s/60)} ${this.t('minutesShort')}${Number.isFinite(r.distance_m)?` · ${this.distance(r.distance_m)}`:''}`;}
 label(row){if(row?.kind==='gps')return this.t('yourLocation');if(!row)return this.t('mapPointName');return this.state.lang==='zh'?row.name:row.name_en||(!hasCJK(row.name||'')?row.name:this.t('originLabelUnavailable'));}
 address(row){return this.state.lang==='zh'?row?.address||'':row?.address_en||(!hasCJK(row?.address||'')?row?.address||'':this.t('originAddressUnavailable'));}
 panel(){
  if(!this.open||this.state.trip?.status!=='PLANNED')return '';
  const t=this.t,first=this.state.trip.active_route.ordered_pois[0].poi_id,lang=this.state.lang;
  return smartStart({lang,ready:this.startReady?.(),location:button(t('useGps'),'nav-gps','secondary'),
   search:button(lang==='zh'?'搜索其他出发点':'Search another starting point','nav-search-toggle','secondary',`aria-expanded="${!!this.searchOpen}"`),
   expanded:this.searchOpen,form:`<form id="origin-search"><label class="field-label">${e(t('searchOrigin'))}<input id="origin-query" value="${e(this.query||'')}" maxlength="100"></label><button class="button secondary" ${this.searchBusy?'disabled':''}>${e(t('search'))}</button></form><div class="origin-results">${(this.searchResults||[]).map((r,i)=>`<button type="button" class="origin-result" data-action="nav-search-result" data-value="${i}"><strong>${e(this.label(r))}</strong><span>${e(this.address(r))}</span></button>`).join('')}</div>`,
   link:amapDirections(this.origin,this.point(first),this.name(first),this.guidance?.mode),
   status:this.busy?`<p role="status">${e(t('guidanceLoading'))}</p>`:this.error?`<p role="alert">${e(t(this.error))}</p>`:'',
   arrival:`<p class="start-location-note" role="status">${e(t(this.startStatus?.()||'startNeedsLocation'))}</p>${button(t('startWalk'),'start','primary',this.busy?'disabled':'')}${button(t('imHere'),'manual-start','secondary')}`});
 }
 mapPanel(){const r=this.guidance,t=this.t;return `<div class="map-guidance-ui">${this.pickPoint?`<p role="status">${e(t('pickOnMapHint'))}</p>${button(t('cancel'),'nav-pick','secondary')}`:''}${r&&r.kind!=='start_access'&&!r.namedPreview?`<div class="guidance-compact-heading"><strong>${e(t(r.kind==='return_to_route'?'returnToRoute':'nearbyDetour'))}</strong><span>${e(this.metrics(r))}</span></div><p class="guidance-source">${e(t(this.originSource||'nearbyAnchorOrigin'))}</p><div class="guidance-buttons">${r.kind==='nearby_detour'?button(t('returnToRoute'),'nav-return','secondary'):''}${button(t('backToWalk'),'nav-back','secondary')}</div>`:''}${this.busy&&!this.open?`<p role="status">${e(t('guidanceLoading'))}</p>`:''}${this.error&&!this.open?`<p role="alert">${e(t(this.error))}</p>`:''}</div>`;}
}
