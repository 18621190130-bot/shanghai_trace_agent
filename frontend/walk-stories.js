import {favoriteButton} from './account.js';
import {icon} from './components.js';
import {escapeHTML as e, minutes, poiName, safeAsset, walkingMetrics} from './lib.js';
import {resolvePoiImage} from './poi-images.js';
import {homeWalkStatus,shanghaiToday} from './home-availability.js';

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

function experienceLength(value,lang,useHours=false){
 if(useHours&&value>=100){
  const lower=Math.floor((value-10)/30)/2,upper=Math.ceil((value+10)/30)/2;
  return `${lower}–${upper} ${bilingual(lang,'hr','小时')}`;
 }
 const lower=Math.max(15,Math.floor((value-10)/15)*15),upper=Math.ceil((value+10)/15)*15;
 return `${lower}–${upper} ${bilingual(lang,'min','分钟')}`;
}

function metrics(walk,kind,t,distance,lang,{detail=false}={}){
 const now=kind==='now',m=now?{metres:walk.walking_distance_m,walkingMinutes:walk.walking_minutes,totalMinutes:walk.experience_minutes}:walkingMetrics(walk.route);
 if(now&&!detail&&walk.theme==='seasonal'){
  const duration=Number.isFinite(m.walkingMinutes)?minutes(m.walkingMinutes,t):null;
  return `<ul class="story-metrics"><li>${e(distance(m.metres))}</li>
   ${duration?`<li>${e(bilingual(lang,`About ${duration} walking`,`步行约 ${duration}`))}</li>`:''}</ul>`;
 }
 const count=now?walk.stop_count:walk.stops.length;
 const duration=now?`${experienceLength(m.totalMinutes,lang,!detail)} ${bilingual(lang,'experience','体验')}`:`${minutes(m.walkingMinutes,t)} ${bilingual(lang,'walking','步行')}`;
 return `<ul class="story-metrics"><li>${distance(m.metres)}</li><li>${e(duration)}</li>
  ${now&&!detail?'':`<li>${count} ${e(t('stops'))}</li>`}
  ${detail?`<li>${e(now?minutes(m.walkingMinutes,t)+' '+bilingual(lang,'walking','步行'):experienceLength(m.totalMinutes,lang)+' '+bilingual(lang,'including stops','含停留'))}</li>`:''}</ul>`;
}

function dates(from,through,lang,{compactRange=false}={}){
 if(!from||!through)return '';
 const showYear=from.slice(0,4)!==through.slice(0,4);
 const format=new Intl.DateTimeFormat(lang==='zh'?'zh-CN':'en',{month:'short',day:'numeric',
  ...(showYear?{year:'numeric'}:{}),timeZone:'Asia/Shanghai'});
 const first=new Date(from+'T12:00:00+08:00');
 if(from===through)return format.format(first);
 const last=new Date(through+'T12:00:00+08:00');
 return compactRange?format.formatRange(first,last):`${format.format(first)} – ${format.format(last)}`;
}

function statusText(walk,lang){
 const status=walk.availability?.status;
 if(!status||status==='active')return '';
 return textPair(STATUS[status]||STATUS.paused,lang);
}
const textPair=(pair,lang)=>pair?.[lang==='zh'?1:0]||'';

const NOW_BADGES={
 happening:['Happening now','正在开放'],season:['In season','正值观赏期'],weekend:['This weekend','本周末'],
 ending:['Ending soon','即将结束'],coming:['Coming soon','即将开始'],later:['Later today','今日稍后开放'],
 session:['Timed session','指定场次'],scheduled:['On the calendar','按日开放'],
};
const SEASON_MARKS={
 bloom:{icon:'flower',title:['Blossoms in view','花开可赏']},
 greenery:{icon:'leaf',title:['A walk in the green','一程绿意']},
 foliage:{icon:'fallenLeaf',title:['A short window of autumn colour','一段短暂的彩叶观赏期']},
 snow:{icon:'snowflake',title:['A glimpse of snow','此刻雪景']},
};

function seasonFeature(highlight,lang){
 if(!highlight)return '';
 const mark=SEASON_MARKS[highlight.appearance];
 const title=mark?textPair(mark.title,lang):bilingual(lang,'Seasonal highlight','时令看点');
 const plants=highlight.plants?.map(plant=>text(plant,lang)).filter(Boolean).join(bilingual(lang,' · ','、'));
 const observation=plants||text(highlight.note,lang)||highlight.landscape;
 return `<div class="story-season-feature" data-appearance="${e(highlight.appearance||'')}">
  ${icon(mark?.icon||'sparkles')}
  <div><strong>${e(title)}</strong>${observation?`<p>${e(observation)}</p>`:''}</div>
 </div>`;
}

