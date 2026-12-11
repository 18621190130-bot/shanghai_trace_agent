import {favoriteButton} from './account.js';
import {icon} from './components.js';
import {escapeHTML as e, hasCJK, minutes, poiName, safeAsset, walkingMetrics} from './lib.js';
import {resolvePoiImage} from './poi-images.js';
import {homeWalkStatus,shanghaiToday} from './home-availability.js';
import {bindDetailGallery,detailGallery,detailPhoto} from './walk-gallery.js';

const THEMES={festival:['Festival Walks','节庆漫游'],seasonal:['Seasonal Walks','时令漫游'],whats_on:["What's On",'近期活动']};
const STATUS={ended:['Event ended','活动已结束'],unverified:['Verification expired','核验已失效'],cancelled:['Cancelled','已取消'],
 paused:['Paused','暂停推荐'],archived:['Archived','已归档'],draft:['Unavailable','待核验'],unavailable:['No verified departure','暂无已核验的出发时段']};
const WEEK={'周一':'Mon','周二':'Tue','周三':'Wed','周四':'Thu','周五':'Fri','周六':'Sat','周日':'Sun'};
const MEDIA_HOSTS=new Set(['sghimages.shobserver.cn','imgpai.thepaper.cn','obj.shine.cn',
 'westbundmuseum-storage.event-lightning.com','img1.xinmin.cn','ep.shxwcb.com','upload.wikimedia.org']);

const text=(value,lang)=>typeof value==='string'?value:(value?.[lang]||value?.en||value?.zh||'');
const bilingual=(lang,en,zh)=>lang==='zh'?zh:en;
export const walkHash=(kind,id)=>`#walk/${kind}/${encodeURIComponent(id)}`;
export const walkSection=kind=>kind==='now'?'shanghai-now':'curated';

function publicLink(value,media=false){
 try{
  const url=new URL(value);
  return url.protocol==='https:'&&!url.username&&!url.password&&!url.port&&(!media||MEDIA_HOSTS.has(url.hostname))?url.href:null;
 }catch{return null;}
}

const nowPhotos=walk=>(walk.images||[]).map(row=>({...row,src:safeAsset(row.src)||publicLink(row.src,true)})).filter(row=>row.src);
const findPlace=(state,id)=>state.data?.pois?.find(p=>p.id===id);

function placePhoto(id,state){
 return resolvePoiImage(id,{manifest:state.imageManifest,curated:state.content?.pois,poi:findPlace(state,id),lang:state.lang});
}

