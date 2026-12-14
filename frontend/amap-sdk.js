import {forwardCenter} from './walk-camera.js';
import {userSymbol,updateUserSymbol} from './user-location-marker.js';
import {serviceIcon,visibleServices} from './service-markers.js';
import {MapLayers,routeStyle,auxiliaryStyle,routeChevrons} from './map-layers.js';
import {escapeHTML as e,poiName,project,unproject} from './lib.js';
import {icon} from './components.js';
import {fitRouteViewport} from './map-fit.js';
// AMap 1.x may replace path entries with LngLat objects. Never hand it domain arrays.
export function sdkPath(points){return (points||[]).map(p=>Array.isArray(p)?[p[0],p[1]]:[p.lng,p.lat]);}
let sdkPromise;
function loadSDK(key){
 if(window.AMap)return Promise.resolve(window.AMap);
 if(!sdkPromise)sdkPromise=new Promise((resolve,reject)=>{
  window._AMapSecurityConfig={serviceHost:`${location.origin}/_AMapService`};
  const script=document.createElement('script');
  script.src=`https://webapi.amap.com/maps?v=1.4.15&key=${encodeURIComponent(key)}`;
  script.onload=()=>window.AMap?resolve(window.AMap):reject(Error('map_sdk_unavailable'));
  script.onerror=()=>reject(Error('map_sdk_unavailable'));document.head.append(script);
 }).catch(error=>{sdkPromise=null;throw error;});
 return sdkPromise;
}
export class SDKMapController {
 constructor(host,options){this.host=host;this.markers=new Map();Object.assign(this,options);this.viewport=options.viewport?.provider==='sdk'?options.viewport:null;this.initEpoch=0;this.mount();}
 mount(){this.ready=false;const host=this.host;delete host.dataset.mapReady;
  host.innerHTML=`<div class="sdk-map" role="region" aria-label="${e(this.t('map'))}"></div><div class="map-state" role="status">${e(this.t('mapLoading'))}</div><div class="map-controls">${[['plus','zoomIn'],['minus','zoomOut'],['fit','fitRoute'],...(!this.routePreview?[['location','locate']]:[])].map(([ico,label])=>`<button data-map="${ico}" aria-label="${e(this.t(label))}">${icon(ico)}</button>`).join('')}</div><div class="map-legend"></div>`;
  host.querySelectorAll('[data-map]').forEach(b=>b.onclick=()=>{const a=b.dataset.map;if(a==='location')return this.onLocate?.();if(!this.map)return;if(a==='fit')this.fit();else this.map.setZoom(this.map.getZoom()+(a==='plus'?1:-1));});this.init();
 }
 async init(){const epoch=++this.initEpoch;clearTimeout(this.readyTimer);this.readyTimer=setTimeout(()=>this.useFallback(epoch),15000);try{this.AMap=await loadSDK(this.jsKey);if(this.destroyed||epoch!==this.initEpoch)return;
  this.map=new this.AMap.Map(this.host.querySelector('.sdk-map'),{viewMode:this.mobileWalk?'3D':'2D',...(this.mobileWalk?{rotateEnable:true,pitchEnable:false,dragEnable:true,touchZoom:true,zoomEnable:true,showBuildingBlock:false}:{}),lang:this.lang==='en'?'en':'zh_cn',zoom:this.viewport?.zoom||14,center:this.viewport?.center||[121.47,31.23],resizeEnable:true,showLabel:true,keyboardEnable:true});
  this.resizeObserver=new ResizeObserver(()=>{if(this.host.isConnected){this.map?.resize?.();window.dispatchEvent(new Event('resize'));
    const size=this.host.clientWidth+':'+this.host.clientHeight;if(this.routePreview&&this.previewSize!==size){this.previewSize=size;this.fit();}
  }});this.resizeObserver.observe(this.host);
  this.layers=new MapLayers(this.map);this.map.on('click',event=>{if(this.pickPoint)this.onPoint?.({lat:event.lnglat.getLat(),lng:event.lnglat.getLng(),coordinate_system:'GCJ02'});});
  this.map.on('zoomend',()=>this.drawDirections());
  this.map.on('rotatechange',()=>this.updateBearing());
  this.map.on('dragstart',()=>this.onDrag?.());
  this.map.on('complete',()=>{if(!this.destroyed&&epoch===this.initEpoch){clearTimeout(this.readyTimer);const first=!this.ready;this.ready=true;this.host.querySelector('.map-state').textContent='';this.host.dataset.mapReady='true';this.localizeCredits();if(first){this.update(this);if(!this.viewport||this.pendingFit)this.fit();if(this.pendingFocus)this.focus(this.pendingFocus);if(this.pendingPoints)this.fitPoints(this.pendingPoints);this.onReady?.();}}});
  // Overlay updates wait for the SDK's first complete event.
 }catch{this.useFallback(epoch);}}
 async useFallback(epoch){
  if(this.destroyed||epoch!==this.initEpoch)return;clearTimeout(this.readyTimer);this.initEpoch++;
  const viewport=this.getViewport();this.resizeObserver?.disconnect();this.layers?.destroy();this.map?.destroy();this.map=null;if(!window.AMap)sdkPromise=null;
  try{const {MapController}=await import('./map-controller.js');if(this.destroyed)return;
   const widgets=[...this.host.querySelectorAll('.map-overlay-stack,.map-location-tools')];
   this.fallback=new MapController(this.host,{...this,jsKey:'',live:false,viewport:this.routePreview?null:viewport});this.fallback.unavailable=()=>{this.host.querySelector('.map-state').textContent=this.t('mapFallback');};this.host.append(...widgets);this.host.dataset.mapReady='fallback';this.onReady?.();
   const retry=document.createElement('button');retry.className='sdk-retry';retry.textContent=this.t('retryMap');retry.onclick=()=>{const widgets=[...this.host.querySelectorAll('.map-overlay-stack,.map-location-tools')];this.viewport=this.fallback.getViewport();this.fallback.destroy();this.fallback=null;this.mount();this.host.append(...widgets);};this.host.append(retry);
  }catch{if(!this.destroyed)this.host.querySelector('.map-state').textContent=this.t('mapUnavailable');}
 }
 update(options){Object.assign(this,options);if(this.fallback)return this.fallback.update({...options,live:false,jsKey:''});if(!this.map||!this.ready)return;const A=this.AMap;
  // The rotating mobile renderer does not consistently draw native showDir.
  this.customDirections=this.mobileWalk||!!(this.routePreview&&globalThis.matchMedia?.('(max-width:760px), (max-width:1024px) and (pointer:coarse)').matches);
  this.layers.replace('main',JSON.stringify([this.legs,this.customDirections]),()=>this.legs.flatMap(leg=>{const live=leg.status==='AVAILABLE'&&leg.polyline?.length;const path=live?leg.polyline:leg.origin&&leg.destination?[[leg.origin.lng,leg.origin.lat],[leg.destination.lng,leg.destination.lat]]:null;return path?[new A.Polyline({...routeStyle,path:sdkPath(path),strokeStyle:live?'solid':'dashed',showDir:!!live&&!this.customDirections,strokeOpacity:live?1:.45})]:[];}));
  this.drawDirections();
  const points=this.stops.map((s,i)=>{const p=this.catalogue.find(p=>p.id===s.poi_id),c=s.estimated_coordinates||p?.coordinates;return c?{id:s.poi_id,position:[c[1],c[0]],name:poiName(p||s,this.lang),label:String(i+1).padStart(2,'0'),end:i===this.stops.length-1}:null;}).filter(Boolean);
  points.push(...visibleServices(this.nearby,this.guidance).filter(p=>p.location).map(p=>({id:p.service_poi_id,position:[p.location.lng,p.location.lat],name:p.name,label:'',service:true,category:p.primary_category})));
  if(this.entrance)points.push({id:'__entrance__',position:[this.entrance.lng,this.entrance.lat],name:this.entrance.label,label:'↳',entrance:true});
  this.layers.replace('pois',JSON.stringify(points),()=>{this.markers.clear();return points.map(p=>this.marker(p));});
  this.updateUser();
  for(const kind of ['start_access','nearby_detour']){const r=this.guidance?.kind===kind||kind==='nearby_detour'&&this.guidance?.kind==='return_to_route'?this.guidance:null;
   const changed=this.layers.replace(kind,JSON.stringify(r),()=>!r||r.availability!=='AVAILABLE'?[]:[...r.segments.map(s=>new A.Polyline({...auxiliaryStyle(kind),path:sdkPath(s.polyline),strokeStyle:kind==='nearby_detour'||s.kind==='walking'&&r.mode==='transit'?'dashed':'solid'})),new A.Marker({position:[r.destination.lng,r.destination.lat],content:`<span class="guidance-target ${kind}" aria-label="${e(r.service?.name||this.t('directions'))}">${r.service?serviceIcon(r.service.primary_category):'↳'}</span>`,zIndex:135}),new A.Marker({position:[r.origin.lng,r.origin.lat],content:`<span class="guidance-origin ${kind}">○</span>`,zIndex:130})]);
   if(changed&&r&&!this.walkingMap)this.map.setFitView([...this.layers.objects('main'),...this.layers.objects(kind)],false,[80,65,100,65],17);
  }
  const proposal=this.guidance?.kind==='route_proposal'?this.guidance.segments:null;
  this.layers.replace('route_proposal',JSON.stringify(proposal),()=>proposal?.map(leg=>new A.Polyline({
   ...auxiliaryStyle('nearby_detour'),strokeColor:'#996a2d',path:sdkPath(leg.polyline),showDir:true}))||[]);
  const discovery=this.discoveryPreview||[];
  this.layers.replace('discovery_preview',JSON.stringify(discovery),()=>discovery.filter(leg=>leg.polyline?.length).map(leg=>new A.Polyline({
   ...auxiliaryStyle('nearby_detour'),strokeWeight:4,strokeOpacity:.85,zIndex:46,showDir:false,path:sdkPath(leg.polyline)})));
  for(const [id,{b}] of this.markers)b.classList.toggle('selected',id===this.selected);
  this.host.classList.toggle('picking-origin',!!this.pickPoint);
  this.host.querySelector('.map-legend').innerHTML=`<i class="legend-main"></i>${e(this.t('yourWalk'))} ${this.guidance?`<i class="legend-${proposal?'proposal':this.guidance.kind==='start_access'?'access':'detour'}"></i>${e(this.t(proposal?'routeProposal':this.guidance.kind==='start_access'?'gettingThere':'nearbyDetour'))}`:''}${this.legs.some(l=>l.status!=='AVAILABLE')?` · ${e(this.t('approximate'))}`:''}`;
 }
 drawDirections(){
  if(!this.ready||!this.map||this.destroyed)return;
  if(!this.customDirections){this.layers.clear('directions');return;}
  // Project once per zoom, then let the SDK pan and rotate the white strokes
  // with the main line. Keep them below completed progress and access routes.
  const z=this.map.getZoom()-1;
  const paths=this.legs.filter(l=>l.status==='AVAILABLE'&&l.polyline?.length>1).map(l=>l.polyline);
  this.layers.replace('directions',JSON.stringify([z,paths]),()=>{
   const lines=paths.map(path=>sdkPath(path).map(([x,y])=>project(x,y,z)));
   const length=lines.reduce((sum,line)=>sum+line.reduce((d,[x,y],i)=>i?d+Math.hypot(x-line[i-1][0],y-line[i-1][1]):d,0),0);
   const spacing=Math.max(46,length/240);
   return lines.flatMap(line=>routeChevrons(line,spacing).map(arrow=>new this.AMap.Polyline({
    path:arrow.map(([x,y])=>unproject(x,y,z)),strokeColor:'#fff',strokeWeight:2,
    strokeOpacity:1,lineCap:'round',lineJoin:'round',showDir:false,bubble:true,zIndex:46
   })));
  });
 }
 updateUser(){const user=this.userLocation,A=this.AMap;
  if(!user){this.layers.clear('user');this.layers.clear('accuracy');this.userOverlay=null;this.accuracyCircle=null;this.userPosition=null;this.markers.delete('__user__');return;}
  this.layers.replace('user','visible',()=>{const marker=this.marker({id:'__user__',position:[user.lng,user.lat],name:this.t('yourLocation'),label:'',user:true});this.userOverlay=this.markers.get('__user__');return [marker];});
  const point=[user.lng,user.lat],moved=!this.userPosition||this.userPosition[0]!==point[0]||this.userPosition[1]!==point[1];
  if(moved)this.userOverlay.marker.setPosition?.(point);
  this.markers.set('__user__',this.userOverlay);this.updateBearing();
  if(Number.isFinite(user.accuracy)&&user.accuracy>0&&user.accuracy<=50){
   this.layers.replace('accuracy','visible',()=>{this.accuracyCircle=new A.Circle({center:point,radius:user.accuracy,fillColor:'#C9AAD6',fillOpacity:.08,strokeOpacity:0,zIndex:60});return [this.accuracyCircle];});
   if(moved)this.accuracyCircle.setCenter?.(point);
   if(this.userAccuracy!==user.accuracy)this.accuracyCircle.setRadius?.(user.accuracy);
  }else{this.layers.clear('accuracy');this.accuracyCircle=null;}
  this.userPosition=point;this.userAccuracy=user.accuracy;
 }
 marker(p){const b=document.createElement('button');b.className=`route-marker ${p.service?'service-marker':''} ${p.entrance?'entrance-marker':''} ${p.user?'user-marker':''} ${p.end?'end-marker':''}`;b.dataset.marker=p.id;b.setAttribute('aria-label',`${p.label} ${p.name}`);b.innerHTML=(p.user?userSymbol():`<span>${p.service?serviceIcon(p.category):e(p.label)}</span>`)+`<span class="marker-label">${e(p.name)}</span>`;if(p.user)updateUserSymbol(b,this.heading);b.onclick=event=>{event.stopPropagation();if(!p.user)this.onSelect?.(p.id);};b.onmouseenter=b.onfocus=()=>this.onHover?.(p.id);b.onmouseleave=b.onblur=()=>this.onHover?.(null);const marker=new this.AMap.Marker({position:p.position,content:b,anchor:'center',zIndex:p.user?150:p.service?115:120});this.markers.set(p.id,{marker,b});return marker;}
 localizeCredits(){if(this.lang!=='en')return;const logo=this.host.querySelector('.amap-logo');if(logo){logo.textContent='AMap';logo.setAttribute('aria-label','AMap');logo.title='AMap';}const code=this.host.querySelector('.amap-mcode');if(code)code.textContent=code.textContent.replace('号','');}
 updateBearing(){
  if(!this.userOverlay)return;
  const rotation=this.map.getRotation?.()??this.rotation??0;
  updateUserSymbol(this.userOverlay.b,Number.isFinite(this.heading)?this.heading+rotation:null);
 }
 isCentered(){
  if(!this.followCenter)return false;
  const [lng,lat]=this.followCenter;
  if(!this.map||!this.ready)return true;
  const center=this.map.getCenter();
  return Math.abs(center.lng-lng)<0.00003&&Math.abs(center.lat-lat)<0.00003;
 }
 followPoint(point,initial,bearing){
  if(this.fallback)return this.fallback.followPoint(point,initial,bearing);
  if(!this.ready||!this.map)return false;
  const zoom=initial?18:this.map.getZoom();
  // AMap uses 256px tiles and clockwise map rotation. Our projection uses 512px.
  if(this.map.setRotation){
   const rotation=(360-(bearing??0))%360;
   if(initial||this.map.getRotation?.()!==rotation)this.map.setRotation(rotation);
   this.rotation=rotation;
   point=forwardCenter(point,bearing,this.host.clientHeight,zoom-1);
   this.updateBearing();
  }
  this.followCenter=point;
  if(initial)this.map.setZoomAndCenter(zoom,point,true);
  else if(this.map.setCenter)this.map.setCenter(point,false,250);
  else this.map.setZoomAndCenter(this.map.getZoom(),point,false,250);
  return true;
 }
 fit(){if(this.fallback)return this.fallback.fit();if(!this.map||!this.ready){this.pendingFit=true;return;}
  const ids=new Set(this.stops.map(s=>s.poi_id));
  const markers=this.routePreview?[...this.markers].filter(([id])=>ids.has(id)).map(([,item])=>item.marker):this.layers.objects('pois');
  const objects=[...this.layers.objects('main'),...markers,...this.layers.objects('route_proposal')];
  if(!objects.length)return;
  const x=Math.max(22,Math.min(70,this.host.clientWidth*.12)),y=Math.max(20,Math.min(70,this.host.clientHeight*.12));
  this.map.setFitView(objects,false,[y,x,y,x],17);this.pendingFit=false;}
 fitPoints(points){if(this.fallback)return this.fallback.fitPoints(points);if(!this.map||!this.ready){this.pendingPoints=points;return;}
  const view=fitRouteViewport(sdkPath(points),this.host.clientWidth,this.host.clientHeight);if(view)this.map.setZoomAndCenter(view.zoom,view.center);this.pendingPoints=null;}
 highlight(id){if(this.fallback)return this.fallback.highlight(id);for(const [key,{b}] of this.markers)b.classList.toggle('hovered',key===id);}
 focus(id){if(this.fallback)return this.fallback.focus(id);const item=this.markers.get(id);if(!item){this.pendingFocus=id;return;}this.map.setZoomAndCenter(Math.max(15,this.map.getZoom()),item.marker.getPosition());}
 getViewport(){if(this.fallback)return this.fallback.getViewport();const c=this.map?.getCenter();return c?{provider:'sdk',center:[c.lng,c.lat],zoom:this.map.getZoom()}:this.viewport;}
 destroy(){this.destroyed=true;this.initEpoch++;clearTimeout(this.readyTimer);this.fallback?.destroy();this.resizeObserver?.disconnect();this.layers?.destroy();this.map?.destroy();}
}