function slideButtons(rows,lang){
 if(rows.length<2)return '';
 return `<div class="story-image-switch" role="group" aria-label="${bilingual(lang,'Route photos','路线图片')}">${rows.map((_,i)=>
    `<button type="button" data-story-slide="${i}" aria-pressed="${i===0}" aria-label="${bilingual(lang,'Photo','图片')} ${i+1}"></button>`).join('')}</div>`;
}

function openingNote(info,lang,emphasize=false){
 const next=info.nextOpen&&info.nextOpen!==info.startsOn&&dates(info.nextOpen,info.nextOpen,lang);
 switch(info.opening){
  case 'open':return info.badge==='happening'&&!emphasize?'':bilingual(lang,'Open now','现在开放');
  case 'later':return info.badge==='later'&&!emphasize?'':bilingual(lang,'Opens later today','今日稍后开放');
  case 'closed_now':return next?bilingual(lang,`Closed now · Next open ${next}`,`当前休场 · ${next}再开放`):bilingual(lang,'Closed now','当前休场');
  case 'closed_today':return next?bilingual(lang,`Closed today · Next open ${next}`,`今日休场 · ${next}再开放`):bilingual(lang,'Closed today','今日休场');
  case 'daylight':return bilingual(lang,'Daylight viewing','建议白天观赏');
  case 'not_started':return next?bilingual(lang,`First opening ${next}`,`首次开放 ${next}`):'';
  default:return '';
 }
}

function homeDates(walk,info,lang){
 if(!info)return '';
 const {from,through,startsOn,daysLeft,progress}=info;
 const seasonal=walk.theme==='seasonal';
 const range=from&&through&&from<=through?dates(from,through,lang,{compactRange:seasonal}):'';
 const opening=seasonal&&info.opening==='open'?'':openingNote(info,lang,walk.theme==='whats_on');
 const openingRow=opening?`<div class="story-card-opening" data-opening="${info.opening}">${e(opening)}</div>`:'';
 if(seasonal)return `${range?`<div class="story-viewing-window">${bilingual(lang,'Suggested viewing window','建议观赏窗口')} <strong>${e(range)}</strong></div>`:''}${openingRow}`;

 const startDate=dates(startsOn,startsOn,lang),endDate=dates(through,through,lang);
 const period=startDate?bilingual(lang,`Starts ${startDate}`,`${startDate}开始`):range||
  (endDate?bilingual(lang,`Through ${endDate}`,`至 ${endDate}`):dates(from,from,lang));
 const active=Number.isFinite(progress);
 const left=active?(daysLeft===0?bilingual(lang,'Ends today','今日结束'):
  bilingual(lang,`${daysLeft} ${daysLeft===1?'day':'days'} left`,`还剩 ${daysLeft} 天`)):'';
 const bar=active?`<progress class="story-event-progress" max="100" value="${progress}" aria-label="${bilingual(lang,'Event date progress','活动日期进度')}"></progress>`:'';
 return `${period?`<div class="story-event-dates" data-ending="${info.badge==='ending'&&active}">
  <div class="story-card-period"><span>${e(period)}</span>${left?`<strong>${e(left)}</strong>`:''}</div>${bar}</div>`:''}${openingRow}`;
}

function card(walk,kind,state,t,distance,index,today){
 const lang=state.lang,now=kind==='now',rows=photos(walk,kind,state),theme=textPair(THEMES[walk.theme],lang);
 const copy=state.content?.home_walks?.[walk.id];
 const storedTitle=text(walk.title,lang);
 const title=now?(text(copy?.title,lang)||storedTitle.split(/\s*[:：]\s*/u)[0]):storedTitle;
 const introduction=text(copy?.introduction,lang)||compact(text(walk.introduction,lang));
 const info=now?homeWalkStatus(walk,today):null;
 const zone=now?null:state.data?.zones?.find(item=>item.id===walk.zone_id);
 const zoneName=zone?.[lang==='zh'?'name_zh':'name_en']||'';
 const label=now?bilingual(lang,'Explore this walk','探索这条路线'):bilingual(lang,'Discover the story','阅读路线故事');
 const stats=metrics(walk,kind,t,distance,lang);
 return `<article class="story-card" data-story-id="${e(walk.id)}" data-story-key="${e(kind+':'+walk.id)}" ${now?`data-theme="${e(walk.theme)}"`:''} ${now&&!info?'hidden':''}>
 <div class="story-card-frame">
   ${(rows.length?rows:[null]).map((row,i)=>`<div data-story-photo class="story-card-image${i?'':' shown'}" ${i?'aria-hidden="true"':''}>${shot(row,lang)}</div>`).join('')}
   ${now?`<span class="story-status-badge" data-home-badge data-badge="${info?.badge||''}">${e(textPair(NOW_BADGES[info?.badge],lang))}</span>`:''}
   ${slideButtons(rows,lang)}
 </div><div class="story-card-copy">
   ${now?`<p class="story-card-category">${e(theme)}</p>`:`<p class="story-collection-index"><span>${bilingual(lang,'No. ','第 ')}${String(index+1).padStart(2,'0')}${lang==='zh'?' 辑':''}</span>${zoneName?`<span>${e(zoneName)}</span>`:''}</p>`}
   <h3>${e(title)}</h3>
   <p class="story-card-intro">${e(introduction)}</p>
   ${now?`<div class="story-card-facts">
    ${walk.theme==='seasonal'?seasonFeature(walk.seasonal_highlight,lang):''}
    ${stats}<div class="story-card-schedule" data-home-schedule>${homeDates(walk,info,lang)}</div>
   </div>`:stats}
   <div class="story-card-actions">
    <a class="story-card-link" href="${walkHash(kind,walk.id)}" draggable="false" aria-label="${e(label+' · '+title)}">${label} <span aria-hidden="true">↗</span></a>
    ${favoriteButton(state,now?'shanghai_now':'curated',walk.id,{compact:true})}
   </div>
 </div></article>`;
}

