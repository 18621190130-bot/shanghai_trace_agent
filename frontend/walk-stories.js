import {favoriteButton} from './account.js';
import {icon} from './components.js';
import {escapeHTML as e, minutes, poiName, safeAsset, walkingMetrics} from './lib.js';
import {resolvePoiImage} from './poi-images.js';

const THEMES={festival:['Festival Walks','节庆漫游'],seasonal:['Seasonal Walks','时令漫游'],whats_on:["What's On",'近期活动']};
const STATUS={upcoming:['Upcoming','即将可走'],expired:['Expired','已过期'],cancelled:['Cancelled','已取消'],
 paused:['Paused','暂停推荐'],archived:['Archived','已归档'],draft:['Unavailable','待核验']};
const WEEK={'周一':'Mon','周二':'Tue','周三':'Wed','周四':'Thu','周五':'Fri','周六':'Sat','周日':'Sun'};
const MEDIA_HOSTS=new Set(['sghimages.shobserver.cn','imgpai.thepaper.cn','obj.shine.cn',
 'westbundmuseum-storage.event-lightning.com','img1.xinmin.cn','ep.shxwcb.com','upload.wikimedia.org']);

const text=(value,lang)=>typeof value==='string'?value:(value?.[lang]||value?.en||value?.zh||'');
const bilingual=(lang,en,zh)=>lang==='zh'?zh:en;
export const walkHash=(kind,id)=>`#walk/${kind}/${encodeURIComponent(id)}`;

function publicLink(value,media=false){
 try{
  const url=new URL(value);
  return url.protocol==='https:'&&!url.username&&!url.password&&!url.port&&(!media||MEDIA_HOSTS.has(url.hostname))?url.href:null;
 }catch{return null;}
}

function photos(walk,kind,state){
 if(kind==='now')return (walk.images||[]).map(row=>({...row,src:safeAsset(row.src)||publicLink(row.src,true)})).filter(row=>row.src).slice(0,5);
 const known=walk.stops.map(stop=>{
  const poi=state.data?.pois?.find(p=>p.id===stop.poi_id);
  return resolvePoiImage(stop.poi_id,{manifest:state.imageManifest,curated:state.content?.pois,poi,lang:state.lang});
 }).filter(row=>row.src);
 const cover=safeAsset(walk.cover?.src);
 return [...new Map([...known,...(cover?[{src:cover,alt:walk.cover.alt}]:[])].map(row=>[row.src,row])).values()].slice(0,5);
}

function shot(row,lang,cls='',eager=false){
 return `<div class="image-slot stone ${cls}">${row?.src?`<img src="${e(row.src)}" alt="${e(text(row.alt,lang))}" loading="${eager?'eager':'lazy'}" referrerpolicy="no-referrer" decoding="async">`:''}</div>`;
}

function compact(intro){
 return (intro.match(/[^.!?。！？]+(?:[.!?。！？]+|$)/gu)||[intro]).slice(0,2).join(' ').trim();
}

function experienceLength(value,lang){
 const lower=Math.max(15,Math.floor((value-10)/15)*15),upper=Math.ceil((value+10)/15)*15;
 return `${lower}–${upper} ${bilingual(lang,'min','分钟')}`;
}

function metrics(walk,kind,t,distance,lang,{detail=false}={}){
 const now=kind==='now',m=now?{metres:walk.walking_distance_m,walkingMinutes:walk.walking_minutes,totalMinutes:walk.experience_minutes}:walkingMetrics(walk.route);
 const count=now?walk.stop_count:walk.stops.length;
 const duration=now?`${experienceLength(m.totalMinutes,lang)} ${bilingual(lang,'experience','体验')}`:`${minutes(m.walkingMinutes,t)} ${bilingual(lang,'walking','步行')}`;
 return `<ul class="story-metrics"><li>${distance(m.metres)}</li><li>${e(duration)}</li>
  ${now&&!detail?'':`<li>${count} ${e(t('stops'))}</li>`}
  ${detail?`<li>${e(now?minutes(m.walkingMinutes,t)+' '+bilingual(lang,'walking','步行'):experienceLength(m.totalMinutes,lang)+' '+bilingual(lang,'including stops','含停留'))}</li>`:''}</ul>`;
}

function dates(from,through,lang){
 const showYear=from?.slice(0,4)!==through?.slice(0,4);
 const format=value=>new Intl.DateTimeFormat(lang==='zh'?'zh-CN':'en',{month:'short',day:'numeric',
  ...(showYear?{year:'numeric'}:{}),timeZone:'Asia/Shanghai'}).format(new Date(value+'T12:00:00+08:00'));
 return from&&through?(from===through?format(from):`${format(from)} – ${format(through)}`):'';
}

