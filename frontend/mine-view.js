import {detailImages} from './walk-stories.js';
import {voiceControl} from './walk-voice.js';
import {amapDirections,smartStart,walkWorkspace,walkItinerary,walkHeading,chatLauncher,chatWindow} from './walk-layout.js';
import {escapeHTML as e,distance as formatDistance,minutes} from './lib.js';
import {icon} from './components.js';
import {favoriteButton} from './account-view.js';
import {discoveryHistory} from './discovery-history.js';
import {settlementPage} from './walk-controls.js';
import {routePreview,previewProposal,previewMode} from './route-preview.js';
import {generationView} from './generation-view.js';
import {translator} from './i18n.js';

const interests={snack:['小吃与简餐','Snacks & quick bites'],restaurant:['餐厅','Restaurants'],cafe:['咖啡','Coffee'],dessert:['茶饮甜品','Desserts'],fashion:['时尚服饰','Fashion'],bookshop:['书店文创','Bookshops'],craft:['工艺小店','Crafts'],art:['艺术展览','Art'],architecture:['文化建筑','Architecture'],photography:['街头摄影','Photography'],nightlife:['夜间体验','Nightlife']};
export const mineInterests=Object.fromEntries(Object.entries(interests).map(([k,v])=>[k,v[0]]));
// English names attested by the Shanghai government's English visitor guides.
const streetNames={'武康路':'Wukang Road','安福路':'Anfu Road','乌鲁木齐中路':'Middle Urumqi Road','五原路':'Wuyuan Road','交通大学地铁站7号口':'Jiaotong University Metro Station · Exit 7','上海图书馆站':'Shanghai Library Station','上海图书馆(地铁站)':'Shanghai Library Station'};
export function placeName(node,lang,catalogue=[]){
 const facts=node?.attributes||{};
 if(lang==='en'&&facts.official_name_en?.value&&facts.official_name_en.status==='known')return facts.official_name_en.value;
 if(lang==='en'&&node){
  const known=catalogue.find(p=>p.name_zh===node.name&&p.name_en);
  return known?.name_en||streetNames[node.name]||facts.name?.value||node.name||'';
 }
 return facts.name?.value||node?.name||'';
}
export const discoveryStatus={
 disabled:['沿途发现已关闭','Discovery is off'],upcoming:['正在留意前方值得探索的地点','Looking ahead for discoveries'],prefetching:['正在搜索前方的街巷','Searching the streets ahead'],collapsed:['本次发现已收起','Discoveries collapsed'],interaction_paused:['操作完成后再继续推荐','Paused while you interact'],api_budget_exhausted:['本次漫游的提前查询次数已用完','Discovery prefetch budget reached'],route_finished:['已到达原路线终点，可继续查找新的去处','At your route end · discover more places'],
 stationary:['停留期间暂停主动发现','Automatic discoveries pause while you are stationary'],
 motion_uncertain:['继续步行后会自动寻找前方地点','Discoveries resume once you are moving'],
 gps_accuracy_low:['等待更准确的定位','Waiting for a more accurate location'],location_required:['等待当前位置','Waiting for your location'],activity_paused:['当前活动期间暂停推荐','Suggestions paused during this activity'],rejection_cooldown:['稍后再为你推荐','Suggestions will resume later'],no_suitable_candidates:['附近暂时没有合适的推荐','No suitable matches nearby'],branch_active:['返回主线后继续发现','Discoveries resume on the main walk'],service_error:['附近搜索暂不可用','Nearby search is temporarily unavailable']
};
// A street row starts at the entrance. Its internal walk and the connector to
// the next entrance together form the distance between the two rows.
export function guideWalkingIntervals(stops,legs=[]){
 const byKind=kind=>new Map(legs.filter(leg=>leg.kind===kind).map(leg=>[leg.to_node,leg]));
 const connectors=byKind('connector'),streets=byKind('segment');
 const sum=parts=>{
  if(parts.some(leg=>!leg||!['verified','estimate'].includes(leg.status)))return {};
  const total=key=>parts.every(x=>Number.isFinite(x[key]))?parts.reduce((sum,x)=>sum+x[key],0):null;
  return {metres:total('distance_m'),minutes:total('minutes'),...(parts.some(x=>x.status==='estimate')?{approximate:true}:{})};
 };
 const intervals=stops.map((stop,i)=>{
  if(!i)return null;
  const previous=stops[i-1];
  return sum([...(previous.kind==='segment'?[streets.get(previous.id)]:[]),connectors.get(stop.id)]);
 });
 const last=stops.at(-1);
 return {intervals,trailing:last?.kind==='segment'?sum([streets.get(last.id)]):null};
}