export function homeWalkRail(walks,kind,state,t,distance,today){
 const lang=state.lang,now=kind==='now';
 const id=now?'shanghai-now':'curated';
 const title=now?bilingual(lang,'Shanghai <em>Now</em>','<em>此刻</em>上海'):bilingual(lang,'Curated Walks','精选漫游');
 const empty=now?bilingual(lang,'No upcoming walks are currently verified.','暂时没有符合条件的近期漫游。'):bilingual(lang,'The collection is temporarily unavailable.','精选漫游暂不可用。');
 const week=now?dates(today.weekStart,today.weekEnd,lang):'';
 const controls=walks.length>1?[-1,1].map(step=>
  `<button class="story-rail-step" type="button" data-rail-step="${step}" aria-controls="${id}-rail" aria-label="${step<0?bilingual(lang,'Previous route','上一条路线'):bilingual(lang,'Next route','下一条路线')}">${step<0?'←':'→'}</button>`).join(''):'';
 return `<section class="home-walks home-walks--${kind}" id="${id}" aria-labelledby="${id}-title">
  <header class="home-walks-heading">
   <div class="story-section-kicker">
    ${now?`<span class="story-live-dot" aria-hidden="true"></span><span>${bilingual(lang,'THE CITY RIGHT NOW','此刻的城市')}</span><span data-home-week class="story-week">${e(week)}</span>`:
    `<span>${bilingual(lang,'THE TRACEMATE COLLECTION','TraceMate 精选集')}</span>`}
   </div>
   <h2 id="${id}-title">${title}</h2>
   <p>${now?bilingual(lang,'The city never stands still.<br>Find your next reason to step outside.','城市从不停歇。<br>给自己一个走出去的新理由。'):
    bilingual(lang,'Six timeless journeys. Discover Shanghai, one story at a time.','六段值得一走再走的路线。跟着故事，一次走进一片上海。')}</p>
  </header>
  ${walks.length?`<div class="story-carousel"><div id="${id}-rail" class="story-rail" data-story-rail>
    ${walks.map((walk,index)=>card(walk,kind,state,t,distance,index,today)).join('')}</div>${controls}</div>
    <div class="story-rail-progress" data-rail-progress hidden role="progressbar" aria-label="${bilingual(lang,'Carousel position','路线浏览进度')}" aria-valuemin="0" aria-valuemax="100"><span></span></div>`:''}
  <p class="story-empty" data-rail-empty ${walks.length?'hidden':''}>${empty}</p>
 </section>`;
}

export function bindHomeDates(root,walks,clock,lang){
 const section=root.querySelector('#shanghai-now');
 if(!section)return ()=>{};
 const model=new Map(walks.map(walk=>[walk.id,walk]));
 const week=section.querySelector('[data-home-week]'),rail=section.querySelector('[data-story-rail]');
 const cards=[...section.querySelectorAll('[data-story-id]')];
 const previous=new Map();
 const refresh=()=>{
  const today=shanghaiToday(clock());
  week.textContent=dates(today.weekStart,today.weekEnd,lang);
  let changed=false;
  for(const card of cards){
   const walk=model.get(card.dataset.storyId),info=homeWalkStatus(walk,today);
   if(card.hidden!==!info){card.hidden=!info;changed=true;}
   if(!info)continue;
   const key=JSON.stringify(info);
   if(previous.get(walk.id)===key)continue;
   previous.set(walk.id,key);
   const badge=card.querySelector('[data-home-badge]');
   badge.dataset.badge=info.badge;badge.textContent=textPair(NOW_BADGES[info.badge],lang);
   card.querySelector('[data-home-schedule]').innerHTML=homeDates(walk,info,lang);
  }
  if(changed)rail?.dispatchEvent(new Event('story-calendar-change'));
 };
 refresh();
 const timer=setInterval(refresh,15000);
 document.addEventListener('visibilitychange',refresh);
 return ()=>{clearInterval(timer);document.removeEventListener('visibilitychange',refresh);};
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
