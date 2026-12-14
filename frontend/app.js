import {WalkVoice} from './walk-voice.js';
import {walkHeading,walkWorkspace,walkItinerary,walkSheet} from './walk-layout.js';
import {MineController} from './mine-controller.js';
import {siteNavigation} from './navigation-view.js';
import {emptyWalk} from './account-view.js';
import {accountView,favoriteButton,AccountController} from './account.js';
import {bindHomeDates,bindWalkDetails,homeWalkRail,walkDetails,walkSection} from './walk-stories.js';
import {bindWalkRails} from './home-walk-rail.js';
import {homeClock,shanghaiToday} from './home-availability.js';
import {newSetup,markExplicit,setupError} from './setup-state.js';
import {setupView,pickerView} from './setup-view.js';
import {generationView} from './generation-view.js';
import {bindMobileSheet} from './mobile-sheet.js';
import {WalkLocationController} from './walk-location.js';
import {NavigationController} from './navigation-controller.js';
import {ArrivalController} from './arrival-controller.js';
import {resolvePoiImage,bindImageFallbacks} from './poi-images.js';
import {settlementPage} from './walk-controls.js';
import {api,setTripContext} from './api.js';
import {translator} from './i18n.js';
import {escapeHTML as e,poiName,minutes,distance as formatDistance,walkingMetrics,remaining,hasCJK,walkSummary} from './lib.js';
import {icon,button,iconButton,imageSlot,skeleton,openingStatus,culturalBridge} from './components.js';
import {MapController} from './map-controller.js';

const root=document.querySelector('#app');
bindImageFallbacks(root);
const state={lang:localStorage.getItem('tracemate-language')||'en',screen:'home',data:null,content:null,trip:null,settlement:null,
  form:newSetup(),forms:{},
  selected:null,detail:null,tab:'overview',nearbyCategory:'CAFE',nearby:null,nearbyBusy:false,nearbyError:null,
  info:{},reality:null,realityBusy:false,realityKey:null,error:null,busy:false,entry:null,mobileView:'map',sheetStop:52,galleryZone:'',modal:null,motionPaused:false,turnResult:null,chatText:""};
if(!['en','zh'].includes(state.lang))state.lang='en';
let map=null,mapTripId=null,mapViewport=null,orbitFrame=0,nearbyRequest=0,realityRequest=0,itineraryScroll=0;
const distance=formatDistance;
const t=key=>translator(state.lang)(key);
const accountController=new AccountController({state,render,navigate,bootstrap:boot,onRestore:()=>mine.restore()});
const pois=()=>state.data?.pois||[];
const getPoi=id=>pois().find(p=>p.id===id);
const name=id=>poiName(getPoi(id)||state.trip?.active_route.ordered_pois.find(stop=>stop.poi_id===id),state.lang);
const route=()=>state.trip?.active_route;
setTripContext(()=>state.trip?.trip_id||null);
const active=()=>state.trip?.status==='ACTIVE';
const themeFor=id=>['stone','sage','clay','blue','amber'][Number(id?.replace('p','')||0)%5];
const arrivals=new ArrivalController({state,t,name,render});
const navigation=new NavigationController({state,t,name,getPoi,arrivals,render,distance,refreshReality:()=>loadReality(true),
 refreshMap:()=>mine.classic?mine.updateMap():map?.update(mapOptions()),fit:()=>mine.classic?mine.map?.fit():map?.fit()});
const walkLocation=new WalkLocationController({state,navigation,arrivals,render,focus:()=>(mine.classic?mine.map:map)?.focus('__user__'),t,
 onFix:pos=>mine.classicPosition(pos)});
navigation.startReady=()=>walkLocation.ready()&&(!mine.classic||mine.classicSynchronized&&!mine.needsClassicPreview);navigation.startStatus=()=>mine.classic&&!mine.classicSynchronized?'syncingWalkRoute':walkLocation.status();navigation.requestLocation=()=>{const p=state.userLocation;if(p&&Date.now()-p.timestamp<=30000)return navigation.setOrigin(p,{kind:'gps'});navigation.origin=null;walkLocation.retry();};
const walkVoice=new WalkVoice();
const mine=new MineController({state,render,t,navigate,placePhoto:photo});
Object.assign(mine,{
 shanghaiClock:()=>shanghaiClock(),
 classicMap:()=>({userLocation:state.userLocation,heading:navigation.heading(),guidance:navigation.guidance,onLocate:locate}),
 classicStart:()=>navigation.panel(),
 walkWeather:()=>weatherContext(mine.weatherData?.id===mine.task?.id?mine.weatherData.data:state.reality?.weather,mine.weatherLoading===mine.task?.id),
 classicEnd:()=>dispatch('end'),
 syncClassicTrip:async()=>{const data=await api.bootstrap();if(data.trip?.trip_id===state.trip?.trip_id&&data.trip?.state_revision<state.trip?.state_revision)return;applyBootstrap(data);state.realityKey=null;walkLocation.initialized=false;if(state.screen==='route')loadReality();},
 backToPlanning:mode=>{selectPlanningMode(mode);navigate('plan');},
 onSettled:showSettlement,exploredIds
});
arrivals.onArrival=(id,source)=>{
 if(source!=='MANUAL'||!mine.classic||mine.task.simulation_of)return;
 const node=Object.values(mine.task.nodes).find(n=>n.classic_id===id);
 if(node)mine.action('arrive_node',{node_id:node.node_id}).catch(()=>{});
};

function photo(id,cls=''){return imageSlot(resolvePoiImage(id,{manifest:state.imageManifest,curated:state.content?.pois,poi:getPoi(id),lang:state.lang}),name(id),cls,`poi-${id}`);}
function announce(text){document.querySelector('#announcement').textContent=text;}
function navigate(screen){state.error=null;state.entry=null;state.detail=null;if(location.hash===`#${screen}`)showScreen(screen);else location.hash=screen;}
function selectPlanningMode(mode){if(state.form.mode!==mode){state.forms[state.form.mode]=state.form;state.form=state.forms[mode]||newSetup(mode);}}
const screens=['home','plan','preview','explore','route','me'];
let unbindWalkRails=null;
let unbindWalkDetails=null;
const homeRailMemory=new Map();
let shanghaiClock=homeClock();
let screenRequest=0;

import {bindDeveloperTools} from './mobile-tools.js';
function syncLanguage(lang){
 const zh=lang==='zh',locale=zh?'zh-CN':'en';
 if(document.documentElement.lang===locale)return;
 document.documentElement.lang=locale;
 document.title=zh?'TraceMate 沪迹｜上海，慢慢走。':'TraceMate — Shanghai, at your pace.';
 document.querySelector('meta[name="description"]').content=zh?'逛街巷、看展览，跟着 TraceMate 发现上海，规划自己的漫游路线。':'Personal city walks, local perspectives. Discover Shanghai at your own pace with TraceMate.';
}
function header(){return `<header class="site-header ${state.screen==='route'?'workspace-header':''}"><a class="wordmark" href="#home" aria-label="TraceMate · ${state.lang==='zh'?'首页':'Home'}"><img src="/assets/brand.jpg" alt="">TraceMate<span class="brand-local">沪迹</span></a>${siteNavigation({state,t})}<div class="header-right"><button class="language-switch" data-action="language" aria-label="${e(t('language'))}"><span class="${state.lang==='en'?'current':''}">EN</span><span class="slash">/</span><span class="${state.lang==='zh'?'current':''}">${state.lang==='en'?'ZH':'中文'}</span></button></div></header>`;}
function errorBanner(){return state.error?`<div class="error-banner ${state.screen==='plan'?'setup-error-banner':''}" role="alert"><span>${e(t(state.error))}</span><button data-action="clear-error" aria-label="${e(t('close'))}">${icon('close')}</button></div>`:'';}
function footer(){return `<footer class="site-footer"><span class="wordmark">TraceMate${state.lang==='zh'?'<span>沪迹</span>':''}</span><p>${e(t('footer'))}</p><span>${e(t('footerCity'))} ↗</span></footer>`;}
function scrollToWalks(){const label=state.lang==='zh'?'发现更多路线':'FIND YOUR NEXT WALK';return `<a class="story-scroll-cue" href="#shanghai-now"><span>${label}</span><span class="story-down" aria-hidden="true">↓</span></a>`;}
function homeWalks(){
 const today=shanghaiToday(shanghaiClock());
 return homeWalkRail(state.nowWalks||[],'now',state,t,distance,today)+homeWalkRail(state.curated||[],'curated',state,t,distance,today)+footer();
}
function setNowWalks(data){state.nowWalks=data.walks;shanghaiClock=homeClock(data.as_of);}

