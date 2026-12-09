import {escapeHTML as e} from './lib.js';

export function amapDirections(origin,destination,label,mode){
 if(!destination||!Number.isFinite(destination.lng)||!Number.isFinite(destination.lat))return '';
 const url=new URL('https://uri.amap.com/navigation');
 url.search=new URLSearchParams({to:[destination.lng,destination.lat,label?.replaceAll(',',' ')].filter(x=>x!=null).join(','),src:'TraceMate',callnative:'1',mode:({walking:'walk',taxi:'car',transit:'bus',bicycle:'ride'})[mode]||'walk'});
 if(origin)url.searchParams.set('from',origin.lng+','+origin.lat);
 return url.href;
}
export function smartStart({location,search,expanded,form,link,status,arrival,lang,ready=false}){
 return `<section class="smart-start ${ready?'start-ready':''}"><div class="section-heading"><h2>Smart Start</h2></div>
 <div class="smart-origin-actions">${location}${search}</div>${expanded?form:''}${status||''}
 ${link?`<a class="button secondary" href="${e(link)}" target="_blank" rel="noopener noreferrer">${lang==='zh'?'用高德导航到首站':'Directions to first stop in Amap'}</a>`:''}
 <div class="smart-arrival-actions">${arrival}</div></section>`;
}
export function walkDivider(label,sidebarId,mapId){
 return `<div class="workspace-divider" role="separator" tabindex="0" aria-orientation="vertical" aria-label="${e(label)}" aria-controls="${e(sidebarId)} ${e(mapId)}"></div>`;
}
export function walkHeading({eyebrow,title,description,metrics,weather='',extra=''}){
 return `<div class="route-heading"><div class="route-eyebrow"><span class="eyebrow">${e(eyebrow)}</span>${weather}</div><h1>${e(title)}</h1>${description?`<p>${e(description)}</p>`:''}<div class="route-metrics">${metrics.map(([value,label])=>`<span><strong>${e(value)}</strong>${e(label)}</span>`).join('')}</div>${extra}</div>`;
}

export function chatLauncher(lang,open,action){
 return `<button type="button" class="mine-chat-launcher" ${action} aria-expanded="${!!open}" ${open?'aria-controls="mine-chat"':''}><span aria-hidden="true">✦</span>${lang==='zh'?'AI 漫游助手':'AI walk assistant'}</button>`;
}
export function chatWindow({lang,close,body}){
 const zh=lang==='zh',move=zh?'拖动聊天窗，或用方向键移动':'Drag the chat or move it with the arrow keys';
 return `<section id="mine-chat" class="mine-chat" role="dialog" aria-labelledby="mine-chat-title"><div class="mine-chat-top"><button type="button" class="mine-chat-grip" aria-label="${move}" title="${move}"><span aria-hidden="true">⠿</span><strong id="mine-chat-title">${zh?'AI 漫游助手':'AI walk assistant'}</strong></button>${close}</div>${body}</section>`;
}
export function bindChatWindow(root,state,close){
  const dialog=root.querySelector('.mine-chat'),grip=dialog?.querySelector('.mine-chat-grip');
  if(!grip)return;
  const place=(x,y)=>{
   const viewport=window.visualViewport,margin=8;
   const left=viewport?.offsetLeft||0,top=viewport?.offsetTop||0;
   const width=viewport?.width||innerWidth,height=viewport?.height||innerHeight;
   const box=dialog.getBoundingClientRect();
   x=Math.max(left+margin,Math.min(x,left+width-box.width-margin));
   y=Math.max(top+margin,Math.min(y,top+height-box.height-margin));
   dialog.style.inset=`${y}px auto auto ${x}px`;
   state.chatPosition={x,y};
  };
  if(state.chatPosition)place(state.chatPosition.x,state.chatPosition.y);
  let drag;
  grip.onpointerdown=event=>{
   if(event.button!==0)return;
   const box=dialog.getBoundingClientRect();
   drag={dx:event.clientX-box.left,dy:event.clientY-box.top};
   grip.setPointerCapture(event.pointerId);
  };
  grip.onpointermove=event=>{if(drag&&grip.hasPointerCapture(event.pointerId))place(event.clientX-drag.dx,event.clientY-drag.dy);};
  grip.onlostpointercapture=()=>{drag=null;};
  grip.onkeydown=event=>{
   const step={ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,-20],ArrowDown:[0,20]}[event.key];
   if(!step)return;
   event.preventDefault();const box=dialog.getBoundingClientRect();place(box.left+step[0],box.top+step[1]);
  };
  dialog.onkeydown=event=>{if(event.key==='Escape')close();};
 }
