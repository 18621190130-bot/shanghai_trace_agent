import {escapeHTML as e,minutes} from './lib.js';
import {shanghaiToday,timeOfDayMinutes} from './home-availability.js';

const modes={plan_for_me:['为我规划','Plan for me'],places_in_mind:['心有所往','Places in mind'],make_it_mine:['我的攻略','Make it mine']};

export function previewMode(s){return s?.planning_mode||(!s?.classic_trip_id?'make_it_mine':'plan_for_me');}
export function previewProposal(s){
 const proposals=s?.proposals||{};
 return proposals[s?.assistant_proposal]||Object.values(proposals).at(-1)||null;
}
export function previewVersion(s){return previewProposal(s)||s?.versions?.find(v=>v.id===s.active_version)||null;}

const DEPARTURE_REMINDER_MINUTES=30;

export function previewDepartureNotice(story,now,L){
 const availability=story?.availability;
 if(!availability||story.theme_detached)return '';

 const today=shanghaiToday(now),seasonal=story.theme==='seasonal';
 if(availability.status==='cancelled')return L('这场活动已取消。','The event has been cancelled.');
 if(availability.reason==='activity_ended'||today.date>availability.activity_through){
  return seasonal?L('建议观赏窗口已结束。','The suggested viewing window has ended.'):L('这场活动已结束。','The event has ended.');
 }
 if(availability.reason==='evidence_expired'||today.timestamp>=Date.parse(availability.evidence_expires_at)){
  return L('开放安排需要复核，出发前请确认现场信息。','Check the latest opening hours before heading out.');
 }

 // Open-ended windows round up from the clock. A fixed session uses its scheduled minute.
 const timed=Boolean(story.home_calendar?.session_start);
 const minute=today.minute+Number(!timed&&today.timestamp%60000!==0);
 const slots=story.slots||(availability.next_slot?[availability.next_slot]:[]);
 const later=slots.filter(slot=>slot.date>today.date||slot.date===today.date&&timeOfDayMinutes(slot.start_latest)>=minute);
 const current=later.find(slot=>slot.date===today.date&&timeOfDayMinutes(slot.start_earliest)<=minute);
 if(current){
  const leaveBy=current.start_latest,cutoff=current.event_last_entry||current.event_closes;
  if(!cutoff||timeOfDayMinutes(cutoff)-today.minute>DEPARTURE_REMINDER_MINUTES)return '';
  if(seasonal)return L('建议最晚 '+leaveBy+' 出发，给观赏留出时间。','Try to leave by '+leaveBy+' to make the viewing window.');
  if(current.event_last_entry&&cutoff!==current.event_closes){
   return L('活动 '+cutoff+' 停止入场，建议最晚 '+leaveBy+' 出发。','Last entry is at '+cutoff+'. Try to leave by '+leaveBy+'.');
  }
  return L('活动 '+cutoff+' 闭场，建议最晚 '+leaveBy+' 出发。','The event closes at '+cutoff+'. Try to leave by '+leaveBy+'.');
 }

 const next=later.sort((a,b)=>a.date.localeCompare(b.date)||a.start_earliest.localeCompare(b.start_earliest))[0];
 let suggestion='';
 if(next?.date===today.date){
  suggestion=L('建议 '+next.start_earliest+' 出发。','Try leaving at '+next.start_earliest+'.');
 }else if(next){
  const date=new Intl.DateTimeFormat(L('zh-CN','en'),{month:'short',day:'numeric',timeZone:'Asia/Shanghai'})
   .format(new Date(next.date+'T00:00:00+08:00'));
  const start=next.suggested_start||next.start_earliest;
  suggestion=L('可考虑 '+date+' '+start+' 出发。','Try leaving at '+start+' on '+date+'.');
 }
 const advise=message=>suggestion?message+' '+suggestion:message;

 if(today.date<availability.activity_from){
  return advise(seasonal?L('建议观赏窗口还没开始。','The suggested viewing window hasn’t started yet.'):
   L('活动还未开始。','The event hasn’t started yet.'));
 }
 if(next?.date===today.date){
  if(!seasonal&&next.event_opens&&today.minute<timeOfDayMinutes(next.event_opens)){
   return advise(L('活动将在 '+next.event_opens+' 开放。','The event opens at '+next.event_opens+'.'));
  }
  return advise(L('现在出发早于可体验的时段。','Leaving now would be too early for this experience.'));
 }
 const hours=story.home_calendar?.days?.[today.date];
 if(hours?.length===0)return advise(L('看点今天不开放。','The main stop is closed today.'));
 if(hours?.length){
  const closing=hours.find(([opens,closes])=>{
   const remaining=timeOfDayMinutes(closes)-today.minute;
   return timeOfDayMinutes(opens)<=today.minute&&remaining>0&&remaining<=DEPARTURE_REMINDER_MINUTES;
  })?.[1];
  if(!seasonal&&closing){
   return advise(L('活动 '+closing+' 闭场，现在出发来不及体验。','The event closes at '+closing+'. Leaving now won’t give you enough time.'));
  }
  return advise(seasonal?L('今天已没有合适的出发时段。','There’s no suitable departure for today’s viewing window.'):
   L('现在出发，预计赶不上今天的活动体验时段。','Leaving now would likely miss today’s event window.'));
 }
 if(next||story.slots?.length||availability.reason==='no_verified_dates'){
  return advise(L('当前没有合适的出发时段。','There’s no suitable departure right now.'));
 }
 if(availability.next_slot)return L('先前核验的出发时段已过，出发前请确认开放安排。','The previously verified departure has passed. Check opening hours before heading out.');
 return '';
}