const mobileCoverQuery=matchMedia('(max-width:760px), (max-width:1024px) and (pointer:coarse)');
function mobileHome(cards){
 const zh=state.lang==='zh';
 const photos=cards.map((slot,i)=>`<div class="journal-photo">${imageSlot(slot,'','','',i<2)}<span>${String(i+1).padStart(2,'0')} / ${e(t(slot.label))}</span></div>`).join('');
 return `<main id="main" class="landing mobile-journal"><section class="journal-cover" aria-labelledby="journal-title">
 <div class="journal-kicker"><span>SHANGHAI FIELD NOTES</span><span>31° N / 121° E</span></div>
 <div class="journal-heading"><p>${zh?'每条街巷，都藏着上海的故事。':'A city of stories. A walk of your own.'}</p><h1 id="journal-title">${zh?'上海，<span>慢慢走。</span>':'Meet<span>Shanghai.</span>'}</h1><span class="journal-aside">${zh?'从街角出发':'At your own pace.'}</span></div>
 <div class="journal-gallery" aria-hidden="true"><svg class="journal-thread" viewBox="0 0 440 300" preserveAspectRatio="none"><path d="M-20 230 C100 330 370 310 380 140 S240 0 270 80 S460 180 490 20"/></svg><div class="journal-reel"><div class="journal-group">${photos}</div><div class="journal-group">${photos}</div></div><span class="journal-stamp">${zh?'在地视角<br>自由漫游':'LOCAL STORIES<br>YOUR OWN WALK'}<b>↗</b></span></div>
  <div class="journal-bottom"><div class="journal-actions">${button(t('planCta'),'plan','primary hero-entry')}</div>${scrollToWalks()}</div>
  </section>${homeWalks()}</main>`;
}
mobileCoverQuery.addEventListener('change',()=>{if(state.screen==='home'&&state.data&&!state.busy&&!state.entry)render();});
function home(){const cards=state.content?.hero||[];if(mobileCoverQuery.matches)return mobileHome(cards);return `<main id="main" class="landing">
 <section class="hero"><div class="hero-orbit" aria-hidden="true">${cards.map((slot,i)=>`<div class="orbit-card" data-orbit="${i}">${imageSlot(slot,t(slot.label),'',slot.id,i<2)}<span class="orbit-caption"><span>${String(i+1).padStart(2,'0')} / ${e(t(slot.label))}</span><span>↗</span></span></div>`).join('')}</div>
 <div class="hero-copy"><p class="eyebrow">${e(t('heroEyebrow'))}</p><h1><span>${e(t('heroOne'))}</span><span class="display-second">${e(t('heroTwo'))}</span></h1><div class="hero-actions">${button(t('planCta'),'plan','primary hero-entry')}</div></div>
  <div class="hero-foot"><div><span>${e(t('location'))}</span><small>${e(t('coordinates'))}</small></div>${scrollToWalks()}<button class="motion-toggle" data-action="motion">${icon(state.motionPaused?'play':'pause')}<span>${e(t(state.motionPaused?'play':'pause'))}</span></button></div></section>
  ${homeWalks()}</main>`;}

function chip(value,label,selected,action,extra=''){return `<button class="chip ${selected?'selected':''}" aria-pressed="${!!selected}" data-action="${action}" data-value="${e(value)}" ${extra}>${e(label)}</button>`;}
function modeSelector(){return `<div class="mode-selector" role="group" aria-label="${e(t('modeLabel'))}">${['plan_for_me','places_in_mind','make_it_mine'].map((mode,i)=>`<button data-action="mode" data-value="${mode}" class="mode-option ${state.form.mode===mode?'selected':''}" aria-pressed="${state.form.mode===mode}"><span class="mode-number">0${i+1}</span><strong>${e(t(mode))}</strong><small>${e(mode==='make_it_mine'?(state.lang==='zh'?'导入小红书链接、文字或截图，生成自己的路线。':'Turn a saved guide into your own walk'):t(`${mode}_desc`))}</small><span class="mode-check">${state.form.mode===mode?icon('check'):''}</span></button>`).join('')}</div>`;}
function zoneCards(){return `<div class="zone-grid">${state.data.zones.map(z=>`<button type="button" class="zone-card" data-action="choose-zone" data-value="${z.id}">${imageSlot(state.content?.zones?.[z.id]||{theme:'sage'},z[state.lang==='zh'?'name_zh':'name_en'],'zone-photo',`zone-${z.id}`)}<strong>${e(z[state.lang==='zh'?'name_zh':'name_en'])}</strong>${icon('arrow')}</button>`).join('')}</div>`;}
function placePicker(){return pickerView({state,t,photo});}
function setup(){return setupView({state,t,chip,modeSelector,photo,zoneCards});}

function generating(){return generationView(t);}
function entryState(){const entry=state.entry;const questions=entry.intent?.clarification_requests||[];return `<main id="main" class="result-page"><span class="eyebrow">TRACEMATE / ${e(t('plan'))}</span><h1>${e(t(entry.status.startsWith('needs_')?'clarification':'routeFailureTitle'))}</h1><p>${e(t(entry.status==='needs_route_quality_clarification'?'qualityQuestion':entry.status==='needs_clarification'?(entry.setup_reason||'setupClarify'):'noRoute'))}</p>
 ${entry.status==='needs_route_quality_clarification'?`<div class="clarification-options">${entry.route_quality.options.map(o=>button(t(o.value)==o.value?`${t('addTheme')} ${t(o.value)}`:t(o.value),'quality','secondary',`data-value="${e(o.value)}"`)).join('')}</div>`:entry.status==='needs_clarification'?`<form id="clarify-form">${entry.setup_reason==='setupAreaConflict'?`<p>${e(t('setupSelectedForConflict'))}: ${entry.intent.must_go_poi_ids.map(id=>e(name(id))).join(', ')}</p>`:''}${questions.map(q=>`<fieldset><legend>${e(t(({available_minutes:'time',interest_tags:'interests',must_go_poi_ids:'choosePlaces',start_location_text:'start',preferred_zone:'area',travel_pace:'pace'})[q.field]||'clarification'))}</legend>${q.options.map(o=>`<label class="clarification-choice"><input type="${q.input_type==='multi_choice'?'checkbox':'radio'}" name="${q.field}" value="${e(JSON.stringify(o.value))}" ${q.input_type==='multi_choice'?'':'required'}><span>${e(q.field==='must_go_poi_ids'?name(o.value):q.field==='available_minutes'?minutes(o.value,t):q.field==='preferred_zone'?(state.data.zones.find(z=>z.id===o.value)?.[state.lang==='zh'?'name_zh':'name_en']||o.value):q.field==='start_location_text'?o.label:t(o.value))}</span></label>`).join('')}</fieldset>`).join('')}<button class="button primary" type="submit">${e(t('continue'))}${icon('arrow')}</button></form>`:''}
 ${entry.feasibility&&!entry.feasibility.feasible?`<p>${e(t('setupFeasibilityHint'))}${entry.feasibility.estimated_candidate_minutes?` · ${e(t('approximate'))} ${minutes(Math.ceil(entry.feasibility.estimated_candidate_minutes),t)}`:''}</p>`:''}${entry.status==='composition_failure'?`<p>${e(t('setupCompositionFailure'))}</p>`:''}${state.lang==='zh'&&entry.errors?.length?`<details class="original-note"><summary>${e(t('originalNote'))}</summary><p>${e(entry.errors.join(' '))}</p></details>`:''}<div>${button(t('adjust'),'back-setup','text')}</div></main>`;}

function zoneIntroductions(){const zone=state.data.zones.find(z=>z.id===state.galleryZone),intro=zone&&state.content?.zones?.[zone.id]?.introduction?.[state.lang];return intro?`<section class="zone-introduction" aria-label="${e(zone[state.lang==='zh'?'name_zh':'name_en'])}"><p>${e(intro)}</p></section>`:'';}
function gallery(){const filtered=pois().filter(p=>!state.galleryZone||p.zone_id===state.galleryZone);return `<main id="main" class="gallery-page"><div class="gallery-heading"><span class="eyebrow">${e(t('galleryEyebrow'))}</span><h1>${e(t('galleryTitle'))}</h1><p>${e(t('galleryCopy'))}</p></div><div class="chips gallery-filters">${chip('',t('browseAll'),!state.galleryZone,'gallery-zone')}${(state.data?.zones||[]).map(z=>chip(z.id,z[state.lang==='zh'?'name_zh':'name_en'],state.galleryZone===z.id,'gallery-zone')).join('')}</div>${zoneIntroductions()}<div class="place-grid">${filtered.map(p=>`<button class="gallery-place" data-action="gallery-poi" data-value="${p.id}">${photo(p.id,'gallery-image')}<span class="eyebrow">${e(p.category?.[state.lang==='zh'?'zh':'en']||'Shanghai')}</span><h2>${e(poiName(p,state.lang))}</h2><span class="gallery-meta">${e(p[state.lang==='zh'?'zone_zh':'zone_en'])}${icon('arrow')}</span></button>`).join('')}</div></main>`;}