function photos(walk,kind,state){
 if(kind==='now')return nowPhotos(walk).slice(0,5);
 const known=walk.stops.map(stop=>placePhoto(stop.poi_id,state)).filter(row=>row.src);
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

function metrics(walk,kind,t,distance,lang){
 const now=kind==='now',m=now?{metres:walk.walking_distance_m,walkingMinutes:walk.walking_minutes,totalMinutes:walk.experience_minutes}:walkingMetrics(walk.route);
 if(now&&walk.theme==='seasonal'){
  const duration=Number.isFinite(m.walkingMinutes)?minutes(m.walkingMinutes,t):null;
  return `<ul class="story-metrics"><li>${e(distance(m.metres))}</li>
   ${duration?`<li>${e(bilingual(lang,`About ${duration} walking`,`步行约 ${duration}`))}</li>`:''}</ul>`;
 }
 const duration=now?`${experienceLength(m.totalMinutes,lang,true)} ${bilingual(lang,'experience','体验')}`:`${minutes(m.walkingMinutes,t)} ${bilingual(lang,'walking','步行')}`;
 return `<ul class="story-metrics"><li>${distance(m.metres)}</li><li>${e(duration)}</li>
  ${now?'':`<li>${walk.stops.length} ${e(t('stops'))}</li>`}</ul>`;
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
 const id=walkSection(kind);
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

function cataloguePhoto(id,state){
 if(!id)return null;
 const photo=placePhoto(id,state);
 if(!photo.src)return null;
 const record=state.imageManifest?.records?.find(row=>row.poi_id===id&&row.image_url===photo.src);
 const credit=photo.source==='AMAP'?{en:'Photo via AMap',zh:'图片来自高德地图'}:{en:'TraceMate place photo collection',zh:'TraceMate 地点图库'};
 return {...photo,credit:record?.source_name||credit,source_url:record?.source_url,
         license:record?.license,usage_note:record?.usage_note};
}

function detailImages(walk,kind,state){
 const lang=state.lang,now=kind==='now',listed=now?nowPhotos(walk):[];
 const collection={en:'TraceMate place photo collection',zh:'TraceMate 地点图库'};
 const cover=!now&&safeAsset(walk.cover?.src)?{...walk.cover,credit:walk.cover.credit||collection}:null;
 const stops=(now?walk.nodes:walk.stops).map(stop=>{
  const place=now?walk.places[stop.place_id]:findPlace(state,stop.poi_id);
  const label=now?(lang==='zh'?place?.name:(place?.name_en||place?.name)):poiName(place,lang);
  const matchedCover=cover&&[cover.alt?.en,cover.alt?.zh].some(alt=>alt&&(alt===place?.name_en||alt===place?.name_zh));
  const listedPhoto=listed.find(row=>row.place_id===stop.place_id);
  const photo=listedPhoto||cataloguePhoto(now?place?.core_poi_id:stop.poi_id,state)||(matchedCover?cover:null);
  return {stop,place,label,photo:photo&&{...photo,alt:text(photo.alt,lang)||label}};
 });
 const seen=new Set(),photos=[];
 for(const row of [...listed,...stops.map(item=>item.photo),cover]){
  if(row?.src&&!seen.has(row.src)){seen.add(row.src);photos.push({...row,alt:text(row.alt,lang)});}
 }
 return {stops,photos};
}

function photoCredits(photos,lang){
 const credited=photos.filter(photo=>photo.credit||photo.license||photo.usage_note||publicLink(photo.source_url));
 if(!credited.length)return '';
 return `<details class="story-credits"><summary>${bilingual(lang,'Photo credits','图片来源与版权')}</summary><ul>${credited.map(row=>{
  const source=publicLink(row.source_url),credit=text(row.credit,lang)||bilingual(lang,'Photo source','图片来源');
  const label=`${e(row.alt)}${row.alt?' · ':''}${e(credit)}${row.year?' · '+e(row.year):''}`;
  const usage=text(row.license||row.usage_note,lang);
  return `<li>${source?`<a href="${e(source)}" target="_blank" rel="noopener">${label} <span aria-hidden="true">↗</span></a>`:label}
   ${usage?`<span class="story-credit-license">${e(usage)}</span>`:''}</li>`;
 }).join('')}</ul></details>`;
}

const SOURCE_PUBLISHERS={
 'jfdaily.com':['Shanghai Observer','上观新闻'],'meet-in-shanghai.net':['Shanghai Tourism','上海市文旅推广网'],
 'bendibao.com':['Shanghai Bendibao','上海本地宝'],'shxwcb.com':['Shanghai Morning Post','新闻晨报'],
 'wbmshanghai.com':['West Bund Museum','西岸美术馆'],'snhm.org.cn':['Shanghai Natural History Museum','上海自然博物馆'],
 'idai.ly':['iDaily Art','iDaily 每日艺术'],'xinmin.cn':['Xinmin Evening News','新民晚报'],
 'shanghai.gov.cn':['Shanghai Municipal Government','上海市人民政府'],'thepaper.cn':['The Paper','澎湃新闻'],
};
const SOURCE_TOPICS={
 observation:['Landscape report','景观实况'],dates:['Event dates','活动日期'],hours:['Opening hours','开放时间'],
 admission:['Tickets and booking','票务预约'],features:['Event coverage','活动报道'],access:['Visitor information','游览资讯'],venue:['Venue information','场地资讯'],
};
const BAD_TITLE=/^(?:thank you for your feedback|access denied|just a moment|page not found|error|404|403)\b|^(?:页面不存在|访问受限|抱歉|感谢您的反馈)/iu;

function activitySources(walk,lang){
 const seen=new Set();
 const links=Object.entries(walk.sources||{}).flatMap(([id,source])=>{
  const href=publicLink(source.url),title=typeof source.title==='string'?source.title.trim():'';
  if(!href||!title||BAD_TITLE.test(title)||seen.has(href))return [];
  seen.add(href);
  const {hostname,pathname}=new URL(href);
  const provider=Object.keys(SOURCE_PUBLISHERS).find(host=>hostname===host||hostname.endsWith('.'+host));
  const publisher=textPair(SOURCE_PUBLISHERS[provider],lang)||hostname.replace(/^www\./u,'');
  const evidence=Object.keys(SOURCE_TOPICS).find(topic=>walk.subject.citations?.[topic]?.some(ref=>ref.source_id===id));
  const labels=/\/exhibition\//u.test(pathname)?['Exhibition information','展览资讯']:
    /\/page\/visit\/?$/u.test(pathname)?['Visitor guide','参观指南']:SOURCE_TOPICS[evidence];
  const purpose=textPair(labels,lang)||bilingual(lang,'Further reading','延伸阅读');
  return [`<li><a href="${e(href)}" title="${e(title)}" target="_blank" rel="noopener"><span>${e(publisher)}</span>
   <small>${e(purpose)}</small><span aria-hidden="true">↗</span></a></li>`];
 });
 return links.length?`<div class="story-sources"><h3>${bilingual(lang,'Sources','来源')}</h3><ul>${links.join('')}</ul></div>`:'';
}

function detailTiming(walk,today,lang){
 const live=homeWalkStatus(walk,today),reason=walk.availability.reason;
 const state=walk.availability.status,through=walk.availability.activity_through;
 const phase=['cancelled','archived','draft'].includes(state)?state:reason==='activity_ended'||today.date>through?'ended':
  reason==='evidence_expired'||today.timestamp>=Date.parse(walk.availability.evidence_expires_at)?'unverified':state;
 const badge=live?.badge||phase;
 const status=textPair(live?NOW_BADGES[badge]:STATUS[badge]||STATUS.unavailable,lang);
 const opening=live?openingNote(live,lang,true):'';
 const localTime=String(Math.floor(today.minute/60)).padStart(2,'0')+':'+String(today.minute%60).padStart(2,'0');
 const next=live&&(walk.slots||[]).find(slot=>slot.date>today.date||slot.date===today.date&&slot.start_latest>=localTime);
 const departure=next?`${dates(next.date,next.date,lang)} · ${next.start_earliest===next.start_latest?next.start_earliest:next.start_earliest+'–'+next.start_latest}`:'';
 return {badge,status,opening,departure,canStart:!!next};
}

const EN_ADMISSION={free:'Free admission.',paid_ticket:'A ticket is required.',free_reservation:'Free admission.',venue_ticket:'A venue ticket is required.'};
const EN_BOOKING={required:'Advance booking is required.',not_required:'Booking is unnecessary.',check_availability:'Check booking availability.'};
const english=value=>typeof value==='string'&&!hasCJK(value)?value:'';

function activity(walk,lang,editorial,anchor,timing){
 const zh=lang==='zh',s=walk.subject,seasonal=walk.theme==='seasonal';
 const spans=rule=>`${rule.opens}–${rule.closes}${rule.last_entry?bilingual(lang,' · Last entry ',' · 最晚入场 ')+rule.last_entry:''}`;
 const weekly=s.schedule?.weekly||[],exceptions=Object.entries(s.schedule?.overrides||{});
 const weekdays=rule=>new Set(rule.weekdays).size===7?bilingual(lang,'Daily','每天'):rule.weekdays.map(day=>zh?day:WEEK[day]).join(zh?'、':', ');
 const hours=[...weekly.map(rule=>`<li>${e(weekdays(rule))} · ${e(spans(rule))}</li>`),
   ...exceptions.sort(([a],[b])=>a.localeCompare(b)).map(([day,rules])=>`<li>${e(dates(day,day,lang))} · ${e(rules.length?rules.map(spans).join(' / '):bilingual(lang,'Closed','休场'))}</li>`)];
 const venue=zh?s.venue.name:english(s.venue.name_en)||english(anchor?.name_en);
 const title=editorial?.subject?.[lang]||(zh?s.name:english(s.name_en)||english(walk.title.en));
 const address=zh?s.venue.address:english(s.venue.address_en)||
  (editorial?.address?.zh===s.venue.address?editorial?.address?.en:'');
 const note=walk.admission_note?.[lang];
 const admission=s.admission&&(zh?(note||s.admission.note):english(note)||[EN_ADMISSION[s.admission.mode],EN_BOOKING[s.admission.reservation]].filter(Boolean).join(' '));
 const features=(walk.features?.[lang]||s.features||[]).filter(feature=>zh||english(feature));
 const daylight=walk.home_calendar?.basis==='daylight_public_path';
 const highlight=walk.seasonal_highlight;
 const observed=s.observed_on?dates(s.observed_on,s.observed_on,lang):'';
 const when=dates(walk.availability.activity_from,walk.availability.activity_through,lang,{compactRange:seasonal});
 return `<section class="story-section story-core${seasonal?' story-core--seasonal':''}" data-appearance="${e(highlight?.appearance||'')}">
  <p class="story-core-kicker">${seasonal?bilingual(lang,'Seasonal notes','时令实况'):bilingual(lang,'The main event','核心活动')}</p>
  <h2>${e(title)}</h2>
  ${seasonal?`${seasonFeature(highlight,lang)}${observed?`<p class="story-observed">${bilingual(lang,'Observed','实况日期')} · ${e(observed)}</p>`:''}`:
   features.length?`<ul class="story-feature-list">${features.map(feature=>`<li>${e(feature)}</li>`).join('')}</ul>`:''}
  <dl class="story-event-facts">
   ${when?`<div><dt>${seasonal?bilingual(lang,'Suggested viewing window','建议观赏窗口'):bilingual(lang,'Event dates','活动日期')}</dt><dd>${e(when)}</dd></div>`:''}
   ${venue?`<div><dt>${bilingual(lang,'Where','地点')}</dt><dd>${e(venue)}${address?` · ${e(address)}`:''}</dd></div>`:''}
   <div data-detail-opening-row ${timing.opening?'':'hidden'}><dt>${bilingual(lang,'Today','今日开放状态')}</dt><dd data-detail-opening>${e(timing.opening)}</dd></div>
   ${!daylight&&hours.length?`<div><dt>${bilingual(lang,'Opening hours','开放安排')}</dt><dd><ul>${hours.join('')}</ul></dd></div>`:''}
   ${admission?`<div><dt>${bilingual(lang,'Tickets and booking','票务与预约')}</dt><dd>${e(admission)}</dd></div>`:''}
   <div data-detail-departure-row ${timing.departure?'':'hidden'}><dt>${bilingual(lang,'Suggested departure','建议出发时间')}</dt><dd data-detail-departure>${e(timing.departure)}</dd></div>
  </dl>${activitySources(walk,lang)}
 </section>`;
}

function detailStats(walk,now,t,distance,lang){
 const m=now?{metres:walk.walking_distance_m,walkingMinutes:walk.walking_minutes,totalMinutes:walk.experience_minutes,live:true}:walkingMetrics(walk.route);
 const stats=[
  [m.live?bilingual(lang,'Distance','步行距离'):bilingual(lang,'Estimated distance','预计步行距离'),distance(m.metres)],
  [m.live?bilingual(lang,'Walking time','步行时间'):bilingual(lang,'Estimated walking time','预计步行时间'),minutes(m.walkingMinutes,t)],
  [bilingual(lang,'Estimated experience','预计总体验时长'),Number.isFinite(m.totalMinutes)?experienceLength(m.totalMinutes,lang,true):'—'],
  [bilingual(lang,'Stops','路线节点'),now?walk.stop_count:walk.stops.length],
 ];
 return `<dl class="story-detail-stats">${stats.map(([label,value])=>`<div><dt>${label}</dt><dd>${e(value)}</dd></div>`).join('')}</dl>`;
}

function walkButton(walk,kind,lang,enabled){
 return `<button type="button" class="button primary story-start" data-action="${kind==='now'?'now-start':'curated-start'}" data-value="${e(walk.id)}" data-detail-start ${enabled?'':'hidden'}>
  ${bilingual(lang,'Walk this route','走这条路线')} ${icon('arrow')}</button>`;
}

export function walkDetails({kind,walk,state,t,distance,photoIndex,error,today}){
 const lang=state.lang,now=kind==='now';
 const back=now?bilingual(lang,'Back to Shanghai Now','返回此刻上海'):bilingual(lang,'Back to Curated Walks','返回精选漫游');
 const backLink=`<a class="story-back" href="#${walkSection(kind)}">${icon('back')} ${back}</a>`;
 if(!walk)return `<main id="main" class="story-details">${backLink}
  <p role="status">${error?bilingual(lang,'This walk could not be loaded.','暂时无法读取这条路线。'):bilingual(lang,'Loading walk…','正在读取路线…')}</p></main>`;
 const name=text(walk.title,lang),editorial=state.content?.walk_details?.[walk.id];
 const {stops,photos}=detailImages(walk,kind,state);
 const timing=now?detailTiming(walk,today,lang):null;
 const paragraphs=editorial?.overview?.[lang]||[text(now?walk.description:walk.introduction,lang)];
 const highlights=editorial?.highlights||[];
 const start=walkButton(walk,kind,lang,!now||timing.canStart);
 return `<main id="main" class="story-details story-details--${kind}">
  ${backLink}
  <header class="story-title">
   <div class="story-detail-meta"><span class="story-theme">${e(now?textPair(THEMES[walk.theme],lang):bilingual(lang,'Curated Walks','精选漫游'))}</span>
    ${now?`<span class="story-detail-status" data-detail-status data-badge="${timing.badge}" aria-live="polite">${e(timing.status)}</span>`:''}</div>
   <h1>${e(name)}</h1>
  </header>
  ${detailGallery(photos,photoIndex,lang)}${photoCredits(photos,lang)}
  <div class="story-detail-summary">
   ${detailStats(walk,now,t,distance,lang)}
   <div class="story-detail-actions">${favoriteButton(state,now?'shanghai_now':'curated',walk.id,{compact:true})}${start}</div>
  </div>
  <div class="story-reading">
   <section class="story-section story-overview"><h2>${bilingual(lang,'Route Overview','路线概览')}</h2>
    ${paragraphs.filter(Boolean).map(paragraph=>`<p>${e(paragraph)}</p>`).join('')}
    ${highlights.length?`<ul class="story-highlights">${highlights.map(item=>`<li>${icon(item.icon)}${e(text(item.label,lang))}</li>`).join('')}</ul>`:''}
   </section>
   ${now?activity(walk,lang,editorial,stops.find(item=>item.stop.role?.endsWith('_anchor'))?.place,timing):''}
   <section class="story-section"><h2>${bilingual(lang,'Along the way','沿途节点')}</h2>
    <ol class="story-timeline">${stops.map(({stop,label,photo},index)=>{
     const anchor=stop.role==='seasonal_anchor'?bilingual(lang,'Seasonal highlight','时令看点'):stop.role==='event_anchor'?bilingual(lang,'Main event','核心活动'):'';
     const intro=editorial?.stops?.[stop.place_id||stop.poi_id]?.[lang]||text(stop.description,lang)||(now?stop.experience:'');
     return `<li ${anchor?'data-anchor':''}><span class="story-stop-number">${index+1}</span>${detailPhoto(photo,'story-stop-photo',false,true)}
      <div class="story-stop-copy">${anchor?`<span class="story-stop-anchor">${anchor}</span>`:''}
       <h3>${!now?`<button class="story-stop-link" data-action="gallery-poi" data-value="${e(stop.poi_id)}">${e(label)} <span aria-hidden="true">↗</span></button>`:e(label)}</h3>
       <p>${e(intro)}</p></div></li>`;
    }).join('')}</ol>
    ${!now&&safeAsset(walk.map_image)?`<a class="story-preview-map" href="${e(walk.map_image)}" target="_blank" rel="noopener"><img src="${e(walk.map_image)}" alt="${e(name+' · '+bilingual(lang,'Route map','步行地图'))}" loading="lazy"></a>`:''}
   </section>
   <div class="story-close">${start}${now?`<p data-detail-unavailable ${timing.canStart?'hidden':''}>${bilingual(lang,'There is no currently verified departure for this walk.', '这条路线当前没有通过核验的出发时段。')}</p>`:''}</div>
  </div>
 </main>`;
}

export function bindWalkDetails(root,story,lang,clock){
 const abort=new AbortController(),{signal}=abort;
 bindDetailGallery(root,story,lang,signal);
 if(story.kind!=='now')return ()=>abort.abort();
 const badge=root.querySelector('[data-detail-status]');
 if(!badge)return ()=>abort.abort();
 const opening=root.querySelector('[data-detail-opening]');
 const departure=root.querySelector('[data-detail-departure]');
 const starts=root.querySelectorAll('[data-detail-start]');
 const unavailable=root.querySelector('[data-detail-unavailable]');
 const refresh=()=>{
  const next=detailTiming(story.walk,shanghaiToday((story.clock||clock)()),lang);
  if(badge.textContent!==next.status)badge.textContent=next.status;
  badge.dataset.badge=next.badge;
  opening.textContent=next.opening;opening.parentElement.hidden=!next.opening;
  departure.textContent=next.departure;departure.parentElement.hidden=!next.departure;
  starts.forEach(button=>button.hidden=!next.canStart);
  unavailable.hidden=next.canStart;
 };
 const timer=setInterval(refresh,15000);
 document.addEventListener('visibilitychange',refresh,{signal});
 return ()=>{clearInterval(timer);abort.abort();};
}
