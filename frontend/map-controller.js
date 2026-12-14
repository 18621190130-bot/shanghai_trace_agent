import {routeChevrons} from './map-layers.js';
import {forwardCenter,rotateOffset} from './walk-camera.js';
import {userSymbol,updateUserSymbol} from './user-location-marker.js';
import {serviceIcon,visibleServices} from './service-markers.js';
import {SDKMapController} from './amap-sdk.js';
import {project,unproject,escapeHTML as e,poiName} from './lib.js';
import {icon} from './components.js';
import {routeFitPoints,fitRouteViewport} from './map-fit.js';
export class MapController {
 constructor(host,{stops=[],legs=[],nearby=[],catalogue=[],lang='en',t,live=false,jsKey='',userLocation=null,entrance=null,selected=null,onSelect,onHover,onLocate,viewport=null,guidance=null,discoveryPreview=[],pickPoint=false,onPoint,heading=null,mobileWalk=false,walkingMap=false,routePreview=false}) {
  if(jsKey)return new SDKMapController(host,{stops,legs,nearby,catalogue,lang,t,live,jsKey,userLocation,entrance,selected,onSelect,onHover,onLocate,viewport,guidance,discoveryPreview,pickPoint,onPoint,heading,mobileWalk,walkingMap,routePreview});
  if(lang==='en')live=false;
  Object.assign(this,{host,stops,legs,nearby,catalogue,lang,t,live,userLocation,entrance,selected,onSelect,onHover,onLocate,guidance,discoveryPreview,pickPoint,onPoint,heading,mobileWalk,walkingMap,routePreview});
  this.center=viewport?.center||[121.47,31.23];this.zoom=viewport?.zoom||13;this.failed=viewport?.failed||false;
  this.host.innerHTML=`<div class="map-surface" tabindex="0" role="region" aria-label="${e(t('map'))}"><img class="basemap" alt="" hidden><svg class="map-lines" aria-hidden="true"></svg><div class="map-markers"></div><div class="map-state" role="status"></div></div>
  <div class="map-top-label"><span class="map-dot"></span>${e(t('location'))}</div><div class="map-controls">${[['plus','zoomIn'],['minus','zoomOut'],['fit','fitRoute'],...(!routePreview?[['location','locate']]:[])].map(([ico,label])=>`<button aria-label="${e(t(label))}" title="${e(t(label))}" data-map="${ico}">${icon(ico)}</button>`).join('')}</div><div class="map-legend"><span></span>${e(t(legs.some(l=>l.status==='AVAILABLE')?'mapReal':'mapEstimate'))}</div><small class="map-attribution">${e(t('mapAttribution'))}</small>`;
  this.surface=host.querySelector('.map-surface');this.markerLayer=host.querySelector('.map-markers');this.img=host.querySelector('img');this.lines=host.querySelector('svg.map-lines');
  this.resize=new ResizeObserver(()=>{const width=this.width,height=this.height;this.measure();
   if(!width&&!viewport||this.routePreview&&(width!==this.width||height!==this.height))this.fit(false);
   else this.draw();this.loadBase();});this.resize.observe(host);
  host.querySelectorAll('[data-map]').forEach(b=>b.onclick=()=>{const a=b.dataset.map;if(a==='location')return this.onLocate?.();if(a==='fit')this.fit();else {this.zoom=Math.max(10,Math.min(17,this.zoom+(a==='plus'?1:-1)));this.draw();this.loadBase();}});
  this.surface.onpointerdown=event=>{if(event.target.closest('button'))return;if(this.pickPoint){const rect=this.surface.getBoundingClientRect(),c=project(...this.center,this.zoom),[dx,dy]=rotateOffset((event.clientX-rect.left)*this.width/rect.width-this.width/2,(event.clientY-rect.top)*this.height/rect.height-this.height/2,-(this.rotation||0)),p=unproject(c[0]+dx,c[1]+dy,this.zoom);this.onPoint?.({lng:p[0],lat:p[1],coordinate_system:'GCJ02'});return;}this.drag={x:event.clientX,y:event.clientY,center:project(...this.center,this.zoom)};this.surface.setPointerCapture(event.pointerId);};
  this.surface.onpointermove=event=>{if(!this.drag)return;const x=(event.clientX-this.drag.x)*this.width/host.clientWidth,y=(event.clientY-this.drag.y)*this.height/host.clientHeight;const [dx,dy]=rotateOffset(x,y,-(this.rotation||0));this.center=unproject(this.drag.center[0]-dx,this.drag.center[1]-dy,this.zoom);this.img.style.transform=`translate(${event.clientX-this.drag.x}px,${event.clientY-this.drag.y}px) rotate(${this.rotation||0}deg)`;this.draw();};
  this.surface.onpointerup=()=>{if(this.drag){this.drag=null;this.loadBase();}};
  this.surface.onpointercancel=()=>{this.drag=null;this.loadBase();};
  this.surface.onkeydown=event=>{const delta={ArrowLeft:[-90,0],ArrowRight:[90,0],ArrowUp:[0,-90],ArrowDown:[0,90]}[event.key];if(!delta)return;event.preventDefault();const c=project(...this.center,this.zoom);this.center=unproject(c[0]+delta[0],c[1]+delta[1],this.zoom);this.draw();this.loadBase();};
 }
 update(options){const old=JSON.stringify(this.guidance);Object.assign(this,options);this.measure();this.draw();if(!this.walkingMap&&this.guidance&&old!==JSON.stringify(this.guidance)){const r=this.guidance;if(!r.origin||!r.destination)return;this.center=[(r.origin.lng+r.destination.lng)/2,(r.origin.lat+r.destination.lat)/2];for(let z=16;z>=10;z--){const a=project(r.origin.lng,r.origin.lat,z),b=project(r.destination.lng,r.destination.lat,z);this.zoom=z;if(Math.abs(a[0]-b[0])<this.width*.6&&Math.abs(a[1]-b[1])<this.height*.6)break;}this.draw();this.loadBase();}}
 measure(){this.width=Math.max(100,Math.min(1024,this.host.clientWidth));this.height=Math.max(100,Math.min(1024,this.host.clientHeight));}
 points(){return this.stops.map((s,i)=>{const p=this.catalogue.find(p=>p.id===s.poi_id);const coords=s.estimated_coordinates||p?.coordinates;return coords?{id:s.poi_id,coords:[coords[1],coords[0]],number:i+1,name:poiName(p||s,this.lang)}:null;}).filter(Boolean);}
 followPoint(point,initial,bearing){
  if(this.drag||!this.width)return false;
  if(initial)this.zoom=18;
  this.rotation=-(bearing??0);
  this.center=forwardCenter(point,bearing,this.height,this.zoom);
  this.alignBase();
  this.draw();return true;
 }
 alignBase(){
  // Reproject the cached static image. GPS ticks must not request paid static maps.
  if(this.baseView){
   const [x,y]=this.pos(this.baseView.center);
   this.img.style.transform='translate('+(x-this.width/2)+'px,'+(y-this.height/2)+'px) rotate('+this.rotation+'deg) scale('+2**(this.zoom-this.baseView.zoom)+')';
  }
 }
 fit(load=true){
  const extra=['route_proposal','start_access'].includes(this.guidance?.kind)?this.guidance.segments:[];
  const points=routeFitPoints(this.stops,this.catalogue,this.legs,extra);
  this.fitPoints(points,load);
 }
 fitPoints(points,load=true){
  this.measure();const view=fitRouteViewport(points.map(p=>Array.isArray(p)?p:[p.lng,p.lat]),this.width,this.height);if(!view)return;
  Object.assign(this,view);
  this.draw();if(load)this.loadBase();
 }
 pos(point){const c=project(...this.center,this.zoom),p=project(...(Array.isArray(point)?point:[point.lng,point.lat]),this.zoom);const [x,y]=rotateOffset(p[0]-c[0],p[1]-c[1],this.rotation||0);return [x+this.width/2,y+this.height/2];}
 draw(){if(!this.width)return;this.lines.setAttribute('viewBox',`0 0 ${this.width} ${this.height}`);this.lines.setAttribute('preserveAspectRatio','none');
  if(this.routePreview)this.host.querySelector('.map-legend').innerHTML=`<span></span>${e(this.t(this.legs.length&&this.legs.every(l=>l.status==='AVAILABLE')?'mapReal':'mapEstimate'))}`;
  this.lines.innerHTML=this.legs.map(leg=>{let points=leg.status==='AVAILABLE'?leg.polyline:null;const fallback=!points?.length;if(fallback&&leg.origin&&leg.destination)points=[[leg.origin.lng,leg.origin.lat],[leg.destination.lng,leg.destination.lat]];
    if(!points?.length)return '';
    const line=points.map(p=>this.pos(p));
    const arrows=fallback?'':routeChevrons(line).map(a=>`M${a.join(' L')}`).join(' ');
    return `<polyline points="${line.join(' ')}" class="route-line ${fallback?'estimated':''} ${leg.to_poi_id===this.selected?'selected':''}"/>${arrows?`<path d="${arrows}" fill="none" stroke="white" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"/>`:''}`;}).join('');
  if(this.guidance?.availability==='AVAILABLE')this.lines.innerHTML+=this.guidance.segments.filter(s=>s.polyline?.length).map(s=>`<polyline class="guidance-line ${this.guidance.kind}" points="${s.polyline.map(p=>this.pos(p).join(',')).join(' ')}"/>`).join('');
  this.lines.innerHTML+=(this.discoveryPreview||[]).filter(s=>s.polyline?.length).map(s=>`<polyline class="guidance-line discovery_preview" points="${s.polyline.map(p=>this.pos(p).join(',')).join(' ')}"/>`).join('');
  const points=[...this.points(),...(this.entrance?[{id:'__entrance__',coords:[this.entrance.lng,this.entrance.lat],name:this.entrance.label,entrance:true}]:[]),...(this.userLocation?[{id:'__user__',coords:[this.userLocation.lng,this.userLocation.lat],name:this.t('yourLocation'),user:true}]:[]),...(this.guidance?.destination?[{id:'__guidance__',coords:[this.guidance.destination.lng,this.guidance.destination.lat],name:this.guidance.service?.name||this.t('directions'),service:true,guidance:true,category:this.guidance.service?.primary_category}]:[]),...visibleServices(this.nearby,this.guidance).filter(p=>p.location).map(p=>({id:p.service_poi_id,coords:[p.location.lng,p.location.lat],name:p.name,service:true,category:p.primary_category}))];
  const existing=new Map([...this.markerLayer.querySelectorAll('[data-marker]')].map(b=>[b.dataset.marker,b]));
  for(const p of points){const [x,y]=this.pos(p.coords);let b=existing.get(p.id);existing.delete(p.id);
   if(!b){b=document.createElement('button');b.dataset.marker=p.id;this.markerLayer.append(b);}
   b.className=`route-marker ${p.service?'service-marker':''} ${p.guidance?'guidance-service':''} ${p.user?'user-marker':''} ${p.entrance?'entrance-marker':''} ${p.id===this.selected?'selected':''}`;
   b.style.left=`${x/this.width*100}%`;b.style.top=`${y/this.height*100}%`;b.setAttribute('aria-label',`${p.number||''} ${p.name}`);b.setAttribute('aria-pressed',String(p.id===this.selected));
   const html=(p.user?userSymbol():`<span>${p.entrance?'↳':p.service?serviceIcon(p.category):String(p.number).padStart(2,'0')}</span>`)+`<span class="marker-label">${e(p.name)}</span>`;
   if(b.dataset.content!==html){b.innerHTML=html;b.dataset.content=html;}
   if(p.user)updateUserSymbol(b,Number.isFinite(this.heading)?this.heading+(this.rotation||0):null);
  }
  for(const b of existing.values())b.remove();
  this.markerLayer.querySelectorAll('button').forEach(b=>{b.onclick=()=>{if(b.dataset.marker!=='__user__')this.onSelect?.(b.dataset.marker);};b.onmouseenter=b.onfocus=()=>this.onHover?.(b.dataset.marker);b.onmouseleave=b.onblur=()=>this.onHover?.(null);});
 }
 highlight(id){this.markerLayer.querySelectorAll('[data-marker]').forEach(b=>b.classList.toggle('hovered',b.dataset.marker===id));}
 focus(id){const p=(id==='__entrance__'&&this.entrance?{coords:[this.entrance.lng,this.entrance.lat]}:null)||(id==='__user__'&&this.userLocation?{coords:[this.userLocation.lng,this.userLocation.lat]}:null)||this.points().find(p=>p.id===id)||this.nearby.map(p=>({id:p.service_poi_id,coords:[p.location.lng,p.location.lat]})).find(p=>p.id===id);if(p){this.center=p.coords;this.zoom=Math.max(15,this.zoom);this.selected=id;this.draw();this.loadBase();}}
 unavailable(){const status=this.host.querySelector('.map-state');status.textContent=this.t(this.lang==='en'?'englishMapUnavailable':'mapUnavailable');if(this.live){const retry=document.createElement('button');retry.textContent=this.t('retry');retry.className='map-retry';retry.onclick=()=>{this.failed=false;this.lastQuery=null;this.loadBase();};status.append(retry);}}
 loadBase(){clearTimeout(this.timer);if(this.destroyed)return;if(!this.live||this.failed){this.unavailable();return;}
  this.timer=setTimeout(async()=>{if(this.destroyed)return;this.center=[Math.max(120,Math.min(123,this.center[0])),Math.max(30,Math.min(32,this.center[1]))];const query=new URLSearchParams({lng:this.center[0].toFixed(6),lat:this.center[1].toFixed(6),zoom:this.zoom,width:Math.round(this.width),height:Math.round(this.height)}).toString();if(query===this.lastQuery)return;this.lastQuery=query;
   const view={center:this.center,zoom:this.zoom};this.abort?.abort();this.abort=new AbortController();this.img.hidden=true;this.host.querySelector('.map-state').textContent=this.t('mapLoading');
   try{const response=await fetch(`/api/map?${query}`,{signal:this.abort.signal});if(!response.ok)throw Error();const blob=await response.blob();if(this.destroyed)return;URL.revokeObjectURL(this.imageUrl);this.imageUrl=URL.createObjectURL(blob);this.img.src=this.imageUrl;this.img.hidden=false;this.baseView=view;this.img.style.transform='';if(this.walkingMap)this.alignBase();this.host.querySelector('.map-state').textContent='';}
   catch(error){if(error.name==='AbortError')return;this.failed=true;this.img.hidden=true;this.img.style.transform='';this.unavailable();}
  },250);
 }
 getViewport(){return {center:this.center,zoom:this.zoom,failed:this.failed};}
 destroy(){this.destroyed=true;clearTimeout(this.timer);this.abort?.abort();this.resize.disconnect();URL.revokeObjectURL(this.imageUrl);}
}