function weatherContext(weather=state.reality?.weather,busy=state.realityBusy){if(busy)return `<span class="weather-context">${icon('sun')}${e(t('contextLoading'))}</span>`;if(!weather||weather.data_status==='UNAVAILABLE')return `<span class="weather-context muted">${icon('sun')}${e(t('weatherUnavailable'))}</span>`;let text=weather.weather_text||'';if(state.lang==='en'){text=text.includes('雪')?t('snow'):text.includes('雨')?t('rain'):text==='晴'?t('sunny'):text.includes('云')||text==='阴'?t('cloudy'):hasCJK(text)?t('conditions'):text;}
 return `<span class="weather-context" title="${e(weather.report_time||'')}">${icon('sun')}${weather.temperature_c??'—'}°C <span>· ${e(text)}</span></span>`;}
function workspace(){
 if(state.settlement)return settlement();
 if(!state.trip)return emptyWalk(state.lang);
 if(['COMPLETED','ABANDONED'].includes(state.trip.status))return settlement();
 const plan=route(),trip=state.trip,walking=active(),metrics=walkingMetrics(plan),zh=state.lang==='zh';
 const zone=state.data?.zones?.find(z=>z.id===plan.selected_zone),next=remaining(trip)[0],nextName=next?name(next.poi_id):walking?(zh?'已到达终点':'At the end of your route'):'';
 const legs=new Map((plan.walking_legs||[]).map(leg=>[leg.to_poi_id,leg]));
 const stops=plan.ordered_pois.map((stop,i)=>{
  const id=stop.poi_id,visited=trip.visited_poi_ids.includes(id),skipped=trip.skipped_poi_ids.includes(id),leg=legs.get(id);
  return {id,name:name(id),category:getPoi(id)?.category?.[state.lang],image:photo(id),
   action:`data-action="poi" data-value="${e(id)}"`,selected:state.selected===id,visited,past:visited||skipped,required:stop.must_go,
   status:t(visited?'completed':skipped?'skipped':'visit'),stayMinutes:stop.estimated_stay_minutes,
   leg:leg?{metres:leg.distance_m,minutes:leg.duration_s==null?null:leg.duration_s/60,approximate:leg.status!=='AVAILABLE'}:i?{}:null};
 });
 const sheet=walkSheet({t,lang:state.lang,active:walking,next:nextName,controls:
  button(t('map'),'sheet-map','secondary')+button(walking?t('currentStop'):(zh?'前往起点':'Smart Start'),'sheet-plan','secondary')+button(t('itinerary'),'sheet-list','secondary')});
 const heading=walkHeading({eyebrow:t(walking?'currentStop':'routeLabel'),title:walking?nextName:[stops[0]?.name,stops.at(-1)?.name].filter(Boolean).join(' → ')||zone?.[zh?'name_zh':'name_en']||t('routeTitle'),
  description:t('routeDescription'),weather:weatherContext(),metrics:[[distance(metrics.metres),t('walking')],[minutes(metrics.totalMinutes,t),t('totalTime')],[stops.length,t('stops')]],
  metricAction:favoriteButton(state,'trip',trip.trip_id),extra:`<span class="route-data-status">${metrics.live?icon('check'):''}${e(t(metrics.live?'liveWalking':'approximate'))}</span>`});
 return walkWorkspace({t,heading,sheet,sidebar:navigation.panel(),itinerary:walkItinerary({stops,t}),
  footer:walking?button(t('stopWalk'),'end','text'):button(t('regenerate'),'regenerate','text'),mobileView:state.mobileView});
}

function nearbyList(){if(state.nearbyBusy)return `<div class="panel-loading" role="status">${skeleton()}<p>${e(t('nearbyLoading'))}</p></div>`;if(state.nearbyError||state.nearby?.status==='UNAVAILABLE')return `<div class="empty-state"><p>${e(t('nearbyError'))}</p>${button(t('retry'),'nearby-retry','secondary')}</div>`;const results=state.nearby?.results||[];return results.length?`<div class="nearby-list">${results.map(p=>`<article class="nearby-item ${state.selected===p.service_poi_id?'selected':''}" data-stop="${e(p.service_poi_id)}"><span class="nearby-symbol">${icon('compass')}</span><div><h3>${e(serviceName(p))}</h3><p>${e(t(p.primary_category))} · ${distance(p.distance_m)}</p>${openingStatus(p,t)}<div class="nearby-actions"><button class="text-link" data-action="nearby-map" data-value="${e(p.service_poi_id)}">${e(t('onMap'))} ↗</button><button class="button secondary" data-action="nav-directions" data-value="${e(p.service_poi_id)}">${e(t('directions'))} ↗</button></div>${p.address?`<details><summary>${e(t('details'))}</summary><p>${e(state.lang==='en'?(p.address_en||(!hasCJK(p.address)?p.address:t('addressEnglishUnavailable'))):p.address)}</p>${p.tel?`<p>${e(state.lang==='en'?p.tel.replace(/转/g,' ext. ').replace(/[\u3400-\u9fff]/gu,''):p.tel)}</p>`:''}</details>`:''}</div></article>`).join('')}</div>`:`<div class="empty-state"><span>↗</span><p>${e(t('nearbyEmpty').replace('{radius}',distance(800)))}</p></div>`;}
function detail(){if(!state.detail||state.screen==='route')return '';const pid=state.detail,poi=getPoi(pid);if(!poi)return '';const info=state.info[pid],stop=route()?.ordered_pois.find(s=>s.poi_id===pid);const summary=poi.summary?.[state.lang==='zh'?'summary_zh':'summary_en'];const original=false;return `<div class="detail-shade" data-action="close-detail"></div><aside class="poi-detail" role="dialog" aria-modal="true" aria-label="${e(poiName(poi,state.lang))}"><div class="detail-top"><span class="eyebrow">${e(t('location'))}</span>${iconButton('close',t('close'),'close-detail')}</div><div class="detail-heading"><span class="eyebrow">${e(poi.category?.[state.lang==='zh'?'zh':'en']||'')}</span><h2>${e(poiName(poi,state.lang))}</h2>${state.lang==='zh'?`<p>${e(poi.name_en)}</p>`:''}</div>${favoriteButton(state,'poi',pid)}${photo(pid,'detail-image')}<div class="detail-tabs" role="tablist">${['overview','story','nearby'].map(tab=>`<button role="tab" aria-selected="${state.tab===tab}" data-action="detail-tab" data-value="${tab}">${e(t(tab))}</button>`).join('')}</div><div class="detail-content" role="tabpanel">
 ${state.tab==='overview'?`<div class="detail-meta">${stop?`<span>${minutes(stop.estimated_stay_minutes,t)} ${e(t('visit'))}</span>`:''}${info?openingStatus(info,t):skeleton()}</div>${info?.opentime_today?`<p class="small muted">${e(state.lang==='en'&&hasCJK(info.opentime_today)?t('hoursUnknown'):info.opentime_today)}</p>`:''}<section class="place-introduction">${original?`<small class="muted">${e(t('originalChinese'))}</small>`:''}<p>${e(summary||original||t('summaryUnavailable'))}</p></section><button class="story-prompt" data-action="detail-tab" data-value="story"><span class="eyebrow">${e(t('cultureEyebrow'))}</span><span>${e(t('lookFor'))}${icon('arrow')}</span></button>${state.screen!=='route'?button(state.screen==='plan'&&state.form.mode==='places_in_mind'?(state.lang==='zh'?(state.form.places.includes(pid)?'移除':'添加'):(state.form.places.includes(pid)?'Remove':'Add')):t(active()?'addCore':'chooseForWalk'),'choose-for-walk','primary',`data-value="${pid}"`):''}`:
 state.tab==='story'?culturalBridge(state.content?.cultural_bridge?.places?.[pid],state.lang,t):`<h3 class="nearby-title">${e(t('nearbyTitle'))}</h3><p class="muted small">${e(t('nearbyCopy'))}</p><div class="nearby-filters">${['CAFE','RESTAURANT','TEA_DRINK','DESSERT_ICE_CREAM','CONVENIENCE_STORE','RESTROOM','MALL'].map(c=>chip(c,t(c),state.nearbyCategory===c,'nearby-category')).join('')}</div>${nearbyList()}<p class="nearby-distance-note">${e(t('nearbyDistanceNote'))}</p>`}
 </div></aside>`;}