function statusText(walk,lang){
 const status=walk.availability?.status;
 if(!status||status==='active')return '';
 return textPair(STATUS[status]||STATUS.paused,lang);
}
const textPair=(pair,lang)=>pair?.[lang==='zh'?1:0]||'';

function slideButtons(rows,lang){
 if(rows.length<2)return '';
 return `<div class="story-image-switch" aria-label="${bilingual(lang,'Route photos','路线图片')}">${rows.map((_,i)=>
    `<button type="button" data-story-slide="${i}" aria-pressed="${i===0}" aria-label="${bilingual(lang,'Photo','图片')} ${i+1}"></button>`).join('')}</div>`;
}

function card(walk,kind,state,t,distance){
 const lang=state.lang,now=kind==='now',rows=photos(walk,kind,state),title=text(walk.title,lang),theme=textPair(THEMES[walk.theme],lang);
 const href=walkHash(kind,walk.id);
 return `<article class="story-card"><div class="story-card-frame">
   ${(rows.length?rows:[null]).map((row,i)=>`<div data-story-photo class="story-card-image${i?'':' shown'}" ${i?'aria-hidden="true"':''}>${shot(row,lang)}</div>`).join('')}
   <a href="${href}" class="story-photo-target" aria-label="${e(title)}"></a>${slideButtons(rows,lang)}
 </div><div class="story-card-copy">
   ${now?`<div class="story-card-category"><span>${e(theme)}</span>${statusText(walk,lang)?`<span>${e(statusText(walk,lang))}</span>`:''}</div>`:''}
   <h3><a href="${href}">${e(title)}</a></h3>
   <p>${e(now?text(walk.introduction,lang):compact(text(walk.introduction,lang)))}</p>
   ${metrics(walk,kind,t,distance,lang)}
   ${now?`<time class="story-card-date">${e(dates(walk.availability.activity_from,walk.availability.activity_through,lang))}</time>`:''}
 </div></article>`;
}

export function homeWalkRail(walks,kind,state,t,distance){
 const lang=state.lang,now=kind==='now';
 const name=now?bilingual(lang,'Shanghai Now','此刻上海'):bilingual(lang,'Curated Walks','精选漫游');
 const id=now?'shanghai-now':'curated';
 return `<section class="home-walks" id="${id}" aria-labelledby="${id}-title"><header class="home-walks-heading">
   <div><h2 id="${id}-title">${name}</h2><p>${now?bilingual(lang,'Festivals, seasonal colour and the city’s latest openings.','去市集过节、追一段时令风景，或逛一场新展。'):bilingual(lang,'Walk through Shanghai’s neighbourhoods, one story at a time.','跟随六条精选路线，走进上海的街区故事。')}</p></div>
   ${walks.length>1?`<div class="story-rail-controls"><button type="button" data-rail-step="-1" aria-label="${bilingual(lang,'Previous route','上一条路线')}">←</button><button type="button" data-rail-step="1" aria-label="${bilingual(lang,'Next route','下一条路线')}">→</button></div>`:''}
 </header>${walks.length?`<div class="story-rail" data-story-rail>${walks.map(walk=>card(walk,kind,state,t,distance)).join('')}</div>`:
    `<p class="story-empty">${now?bilingual(lang,'No upcoming walks are currently verified.','暂时没有符合条件的近期漫游。'):bilingual(lang,'The collection is temporarily unavailable.','精选漫游暂不可用。')}</p>`}
 </section>`;
}

