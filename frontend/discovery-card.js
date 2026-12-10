// Count real foreground exposure; the walk clock may run at any speed.
export class DiscoveryCard {
 constructor(refresh, visibleMs=15000, report=()=>{},onInteraction=()=>{}){
  this.refresh=refresh;this.visibleMs=visibleMs;this.visible=false;this.elapsed=0;this.total=0;this.report=report;
  this.onInteraction=onInteraction;this.memberTotals={};
  this.visibility=()=>{this.sync();if(document.hidden)this.record();this.onInteraction();};
  document.addEventListener('visibilitychange',this.visibility);
 }
 clock(){return performance.now();}
 sync(){
  const now=this.clock();
  if(this.since!=null){const dt=Math.max(0,now-this.since);this.elapsed+=dt;this.total+=dt;
   if(this.memberId)this.memberTotals[this.memberId]=(this.memberTotals[this.memberId]||0)+dt;}
  this.since=null;clearTimeout(this.timer);
  if(!this.visible||document.hidden||this.expanded===false||this.interacting||!this.card?.isConnected)return;
  const remaining=this.visibleMs-this.elapsed;
  if(remaining<=0){this.expanded=false;this.record();this.refresh();return;}
  this.since=now;this.timer=setTimeout(()=>this.sync(),remaining);
 }
 bind(card,id){
  if(this.card===card&&this.id===id)return;
  this.visible=false;this.sync();this.observer?.disconnect();
  if(this.card)this.record();
  if(id!==this.id){this.record();this.id=id;this.elapsed=0;this.total=0;this.expanded=true;this.memberId=null;this.memberTotals={};this.bundle=false;}
  this.card=card;this.setInteraction(false);this.scrolling=false;this.pointer=false;this.hover=false;
  if(!card||!id||this.expanded===false||typeof IntersectionObserver==='undefined')return;
  const paused=()=>{if(this.card!==card)return;this.setInteraction(this.hover||this.keyboardFocused()||!!this.pointer||!!this.scrolling);};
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
 setInteraction(value){
  const next=!!value,changed=next!==!!this.interacting;this.interacting=next;this.sync();
  if(changed){if(next)this.record();this.onInteraction();}
 }
 keyboardFocused(){const active=document.activeElement;return this.card?.contains(active)&&(active?.matches?.(':focus-visible')??true);}
 setScrolling(value){this.scrolling=!!value;this.setInteraction(this.scrolling||this.pointer||this.hover||this.keyboardFocused());}
 select(id){if(id===this.memberId)return;this.sync();this.record();this.memberId=id;}
 record(){if(!this.walkId||!this.id||this.total<1)return;
  const members=Object.fromEntries(Object.entries(this.memberTotals).map(([k,v])=>[k,Math.floor(v)]));
  const total=Math.floor(this.total),key=JSON.stringify([this.walkId,this.id,total,members]);
  if(key===this.lastReport||this.retryAt>this.clock())return;this.lastReport=key;
  const sent=this.report(this.walkId,this.id,total,members,this.bundle);
  sent?.catch?.(()=>{if(this.lastReport===key){this.lastReport=null;this.retryAt=this.clock()+5000;}});
 }
 update(walkId,item,visibleMs=0){
  if(walkId!==this.walkId){
   this.bind(null,null);
   this.walkId=walkId;
  }
  if(!walkId)return null;
  if(item?.node_id&&item.node_id!==this.id){
   this.bind(null,item.node_id);
   this.elapsed=visibleMs;this.total=visibleMs;
   this.expanded=visibleMs<this.visibleMs;
  }
  return item?{item}:null;
 }
 updateBundle(walkId,event,items=[],visibleMs=0,memberMs={}){
  if(walkId!==this.walkId){this.bind(null,null);this.walkId=walkId;}
  if(!walkId||!event||!items.length){this.bind(null,null);return null;}
  if(event.id!==this.id){
   this.bind(null,event.id);this.bundle=true;this.visibleMs=event.required_ms||15000+5000*(event.initial_count-1);
   this.elapsed=visibleMs;this.total=visibleMs;this.memberTotals={...memberMs};
   this.expanded=event.status==='expanded'&&visibleMs<this.visibleMs;
  }else if(event.status==='deferred'||(event.status==='collapsed'&&this.serverStatus==='expanded'&&this.elapsed<this.visibleMs)){
   this.expanded=false;this.sync();
  }
  this.serverStatus=event.status;
  if(!items.some(x=>x.node_id===this.memberId))this.select(items[0].node_id);
  return {event,items,item:items.find(x=>x.node_id===this.memberId)};
 }
 reopen(){this.elapsed=0;this.expanded=true;this.refresh();}
}