function modal(){if(!state.modal)return '';if(state.modal.type==='switch-area')return areaSwitchDialog();if(state.modal.type==='replace')return extraModal();
 if(state.modal.type==='route-end'){
  const zh=state.lang==='zh';return `<dialog id="action-dialog" aria-labelledby="modal-title"><div class="dialog-top">${iconButton('close',t('close'),'close-modal')}</div><h2 id="modal-title">${zh?'已到达漫游终点':'You’ve reached your destination'}</h2><p>${zh?'是否结束本次漫游并查看记录？你也可以继续漫游。':'End this walk and view your record, or keep walking.'}</p><div class="dialog-actions">${button(zh?'继续漫游':'Keep walking','close-modal','secondary')}${button(zh?'结束并查看记录':'End & view record','confirm-action')}</div></dialog>`;
 }
 const replan=state.modal.type==='replan';return `<dialog id="action-dialog" aria-labelledby="modal-title"><div class="dialog-top">${iconButton('close',t('close'),'close-modal')}</div><span class="eyebrow">TRACEMATE</span><h2 id="modal-title">${e(t(replan?'replanTitle':state.modal.type==='skip'?'skipConfirm':'endConfirm'))}</h2><p>${e(t(replan?'replanNotice':state.modal.type==='skip'?'skipCopy':'endCopy'))}</p>${replan?`<form id="replan-form"><label class="field-label">${e(t('remainingTime'))}<input name="minutes" type="number" min="1" max="${Math.ceil(state.trip.remaining_minutes)}" value="${Math.ceil(state.trip.remaining_minutes)}" required></label><label class="field-label">${e(t('pace'))}<select name="pace">${['quick','standard','deep'].map(p=>`<option value="${p}" ${state.trip.current_intent.travel_pace===p?'selected':''}>${e(t(p))}</option>`).join('')}</select></label><button class="button primary" type="submit">${e(t('replanCta'))}${icon('arrow')}</button></form>`:`<div class="dialog-actions">${button(t('cancel'),'close-modal','secondary')}${button(t(state.modal.type==='skip'?'confirmSkip':'confirmEnd'),'confirm-action')}</div>`}</dialog>`;}

