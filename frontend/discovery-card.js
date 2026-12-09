// Count real foreground exposure; the walk clock may run at any speed.
export class DiscoveryCard {
 constructor(refresh, visibleMs=15000, report=()=>{}){
  this.refresh=refresh;this.visibleMs=visibleMs;this.visible=false;this.elapsed=0;this.total=0;this.report=report;
  this.visibility=()=>{this.sync();if(document.hidden)this.record();};
  document.addEventListener('visibilitychange',this.visibility);
 }
 clock(){return performance.now();}
 sync(){
  const now=this.clock();
  if(this.since!=null){this.elapsed+=now-this.since;this.total+=now-this.since;}
  this.since=null;clearTimeout(this.timer);
  if(!this.visible||document.hidden||this.expanded===false||this.interacting||!this.card?.isConnected)return;
  const remaining=this.visibleMs-this.elapsed;
  if(remaining<=0){this.expanded=false;this.record();this.refresh();return;}
  this.since=now;this.timer=setTimeout(()=>this.sync(),remaining);
 }
 bind(card,id){
  if(this.card===card&&this.id===id)return;
  this.visible=false;this.sync();this.observer?.disconnect();
  if(id!==this.id){this.record();this.id=id;this.elapsed=0;this.total=0;this.expanded=true;}
  this.card=card;this.interacting=false;
  if(!card||!id||this.expanded===false||typeof IntersectionObserver==='undefined')return;
  const paused=()=>{this.interacting=this.hover||card.contains(document.activeElement)||!!this.pointer;this.sync();};
  this.pointer=false;this.hover=matchMedia('(hover: hover)').matches&&card.matches(':hover');
  card.onpointerenter=event=>{if(event.pointerType==='mouse'){this.hover=true;paused();}};
  card.onpointerleave=()=>{this.hover=false;this.pointer=false;paused();};
  card.onpointerdown=()=>{this.pointer=true;paused();};
  card.onpointerup=card.onpointercancel=card.onlostpointercapture=()=>{this.pointer=false;paused();};
  card.onfocusin=paused;card.onfocusout=()=>queueMicrotask(paused);
  this.observer=new IntersectionObserver(entries=>{
   if(this.card!==card)return;
   this.visible=entries.at(-1).intersectionRatio>=.5;paused();
  },{threshold:.5});
  this.observer.observe(card);
 }
 record(){if(this.walkId&&this.id&&this.total>=1)this.report(this.walkId,this.id,Math.round(this.total));}
 // Passing a location revokes its actions immediately. A card already being read
 // gets the remainder of its exposure as an archived notice, rather than disappearing.
 update(walkId,item,history={}){
  if(walkId!==this.walkId){
   this.bind(null,null);
   this.item=null;this.retired=false;this.walkId=walkId;
  }
  if(!walkId)return null;
  const archived=history[this.item?.node_id]?.status;
  const invalid=archived==='passed'||archived==='no_longer_on_route';
  if(this.item&&this.item.node_id!==item?.node_id&&invalid&&this.expanded!==false){
   if(this.retired||this.visible&&!document.hidden){
    this.retired=true;
    return {item:this.item,retired:true};
   }
  }
  this.item=item||null;this.retired=false;
  return this.item?{item:this.item,retired:false}:null;
 }
 reopen(){this.elapsed=0;this.expanded=true;this.refresh();}
}
