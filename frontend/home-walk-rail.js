function bindPhotos(card,interval,preference,memory,signal){
 const slides=[...card.querySelectorAll('[data-story-photo]')];
 const buttons=[...card.querySelectorAll('[data-story-slide]')];
 const entry=memory.get(card.dataset.storyKey)||{index:0,remaining:interval,manualUntil:0};
 memory.set(card.dataset.storyKey,entry);
 let timer=null,runningAt=null,visible=false;
 let hovered=matchMedia('(hover: hover)').matches&&card.matches(':hover');

 function select(index){
  entry.index=index;
  slides.forEach((slide,i)=>{
   slide.classList.toggle('shown',i===index);slide.setAttribute('aria-hidden',String(i!==index));
  });
  buttons.forEach((button,i)=>button.setAttribute('aria-pressed',String(i===index)));
 }
 function pause(){
  if(runningAt!==null)entry.remaining=Math.max(0,entry.remaining-(performance.now()-runningAt));
  clearTimeout(timer);timer=null;runningAt=null;
  card.dataset.photoPlaying='false';
 }
 function refresh(){
  pause();
  if(!visible||hovered||card.hidden||document.hidden||preference.matches||slides.length<2)return;
  const hold=entry.manualUntil-performance.now();
  if(hold>0){timer=setTimeout(refresh,hold);return;}
  card.dataset.photoPlaying='true';
  runningAt=performance.now();
  timer=setTimeout(()=>{
   runningAt=null;
   entry.remaining=interval;
   for(let step=1;step<slides.length;step++){
    const next=(entry.index+step)%slides.length;
    if(slides[next].querySelector('img')){select(next);break;}
   }
   refresh();
  },entry.remaining);
 }
 select(Math.min(entry.index,slides.length-1));
 card.addEventListener('pointerenter',event=>{
  if(event.pointerType==='mouse'){hovered=true;refresh();}
 },{signal});
 card.addEventListener('pointerleave',event=>{
  if(event.pointerType==='mouse'){hovered=false;refresh();}
 },{signal});
 for(const button of buttons)button.addEventListener('click',()=>{
  pause();
  select(Number(button.dataset.storySlide));
  entry.remaining=interval;
  entry.manualUntil=performance.now()+2200;
  refresh();
 },{signal});
 return {refresh,pause,observe(value){visible=value;refresh();}};
}

function bindDrag(rail,signal){
 let drag=null,suppressClick=false;
 rail.addEventListener('pointerdown',event=>{
  if(event.pointerType!=='mouse'||event.button!==0)return;
  suppressClick=false;
  if(event.target.closest('button')||rail.scrollWidth<=rail.clientWidth+2)return;
  drag={id:event.pointerId,x:event.clientX,left:rail.scrollLeft,moved:false};
 },{signal});
 window.addEventListener('pointermove',event=>{
  if(!drag||drag.id!==event.pointerId)return;
  const delta=event.clientX-drag.x;
  if(!drag.moved&&Math.abs(delta)<6)return;
  if(!drag.moved){
   drag.moved=true;
   rail.classList.add('dragging');
   rail.setPointerCapture(event.pointerId);
  }
  rail.scrollLeft=drag.left-delta;
  event.preventDefault();
 },{signal});
 const finish=event=>{
  if(!drag||drag.id!==event.pointerId)return;
  suppressClick=drag.moved;
  drag=null;
  rail.classList.remove('dragging');
  if(rail.hasPointerCapture(event.pointerId))rail.releasePointerCapture(event.pointerId);
 };
 window.addEventListener('pointerup',finish,{signal});
 window.addEventListener('pointercancel',finish,{signal});
 rail.addEventListener('click',event=>{
  if(!suppressClick)return;
  suppressClick=false;event.preventDefault();event.stopImmediatePropagation();
 },{capture:true,signal});
}

export function bindWalkRails(root,memory){
 const abort=new AbortController(),{signal}=abort;
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 const players=new Map(),rails=[];
 const intersect=new IntersectionObserver(entries=>{
  for(const entry of entries)players.get(entry.target)?.observe(entry.isIntersecting&&entry.intersectionRatio>0);
 },{threshold:[0,.02]});
 const refresh=()=>players.forEach(player=>player.refresh());
 document.addEventListener('visibilitychange',refresh,{signal});
 reduced.addEventListener('change',refresh,{signal});
 for(const rail of root.querySelectorAll('[data-story-rail]')){
  const cards=[...rail.children],shell=rail.closest('.story-carousel');
  const section=shell.closest('section'),controls=[...shell.querySelectorAll('[data-rail-step]')];
  const progress=section.querySelector('[data-rail-progress]');
  const thumb=progress?.firstElementChild;
  rail.scrollLeft=memory.get(section.id)||0;
  const sync=()=>{
   const available=cards.find(card=>!card.hidden)?.querySelector('.story-card-frame');
   if(available)shell.style.setProperty('--story-arrow-y',(available.offsetHeight/2+rail.offsetTop+4)+'px');
   const max=Math.max(0,rail.scrollWidth-rail.clientWidth),canScroll=max>2;
   const position=Math.max(0,Math.min(1,rail.scrollLeft/(max||1)));
   shell.classList.toggle('has-overflow',canScroll);
   const empty=section.querySelector('[data-rail-empty]');
   if(empty)empty.hidden=!!available;
   if(progress){progress.hidden=!canScroll;progress.setAttribute('aria-valuenow',String(Math.round(position*100)));}
   if(thumb){
    thumb.style.width=(100*rail.clientWidth/(rail.scrollWidth||1))+'%';
    thumb.style.left=(100*position*max/(rail.scrollWidth||1))+'%';
   }
   for(const button of controls)button.disabled=Number(button.dataset.railStep)<0?position<=.003:position>=.997;
  };
  for(const button of controls)button.addEventListener('click',()=>{
   const visibleCards=cards.filter(card=>!card.hidden);
   const stride=visibleCards[1]?visibleCards[1].offsetLeft-visibleCards[0].offsetLeft:rail.clientWidth;
   rail.scrollBy({left:Number(button.dataset.railStep)*stride,behavior:reduced.matches?'instant':'smooth'});
  },{signal});
  rail.addEventListener('scroll',sync,{passive:true,signal});
  rail.addEventListener('story-calendar-change',sync,{signal});
  bindDrag(rail,signal);
  const resize=new ResizeObserver(sync);
  resize.observe(rail);
  for(const [index,card] of cards.entries()){
   const interval=4300+((index+(section.id==='curated'?2:0))%6)*290;
   players.set(card,bindPhotos(card,interval,reduced,memory,signal));
   intersect.observe(card);
  }
  sync();
  rails.push(()=>{memory.set(section.id,rail.scrollLeft);resize.disconnect();});
 }
 return ()=>{
  rails.forEach(stop=>stop());
  players.forEach(player=>player.pause());
  intersect.disconnect();abort.abort();
 };
}