// Keep a live SDK container connected during route rerenders, including its first load.
function replaceApp(markup,workspace){
 if(!workspace){root.innerHTML=markup;return;}
 const template=document.createElement('template');template.innerHTML=markup;
 const replacement=template.content.querySelector('.workspace');
 if(!replacement){root.innerHTML=markup;return;}
 workspace.className=replacement.className;
 for(const child of [...workspace.children])if(child.id!=='route-map')child.remove();
 const mapNode=workspace.querySelector('#route-map');let afterMap=false;
 for(const child of [...replacement.children]){if(child.id==='route-map'){afterMap=true;continue;}if(afterMap)workspace.append(child);else workspace.insertBefore(child,mapNode);}
 for(const child of [...root.children])if(child!==workspace)child.remove();
 let afterWorkspace=false;for(const child of [...template.content.children]){if(child===replacement){afterWorkspace=true;continue;}if(afterWorkspace)root.append(child);else root.insertBefore(child,workspace);}
}
function render(){
 unbindWalkRails?.();unbindWalkRails=null;
 unbindWalkDetails?.();unbindWalkDetails=null;
 const showingSettlement=state.screen==='route'&&!!state.settlement;
 if((state.screen==='route'&&!showingSettlement||state.screen==='preview'&&mine.previewKind==='classic')&&state.trip)mine.attachClassic();
 if(state.screen==='route'&&!showingSettlement&&mine.needsClassicPreview){mine.openClassicPreview(state.trip);return;}
 if(state.screen==='route'&&!showingSettlement&&state.trip?.status==='PLANNED'&&!mine.classic){
  // A generated walk must finish preview before exposing Smart Start. Wait
  // for its shared task, or return to the preview's retry surface.
  if(mine.classicUnavailable===state.trip.trip_id+':'+state.trip.state_revision){mine.openClassicPreview(state.trip);mine.previewError=true;return;}
  mine.suspend();walkLocation.stop();navigation.cancelGps?.();root.innerHTML=header()+generating();bind();return;
 }
 if(mine.isActive()){
  if(state.screen==='route'&&mine.classic&&mine.task.mine_status==='ready'&&!mine.task.simulation_of){
   navigation.sync();walkLocation.sync();
   if(state.userLocation)queueMicrotask(()=>mine.classicPosition(state.userLocation));
  }else {walkLocation.stop();navigation.cancelGps?.();}
  map?.host.remove();
  if(state.screen==='route'){arrivals.sync();recordExploration();}
  document.body.classList.add('app-surface');
  mine.mount(root,header(),modeSelector());
  if(state.modal){root.insertAdjacentHTML('beforeend',modal());const dialog=root.querySelector('#action-dialog');dialog.showModal();dialog.oncancel=()=>{state.modal=null;};}
  if(state.error)root.insertAdjacentHTML('beforeend',errorBanner());
  bind();
  root.querySelector('.arrived-history')?.addEventListener('toggle',event=>arrivals.historyExpanded=event.target.open);
  return;
 }
 // The manual classic fallback is only used when the shared walk workspace
 // cannot attach. It still offers explicit settlement instead of auto-ending.
 if(state.screen==='route'&&!showingSettlement&&!state.busy&&!state.modal&&active()&&mine.classicUnavailable===state.trip.trip_id+':'+state.trip.state_revision&&!remaining(state.trip).length){
  const last=route().ordered_pois.at(-1)?.poi_id,key=state.trip.trip_id+':'+state.trip.route_versions?.at(-1)?.version_id+':'+last;
  if(last&&state.trip.visited_poi_ids.includes(last)&&state.fallbackEndKey!==key){state.fallbackEndKey=key;state.modal={type:'route-end'};}
 }
 mine.suspend();if(showingSettlement){walkLocation.stop();navigation.cancelGps?.();}else navigation.sync();
 const detailScroll=document.querySelector('.poi-detail')?.scrollTop||0;const expanded=[...document.querySelectorAll('.account-editor[open],.account-signin[open],.arrived-history[open],.route-warnings[open],.advanced-options[open],.original-route[open],.adjustment-history[open]')].map(el=>'.'+el.classList[0]);if(!showingSettlement){arrivals.sync();walkLocation.sync();}recordExploration();const prior=document.activeElement;const inputFocus=prior?.matches('input,textarea,select')?{id:prior.id,input:prior.dataset.input,start:prior.selectionStart,end:prior.selectionEnd}:null;const focusAction=prior?.dataset?.action,focusValue=prior?.dataset?.value;const wasInDetail=!!prior?.closest('.poi-detail');itineraryScroll=document.querySelector('.itinerary-panel')?.scrollTop??itineraryScroll;const savedMapHost=map?.host;const keepWorkspace=map?.host.closest('.workspace')&&state.screen==='route'&&(!state.busy||state.turnBusy)&&!state.entry&&['PLANNED','ACTIVE'].includes(state.trip?.status)&&map.lang===state.lang&&mapTripId===state.trip.trip_id?map.host.closest('.workspace'):null;if(map){mapViewport=map.getViewport();if(showingSettlement||mapTripId!==state.trip?.trip_id||!state.trip||['COMPLETED','ABANDONED'].includes(state.trip?.status)||map.lang!==state.lang){map.destroy();map=null;}else if(!keepWorkspace)savedMapHost.remove();}cancelAnimationFrame(orbitFrame);syncLanguage(state.lang);updateNetworkNotice();document.body.classList.toggle('has-detail',!!state.detail);document.body.classList.toggle('app-surface',state.screen!=='home');document.querySelector('.skip-link').textContent=state.lang==='en'?'Skip to content':'跳到正文';
 const content=state.busy&&!state.turnBusy?generating():state.entry?entryState():state.screen==='home'?home():state.screen==='me'?accountView(state):state.screen==='explore'?gallery():state.screen==='walk'?walkDetails({...state.walkStory,state,distance,today:shanghaiToday((state.walkStory?.clock||shanghaiClock)())}):state.screen==='route'?workspace():setup();
 replaceApp(header()+errorBanner()+content+detail()+modal(),keepWorkspace);bind();for(const selector of expanded){const el=document.querySelector(selector);if(el)el.open=true;}if(wasInDetail&&document.querySelector('.poi-detail'))document.querySelector('.poi-detail').scrollTop=detailScroll;if(document.querySelector('.itinerary-panel'))document.querySelector('.itinerary-panel').scrollTop=itineraryScroll;if(state.screen==='home'&&!state.busy&&!state.entry)animateOrbit();
 bindMobileSheet({state,onResize:()=>map?.map?.resize?.()});
 if(state.screen==='home'){
  const unbindRails=bindWalkRails(root,homeRailMemory);
  const unbindDates=bindHomeDates(root,state.nowWalks||[],shanghaiClock,state.lang);
  unbindWalkRails=()=>{unbindRails();unbindDates();};
 }
 if(state.screen==='walk'&&state.walkStory?.walk)unbindWalkDetails=bindWalkDetails(root,state.walkStory,state.lang,shanghaiClock);
 const newMapHost=document.querySelector('#route-map');if(newMapHost){if(map){if(newMapHost!==savedMapHost)newMapHost.replaceWith(savedMapHost);map.update(mapOptions());}else if(!mine.classicFlight&&newMapHost.clientWidth>0)map=new MapController(newMapHost,mapOptions());}
 if(map)mapTripId=state.trip?.trip_id;
 const historyHost=document.querySelector('#route-map');if(historyHost){historyHost.querySelectorAll('.map-overlay-stack,.map-guidance-ui,.map-location-tools,.mine-chat-launcher').forEach(el=>el.remove());historyHost.insertAdjacentHTML('beforeend','<div class="map-overlay-stack">'+navigation.mapPanel()+'</div>'+walkLocation.panel());historyHost.querySelectorAll('[data-action]').forEach(el=>el.onclick=()=>dispatch(el.dataset.action,el.dataset.value));}
 if(state.modal){const d=document.querySelector('#action-dialog');d.showModal();d.oncancel=()=>{state.modal=null;};}
 const restoreFocus=()=>{if(inputFocus){const input=inputFocus.id?document.getElementById(inputFocus.id):root.querySelector(`[data-input="${CSS.escape(inputFocus.input||'')}"]`);input?.focus({preventScroll:true});if(input&&inputFocus.start!==null&&inputFocus.start!==undefined)try{input.setSelectionRange(inputFocus.start,inputFocus.end);}catch{}return;}if(focusAction){const selector=`[data-action="${CSS.escape(focusAction)}"]${focusValue!==undefined?`[data-value="${CSS.escape(focusValue)}"]`:''}`;root.querySelector(selector)?.focus({preventScroll:true});}};if(state.detail&&!wasInDetail)document.querySelector('.poi-detail [data-action="close-detail"]')?.focus({preventScroll:true});else if(!state.modal)restoreFocus();
}
function mapOptions(){return {stops:route().ordered_pois,legs:route().walking_legs,nearby:(state.nearby?.results||[]).map(p=>({...p,name:serviceName(p)})),catalogue:pois(),lang:state.lang,t,live:state.data.capabilities.live_world,jsKey:state.data.capabilities.map_js_key,userLocation:state.userLocation,heading:navigation.heading(),guidance:navigation.guidance,selected:state.selected,viewport:mapViewport,onSelect:selectPoi,onHover:highlight,onLocate:locate};}
function highlight(id){map?.highlight(id);document.querySelectorAll('[data-stop]').forEach(el=>el.classList.toggle('hovered',el.dataset.stop===id));}
function bind(){bindDeveloperTools(root,state,mine);walkVoice.bind(root,state.lang,mine.isActive()?mine.task?.id:state.trip?.trip_id);accountController.bind();document.querySelector('.setup-more')?.addEventListener('toggle',event=>{state.form.moreOpen=event.target.open;});document.querySelector('#origin-query')?.addEventListener('input',event=>{navigation.query=event.target.value;});document.querySelector('#origin-search')?.addEventListener('submit',event=>{event.preventDefault();navigation.search();});bindExtras();root.querySelectorAll('[data-action]').forEach(el=>el.addEventListener('click',event=>{event.preventDefault();dispatch(el.dataset.action,el.dataset.value);}));root.querySelectorAll('[data-input]').forEach(el=>{const fn=()=>{state.form[el.dataset.input]=el.value;state.form.error=null;if(el.dataset.input==='zone'){markExplicit(state.form,'preferred_zone');state.form.start='';}if(el.dataset.input==='query'){document.querySelector('#place-picker').innerHTML=placePicker();document.querySelectorAll('#place-picker [data-action]').forEach(b=>b.onclick=()=>dispatch(b.dataset.action,b.dataset.value));}};el.addEventListener(el.tagName==='SELECT'?'change':'input',fn);});
 root.querySelectorAll('.nearby-item').forEach(el=>{el.onmouseenter=()=>highlight(el.dataset.stop);el.onmouseleave=()=>highlight(null);});root.querySelectorAll('.stop-button[data-action=poi]').forEach(el=>{el.onmouseenter=el.onfocus=()=>highlight(el.dataset.value);el.onmouseleave=el.onblur=()=>highlight(null);});
 document.querySelector('#setup-form')?.addEventListener('submit',event=>{event.preventDefault();generate();});
 document.querySelector('#clarify-form')?.addEventListener('submit',event=>{event.preventDefault();const data=new FormData(event.target),answers={};for(const q of state.entry.intent.clarification_requests){const values=data.getAll(q.field).map(v=>JSON.parse(v));if(values.length)answers[q.field]=q.input_type==='multi_choice'?values:values[0];}for(const [field,value] of Object.entries(answers)){if(field==='available_minutes')state.form.time=value;if(field==='travel_pace')state.form.pace=value;if(field==='interest_tags')state.form.interests=value;if(field==='preferred_zone'){state.form.zone=value;if(state.entry.setup_reason==='setupAreaConflict')state.form.places=state.form.places.filter(id=>getPoi(id)?.zone_id===value);}}runGeneration(()=>api.clarify({answers}));});
 document.querySelector('#replan-form')?.addEventListener('submit',event=>{event.preventDefault();const form=new FormData(event.target);act('replan',{delta:{remaining_minutes:Number(form.get('minutes')),pace:form.get('pace')}});});
}
async function dispatch(action,value){
 if(action==='gps-retry')return walkLocation.retry();
 if(action.startsWith('nav-'))return navigation.action(action,value);
 if(action==='account-favorite'&&value?.startsWith('mine:'))return mine.toggleFavorite(value.slice(5));
 if(action==='open-saved-guide'){
  try{const task=await mine.request('/tasks/'+value);if(task.settlement?.id)await accountController.call('restore_record',{record_id:task.settlement.id});else{selectPlanningMode('make_it_mine');mine.openImportedPreview(task);}}
  catch{state.error='server_error';render();}return;
 }
 if(action==='arrival-history-place'){
  if(mine.classic){const node=Object.values(mine.task.nodes).find(n=>n.classic_id===value);if(node)mine.focusPlace(node.node_id);}
  else map?.focus(value);
  return;
 }
 if(action.startsWith('account-')){await accountController.action(action,value);return;}switch(action){
 case 'language':state.lang=state.lang==='en'?'zh':'en';localStorage.setItem('tracemate-language',state.lang);render();return;
 case 'plan':if(mine.draft?.original?.length||state.screen==='preview'&&mine.previewKind==='mine')mine.draft=null;navigate('plan');return;
 case 'replace-walk':{const body=state.modal.body;state.modal=null;await runGeneration(()=>api.generate(body));return;}
 case 'motion':state.motionPaused=!state.motionPaused;render();return;
 case 'mode':selectPlanningMode(value);state.error=null;state.entry=null;render();return;
 case 'time':state.form.time=Number(value);markExplicit(state.form,'available_minutes');render();return;
 case 'pace':state.form.pace=value;markExplicit(state.form,'travel_pace');render();return;
 case 'interest':state.form.error=null;state.form.interests=state.form.interests.includes(value)?state.form.interests.filter(v=>v!==value):[...state.form.interests,value];render();return;
 case 'choose-zone':state.form.browseZone=value;state.form.query='';render();return;
 case 'change-zone':state.form.browseZone='';render();return;
 case 'setup-poi':selectPoi(value);return;
 case 'switch-area-confirm':{const pid=state.modal.poi;state.form.places=[pid];state.form.zone=getPoi(pid).zone_id;state.form.browseZone='';state.modal=null;state.detail=null;render();return;}
 case 'turn-answer':sendTurn({text:value});return;
 case 'place':{const f=state.form,p=getPoi(value);if(!p)return;if(!f.places.includes(value)&&f.places.length&&getPoi(f.places[0]).zone_id!==p.zone_id){state.modal={type:'switch-area',poi:value};render();return;}const scroll=document.querySelector('#place-picker')?.scrollTop||0,win=scrollY;f.error=null;f.places=f.places.includes(value)?f.places.filter(v=>v!==value):[...f.places,value];f.zone=f.places.length?getPoi(f.places[0]).zone_id:'';render();if(document.querySelector('#place-picker'))document.querySelector('#place-picker').scrollTop=scroll;window.scrollTo(0,win);return;}
 case 'curated-start':{const body={curated_walk_id:value};if(active()){state.modal={type:'replace',body:{...body,replace_active:true,expected_trip_id:state.trip.trip_id,expected_revision:state.trip.state_revision}};render();return;}await runGeneration(()=>api.generate(body));return;}
 case 'now-start':{
   if(state.nowStarting)return;
   state.nowStarting=true;
   try{
    const task=await mine.request('/shanghai-now/'+encodeURIComponent(value),{});
    if(state.screen==='walk'&&state.walkStory?.id===value)mine.openImportedPreview(task);
   }catch(error){
    if(state.screen==='walk'&&state.walkStory?.id===value){state.error=error.message||'server_error';render();}
   }finally{state.nowStarting=false;}
   return;
 }
 case 'retry-curated':try{state.curated=(await api.curated()).walks;state.error=null;}catch(error){state.error=error.code||'networkError';}render();return;
 case 'gallery-zone':state.galleryZone=value;render();return;
 case 'gallery-poi':selectPoi(value);return;
 case 'poi':selectPoi(value);return;
 case 'close-detail':{const old=state.detail;state.detail=null;render();window.scrollTo(0,state.galleryScroll||0);document.querySelector(`[data-action="gallery-poi"][data-value="${old}"]`)?.focus({preventScroll:true});return;}
 case 'detail-tab':state.tab=value;render();if(value==='nearby')loadNearby();return;
 case 'nearby-category':state.nearbyCategory=value;loadNearby();return;
 case 'nearby-retry':loadNearby();return;
 case 'nearby-map':if(!['PLANNED','ACTIVE'].includes(state.trip?.status)){state.error='planForGuidance';render();return;}state.selected=value;state.detail=null;state.mobileView='map';navigate('route');render();map?.focus(value);return;
 case 'choose-for-walk':if(state.screen==='plan'&&state.form.mode==='places_in_mind'){await dispatch('place',value);if(!state.modal){state.detail=null;render();}return;}if(active()){state.detail=null;navigate('route');sendTurn({kind:'ADD_MUST_GO',targets:[value]});return;}state.forms[state.form.mode]=state.form;state.form=state.forms.places_in_mind||newSetup('places_in_mind');if(state.form.places.length&&!state.form.places.includes(value)){navigate('plan');await dispatch('place',value);return;}state.form.places=[value];state.form.zone=getPoi(value).zone_id;navigate('plan');return;
 case 'mobile-view':state.mobileView=value;state.sheetStop=value==='map'?22:88;render();return;
 case 'sheet-map':state.sheetStop=22;render();map?.focus(remaining(state.trip)[0]?.poi_id);return;
 case 'sheet-plan':state.sheetStop=88;render();document.querySelector(active()?'.active-stop':'.smart-start')?.scrollIntoView({block:'start'});return;
 case 'sheet-list':state.sheetStop=88;render();document.querySelector('.itinerary-title')?.scrollIntoView({block:'start'});return;
 case 'back-setup':state.entry=null;state.error=null;render();return;
 case 'quality':runGeneration(()=>api.clarify({answer:value}));return;
 case 'clear-error':state.error=null;render();return;
 case 'start':if(!navigation.startReady()){navigation.error=null;render();const note=document.querySelector('.start-location-note');note?.scrollIntoView({block:'nearest'});note?.animate([{opacity:1},{opacity:.3},{opacity:1}],{duration:600,iterations:2});return;}navigation.open=false;navigation.guidance=null;navigation.epoch++;navigation.pickPoint=false;act('start');return;
 case 'complete':act('complete',{poi_id:value,keep_walking:true});return;
 case 'skip':state.modal={type:'skip',poi:value};render();return;
 case 'end':state.modal={type:'end'};render();return;
 case 'confirm-action':{const m=state.modal;
  if(m.type!=='skip'&&mine.classic&&!mine.task.simulation_of&&mine.task.mine_status==='walking'){
   state.modal=null;await mine.endWalk(true).catch(error=>mine.showError(error));return;
  }
  act(m.type==='skip'?'skip':remaining(state.trip).length||!state.trip.visited_poi_ids.length?'abandon':'finish',{poi_id:m.poi});return;}
 case 'close-modal':state.modal=null;render();return;
 case 'adjust':if(active()){state.modal={type:'replan'};render();}else navigate('plan');return;
 case 'regenerate':if(state.trip?.curated_walk_id){await runGeneration(()=>api.generate({curated_walk_id:state.trip.curated_walk_id}));}else generate();return;
 case 'reality':loadReality(true);return;
 case 'retry-bootstrap':boot();return;
}}
function selectPoi(id){if(id==='__entrance__'){map?.focus(id);return;}state.selected=id;if(state.screen==='route'){render();map?.focus(id);return;}if(!state.detail)state.galleryScroll=scrollY;if(id.startsWith('amap:')){state.detail=state.nearbyOrigin;state.tab='nearby';render();map?.focus(id);return;}const changed=state.detail!==id;state.detail=id;if(changed){state.tab='overview';state.nearby=null;nearbyRequest++;}render();map?.focus(id);const row=document.querySelector(`[data-stop="${id}"]`),panel=document.querySelector('.itinerary-panel');if(row&&panel)panel.scrollTop=Math.max(0,row.offsetTop-panel.clientHeight/3);if(!state.info[id]||Date.now()-(state.info[id]._loadedAt||0)>60000)api.poi(id).then(info=>{state.info[id]={...info,_loadedAt:Date.now()};if(state.detail===id)render();}).catch(()=>{state.info[id]={open_status:'UNKNOWN'};if(state.detail===id)render();});}
async function generate(){if(state.busy)return;const f=state.form,text=f.mode==='plan_for_me'?f.text.trim():'';f.error=setupError(f);if(f.error){render();document.querySelector('.setup-field-error')?.focus();return;}
 const intent={route_mode:f.mode,available_minutes:f.mode==='places_in_mind'?null:f.time,travel_pace:f.pace,preferred_zone:f.zone||null,interest_tags:f.mode==='plan_for_me'?f.interests:[],must_go_poi_ids:f.mode==='places_in_mind'?f.places:[]};
 const body={text,intent,explicit_fields:f.explicit};if(active()){state.modal={type:'replace',body:{...body,replace_active:true,expected_trip_id:state.trip.trip_id,expected_revision:state.trip.state_revision}};render();return;}await runGeneration(()=>api.generate(body));}
