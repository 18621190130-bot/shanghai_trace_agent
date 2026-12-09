import {request} from './api.js';
import {ArrivalHistory,usablePosition} from './arrival-session.js';
import {escapeHTML as e,remaining} from './lib.js';
import {button} from './components.js';

// Arrival is an observation; only an explicit visit action completes a stop.
export class ArrivalController {
 constructor({state,t,name,render,focus}){
  Object.assign(this,{state,t,name,render,focus});
  this.history=new ArrivalHistory(localStorage);
  this.sequence=0;
 }
 sync(){
  const trip=this.state.trip;
  if(!trip){this.history=new ArrivalHistory(localStorage);return;}
  this.history.sync(trip);
 }
 arrived(id){
  this.sync();
  return this.history.records.some(r=>r.core_poi_id===id&&r.arrival_cycle===this.history.cycles[id]&&!r.skipped_status);
 }
 async observe(position, source=position?.source){
  const trip=this.state.trip,target=remaining(trip)[0];
  if(this.state.screen!=='route'||trip?.status!=='ACTIVE'||!target||this.arrived(target.poi_id))return;
  if(source!=='MANUAL'&&(source!=='GPS'||!usablePosition(position)))return;
  const sequence=++this.sequence;
  try{
   const result=await request('/api/arrival/check',{trip_id:trip.trip_id,revision:trip.state_revision,poi_id:target.poi_id,source,position});
   if(sequence!==this.sequence||this.state.trip?.trip_id!==trip.trip_id||this.state.trip.state_revision!==trip.state_revision)return;
   if(result.status==='ARRIVED'&&this.history.arrive(trip,source)){this.error=null;this.onArrival?.(target.poi_id,source);this.render();}
  }catch{
   if(source==='MANUAL'&&sequence===this.sequence){this.error='arrivalUnavailable';this.render();}
  }
 }
 controls(shared=false){
  const stop=remaining(this.state.trip)[0];
  if(!stop)return '';
  const found=this.arrived(stop.poi_id),t=this.t;
  const control=(label,action)=>shared?'<button class="button primary" type="button" data-mine="'+action+'">'+e(label)+'</button>':
   button(label,action==='complete-classic'?'complete':'arrive-manual','primary','data-value="'+e(stop.poi_id)+'"');
  return '<div class="walk-section-actions">'+(found
   ?'<small>'+e(this.name(stop.poi_id))+'</small>'+control(t('markVisited'),'complete-classic')
   :control(t('imHere'),'arrive-classic'))+
   (this.error?'<small role="status">'+e(t(this.error))+'</small>':'')+'</div>';
 }
 historyList(){
  this.sync();
  const t=this.t,records=this.history.records;
  const rows=records.map(r=>'<button class="history-place" data-action="arrival-history-place" data-value="'+e(r.core_poi_id)+'"><span>'+
    String(r.ordinal).padStart(2,'0')+' · '+e(this.name(r.core_poi_id)||r.stop?.[this.state.lang==='en'?'name_en':'name_zh'])+
    '</span><small>'+e(t(r.visited_status?'visitedLabel':r.skipped_status?'skipped':'arrivalReached'))+'</small></button>');
  return '<details class="arrived-history" '+(this.historyExpanded?'open':'')+'><summary>'+e(t('arrivedPlaces'))+' <span>'+records.length+
   '</span></summary>'+(rows.length?rows.join(''):'<p>'+e(t('noArrivals'))+'</p>')+'</details>';
 }
 mapHistory(){return '<div class="map-arrival-history">'+this.historyList()+'</div>';}
}