function assistantPanel(c,s,{L,name,btn,t}){
 const tab=c.chatTab==='discoveries'?'discoveries':'chat';
 const count=Object.keys(s.discovery_log||{}).length;
 const messages=(s.chat||[]).filter(x=>!(c.pendingChat&&x.request_id===c.chatRequest));
 const transcript=messages.map(x=>`<p class="${e(x.role)}">${e(c.state.lang==='en'&&x.role==='assistant'?x.en||x.text:x.text)}</p>`).join('');
 const pending=c.pendingChat?`<p class="user">${e(c.pendingChat)}</p>
  <p id="mine-live-reply" class="${c.streamText?'assistant':'mine-chat-progress'}">${e(c.streamText||c.streamProgress||L('正在想…','Thinking…'))}</p>`:'';
 const proposal=s.proposals[s.assistant_proposal];
 const removedAnchor=s.published_walk&&!s.published_walk.theme_detached&&proposal&&!proposal.stops.some(stop=>stop.node_id===s.published_walk.node_id);
 const results=!c.pendingChat&&!c.failedChat?`
  ${(s.assistant_places||[]).map(x=>`<article class="assistant-result"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong>
    <small>${x.anchor_name?L('从','From ')+e(x.anchor_name)+' · ':['along_route','route_approach'].includes(x.anchor_kind)?L('从沿途位置 · ','From the route · '):x.anchor_kind==='current'?L('从当前位置 · ','From your location · '):''}
    ${e(minutes(x.walk_minutes??x.detour?.legs?.[0]?.minutes,t))}${x.access_uncertain?' · '+L('入口或开放情况待确认','Access unconfirmed'):''}</small>
    <small>${e(x.row?.type||'')}${x.row?.rating>0?' · ★ '+e(x.row.rating):''}${x.row?.cost>0?' · ¥'+e(x.row.cost):''}</small>
    ${btn('地图上看','On map','focus',x.node_id)}${btn('查看路线','See walking route','preview',x.node_id)}</article>`).join('')}
  ${(s.assistant_choices||[]).map(x=>`<article class="assistant-result"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong>
    ${btn('地图上看','On map','focus',x.node_id)}${btn('选这里','Choose this place','choose-place',x.node_id)}</article>`).join('')}
  ${proposal?.validation.passed?`<article class="assistant-result"><strong>${L('新的步行路线','Proposed walk')}</strong>
    <small>${e(formatDistance(proposal.validation.remaining_distance_m??proposal.validation.distance_m))} · ${e(minutes(proposal.validation.remaining_walking_minutes??proposal.validation.walking_minutes,t))}</small>
    ${btn('地图上预览','Preview on map','route-preview',proposal.id)}
    ${removedAnchor?`<p class="published-walk-note">${L('去掉这一站，路线就不再包含原来的主题体验。','Removing the anchor takes this walk away from its original theme.')}</p>`:''}
    ${btn(removedAnchor?'确认移除这一站':'确认调整',removedAnchor?'Confirm anchor removal':'Confirm change','confirm',proposal.id,true)}</article>`:''}
  ${s.branch_preview&&!s.branch_preview.preview_only?btn('开始支线','Start detour','branch',s.branch_preview.node_id,true):''}`:'';
 const error=c.failedChat?`<p class="mine-chat-progress">${e(L('刚才没连上，再试一次？','That didn’t go through. Try again?'))}
  ${btn('重试','Retry','retry-chat')}</p>`:'';
 return chatWindow({lang:c.state.lang,close:btn('关闭','Close','chat-toggle'),
  body:`<div class="mine-chat-tabs" role="tablist" aria-label="${L('小迹','Walk assistant')}">
   <button type="button" role="tab" id="mine-tab-chat" aria-controls="mine-chat-pane" aria-selected="${tab==='chat'}" data-mine="chat-tab" data-id="chat">${L('聊天','Chat')}</button>
   <button type="button" role="tab" id="mine-tab-discoveries" aria-controls="mine-discoveries-pane" aria-selected="${tab==='discoveries'}" data-mine="chat-tab" data-id="discoveries">${L('发现记录','Discoveries')} <span>${count}</span></button>
  </div>
  <div id="mine-chat-pane" class="mine-chat-pane" role="tabpanel" aria-labelledby="mine-tab-chat" ${tab==='chat'?'':'hidden'}>
  <div class="mine-chat-history" aria-live="polite">${transcript}${pending}${results}${error}</div>
  <form id="mine-chat-form"><input id="mine-chat-text" aria-label="${L('消息','Message')}" maxlength="1500"
   placeholder="${L('问问沿途的事…','Ask about your walk…')}">${voiceControl(c.state.lang)}
   <button class="button primary" type="submit" ${c.pendingChat?'disabled':''}>${L('发送','Send')}</button></form></div>
  <div id="mine-discoveries-pane" class="mine-chat-pane" role="tabpanel" aria-labelledby="mine-tab-discoveries" ${tab==='discoveries'?'':'hidden'}>
  ${discoveryHistory(c,s,{L,name,btn,t,categoryName:k=>interests[k]?L(...interests[k]):''})}</div>`});
}