async function runGeneration(call){if(mine.active&&mine.walk?.mine_status==='walking'&&!confirm(state.lang==='zh'?'用新路线替换当前漫游？':'Replace your current walk with a new route?'))return;state.busy=true;state.error=null;state.entry=null;state.detail=null;render();try{const result=await call();state.busy=false;if(result.entry?.status==='success'){mine.useClassic();state.settlement=null;state.trip=result.trip;state.turnResult=null;state.chatText='';state.walkChatPrompt='';state.walkChatError=false;state.walkChatOpen=false;state.selected=null;mapViewport=null;state.reality=null;state.realityKey=null;state.mobileView='map';state.sheetStop=52;mine.openClassicPreview(state.trip);}else{state.entry=result.entry;render();}}catch(error){state.busy=false;state.error=error.code||'server_error';render();}announce(state.error?t(state.error):t('yourWalk'));}
async function act(action,extra={}){if(state.busy)return;const revision=state.trip.state_revision;state.modal=null;state.busy=true;state.error=null;render();try{const result=await api.action({action,revision,...extra});state.busy=false;if(result.settlement){await showSettlement(result.settlement);return;}state.trip=result.trip;if(result.turn)state.turnResult=result.turn;if(result.replan&&!['success','no_change'].includes(result.replan.status)&&!result.replan.committed)state.error='replanFailed';state.realityKey=null;render();loadReality();}catch(error){state.busy=false;state.error=error.code||'server_error';if(error.code==='stale_state_conflict'){const data=await api.bootstrap();applyBootstrap(data);await mine.restore();}render();}}
async function loadReality(force=false){if(state.settlement||!['PLANNED','ACTIVE'].includes(state.trip?.status))return;const key=`${state.trip.trip_id}:${state.trip.state_revision}`;if(!force&&state.realityKey===key)return;state.realityKey=key;const token=++realityRequest;state.realityBusy=true;if(state.screen==='route'&&!state.busy)render();try{const result=await api.reality(state.gps?{current_location:state.gps}:{});if(token!==realityRequest)return;state.reality=result;const point=result.weather?.resolved_location?.location;if(state.locatePending&&point?.coordinate_system==='GCJ02'){if(point.lat>=30&&point.lat<=32&&point.lng>=120&&point.lng<=123)state.userLocation={...point,...state.gpsMeta};else state.error='locationOutside';}}catch{if(token!==realityRequest)return;state.reality=null;state.error='contextError';}state.realityBusy=false;if(state.screen==='route'&&!state.busy)render();if(state.locatePending&&state.userLocation)map?.focus('__user__');state.locatePending=false;}
async function loadNearby(){
 const pid=state.detail;
 if(!pid)return;
 state.nearbyOrigin=pid;const token=++nearbyRequest;state.nearbyBusy=true;state.nearby=null;state.nearbyError=null;render();
 try{const data=await api.nearby({poi_id:pid,categories:[state.nearbyCategory],lang:state.lang});if(token!==nearbyRequest||state.detail!==pid)return;state.nearby=data;}
 catch{if(token!==nearbyRequest)return;state.nearbyError=true;}
 state.nearbyBusy=false;if(state.detail===pid)render();
}
function locate(){if(state.userLocation&&Date.now()-state.userLocation.timestamp<=30000){(mine.classic?mine.map:map)?.focus('__user__');return;}walkLocation.retry();}

