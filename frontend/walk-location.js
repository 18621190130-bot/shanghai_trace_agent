import {request} from './api.js';
import {BrowserLocationProvider} from './arrival-session.js';
import {escapeHTML as e} from './lib.js';

export function distanceTo(a,b){if(!a||!b)return Infinity;const rad=Math.PI/180,dlat=(b.lat-a.lat)*rad,dlng=(b.lng-a.lng)*rad;const h=Math.sin(dlat/2)**2+Math.cos(a.lat*rad)*Math.cos(b.lat*rad)*Math.sin(dlng/2)**2;return 6371000*2*Math.atan2(Math.sqrt(h),Math.sqrt(Math.max(0,1-h)));}
export function startProximity(position,target,now=Date.now()){
 if(!position||![position.lat,position.lng,position.accuracy,position.timestamp].every(Number.isFinite)||position.coordinate_system!=='GCJ02'||position.accuracy<0||position.accuracy>50||now-position.timestamp>30000||now-position.timestamp< -5000)return 'startNeedsLocation';
 return distanceTo(position,target)<=80?'readyToStart':'startNotThere';
}
// One location owner for planning and arrival; mode changes invalidate in-flight fixes.
export class WalkLocationController {
 constructor({state,navigation,arrivals,render,focus,t,onFix}){Object.assign(this,{state,navigation,arrivals,render,focus,t,onFix});this.browser=new BrowserLocationProvider();this.epoch=0;this.sequence=0;}
 target(){return this.navigation.point(this.state.trip?.active_route.ordered_pois[0]?.poi_id);}
 status(){return startProximity(this.state.userLocation,this.target());}
 ready(){return this.status()==='readyToStart';}
 sync(){const trip=this.state.trip,enabled=this.state.screen==='route'&&['PLANNED','ACTIVE'].includes(trip?.status);
  if(!enabled){this.stop();this.entry=null;return;}
  if(this.entry!==trip.trip_id){this.stop();this.entry=trip.trip_id;this.navigation.headingTracker?.enable();this.initialized=false;this.state.userLocation=null;if(trip.status==='PLANNED')this.navigation.open=true;}
  if(this.navigation.headingTracker?.permissionState==='granted'&&!this.navigation.headingTracker.enabled)this.navigation.headingTracker.enable();
  if(trip.status==='PLANNED')this.navigation.open=true;
  const ready=trip.status==='PLANNED'&&this.ready();if(ready&&!this.wasReady)queueMicrotask(()=>globalThis.document?.querySelector('.start-ready')?.scrollIntoView({block:'nearest'}));this.wasReady=ready;
  if(!this.watching){this.watching=true;const token=this.epoch;queueMicrotask(()=>{if(token!==this.epoch||!this.watching)return;this.browser.start(p=>this.receive(p,token),error=>{if(token!==this.epoch)return;this.sequence++;this.error=({gpsDenied:'walkGpsDenied',gpsTimeout:'walkGpsTimeout',gpsUnavailable:'walkGpsUnavailable'})[error]||error;this.state.userLocation=null;this.render();});});}
 }
 stop(){this.epoch++;this.sequence++;this.browser.stop();this.watching=false;clearTimeout(this.expiry);}
 retry(){this.stop();this.error=null;this.initialized=false;this.render();}
 async receive(p,token=this.epoch){if(token!==this.epoch||p.source!=='GPS')return;
  if(![p.latitude,p.longitude,p.accuracy,p.timestamp].every(Number.isFinite)||p.accuracy<0||p.accuracy>5000||Date.now()-p.timestamp>30000||Date.now()-p.timestamp< -5000){this.sequence++;this.error='gpsLowQuality';this.state.userLocation=null;this.render();return;}
  const seq=++this.sequence;
  try{const loc=p.coordinate_system==='GCJ02'?{lat:p.latitude,lng:p.longitude,coordinate_system:'GCJ02'}:
   (await request('/api/guidance/location',{location:{lat:p.latitude,lng:p.longitude,coordinate_system:'WGS84'}})).location;
   if(token!==this.epoch||seq!==this.sequence)return;
   this.error=null;this.state.userLocation={...loc,accuracy:p.accuracy,timestamp:p.timestamp,heading:p.heading,source:p.source};this.onFix?.(this.state.userLocation);
   clearTimeout(this.expiry);this.expiry=setTimeout(()=>{if(token===this.epoch)this.render();},31000);
   if(this.state.trip.status==='ACTIVE'){this.render();if(p.accuracy<=50)await this.arrivals.observe(p);return;}
   if(!this.initialized){this.initialized=true;const n=this.navigation,trip=this.state.trip,stops=(trip.direction_lock?trip.active_route:trip.original_route).ordered_pois,nearOriginal=startProximity(this.state.userLocation,n.point(stops[0].poi_id))==='readyToStart',nearReverse=!trip.direction_lock&&startProximity(this.state.userLocation,n.point(stops.at(-1).poi_id))==='readyToStart';
    if(nearOriginal||nearReverse){n.origin=loc;n.originLabel={kind:'gps'};const desired=nearOriginal?'original':'reverse',current=this.state.trip.active_route.ordered_pois[0].poi_id===stops[0].poi_id?'original':'reverse';if(desired!==current){n.busy=true;await n.applyDirection(desired,++n.epoch);}else this.render();}
    else if(!n.origin)await n.setOrigin(loc,{kind:'gps'});else this.render();
   }else this.render();
  }catch(err){if(token!==this.epoch||seq!==this.sequence)return;this.error=err.code==='location_outside'?'locationOutside':'gpsUnavailable';this.state.userLocation=null;this.render();}
 }
 panel(){return '<div class="map-location-tools">'+(this.error?'<p role="alert">'+e(this.t(this.error))+'</p>':!this.state.userLocation?'<p role="status">'+e(this.t('startNeedsLocation'))+'</p>':'')+'</div>';}
}