export function bindWalkRails(root){
 const cleanup=[];
 for(const rail of root.querySelectorAll('[data-story-rail]')){
  const cards=[...rail.children],ratios=new Map();
  let currentHover=null,chosen=null;
  const slide=(card,index)=>{
   const slots=[...card.querySelectorAll('[data-story-photo]')];
   if(slots.length<2)return;
   slots.forEach((item,i)=>{
    item.classList.toggle('shown',i===index);item.setAttribute('aria-hidden',String(i!==index));
   });
   [...card.querySelectorAll('[data-story-slide]')].forEach((button,i)=>button.setAttribute('aria-pressed',String(i===index)));
  };
  const update=()=>{
   // With equal visibility, favor the leading card in this scroll area.
   chosen=cards.reduce((best,card)=>(ratios.get(card)||0)>(ratios.get(best)||.5)?card:best,null);
  };
  const obs=new IntersectionObserver(entries=>{
   for(const item of entries)ratios.set(item.target,item.intersectionRatio);
   update();
  },{threshold:[0,.25,.5,.68,.85,.98,1]});
  cards.forEach(card=>obs.observe(card));
  rail.onpointerover=event=>{if(event.pointerType==='mouse')currentHover=event.target.closest('.story-card');};
  rail.onpointerout=event=>{if(event.pointerType==='mouse')currentHover=event.relatedTarget?.closest?.('.story-card')||null;};
  rail.onclick=event=>{
   const target=event.target.closest('[data-story-slide]');
   if(target)slide(target.closest('.story-card'),Number(target.dataset.storySlide));
  };
  const controls=[...rail.closest('section').querySelectorAll('[data-rail-step]')];
  const sync=()=>{
   if(controls.length){
    controls[0].disabled=rail.scrollLeft<=2;
    controls[1].disabled=rail.scrollLeft+rail.clientWidth>=rail.scrollWidth-2;
   }
  };
  for(const button of controls)button.onclick=()=>{
   const width=cards[1]?cards[1].offsetLeft-cards[0].offsetLeft:rail.clientWidth;
   rail.scrollBy({left:Number(button.dataset.railStep)*width,behavior:'smooth'});
  };
  rail.addEventListener('scroll',sync,{passive:true});
  const resize=new ResizeObserver(sync);
  resize.observe(rail);sync();
  const timer=setInterval(()=>{
   if(document.hidden||!chosen||currentHover===chosen||!rail.isConnected)return;
   const slots=[...chosen.querySelectorAll('[data-story-photo]')];
   const current=slots.findIndex(item=>item.classList.contains('shown'));
   for(let step=1;step<slots.length;step++){
    const next=(current+step)%slots.length;
    if(slots[next].querySelector('img')){slide(chosen,next);break;}
   }
  },5000);
  cleanup.push(()=>{clearInterval(timer);obs.disconnect();resize.disconnect();rail.removeEventListener('scroll',sync);});
 }
 return ()=>cleanup.forEach(stop=>stop());
}

function gallery(rows,lang){
 const pictured=rows.slice(0,3);
 return `<div class="story-gallery ${pictured.length>1?'story-gallery-grid':''}">${(pictured.length?pictured:[null]).map((row,i)=>
   row?`<a href="${e(row.src)}" target="_blank" rel="noopener" aria-label="${e(text(row.alt,lang)||bilingual(lang,'Open photo','打开图片'))}">${shot(row,lang,'',i===0)}</a>`:shot(null,lang)).join('')}</div>`;
}

function activity(walk,lang){
 const zh=lang==='zh',s=walk.subject,seasonal=walk.theme==='seasonal';
 const spans=(rule)=>`${rule.opens}–${rule.closes}${rule.last_entry?bilingual(lang,' · Last entry ',' · 最晚入场 ')+rule.last_entry:''}`;
 const weekly=s.schedule?.weekly||[],exceptions=Object.entries(s.schedule?.overrides||{});
 const hours=[...weekly.map(rule=>`<li>${e(rule.weekdays.map(day=>zh?day:WEEK[day]).join(zh?'、':', '))} · ${e(spans(rule))}</li>`),
   ...exceptions.sort().map(([day,rules])=>`<li>${e(day)} · ${e(rules.length?rules.map(spans).join(' / '):bilingual(lang,'Closed','休场'))}</li>`)];
 const sources=Object.values(walk.sources||{}).filter(row=>publicLink(row.url));
 const first=walk.availability?.next_slot;
 return `<section class="story-section"><h2>${seasonal?bilingual(lang,'Seasonal notes','近期时令实况'):bilingual(lang,'The main event','这次漫游的活动')}</h2>
  <h3>${e(zh?s.name:(s.name_en||s.name))}</h3>
  ${seasonal?`<p>${e(text(walk.season_note,lang)||s.landscape)} · ${bilingual(lang,'Observed','实况日期')} ${e(s.observed_on)}</p>`:
    `<ul class="story-feature-list">${(walk.features?.[lang]||s.features||[]).map(feature=>`<li>${e(feature)}</li>`).join('')}</ul>`}
  <dl class="story-event-facts">
    <div><dt>${seasonal?bilingual(lang,'Recommended window','建议观赏窗口'):bilingual(lang,'Event dates','活动日期')}</dt><dd>${e(dates(walk.availability.activity_from,walk.availability.activity_through,lang))}</dd></div>
    <div><dt>${bilingual(lang,'Where','地点')}</dt><dd>${e(s.venue.name)}${s.venue.address?` · ${e(s.venue.address)}`:''}</dd></div>
    ${hours.length?`<div><dt>${bilingual(lang,'Opening hours','开放安排')}</dt><dd><ul>${hours.join('')}</ul></dd></div>`:''}
    ${s.admission?`<div><dt>${bilingual(lang,'Tickets and booking','票务与预约')}</dt><dd>${e(text(walk.admission_note,lang)||s.admission.note)}</dd></div>`:''}
    ${first?`<div><dt>${bilingual(lang,'Next verified departure','下次可走')}</dt><dd>${e(first.date)} · ${e(first.start_earliest)}–${e(first.start_latest)}</dd></div>`:''}
    ${sources.length?`<div><dt>${bilingual(lang,'Sources','活动资讯与来源')}</dt><dd><ul>${sources.map(source=>`<li><a href="${e(publicLink(source.url))}" target="_blank" rel="noopener">${e(source.title||source.url)} ↗</a></li>`).join('')}</ul></dd></div>`:''}
  </dl></section>`;
}