function animateOrbit(){if(mobileCoverQuery.matches)return;const orbit=document.querySelector('.hero-orbit'),cards=[...document.querySelectorAll('[data-orbit]')];const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;const start=performance.now();function frame(time){const width=orbit.clientWidth,height=orbit.clientHeight,small=width<700;const elapsed=(state.motionPaused||reduced?0:(time-start)/110000)*Math.PI*2;cards.forEach((card,i)=>{const angle=i/cards.length*Math.PI*2+elapsed-Math.PI/2;const x=Math.cos(angle)*width*(small?.53:.46),y=Math.sin(angle)*height*(small ? .40 : state.lang==='zh' ? .425 : .365);const rotate=Math.sin(angle*1.5+i)*7;card.style.transform=`translate(${width/2+x}px,${height/2+y-20}px) translate(-50%,-50%) rotate(${rotate}deg)`;});if(!state.motionPaused&&!reduced&&state.screen==='home')orbitFrame=requestAnimationFrame(frame);}frame(start);}

document.addEventListener('keydown',event=>{if(event.key==='Escape'&&state.detail){dispatch('close-detail');}if(event.key==='Tab'&&state.detail){const panel=document.querySelector('.poi-detail'),items=[...panel.querySelectorAll('button,a[href],input,select,textarea,[tabindex="0"],summary')].filter(el=>!el.disabled&&el.getClientRects().length);if(event.shiftKey&&document.activeElement===items[0]){event.preventDefault();items.at(-1)?.focus();}else if(!event.shiftKey&&document.activeElement===items.at(-1)){event.preventDefault();items[0]?.focus();}}});
async function showScreen(page,initial=false){
 const request=++screenRequest;
 if(page==='main')return;
 const fromHome=state.screen==='home';
 const previousWalk=state.screen==='walk'?state.walkStory:null;
 const backToHome=previousWalk&&(!page||page==='home')&&history.state?.walkOrigin===previousWalk.kind+':'+previousWalk.id;
 const section=backToHome?walkSection(previousWalk.kind):page==='how'?'shanghai-now':['curated','shanghai-now'].includes(page)?page:null;
 if(page==='plan'&&state.screen==='preview'&&mine.previewKind==='mine')mine.draft=null;
 state.detail=null;state.entry=null;state.error=null;
 const match=/^walk\/(now|curated)\/([a-z0-9-]+)$/.exec(page);
 if(match){
  const [,kind,id]=match;
  const origin=fromHome?document.getElementById(walkSection(kind)):null;
  state.screen='walk';
  state.walkStory={kind,id,homeOffset:origin?-origin.getBoundingClientRect().top:null,
                   walk:kind==='curated'?state.curated?.find(walk=>walk.id===id):null};
  if(kind==='curated'&&!state.walkStory.walk)state.walkStory.error=true;
  render();window.scrollTo({top:0,behavior:'instant'});
  if(kind==='now'){
   try{
    const walk=await api.nowDetail(id);
    if(request!==screenRequest)return;
    state.walkStory.walk=walk;
    state.walkStory.clock=homeClock(walk.as_of);
   }catch{if(request!==screenRequest)return;state.walkStory.error=true;}
   render();
  }
  return;
 }
 state.screen=screens.includes(page)?page:'home';
 if(state.screen==='preview')await mine.restorePreview();
 if(request!==screenRequest)return;
 if(state.screen==='home'&&!initial&&!fromHome){
  const data=await api.shanghaiNow().catch(()=>({walks:[]}));
  if(request!==screenRequest)return;
  setNowWalks(data);
 }
 if(!section||!fromHome||initial)render();
 if(section&&previousWalk?.homeOffset!=null&&section===walkSection(previousWalk.kind)){
  const target=document.getElementById(section);
  if(target){
   window.scrollTo({top:window.scrollY+target.getBoundingClientRect().top+previousWalk.homeOffset,behavior:'instant'});
   target.querySelector('[data-story-key="'+previousWalk.kind+':'+CSS.escape(previousWalk.id)+'"]:not([hidden]) .story-card-link')?.focus({preventScroll:true});
  }
 }
 else if(section)document.getElementById(section)?.scrollIntoView({behavior:fromHome&&!initial&&!matchMedia('(prefers-reduced-motion: reduce)').matches?'smooth':'instant',block:'start'});
 else window.scrollTo({top:0,behavior:'instant'});
 if(state.screen==='route'&&state.trip&&!mine.needsClassicPreview)loadReality();
 if(state.screen==='me')refreshAccount();
}
root.addEventListener('click',event=>{
 if(state.screen!=='home'||event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
 const card=event.target.closest('.story-card-link')?.closest('[data-story-key]');
 if(card)history.replaceState({...history.state,walkOrigin:card.dataset.storyKey},'');
});
window.addEventListener('hashchange',()=>showScreen(location.hash.slice(1)));

function serviceName(p){if(state.lang==='zh')return p.name;const value=p.name_en||p.name;if(!hasCJK(value))return value;const latin=value.replace(/[\u3400-\u9fff]+/gu,' ').replace(/[（）]/g,' ').trim();return latin&&/[a-z]/i.test(latin)?latin:`${t(p.primary_category)} · ${t('nameEnglishUnavailable')}`;}
function exploredIds(){try{const a=JSON.parse(localStorage.getItem('tracemate-explored')||'[]');return Array.isArray(a)?a.filter(id=>pois().some(p=>p.id===id)):[];}catch{return [];}}
function recordExploration(){if(!state.data)return;try{const archive=state.settlement?.kind==='simulation'?[]:state.settlement?.core_visited||[];localStorage.setItem('tracemate-explored',JSON.stringify([...new Set([...exploredIds(),...(state.trip?.visited_poi_ids||[]),...archive])].filter(id=>getPoi(id))));}catch{}}
function settlement(){return settlementPage({trip:state.trip,record:state.settlement,t,lang:state.lang,explored:exploredIds(),
 hasCurrent:['PLANNED','ACTIVE'].includes(state.trip?.status)||['ready','walking'].includes(state.mineCurrent?.mine_status)})+(state.settlement?'':arrivals.historyList());}

function applyBootstrap(data){
 state.data=data;state.account=data.account;state.trip=data.trip;state.settlement=data.settlement||null;
 state.mineHistory=data.walk_history||[];
}
async function showSettlement(record,task=null){
 if(!record)return;
 state.settlement=record;state.realityKey=null;state.realityBusy=false;realityRequest++;state.modal=null;
 if(record.kind==='classic'&&state.trip?.trip_id===record.trip_id)state.trip=null;
 if(task&&Object.hasOwn(task,'current_classic_trip')&&state.trip?.trip_id!==task.current_classic_trip)state.trip=null;
 if(task&&Object.hasOwn(task,'current_mine_task')){
  state.data.mine_task=task.current_mine_task;
  if(state.mineCurrent?.id!==task.current_mine_task)state.mineCurrent=null;
 }
 if(typeof sessionStorage!=='undefined')sessionStorage.removeItem('tracemate-simulation-task');
 const stops=record.route_snapshot.stops;
 const routeNames=stops.map(x=>({zh:x.name_zh,en:x.name_en}));
 if(record.kind!=='classic'){
  const row={...record,stops:stops.map(x=>x.name_zh),route_names:routeNames,
    elapsed_minutes:Number.isFinite(record.elapsed_seconds)?Math.round(record.elapsed_seconds/60):null};
  state.mineHistory=[row,...(state.mineHistory||[]).filter(x=>x.id!==record.id)];
 }else if(state.account){
  state.account.history=(state.account.history||[]).map(row=>row.id===record.trip_id?{...row,status:record.status,
   record_id:record.id,route_names:routeNames,stops:stops.map(x=>x.classic_id||x.id),visited:record.visited_count}:row);
 }
 if(state.account){state.account.current_trip_id=state.trip?.trip_id||null;state.account.current_mine_task=state.data.mine_task||null;}
 recordExploration();
 render();
 // The terminal record is already committed. Refresh the two independent
 // active pointers and the selected settlement, including after simulation.
 try{const data=await api.bootstrap();if(state.settlement?.id!==record.id)return;applyBootstrap(data);await mine.restore();}
 catch{
  if(!state.data.mine_task)mine.useClassic();
 }
 render();if(state.screen==='me')refreshAccount();
}
async function sendTurn(body){if(state.busy)return;const requestTrip=state.trip.trip_id;
 if(body.text){state.walkChatPrompt=body.text;state.chatText='';state.turnResult=null;}
 state.walkChatError=false;state.modal=null;state.turnBusy=true;state.busy=true;state.error=null;render();try{const result=await api.turn({revision:state.trip.state_revision,...body});if(state.trip.trip_id!==requestTrip){state.turnBusy=false;state.busy=false;render();return;}state.turnBusy=false;state.trip=result.trip;state.turnResult=result.turn;state.realityKey=null;state.busy=false;mapViewport=null;render();loadReality();}catch(error){state.turnBusy=false;state.busy=false;state.walkChatError=true;if(body.text&&!state.chatText)state.chatText=body.text;state.error=error.code||'server_error';if(error.code==='stale_state_conflict')state.trip=(await api.bootstrap()).trip;render();}}

async function boot(){
 try{
  const [data,content,images,curated,now]=await Promise.all([
   api.bootstrap(),api.content(),fetch('/api/poi-images').then(r=>r.ok?r.json():null).catch(()=>null),
   api.curated().catch(()=>({walks:[]})),api.shanghaiNow().catch(()=>({walks:[]}))
  ]);
  state.curated=curated.walks;setNowWalks(now);state.imageManifest=images;state.content=content;
  applyBootstrap(data);await mine.restore();await showScreen(location.hash.slice(1)||'home',true);
 }catch{
  root.innerHTML=header()+`<main id="main" class="result-page"><h1>${e(t('errorTitle'))}</h1><p>${e(t('networkError'))}</p>${button(t('retry'),'retry-bootstrap')}</main>`;
  bind();
 }
}
boot();

function extraModal(){return `<dialog id="action-dialog" aria-labelledby="modal-title"><div class="dialog-top">${iconButton('close',t('close'),'close-modal')}</div><h2 id="modal-title">${e(t('replaceTitle'))}</h2><p>${e(t('replaceCopy'))}</p><div class="dialog-actions">${button(t('cancel'),'close-modal','secondary')}${button(t('replaceWalk'),'replace-walk')}</div></dialog>`;}
function bindExtras(){
 const divider=document.querySelector('.workspace-divider'),workspace=document.querySelector('.workspace');if(!divider)return;
 const saved=Number(localStorage.getItem('tracemate-panel-ratio'));let ratio=Number.isFinite(saved)&&saved>=25&&saved<=70?saved:40;
 const update=value=>{ratio=Math.max(25,Math.min(70,value));workspace.style.setProperty('--panel-ratio',ratio+'%');divider.setAttribute('aria-valuenow',String(Math.round(ratio)));divider.setAttribute('aria-valuemin','25');divider.setAttribute('aria-valuemax','70');(mine.isActive()?mine.map:map)?.map?.resize?.();};update(ratio);
 const save=()=>{localStorage.setItem('tracemate-panel-ratio',String(ratio));window.dispatchEvent(new Event('resize'));};
 divider.onpointerdown=event=>{if(event.button!==0)return;event.preventDefault();divider.setPointerCapture(event.pointerId);workspace.classList.add('resizing');};
 divider.onpointermove=event=>{if(!divider.hasPointerCapture(event.pointerId))return;const box=workspace.getBoundingClientRect();update((event.clientX-box.left)/box.width*100);};
 divider.onpointerup=divider.onpointercancel=event=>{if(divider.hasPointerCapture(event.pointerId))divider.releasePointerCapture(event.pointerId);workspace.classList.remove('resizing');save();};
 divider.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();update(event.key==='Home'?25:event.key==='End'?70:ratio+(event.key==='ArrowLeft'?-2:2));save();};
}