export function mineView(c){
 const s=c.task, en=c.state?.lang==='en', L=(zh,english)=>en?english:zh;
 const name=n=>placeName(n,c.state?.lang,c.state?.data?.pois||[]);
 const btn=(zh,english,a,id='',primary=false)=>`<button type="button" class="button ${primary?'primary':'secondary'}" data-mine="${a}" data-id="${e(id)}">${L(zh,english)}</button>`;
 const inWalk=(c.state?.screen||c.screen)==='route',walk=inWalk&&s?.mine_status==='walking',pending=previewProposal(s),version=s?.versions.find(v=>v.id===s.active_version),displayVersion=(inWalk?version:pending||version),stops=displayVersion?.stops||s?.original||[],checks=displayVersion?.validation;
 const t=c.t||((key)=>({itinerary:L('路线','Itinerary'),stops:L('个地点','stops'),min:L('分钟','min'),resizePanels:L('调整侧栏和地图宽度','Resize itinerary and map')}[key]||key));
 const loading=mode=>generationView(c.t||translator(c.state.lang),mode);
 if(c.importingGuide&&['plan','preview'].includes(c.state.screen))return loading('make_it_mine');
 // An older preview may have been opened before node photos were included in tasks.
 const story=c.state.walkStory,ref=s?.published_walk;
 const priorPhotos=ref&&!ref.photos_attached&&story?.kind==='now'&&story.id===ref.id&&story.walk
  ?new Map(detailImages(story.walk,'now',c.state).stops.map(row=>[row.stop.place_id,row.photo?.src])):null;
 const nodePhoto=n=>n.attributes.photo?.value||priorPhotos?.get(n.core_poi_id?'core:'+n.core_poi_id:'amap:'+n.provider_id);
 const localPoi=n=>c.state.data?.pois?.find(p=>n.core_poi_id?p.id===n.core_poi_id:!ref&&p.name_zh===n.name);
 function node(id,discovery=false){const n=s.nodes[id],local=localPoi(n),photo=nodePhoto(n);
 const localPhoto=local&&c.placePhoto?c.placePhoto(local.id,'mine-photo'):'';
 return `<article class="mine-node">${photo?`<img class="mine-photo" loading="lazy" src="${e(photo)}" alt="" referrerpolicy="no-referrer">`:localPhoto||(discovery?`<span class="mine-photo discovery-photo-missing">${L('暂无图片','No photo')}</span>`:'')}<div><small>${({segment:L('街段','Street'),area:L('区域入口','Area entrance'),point:L('地点','Place')})[n.kind]}</small><button class="mine-name" data-mine="focus" data-id="${e(id)}">${e(name(n))}</button><p>${e(en?(n.attributes.address_en?.value||(/[\u3400-\u9fff]/u.test(n.attributes.address?.value||'')?'':n.attributes.address?.value)||''):(n.attributes.address?.value||''))}</p></div></article>`;}
 const presentation=c.discoveryPresentation;
 const event=presentation?.event;
 const members=(presentation?.items||(presentation?.item?[presentation.item]:[])).filter(x=>x.node_id!==c.hiddenDiscovery);
 const activeIndex=Math.max(0,members.findIndex(x=>x.node_id===(c.discoveryCard?.memberId||presentation?.item?.node_id)));
 function discoveryMember(x,i){
  const category=L(...(interests[x.category]||['附近体验','Nearby experience']));
  const features=[...new Set((x.feature_evidence||[]).filter(v=>v.strength!=='weak').map(v=>v.quote).filter(Boolean))].slice(0,2);
  const reason=x.recommendation_reason?.[c.state.lang]||(features.length?L('这里的特色：','Map-listed features: ')+features.join(L('、',', ')):
   x.brand?.category==='local_featured'?L('附近的本地品牌','A local featured brand worth considering'):
   x.row?.rating>=4.5?L('高德评分较高，符合你的探索兴趣','Well rated on Amap and relevant to your interests'):
   s.preferences.include.includes(x.category)?L('符合你选择的兴趣','Matches an interest you selected'):L('附近值得一逛','A nearby experience worth considering'));
  const linkedPlace=x.poi_id?`<a href="https://uri.amap.com/poidetail?poiid=${encodeURIComponent(x.poi_id)}&amp;src=TraceMate&amp;callnative=1" target="_blank" rel="noopener noreferrer">${L('地点详情与评价','Place details and reviews')}</a>`:'';
  const off=x.off_route,extra=off?off.extra_minutes:x.detour?.extra_minutes;
  const closed=off?.reason==='known_closed_at_arrival'||x.time_context?.open_at_arrival==='closed';
  const offRouteMessage=closed?L('预计到达时不营业','Expected closed on arrival'):
   off?extra==null?L('前往时将重新计算步行时间。','We’ll recalculate walking time when you explore.'):
   (off.reason.startsWith('passed')?L(`刚刚经过，返回约需额外步行 ${Math.ceil(extra)} 分钟。`,`Just passed · about ${Math.ceil(extra)} extra min.`):
    L(`路线已变化，前往约需额外步行 ${Math.ceil(extra)} 分钟。`,`Route changed · about ${Math.ceil(extra)} extra min.`)):
   Number.isFinite(extra)?`${category} · +${Math.ceil(extra)} ${L('分钟步行','min walking')}`:category;
  const row=x.row||{};
  return `<article class="mine-discovery-member" data-discovery-member="${e(x.node_id)}" role="group" aria-label="${i+1} / ${members.length}">
   ${node(x.node_id,true)}<p class="discovery-distance">${e(offRouteMessage)}</p><p>${e(reason)}</p>
   <div class="discovery-facts">${row.rating>0?`<span>★ ${e(row.rating)} / 5</span>`:''}${row.cost>0?`<span>${L('人均','Avg.')} ¥${e(row.cost)}</span>`:''}
   ${x.time_context?.open_at_arrival==='open'?`<span>${L('预计营业','Expected open')}</span>`:closed?`<span>${L('预计关闭','Expected closed')}</span>`:`<span>${L('营业状态待确认','Hours unconfirmed')}</span>`}</div>
   ${row.opening_hours?`<p class="muted small">${e(row.opening_hours)}</p>`:''}${linkedPlace}
   <div class="walk-section-actions">${closed?'':btn('去看看','Explore','branch',x.node_id,true)}${btn('稍后','Later','later',x.node_id)}${btn('不感兴趣','Dismiss','reject',x.node_id)}<button class="peek-close" data-mine="collapse-card" aria-label="${L('收起','Collapse')}">×</button></div></article>`;
 }
 const collapsed=c.discoveryCard?.expanded===false;
 const recommendation=members.length?(collapsed?
   btn(L(`展开 · ${members.length} 处发现`,`Expand · ${members.length} discoveries`),`Expand · ${members.length} discoveries`,'expand-discovery'):
   `<section class="mine-discovery discovery-bundle" data-discovery-id="${e(event?.id||members[0].node_id)}" aria-label="${L('探索推荐','Discovery recommendations')}">
    <div class="discovery-bundle-top"><button type="button" class="discovery-peek" data-mine="panel-discover">${L('✦ 沿途发现','✦ Nearby')} ›</button><strong>${L(`前方发现了 ${members.length} 个可能让你感兴趣的地方`,`${members.length} discoveries ahead`)}</strong>
    ${members.length>1?`<div class="discovery-pagination"><button type="button" class="discovery-arrow" data-mine="discovery-prev" aria-label="${L('上一个','Previous')}">‹</button><span data-discovery-index aria-live="polite">${activeIndex+1} / ${members.length}</span><button type="button" class="discovery-arrow" data-mine="discovery-next" aria-label="${L('下一个','Next')}">›</button></div>`:''}</div>
    <div class="discovery-rail" data-discovery-rail tabindex="0" aria-label="${L('左右滑动选择地点','Swipe to choose a place')}">${members.map(discoveryMember).join('')}</div>
   </section>`):'';
 const toggle=walk?`<button type="button" class="button discovery-switch" data-mine="toggle-discovery" aria-pressed="${!!s.active_discovery}">✦ ${L('沿途发现','Discover')}</button>`:'';
 const discovery=walk?`<div class="mine-findings ${members.length?'has-discovery':''}">
  <div class="discovery-shortcuts">${toggle}<button class="text-link" type="button" data-mine="discovery-history">${L('在小迹中查看发现记录','View discovery history in Mate')} →</button></div>
  ${recommendation}
  ${c.discoveryAction?.action==='branch'?`<p role="status">${L('正在计算步行支线…','Finding a walking route…')}</p>`:''}
 </div>`:'';
 const optional=(s?.roles||[]).filter(r=>r.role==='optional_experience'&&!r.excluded).sort((a,b)=>(b.preference_score||0)-(a.preference_score||0));
 const input=c.importSource||{};
 const importForm=`<section class="setup-form mine-import"><p class="small">${L('每天可用 3 篇攻略生成路线，上海时间零点重置。当天重复导入同一篇不占次数。','Up to 3 different guides per day. Repeats are free that day. Resets at midnight in Shanghai.')}</p><label class="field-label">${L('攻略链接或正文','Guide link or text')}<textarea id="mine-share" placeholder="${L('粘贴小红书分享链接，或直接粘贴攻略正文','Paste a Xiaohongshu link or the guide itself')}">${e(input.share||'')}</textarea></label><details ${input.expanded||input.text||s?.job?.status==='partial'?'open':''}><summary>${L('输入攻略正文或上传截图','Add guide text or screenshots')}</summary><label>${L('攻略正文','Guide text')}<textarea id="mine-text" rows="4">${e(input.text||'')}</textarea></label><label>${L('选择截图（最多 9 张，共 12 MB）','Choose screenshots (up to 9, 12 MB total)')}<span class="mine-file-button button secondary">${L('选择文件','Choose files')}</span><span id="mine-file-count">${L('未选择文件','No files selected')}</span><input class="mine-file-input" id="mine-files" type="file" accept="image/png,image/jpeg,image/webp" multiple></label></details><div class="form-footer">${btn('导入攻略','Import guide','import','',true)}</div></section>`;
 const chat=inWalk&&c.chatOpen&&s?assistantPanel(c,s,{L,name,btn,t}):'';
 if(!s&&c.state.screen==='preview'){
  if(!c.previewError)return loading(c.previewKind==='mine'?'make_it_mine':'plan_for_me');
  return `<main id="main" class="mine-page route-preview-page"><header class="mine-heading"><h1>${L('路线预览','Route Preview')}</h1></header><p role="alert">${L('暂时无法读取路线预览。','Could not load the route preview.')}</p>${btn('重试','Retry','retry-preview')}${btn('返回规划','Back to planning','back-planning')}</main>`;
 }
 if(!s)return `<div class="mine-page"><p class="mine-message" role="status">${e(c.message||'')}</p>${importForm}</div>`;
 if(!inWalk&&s.mine_status==='importing'&&!stops.length){
  if(['running','queued'].includes(s.job?.status))return loading('make_it_mine');
  const code=s.job?.error||'';
  const reason=code==='guide_daily_limit'
   ?L('今天的 3 次机会已用完。可以再次导入今天用过的攻略，或明天再试。','You’ve used all 3 guides today. Reopen one of today’s guides or try again tomorrow.')
   :code==='import_budget_exceeded'
   ?L('今天的新链接导入额度已用完。可以粘贴攻略正文、上传截图或明天再试。','Today’s new link allowance is used up. Paste text, upload screenshots or try tomorrow.')
   :code==='guide_ocr_unavailable'
   ?L('暂时无法识别截图，请直接粘贴攻略正文。','Screenshot reading is unavailable. Paste the guide text instead.')
   :code==='guide_link_unconfigured'
   ?L('链接导入暂不可用。请把小红书笔记正文粘贴到下方，保留原链接也可以。','Link import is unavailable. Paste the note below. You can keep the link.')
   :/link|provider|note_id|detail_identity|previous_attempt/.test(code)
    ?L('没能读取这篇笔记。请在小红书里复制正文，粘贴到下方后重新导入。','We couldn’t read this note. Copy the text from Xiaohongshu and paste it below.')
    :L('没能生成路线。请检查攻略里是否有清晰的地名和游览顺序，或稍后重试。','We couldn’t build a route. Check that the guide lists places in order, or try again later.');
  return `<main id="main" class="mine-page"><p role="alert">${reason}</p>${importForm}${btn('清空并重新导入','Import a new guide','new')}</main>`;
 }
 const distance=m=>Number.isFinite(m)?(m>=1000?(m/1000).toFixed(1)+L('公里',' km'):Math.round(m)+L('米',' m')):'—';
 const summary=s.summary;
 if(inWalk&&s.mine_status==='ended'&&summary){
  const arrived=new Set((s.arrival_records||[]).map(x=>x.node_id));
  const rows=stops.map(x=>{const n=s.nodes[x.node_id];return {id:x.node_id,name_zh:placeName(n,'zh'),name_en:placeName(n,'en'),
   visit_status:arrived.has(x.node_id)?'visited':s.progress.includes(x.node_id)?'skipped':'not_visited'};});
  const visited=rows.filter(x=>x.visit_status==='visited').length;
  const record=s.settlement||{kind:s.simulation_of?'simulation':s.classic_trip_id?'classic':'mine',
   elapsed_seconds:summary.elapsed_seconds??(Number.isFinite(summary.elapsed_minutes)?summary.elapsed_minutes*60:null),
   distance_m:s.walk_metrics?.distance_m,walking_seconds:s.walk_metrics?.seconds,visited_count:visited,total_stops:rows.length,
   completion_rate:rows.length?Math.round(100*visited/rows.length):0,discoveries:summary.discoveries,
   route_snapshot:{stops:rows},discovery_records:s.discovery_log};
  return settlementPage({record,t,lang:c.state.lang,explored:c.exploredIds?.()||[]});
 }
 const walkingTime=Number.isFinite(checks?.walking_minutes)?`${Math.round(checks.walking_minutes)} ${L('分钟','min')}`:'—';
 const stats=`<div class="mine-metrics"><span><b>${distance(checks?.distance_m)}</b>${L('步行总距离','Walking distance')}</span><span><b>${walkingTime}</b>${L('预计步行','Walking time')}</span><span><b>${stops.length}</b>${L('原路线上的站点','Stops')}</span></div>`;
 const child=r=>s.nodes[r.node_id].status==='verified'?node(r.node_id):`<p class="small">${e(name(s.nodes[r.node_id]))} · ${L('攻略提及，未加入路线','Mentioned in the guide, off route')}</p>`;
 const topIds=new Set(stops.map(x=>x.node_id)),extra=optional.filter(r=>!topIds.has(r.node_id)),loose=extra.filter(r=>!topIds.has(r.anchor_id));
 const routeStops=stops.map(x=>({id:x.node_id,kind:s.nodes[x.node_id].kind}));
 const {intervals,trailing}=guideWalkingIntervals(routeStops,checks?.legs);
 const itinerary=`<ol class="mine-itinerary">${stops.map((x,i)=>`<li><span>${String(i+1).padStart(2,'0')}</span><div>${node(x.node_id)}${extra.filter(r=>r.anchor_id===x.node_id).map(child).join('')}</div></li>`).join('')}</ol>`;
 const previewDetails=`<details><summary>${L('路线详情','Route details')} · ${stops.length}</summary>${itinerary}${loose.length?`<h3>${L('攻略中另外提到','Also in the guide')}</h3>${loose.map(child).join('')}`:''}</details>`;
 const first=stops[0],anchor=s.nodes[first?.node_id];
 const endpoint=s.start_destination||anchor?.spatial?.[anchor?.kind==='segment'&&first?.direction==='reverse'?'exit':'entry'];
 const classic=s.classic_trip_id&&!s.simulation_of;
 const startReady=c.importStartReady?.()||false;
 const smart=inWalk&&!walk?(classic?c.classicStart?.()||'':smartStart({lang:c.state.lang,location:btn('使用当前位置','Use my location','access'),
   search:btn('更换出发点','Change origin','start-search-toggle'),expanded:c.startSearchOpen,
   form:`<label>${L('地点名称','Place name')}<input id="mine-origin" maxlength="100"></label>${btn('搜索','Search','start_search')}${(s.start_choices||[]).map(row=>`<button type="button" class="button secondary" data-mine="start_place" data-id="${e(row.poi_id)}">${e(row.name)} · ${e(row.address||'')}</button>`).join('')}${s.start_choices?.length===0?L('未找到地点，请换个名称。','No matches. Try another name.'):''}`,
   link:amapDirections(s.start_origin||s.position?.location,endpoint,name(anchor),'walking'),
   status:`<p class="start-location-note" role="status">${e(c.message||t(startReady?'startLocationReady':'startNeedsLocation'))}</p>`, ready:startReady,
   arrival:`<button type="button" class="button primary" data-mine="start-walking" ${startReady?'':'disabled'}>${e(t('startWalk'))}</button>`})):'';
 const debug=`<details class="mine-debug"><summary>${L('开发者工具','Developer tools')}</summary>${inWalk&&!s.simulation_of?btn('模拟漫游','Simulate walk','simulation'):''}${s.simulation_of?btn('返回真实漫游','Return to real walk','real'):''}<div id="mine-simulator"></div>${s.simulation_of?`<label><input type="checkbox" id="mine-click-mode" ${c.clickMode?'checked':''}>${L('点击地图模拟位置','Pick simulated location')}</label>`:''}${btn('新旧推荐 · 热缓存','Old vs new · warm cache','compare-warm')}${btn('新旧推荐 · 冷缓存','Old vs new · cold cache','compare-cold')}${btn('沿途发现评估','Discovery evaluation','discovery-debug')}${btn('证据与日志','Evidence and logs','debug')}${!classic?btn('重新匹配','Refresh matches','verify'):''}<pre id="mine-debug-output">${e(c.debugOutput&&c.debugOutput.taskId===s.id?c.debugOutput.text:'')}</pre></details>`;
 const missing=stops.map(x=>s.nodes[x.node_id]).filter(n=>n.status!=='verified');
 const retry=previewMode(s)==='make_it_mine'&&s.mine_status==='review'&&!s.active_version&&!inWalk;
 const notice=pending&&!pending.validation.passed?`<div role="status"><p>${missing.length
  ?L('地图暂时无法连通以下地点','Could not connect these stops')+' · '+missing.map(n=>e(name(n))).join(en?', ':'、')
  :L('暂时无法生成完整步行路线。','A complete walking route is unavailable.')}</p>
  ${retry?btn('重新自动匹配','Retry automatic matching','verify'):''}</div>`:'';
 const message=`<p class="mine-message" role="status">${e(c.message||'')}</p>`;
 const map='<div id="mine-map"></div>';
 if(inWalk){
  const target=stops.find(stop=>!s.progress.includes(stop.node_id));
  const stopId=target?.node_id,nextName=walk?(stopId?name(s.nodes[stopId]):''):name(anchor);
  const atEnd=walk&&!target;
  const b=s.branch,detour=b&&b.kind!=='start_access',returning=detour&&b.phase==='returning';
  const destination=returning?L('返回主线','Return to route'):detour&&b.node_id?name(s.nodes[b.node_id]):nextName;
  const access=(!walk&&(b||c.classicMap?.()?.guidance))||null;
  const accessPath=access?.kind==='start_access'&&access.distance_m!=null?{distance_m:access.distance_m,minutes:access.duration_s/60}:access?.segments?.[0];
  const accessInfo=accessPath&&Number.isFinite(accessPath.distance_m)&&access.availability==='AVAILABLE'
   ?`<small>${distance(accessPath.distance_m)}${Number.isFinite(accessPath.minutes)?' · '+minutes(accessPath.minutes,t):''}</small>`:'';
  const index=stops.findIndex(x=>x.node_id===stopId);
  const progress=(index<0?stops.length:index+1)+' / '+stops.length;
  const sheet=`<div class="walk-tools">
    ${walk?'':`<div class="access-title"><small>${L('前往起点','Smart Start')}</small><strong>${e(nextName)}</strong>${accessInfo}</div>`}
    ${btn('行程','Itinerary','panel-list')}
    ${walk?toggle+btn('更多','More','panel-more'):''}
   </div><div class="walk-panel-bar"><strong>${e(({list:t('itinerary'),discover:L('沿途发现','Discover'),more:L('更多','More')})[c.walkPanel]||'')}</strong>${btn('关闭','Close','panel-close')}</div>`;
  const metrics=walk?[
   ...(!atEnd||detour?[[Number.isFinite(s.distance_to_next_stop_m)?distance(s.distance_to_next_stop_m):L('暂不可用','Unavailable'),L('距下一站','To next stop')]]:[]),
   [minutes((s.walk_metrics?.seconds??0)/60,t),L('已步行时长','Time walked')]]:
   [[formatDistance(checks?.distance_m),t('walking')],[minutes(checks?.total_minutes??checks?.walking_minutes,t),t('totalTime')],[stops.length,t('stops')]];
  const heading=walkHeading({eyebrow:detour?L('探索支线','Detour'):atEnd?L('主路线已完成','Route reached'):walk?L('下一站','Next stop')+'  ·  '+progress:t('routeLabel'),
   title:walk?(destination||L('已到达终点','At the end of your route')):[name(anchor),name(s.nodes[stops.at(-1)?.node_id])].filter(Boolean).join(' → '),
   metrics,weather:c.walkWeather?.()||'',
   titleAction:walk&&stopId&&!detour?`<button class="button secondary show-walk-stop" data-mine="focus" data-id="${e(stopId)}" aria-label="${L('在地图上查看','Show on map')}">${icon('compass')}<span>${L('在地图上查看','Show on map')}</span></button>`:'',
   metricAction:favoriteButton(c.state,s.classic_trip_id?'trip':'mine',s.classic_trip_id||s.simulation_of||s.id,{compact:true}),
   extra:!walk&&checks?.passed?`<span class="route-data-status">✓ ${e(t('liveWalking'))}</span>`:''});
  const branch=detour?`<section class="walk-section mine-branch"><h2>${returning?L('返回主线','Returning to your walk'):L('探索支线','Detour')}</h2><div class="walk-section-actions">${b.reentry&&!returning?btn('返回主线','Return to walk','return'):''}${btn('继续主线','Resume walk','cancel_branch')}</div></section>`:'';
  const welcome=walk&&c.greetUntil>Date.now()&&!c.chatOpen?`<div class="mate-welcome"><button data-mine="chat-toggle"><strong>✦ ${L('你好，我是小迹！',"Hi, I'm Mate!")}</strong>${L('想了解附近的故事、找咖啡馆或调整路线，随时问我。沿途发现记录也可以在这里查看。','Ask about local stories, nearby places or route changes. Find your discovery history here, too.')}</button><button data-mine="hide-welcome" aria-label="${L('关闭','Close')}">×</button></div>`:'';
  const rows=stops.map(({node_id:id,extra_stay_minutes:stayMinutes},i)=>{
   const n=s.nodes[id],photo=nodePhoto(n),local=localPoi(n),completed=s.progress?.includes(id),visited=s.arrival_records?.some(x=>x.node_id===id);
   const image=photo?`<span class="image-slot"><img src="${e(photo)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>`:local&&c.placePhoto?c.placePhoto(local.id):'';
   return {id,name:name(n),image,visited,past:completed,required:n.must_go,selected:c.selected===id,stayMinutes,
    category:({segment:L('街段','Street'),area:L('区域','Area'),point:L('地点','Place')})[n.kind],
    status:visited?t('completed'):s.passed_unvisited?.includes(id)?L('已越过 · 未到访','Passed · not visited'):completed?t('skipped'):n.kind==='segment'?L('沿街步行','Walk the street'):t('visit'),
    leg:intervals[i],action:`data-mine="focus" data-id="${e(id)}"`};
  });
  const completion=walk&&s.route_completion&&c.shouldShowCompletion?.(s)?`<dialog id="mine-end-dialog" aria-labelledby="mine-end-title">
   <div class="dialog-top"><button class="icon-button" type="button" data-mine="dismiss-completion" aria-label="${L('关闭','Close')}">${icon('close')}</button></div>
   <h2 id="mine-end-title">${L('已到达漫游终点','You’ve reached your destination')}</h2>
   <p>${e(name(s.nodes[s.route_completion.node_id]))} · ${(s.arrival_records||[]).length} / ${stops.length} ${L('处已到访','stops visited')}</p>
   <p>${L('是否结束本次漫游并查看记录？你也可以继续漫游，和小迹一起添加新的去处。','End this walk and view your record, or keep walking and add more places with Mate.')}</p>
   <div class="dialog-actions">${btn('继续漫游','Keep walking','dismiss-completion')}${btn('结束并查看记录','End & view record','end-from-completion','',true)}</div></dialog>`:'';
  return walkWorkspace({t,sheet,heading,navigation:`walk-nav ${walk?'on-foot':'before-walk'} panel-${c.walkPanel||'base'}${c.chatOpen?' chatting':''}`,sidebar:smart+discovery+branch+(walk?message:'')+(notice?`<div class="walk-section">${notice}</div>`:''),
   itinerary:walkItinerary({stops:rows,t,trailing}),
   footer:(walk?btn('结束漫游','End walk','end'):'')+(s.mine_status==='ready'&&!s.simulation_of?btn('返回路线预览','Back to route preview','back-preview'):'')+debug,
   mapClass:'mine-map-shell',mapBody:map+welcome+(walk?`<button type="button" class="resume-map" data-mine="recenter">${icon('location')} ${L('回到我的位置','Recenter')}</button><button class="exit-map" data-mine="leave-map" aria-label="${L('离开地图','Leave map')}">←</button>`:'')+chatLauncher(c.state?.lang,c.chatOpen,'data-mine="chat-toggle"')+
    (s.simulation_of?`<span class="mine-sim-badge">${L('模拟漫游','Simulation')}</span>`:''),chat:chat+completion});
 }
 return routePreview({c,s,L,name,btn,t,stops,pending,checks,stats,notice,previewDetails,interests,debug});
}
