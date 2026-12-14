import {escapeHTML as e,distance,minutes} from './lib.js';
import {icon} from './components.js';

export function amapDirections(origin,destination,label,mode){
 if(!destination||!Number.isFinite(destination.lng)||!Number.isFinite(destination.lat))return '';
 const url=new URL('https://uri.amap.com/navigation');
 url.search=new URLSearchParams({to:[destination.lng,destination.lat,label?.replaceAll(',',' ')].filter(x=>x!=null).join(','),src:'TraceMate',callnative:'1',mode:({walking:'walk',taxi:'car',transit:'bus',bicycle:'ride'})[mode]||'walk'});
 if(origin)url.searchParams.set('from',origin.lng+','+origin.lat);
 return url.href;
}
export function smartStart({location,search,expanded,form,link,status,arrival,lang,ready=false}){
 return `<section class="smart-start ${ready?'start-ready':''}"><div class="section-heading"><h2>${lang==='zh'?'前往起点':'Smart Start'}</h2></div>
 <div class="smart-origin-actions">${location}${search}</div>${expanded?form:''}${status||''}
 ${link?`<a class="button secondary" href="${e(link)}" target="_blank" rel="noopener noreferrer">${lang==='zh'?'用高德导航到首站':'Directions to first stop in Amap'}</a>`:''}
 <div class="smart-arrival-actions">${arrival}</div></section>`;
}
export function walkDivider(label,sidebarId,mapId){
 return `<div class="workspace-divider" role="separator" tabindex="0" aria-orientation="vertical" aria-label="${e(label)}" aria-controls="${e(sidebarId)} ${e(mapId)}"></div>`;
}
export function walkHeading({eyebrow,title,description,metrics,weather='',extra='',titleAction='',metricAction=''}){
 return `<div class="route-heading"><div class="route-eyebrow"><span class="eyebrow">${e(eyebrow)}</span>${weather}</div>
 <div class="walk-heading-title"><h1>${e(title)}</h1>${titleAction}</div>${description?`<p>${e(description)}</p>`:''}
 <div class="walk-heading-stats"><div class="route-metrics">${metrics.map(([value,label])=>`<span><strong>${e(value)}</strong>${e(label)}</span>`).join('')}</div>${metricAction}</div>${extra}</div>`;
}

export function walkCurrentStop({label,name,action=''}){
 return name?`<section class="active-stop"><span class="eyebrow">${e(label)}</span><h2>${e(name)}</h2>${action?'<div>'+action+'</div>':''}</section>`:'';
}

export function walkSheet({t,lang,active,next,arrive='',controls}){
 const zh=lang==='zh';
 return `<div class="sheet-handle" role="slider" tabindex="0" aria-label="${zh?'拖动调整行程面板，或使用上下方向键':'Drag to resize itinerary, or use arrow keys'}" aria-valuemin="22" aria-valuemax="88" aria-controls="route-itinerary"></div><div class="sheet-summary"><div><small>${e(t(active?'currentStop':'gettingThere'))}</small><strong>${e(next||t('yourWalk'))}</strong></div>${arrive}</div><div class="sheet-shortcuts">${controls}</div>`;
}

export function walkWorkspace({t,heading,sheet,sidebar='',itinerary,footer='',mapBody='',mapClass='',chat='',mobileView='map',navigation=''}){
 return `<main id="main" class="workspace walk-workspace ${navigation} mobile-${e(mobileView)}"><section class="itinerary-panel" id="route-itinerary">${sheet}${heading}${sidebar}${itinerary}<div class="itinerary-foot">${footer}</div></section>${walkDivider(t('resizePanels'),'route-itinerary','route-map')}<section class="map-panel ${e(mapClass)}" id="route-map" aria-label="${e(t('map'))}">${mapBody}</section>${chat}</main>`;
}

function walkingLeg(leg,t){
 if(!leg)return '';
 const known=Number.isFinite(leg.metres)||Number.isFinite(leg.minutes);
 return `<div class="walking-segment">${icon('walk')}<span>${known?`${e(distance(leg.metres))} <span>·</span> ${e(minutes(leg.minutes,t))}${leg.approximate?' · '+e(t('approximate')):''}`:e(t('walkingInfoUnavailable'))}</span></div>`;
}

export function walkItinerary({stops,t,trailing}){
 const rows=stops.map((stop,i)=>`${walkingLeg(stop.leg,t)}
 <article class="itinerary-stop ${stop.selected?'selected':''} ${stop.past?'past':''}" data-stop="${e(stop.id)}"><button type="button" class="stop-button" ${stop.action} aria-pressed="${!!stop.selected}">
 <span class="stop-number">${stop.visited?icon('check'):String(i+1).padStart(2,'0')}</span><span class="stop-body"><span class="stop-category">${e(stop.category||'')}</span><strong>${e(stop.name)}</strong><span class="stop-meta">${Number.isFinite(stop.stayMinutes)&&stop.stayMinutes>0?e(minutes(stop.stayMinutes,t))+' <i>·</i> ':''}${e(stop.status||'')}${stop.required?'<span class="must-go-dot">*</span>':''}</span></span>${stop.image?`<span class="stop-thumbnail">${stop.image}</span>`:''}</button></article>`).join('');
 return `<div class="itinerary-title"><h2>${e(t('itinerary'))}</h2><span>${stops.length} ${e(t('stops'))}</span></div><div class="itinerary-list">${rows}${walkingLeg(trailing,t)}</div>`;
}

export function chatLauncher(lang,open,action){
 const label=lang==='zh'?'小迹':'Mate';
 return `<button type="button" class="mine-chat-launcher" ${action} aria-label="${label}" aria-expanded="${!!open}" ${open?'aria-controls="mine-chat"':''}><span aria-hidden="true">✦</span><span class="chat-launcher-label">${label}</span><span aria-hidden="true" class="chat-launcher-short">${label}</span></button>`;
}
export function chatWindow({lang,close,body}){
 const zh=lang==='zh',move=zh?'拖动聊天窗，或用方向键移动':'Drag the chat or move it with the arrow keys';
 return `<section id="mine-chat" class="mine-chat" role="dialog" aria-labelledby="mine-chat-title"><div class="mine-chat-top"><button type="button" class="mine-chat-grip" aria-label="${move}" title="${move}"><span aria-hidden="true">⠿</span><strong id="mine-chat-title">${zh?'小迹':'Mate'}</strong></button>${close}</div>${body}</section>`;
}
export function bindChatWindow(root,state,close){
  state.chatViewportCleanup?.();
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
  const viewport=window.visualViewport;
  const adjust=()=>{
   const inset=Math.max(0,innerHeight-viewport.height-viewport.offsetTop);
   dialog.style.setProperty('--keyboard-space',inset+'px');
   if(state.chatPosition)place(state.chatPosition.x,state.chatPosition.y);
  };
  if(viewport){
   viewport.addEventListener('resize',adjust);
   viewport.addEventListener('scroll',adjust);
   state.chatViewportCleanup=()=>{
    viewport.removeEventListener('resize',adjust);viewport.removeEventListener('scroll',adjust);
   };
   adjust();
  }else if(state.chatPosition)place(state.chatPosition.x,state.chatPosition.y);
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