function nearbyPanel(){return `<h3 class="nearby-title">${e(t('nearbyTitle'))}</h3><div class="nearby-filters">${['CAFE','RESTAURANT','TEA_DRINK','DESSERT_ICE_CREAM','CONVENIENCE_STORE','RESTROOM','MALL'].map(c=>chip(c,t(c),state.nearbyCategory===c,'nearby-category')).join('')}</div>${nearbyList()}<p class="nearby-distance-note">${e(t('nearbyDistanceNote'))}</p>`;}

window.addEventListener('pagehide',()=>{navigation.cancelGps?.();walkLocation.stop();navigation.headingTracker.stop();clearTimeout(navigation.locationExpiry);mine.stopGps();});

const headerObserver=new ResizeObserver(entries=>{for(const entry of entries)document.documentElement.style.setProperty('--mobile-header-height',`${entry.target.getBoundingClientRect().height}px`);});
const observeHeader=()=>{headerObserver.disconnect();const header=document.querySelector('.site-header');if(header)headerObserver.observe(header);};
new MutationObserver(observeHeader).observe(root,{childList:true});observeHeader();
window.addEventListener('pageshow',event=>{if(event.persisted){walkLocation.watching=false;render();}});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'&&state.screen==='route'&&!mine.isActive()){walkLocation.retry();}});

function updateNetworkNotice(){const notice=document.querySelector('#network-notice');if(!notice)return;notice.hidden=navigator.onLine;notice.textContent=state.lang==='zh'?'网络已断开。当前路线仍保留；请联网后再保存访问进度或调整路线。':'You are offline. Your current route is kept; reconnect to save visits or change the walk.';}
window.addEventListener('offline',updateNetworkNotice);window.addEventListener('online',updateNetworkNotice);

// iOS requires a real gesture for its first permission prompt. Reuse normal walk actions.
function prepareHeading(event){if(mine.isActive()||state.screen==='route'&&state.settlement)return;
 const entering=event.target.closest?.('#setup-form, a[href="#route"], [data-action="plan"], [data-action="start"]');
 if(state.screen!=='route'&&!entering)return;
 navigation.headingTracker.permission().then(ok=>{if(ok&&state.screen==='route'&&['PLANNED','ACTIVE'].includes(state.trip?.status))navigation.headingTracker.enable();});
}
root.addEventListener('click',prepareHeading,true);
root.addEventListener('submit',prepareHeading,true);

function areaSwitchDialog(){const p=getPoi(state.modal.poi),zh=state.lang==='zh';return `<dialog id="action-dialog" aria-labelledby="modal-title"><h2 id="modal-title">${zh?'这个地点位于另一个街区':'This place is in another area.'}</h2><p>${e(poiName(p,state.lang))} · ${e(p[zh?'zone_zh':'zone_en'])}</p><p>${zh?'每条路线只在一个街区内规划。切换后将移除以下已选地点：':'TraceMate plans within one neighborhood. Switching will remove these selected places:'}</p><ul>${state.form.places.map(id=>`<li>${e(name(id))}</li>`).join('')}</ul><div class="dialog-actions">${button(zh?'保留当前街区':'Keep current area','close-modal','secondary')}${button(zh?'确认切换街区':'Switch area','switch-area-confirm','primary')}</div></dialog>`;}

async function refreshAccount(){try{const data=await api.bootstrap();const changed=state.data?.mine_task!==data.mine_task||(state.mineCurrent?.id||null)!==(data.mine_task||null);applyBootstrap(data);if(changed)await mine.restore();const guideRecords=await mine.request('/history');state.mineHistory=guideRecords.walks;state.favoriteGuides=guideRecords.favorites;if(state.screen==='me')render();}catch{}}
window.addEventListener('focus',()=>{if(state.screen==='me'&&!state.busy&&!state.accountBusy)refreshAccount();});