export function walkDetails({kind,walk,state,t,distance,error,id}){
 const lang=state.lang,zh=lang==='zh',now=kind==='now';
 const back=bilingual(lang,'Back to walks','返回路线推荐');
 if(!walk)return `<main id="main" class="story-details"><a class="story-back" href="#${kind==='now'?'shanghai-now':'curated'}">${back}</a>
  <p role="status">${error?bilingual(lang,'This walk could not be loaded.','暂时无法读取这条路线。'):bilingual(lang,'Loading walk…','正在读取路线…')}</p></main>`;
 const name=text(walk.title,lang),rows=photos(walk,kind,state),status=statusText(walk,lang);
 const stops=now?walk.nodes:walk.stops;
 return `<main id="main" class="story-details">
  <a class="story-back" href="#${now?'shanghai-now':'curated'}">← ${back}</a>
  <header class="story-title"><div>${now?`<p class="story-theme">${e(textPair(THEMES[walk.theme],lang))}</p>`:''}<h1>${e(name)}</h1></div>
    ${favoriteButton(state,now?'shanghai_now':'curated',walk.id)}</header>
  ${gallery(rows,lang)}${now&&rows.some(photo=>photo.credit)?`<details class="story-credits"><summary>${bilingual(lang,'Photo credits','图片来源')}</summary><ul>${rows.filter(row=>row.credit).map(row=>`<li>${publicLink(row.source_url)?`<a href="${e(publicLink(row.source_url))}" target="_blank" rel="noopener">${e(text(row.credit,lang))} ↗</a>`:e(text(row.credit,lang))}${row.year?' · '+e(row.year):''}</li>`).join('')}</ul></details>`:''}
  ${metrics(walk,kind,t,distance,lang,{detail:true})}
  ${status?`<p class="story-status" role="status">${e(status)}</p>`:''}
  <section class="story-section"><h2>${bilingual(lang,'The story','路线故事')}</h2><p>${e(text(now?walk.description:walk.introduction,lang))}</p></section>
  ${now?activity(walk,lang):''}
  <section class="story-section"><h2>${bilingual(lang,'Along the way','行程概览')}</h2>
   <ol class="story-timeline">${stops.map((stop,index)=>{
    const place=now?walk.places[stop.place_id]:state.data?.pois?.find(p=>p.id===stop.poi_id);
    const label=now?(zh?place?.name:(place?.name_en||place?.name)):poiName(place,lang);
    const anchor=stop.role==='seasonal_anchor'?bilingual(lang,'Seasonal highlight','时令锚点'):stop.role==='event_anchor'?bilingual(lang,'Main event','活动锚点'):'';
    const cover=now?walk.images?.find(image=>image.place_id===stop.place_id):resolvePoiImage(stop.poi_id,{manifest:state.imageManifest,curated:state.content?.pois,poi:place,lang});
    const safeCover=cover&&(safeAsset(cover.src)||publicLink(cover.src,true)||(!now&&cover.src));
    return `<li><span class="story-stop-number">${index+1}</span>${safeCover?shot({...cover,src:safeCover},lang,'story-stop-photo'):''}
      <div>${anchor?`<span class="story-theme">${anchor}</span>`:''}<h3>${!now?`<button class="story-stop-link" data-action="gallery-poi" data-value="${e(stop.poi_id)}">${e(label)} ↗</button>`:e(label)}</h3>
      <p>${e(now?text(stop.description,lang)||stop.experience:text(stop.description,lang))}</p></div></li>`;
   }).join('')}</ol>
   ${!now&&safeAsset(walk.map_image)?`<a class="story-preview-map" href="${e(walk.map_image)}" target="_blank" rel="noopener"><img src="${e(walk.map_image)}" alt="${e(name+' · '+bilingual(lang,'Route map','步行地图'))}" loading="lazy"></a>`:''}
  </section>
  <section class="story-close">${!now||walk.availability.can_preview?`<button class="button primary" data-action="${now?'now-start':'curated-start'}" data-value="${e(walk.id)}">${bilingual(lang,'Walk this route','走这条路线')} ${icon('arrow')}</button>`:
    `<p>${bilingual(lang,'This walk has no currently verified departure.', '这条路线当前没有通过核验的出发时段。')}</p>`}</section>
 </main>`;
}