function nodeIcon(kind){
 const path=kind==='segment'?'<path d="M5 15l4-9 6 8 4-5"/><circle cx="5" cy="15" r="1.4"/><circle cx="19" cy="9" r="1.4"/>':
  kind==='area'?'<rect x="5" y="5" width="14" height="14" rx="2" stroke-dasharray="3 2"/><circle cx="12" cy="12" r="2"/>':
  '<circle cx="12" cy="12" r="4"/>';
 return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

export function routeTimeline({s,stops,L,name,selected}){
 return `<div class="preview-timeline-wrap"><ol class="preview-timeline" data-preview-timeline tabindex="0" aria-label="${L('路线节点，可横向滚动','Route stops, scroll horizontally')}">${stops.map((x,i)=>{
  const n=s.nodes[x.node_id],first=i===0,last=i===stops.length-1,label=first&&last?L('起点 / 终点','Start / finish'):first?L('起点','Start'):last?L('终点','Finish'):String(i+1).padStart(2,'0');
  const kind=({point:L('地点','Point'),segment:L('街段','Segment'),area:L('区域','Area')})[n.kind]||L('地点','Point');
  return `<li class="preview-timeline-stop ${first?'is-first':''} ${last?'is-last':''}"><button type="button" class="preview-node ${n.status==='verified'?'':'unverified'}" data-mine="focus" data-id="${e(x.node_id)}" data-preview-stop="${e(x.node_id)}" aria-pressed="${selected===x.node_id}" aria-label="${e(`${label} · ${name(n)} · ${kind}`)}" title="${e(name(n))}"><span class="preview-node-marker">${nodeIcon(n.kind)}</span><span class="preview-node-title">${e(name(n))}</span><small>${e(label)} · ${e(kind)}${n.status==='verified'?'':` · ${L('待核验','Unverified')}`}</small></button></li>`;
 }).join('')}</ol><div class="preview-timeline-nav"><button type="button" data-preview-scroll="-1" aria-label="${L('向左滚动路线','Scroll route left')}">‹</button><button type="button" data-preview-scroll="1" aria-label="${L('向右滚动路线','Scroll route right')}">›</button></div></div>`;
}

export function explorationInterests({s,interests,L}){
 const suggested=s.planning_mode==='plan_for_me'&&(s.planning_interests||[]).length;
 return `<section class="preview-interests"><h2>${L('沿途想发现什么？（选填）','What would you like to discover? (optional)')}</h2><p class="small">${L('让 TraceMate 根据你的兴趣，沿途为你发现宝藏去处和有趣的地点，带来不期而遇的惊喜。','Let TraceMate surprise you with hidden gems and interesting places along your walk, tailored to your interests.')}</p><label class="preview-toggle preview-toggle-main"><input type="checkbox" id="mine-active" ${s.active_discovery?'checked':''}>${L('开启沿途发现','Suggest places along the way')}</label>${suggested?`<p class="small preview-interest-note">${L('已参考路线规划兴趣作为初始建议，可独立修改。','Your planning interests inform initial suggestions; change them independently.')}</p>`:''}<div class="mine-chips">${Object.entries(interests).map(([k,v])=>`<label><input type="checkbox" name="mine-interest" value="${e(k)}" ${(s.preferences.include||[]).includes(k)?'checked':''}>${L(...v)}</label>`).join('')}</div><label class="preview-toggle"><input type="checkbox" id="mine-willing" ${s.preferences.willing_detour||s.preferences.explicit_long_detour?'checked':''}>${L('愿意额外步行 25–30 分钟探索','Willing to walk 25–30 extra minutes to explore')}</label><p class="small">${L('关闭主动探索后，仍可使用 AI 漫游助手主动查找地点。','You can still ask the AI walk assistant to find places with suggestions turned off.')}</p></section>`;
}

function adjustment({c,s,L,name,btn,t}){
 const latest=(s.chat||[]).filter(x=>x.role==='assistant').at(-1);
 const response=latest?.text;
 return `<details id="route-preview-adjust" class="preview-adjust"><summary><span><strong>${L('想怎样调整这条路线？','How would you change this route?')}</strong><small>${L('（选填） · 使用 AI 调整漫游路线','(Optional) · Adjust your route with AI')}</small></span></summary><p class="small">${L('满意当前路线，可以直接确认；只有确认后的调整才会应用。','Happy with this route? Continue as it is. Changes apply only after you confirm them.')}</p><label class="sr-only" for="mine-adjust">${L('AI 路线调整要求','AI route adjustment request')}</label><textarea id="mine-adjust" maxlength="1500" placeholder="${L('例如，去掉最后一站，或在武康路附近加一家咖啡馆','For example, remove the last stop or add a café near the route')}"></textarea>${btn('让助手预览调整','Preview changes with AI','improve')}${response?`<p class="preview-ai-reply" role="status">${e(response)}</p>`:''}${(s.assistant_choices||[]).map(x=>`<article class="preview-ai-place"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong>${btn('地图上看','On map','focus',x.node_id)}${btn('选这里','Choose this place','choose-preview-place',x.node_id)}</article>`).join('')}${(s.assistant_places||[]).filter(x=>!s.assistant_choices?.some(y=>y.node_id===x.node_id)).map(x=>`<article class="preview-ai-place"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong><small>${e(x.anchor_name||'')} ${e(minutes(x.walk_minutes,t))}</small>${btn('地图上看','On map','focus',x.node_id)}${btn('加入路线','Add to route','choose-preview-place',x.node_id)}</article>`).join('')}</details>`;
}

export function routePreview({c,s,L,name,btn,t,stops,pending,checks,stats,notice,resolve,previewDetails,interests,debug}){
 const mode=previewMode(s);
 const ai=!!pending&&(pending.origin==='walk_assistant_request'||!!s.active_version);
 const story=s.published_walk, anchorRemoved=story&&!story.theme_detached&&pending&&!pending.stops.some(stop=>stop.node_id===story.node_id);
 const modebar=`<div class="preview-source" aria-label="${L('路线来源','Route source')}">${story?`<span class="current">${L('此刻上海','Shanghai Now')}</span>`:s.curated_walk_id?`<span class="current">${L('精选路线','Curated walk')}</span>`:Object.entries(modes).map(([key,label])=>`<span class="${mode===key?'current':''}" ${mode===key?'aria-current="true"':''}>${L(...label)}</span>`).join('')}</div>`;
 const confirm=pending?.validation.passed?btn(anchorRemoved?'确认移除主题锚点':ai?'确认调整':'确认路线',anchorRemoved?'Confirm anchor removal':ai?'Confirm change':'Confirm route','confirm',pending.id,true):'';
 const begin=s.mine_status==='ready'&&s.active_version&&!pending&&!s.extraction_review?btn('确认路线并继续','Confirm route & continue','start','',true):'';
 const back=story||s.curated_walk_id?btn('返回路线详情','Back to walk details','back-walk-details'):mode==='make_it_mine'?btn('导入新攻略','Import a new guide','new'):btn('返回规划','Back to planning','back-planning');
 const estimate=checks?.legs?.some(x=>x.status==='estimate');
 const storyNote=anchorRemoved||story?.theme_detached?L('移除锚点后，路线将失去原来的主题体验。','Removing the anchor takes this walk away from its original theme.'):'';
 const showTiming=story&&!story.theme_detached&&!pending;
 return `<main id="main" class="mine-page mine-has-route route-preview-page"><header class="mine-heading preview-heading"><h1>${L('路线预览','Route Preview')}</h1></header><section class="preview-summary" aria-label="${L('路线概览','Route overview')}">${modebar}${routeTimeline({s,stops,L,name,selected:c.selected})}</section>
 <p class="mine-message" role="status">${e(c.message||'')}</p>
 ${storyNote?`<p class="published-walk-note" role="status">${e(storyNote)}</p>`:''}
 ${showTiming?'<p class="mine-message mine-warning preview-time-note" data-preview-time-note role="status"></p>':''}
 <section class="workspace mine-workspace preview-workspace"><div class="mine-map-shell"><div id="mine-map"></div></div><aside class="itinerary-panel mine-panel" aria-label="${L('路线设置','Route settings')}"><div class="sheet-handle" tabindex="0" role="slider" aria-label="${L('面板高度','Panel height')}"></div><div class="mine-panel-body">${stats}${Number.isFinite(checks?.total_minutes)?`<p class="small">${L('含停留预计','Including stops')} · ${e(minutes(checks.total_minutes,t))}</p>`:''}${estimate?`<p class="small mine-warning">${L('部分步行路径为估算，尚未取得实际路线。','Some walking legs are estimates; actual routes are not verified.')}</p>`:''}${ai?`<p class="preview-change-note" role="status">${L('正在预览 AI 调整，确认前原路线保持不变。','Previewing AI changes. Your saved route is unchanged until confirmed.')}</p>`:''}${notice}${stops.filter(x=>s.nodes[x.node_id].status!=='verified').map(x=>resolve(s.nodes[x.node_id])).join('')}
 ${s.extraction_review?btn('查看识别文字','Show extracted text','ocr-view')+btn('已核对识别文字','Confirm extracted text','ocr'):''}
 ${adjustment({c,s,L,name,btn,t})}${explorationInterests({s,L,interests})}${previewDetails}<div class="mine-start preview-actions"><button type="button" class="preview-interest-jump text-link" data-mine="preview-interests">${L('沿途探索兴趣设置','Discovery preferences')} · ${s.preferences.include?.length||0} ${L('项已选','selected')}</button>${confirm}${ai?btn('放弃本次调整','Discard change','discard-preview'):''}${begin}${back}</div>${debug}</div></aside></section></main>`;
}

export function bindPreviewTimeline(root){
 const rail=root.querySelector('[data-preview-timeline]');if(!rail)return;
 const buttons=[...root.querySelectorAll('[data-preview-scroll]')];
 const update=()=>{for(const b of buttons)b.disabled=b.dataset.previewScroll==='-1'?rail.scrollLeft<=1:rail.scrollLeft+rail.clientWidth>=rail.scrollWidth-1;};
 for(const b of buttons)b.onclick=()=>rail.scrollBy({left:Number(b.dataset.previewScroll)*Math.max(120,rail.clientWidth*.7),behavior:'smooth'});
 rail.addEventListener('scroll',update,{passive:true});
 rail.addEventListener('keydown',event=>{if(event.target===rail&&['ArrowLeft','ArrowRight'].includes(event.key)){event.preventDefault();rail.scrollBy({left:event.key==='ArrowLeft'?-160:160});}});
 update();const observer=typeof ResizeObserver!=='undefined'?new ResizeObserver(update):null;observer?.observe(rail);
 return ()=>observer?.disconnect();
}
