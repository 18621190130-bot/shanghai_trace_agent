import {voiceControl} from './walk-voice.js';
import {amapDirections,smartStart,walkWorkspace,walkCurrentStop,walkSheet,walkItinerary,walkHeading,chatLauncher,chatWindow} from './walk-layout.js';
import {escapeHTML as e,distance as formatDistance,minutes} from './lib.js';

const interests={snack:['小吃与简餐','Snacks & quick bites'],restaurant:['餐厅','Restaurants'],cafe:['咖啡','Coffee'],dessert:['茶饮甜品','Desserts'],fashion:['时尚服饰','Fashion'],bookshop:['书店文创','Bookshops'],craft:['工艺小店','Crafts'],art:['艺术展览','Art'],architecture:['文化建筑','Architecture'],photography:['街头摄影','Photography']};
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
 disabled:['主动发现已关闭','Discovery is off'],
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
  if(parts.some(leg=>!leg||leg.status!=='verified'))return {};
  const total=key=>parts.every(x=>Number.isFinite(x[key]))?parts.reduce((sum,x)=>sum+x[key],0):null;
  return {metres:total('distance_m'),minutes:total('minutes')};
 };
 const intervals=stops.map((stop,i)=>{
  if(!i)return null;
  const previous=stops[i-1];
  return sum([...(previous.kind==='segment'?[streets.get(previous.id)]:[]),connectors.get(stop.id)]);
 });
 const last=stops.at(-1);
 return {intervals,trailing:last?.kind==='segment'?sum([streets.get(last.id)]):null};
}

export function mineView(c){
 const s=c.task, en=c.state?.lang==='en', L=(zh,english)=>en?english:zh;
 const name=n=>placeName(n,c.state?.lang,c.state?.data?.pois||[]);
 const btn=(zh,english,a,id='',primary=false)=>`<button type="button" class="button ${primary?'primary':'secondary'}" data-mine="${a}" data-id="${e(id)}">${L(zh,english)}</button>`;
 const inWalk=(c.state?.screen||c.screen)==='route',walk=inWalk&&s?.mine_status==='walking',pending=Object.values(s?.proposals||{}).at(-1),version=s?.versions.find(v=>v.id===s.active_version),displayVersion=(inWalk?version:pending||version),stops=displayVersion?.stops||s?.original||[],checks=displayVersion?.validation;
 const t=c.t||((key)=>({itinerary:L('路线','Itinerary'),stops:L('个地点','stops'),min:L('分钟','min'),resizePanels:L('调整侧栏和地图宽度','Resize itinerary and map')}[key]||key));
 function node(id){const n=s.nodes[id],local=c.state?.data?.pois?.find(p=>p.name_zh===n.name),photo=n.attributes.photo?.value;
 const localPhoto=local&&c.placePhoto?c.placePhoto(local.id,'mine-photo'):'';
 return `<article class="mine-node">${photo?`<img class="mine-photo" loading="lazy" src="${e(photo)}" alt="" referrerpolicy="no-referrer">`:localPhoto}<div><small>${({segment:L('街段','Street'),area:L('区域入口','Area entrance'),point:L('地点','Place')})[n.kind]}</small><button class="mine-name" data-mine="focus" data-id="${e(id)}">${e(name(n))}</button><p>${e(en?(n.attributes.address_en?.value||(/[\u3400-\u9fff]/u.test(n.attributes.address?.value||'')?'':n.attributes.address?.value)||''):(n.attributes.address?.value||''))}</p></div></article>`;}
 function resolve(n){return `<details><summary>${L('选择攻略对应的地点','Choose the place in the guide')} · ${e(n.name)}</summary><select id="mine-match-${n.node_id}">${(n.candidates||[]).map(r=>`<option value="${e(r.poi_id)}">${e(r.name)} · ${e(r.address||'')}</option>`).join('')}</select><label><input type="checkbox" id="mine-entry-${n.node_id}">${L('分店和入口正确','This branch and entrance match')}</label>${btn('使用此地点','Use this place','match',n.node_id)}</details>`;}
 const status=discoveryStatus[!s?.active_discovery?'disabled':s?.discovery_status];
 const presentation=c.discoveryPresentation;
 const x=presentation?.item,retired=presentation?.retired;
 const category=x?L(...(interests[x.category]||['附近体验','Nearby experience'])):'';
 const reason=x?(s.preferences.include.includes(x.category)?L('符合你选择的兴趣','Matches an interest you selected'):L('位于主线前方，可沿步行路径接回原路线','Ahead on your walk with a walking route back to the itinerary')):'';
 const linkedPlace=x?.poi_id?`<a href="https://uri.amap.com/poidetail?poiid=${encodeURIComponent(x.poi_id)}&amp;src=TraceMate&amp;callnative=1" target="_blank" rel="noopener noreferrer">${L('去高德看地点与评价','See the place and reviews in Amap')}</a>`:'';
 const recommendation=x?(c.discoveryCard?.id===x.node_id&&c.discoveryCard.expanded===false?
   btn('展开 · '+name(s.nodes[x.node_id]),'Expand · '+name(s.nodes[x.node_id]),'expand-discovery'):
   `<article class="mine-discovery" data-discovery-id="${e(x.node_id)}" data-retired="${!!retired}">${node(x.node_id)}
   ${retired?`<p role="status">${L('这个地点已不再顺路，可在本次发现记录中查看。','This place is no longer along your walk. It is saved in your discoveries.')}</p>`:
   `<p>${e(category)} · +${e(x.detour.extra_minutes)} ${L('分钟','min')} ${L('步行','walking')}</p><p>${reason}</p>`}
   ${x.row?.rating>0?`<p>★ ${e(x.row.rating)} / 5 · ${L('高德用户评分','Amap user rating')}</p>`:''}${linkedPlace}
   ${retired?'':`<div>${btn('去看看','Explore','branch',x.node_id)}${btn('稍后','Later','later',x.node_id)}${btn('不感兴趣','Dismiss','reject',x.node_id)}</div>`}</article>`):'';
 const discovery=walk?`<section class="walk-section mine-findings" aria-label="${L('沿途发现','Along your walk')}"><h2>${L('沿途发现','Along your walk')}</h2>${recommendation||(!x&&status?`<p>${L(...status)}</p>`:'')}<div class="walk-section-actions">${btn(s.active_discovery?'暂停推荐':'开启主动发现',s.active_discovery?'Pause suggestions':'Turn on discovery','toggle-discovery')}${btn('查找附近','Search nearby','discover')}</div></section>`:'';
 const optional=(s?.roles||[]).filter(r=>r.role==='optional_experience'&&!r.excluded).sort((a,b)=>(b.preference_score||0)-(a.preference_score||0));
 const names=xs=>xs.map(x=>e(name(s.nodes[x.node_id]))).join(' → ');
 const importForm=`<section class="setup-form mine-import"><label class="field-label">${L('攻略分享链接','Guide link')}<textarea id="mine-share" placeholder="${L('粘贴小红书链接或分享文字','Paste a Xiaohongshu link or share text')}"></textarea></label><details><summary>${L('输入攻略正文或上传截图','Add guide text or screenshots')}</summary><label>${L('攻略正文','Guide text')}<textarea id="mine-text" rows="4"></textarea></label><label>${L('选择截图（最多 9 张，共 12 MB）','Choose screenshots (up to 9, 12 MB total)')}<span class="mine-file-button button secondary">${L('选择文件','Choose files')}</span><span id="mine-file-count">${L('未选择文件','No files selected')}</span><input class="mine-file-input" id="mine-files" type="file" accept="image/png,image/jpeg,image/webp" multiple></label></details><div class="form-footer">${btn('导入攻略','Import guide','import','',true)}</div></section>`;
 const chat=inWalk&&c.chatOpen&&s?chatWindow({lang:c.state?.lang,close:btn('关闭','Close','chat-toggle'),body:`<div class="mine-chat-history" aria-live="polite">${s.chat.filter(x=>!(c.pendingChat&&x.request_id===c.chatRequest)).map(x=>`<p class="${x.role}">${e(en&&x.role==='assistant'?x.en||x.text:x.text)}</p>`).join('')}${c.pendingChat?`<p class="user">${e(c.pendingChat)}</p><small>${L('正在思考…','Thinking…')}</small>`:''}${!c.pendingChat?(s.assistant_places||[]).map((x,i)=>`<article>${i?L('备选','Alternative'):L('最近可达','Nearest by foot')} · ${e(name(s.nodes[x.node_id])||x.name)}<br>${e(x.detour.legs[0].minutes)} min · ${L('公共可进入性待确认','Public access unconfirmed')}${btn('查看路线','Preview route','preview',x.node_id)}</article>`).join(''):''}${!c.pendingChat&&s.branch_preview?btn('开始支线','Start detour','branch',s.branch_preview.node_id):''}${c.failedChat?btn('重新发送','Retry','retry-chat'):''}</div>${Object.keys(s.discovery_log||{}).length?`<details class="mine-discovery-log"><summary>${L('本次沿途发现记录','Discoveries from this walk')}</summary><ul>${Object.values(s.discovery_log).map(r=>`<li>${e(name(s.nodes[r.node_id]))}${r.status==='passed'?' · '+L('已走过','Passed'):''}</li>`).join('')}</ul></details>`:''}<form id="mine-chat-form"><input id="mine-chat-text" aria-label="${L('消息','Message')}" placeholder="${L('问问沿途的事…','Ask about your walk…')}">${voiceControl(c.state?.lang)}<button class="button primary" type="submit">${L('发送','Send')}</button></form>`}):'';
 if(!s)return `<div class="mine-page"><p class="mine-message" role="status">${e(c.message||'')}</p>${importForm}</div>`;
 const distance=m=>Number.isFinite(m)?(m>=1000?(m/1000).toFixed(2)+' km':Math.round(m)+' m'):'—';
 const summary=s.summary;
 if(inWalk&&s.mine_status==='ended'&&summary)return `<main class="mine-page setup-page"><header><span class="eyebrow">${L('漫游手记','Walk journal')}</span><h1>${L('本次漫游','Your walk in review')}</h1></header><section class="setup-form"><p>${summary.stops.map(e).join(' → ')}</p><p>${summary.elapsed_minutes} min · ${distance(summary.progress_m)} ${L('主线进度','along the main route')} · ${summary.discoveries} ${L('次沿途探索','discoveries accepted')}</p><a href="#me">${L('我的行程','My walks')}</a></section></main>`;
 const stats=`<div class="mine-metrics"><span><b>${distance(checks?.distance_m)}</b>${L('步行总距离','Walking distance')}</span><span><b>${checks?.walking_minutes??'—'} min</b>${L('预计步行','Walking time')}</span><span><b>${stops.length}</b>${L('主线节点','Stops')}</span></div>`;
 const child=r=>s.nodes[r.node_id].status==='verified'?node(r.node_id):resolve(s.nodes[r.node_id]);
 const topIds=new Set(stops.map(x=>x.node_id)),extra=optional.filter(r=>!topIds.has(r.node_id)),loose=extra.filter(r=>!topIds.has(r.anchor_id));
 const routeStops=stops.map(x=>({id:x.node_id,kind:s.nodes[x.node_id].kind}));
 const {intervals,trailing}=guideWalkingIntervals(routeStops,checks?.legs);
 const itinerary=`<ol class="mine-itinerary">${stops.map((x,i)=>`<li><span>${String(i+1).padStart(2,'0')}</span><div>${node(x.node_id)}${extra.filter(r=>r.anchor_id===x.node_id).map(child).join('')}</div></li>`).join('')}</ol>`;
 const previewDetails=`<details><summary>${L('路线详情','Route details')} · ${stops.length}</summary>${itinerary}${loose.length?`<h3>${L('攻略中另外提到','Also in the guide')}</h3>${loose.map(child).join('')}`:''}</details>`;
 const first=stops[0],anchor=s.nodes[first?.node_id];
 const endpoint=s.start_destination||anchor?.spatial?.[anchor?.kind==='segment'&&first?.direction==='reverse'?'exit':'entry'];
 const smart=inWalk&&!walk?smartStart({lang:c.state.lang,location:btn('使用当前位置','Use my location','access'),
   search:btn('搜索其他出发点','Search another starting point','start-search-toggle'),expanded:c.startSearchOpen,
   form:`<label>${L('地点名称','Place name')}<input id="mine-origin" maxlength="100"></label>${btn('搜索','Search','start_search')}${(s.start_choices||[]).map(row=>`<button type="button" class="button secondary" data-mine="start_place" data-id="${e(row.poi_id)}">${e(row.name)} · ${e(row.address||'')}</button>`).join('')}${s.start_choices?.length===0?L('未找到地点，请换个名称。','No matches. Try another name.'):''}`,
   link:amapDirections(s.start_origin||s.position?.location,endpoint,name(anchor),'walking'),
   status:c.message?`<p class="mine-message" role="status">${e(c.message)}</p>`:'',
   arrival:btn('我已到达，开始漫游','I’m here · Begin walk','arrive','',true)}):'';
 const adjust=`<section><label for="mine-adjust"><strong>${L('想怎样调整这条路线？','How would you change this route?')}</strong> <small class="muted">${L('（选填）','(Optional)')}</small></label><p class="small muted">${L('满意当前路线的话，可以直接开始。','Happy with this route? You can continue as it is.')}</p><textarea id="mine-adjust" placeholder="${L('例如，去掉最后一站，或加一家想去的小店','For example, remove the last stop or add a shop')}"></textarea>${btn('让助手预览调整','Preview changes with AI','improve')}${s.existing_stop?`<p role="status">${e(s.existing_stop.place)} · ${e(s.existing_stop.street)} · ${L('已在这段路附近，可以顺路去。','Already along this street.')}</p>`:''}${s.removed_names?.length?`<p role="status">${L('已移除','Removed')} · ${s.removed_names.map(e).join('、')}</p>`:''}</section>`;
 const prefs=`<section><h2>${L('沿途想发现什么？','What would you like to discover?')}</h2><p>${L('选择兴趣，漫步时会优先推荐这些去处。留空也可以，沿途会推荐不同类型的地点。','Choose interests for suggestions as you walk. Leave them empty for a mix of nearby places.')}</p><div class="mine-chips">${Object.entries(interests).map(([k,v])=>`<label><input type="checkbox" name="mine-interest" value="${k}" ${s.preferences.include.includes(k)?'checked':''}>${L(...v)}</label>`).join('')}</div><label><input type="checkbox" id="mine-active" ${s.active_discovery?'checked':''}>${L('开启沿途发现','Suggest places along the way')}</label></section>`;
 const debug=`<details class="mine-debug"><summary>${L('开发与研究面板','Research tools')}</summary>${inWalk?btn('模拟漫游','Simulate walk','simulation'):''}${s.simulation_of?btn('返回真实漫游','Return to real walk','real'):''}<div id="mine-simulator"></div><label><input type="checkbox" id="mine-click-mode" ${c.clickMode?'checked':''}>${L('点击地图模拟位置','Pick simulated location')}</label>${btn('热缓存对照','Compare warm cache','compare-warm')}${btn('冷缓存对照','Compare cold cache','compare-cold')}${btn('证据与日志','Evidence and logs','debug')}${btn('重新匹配','Refresh matches','verify')}<pre id="mine-debug-output"></pre></details>`;
 const confirm=pending?.validation.passed?btn('确认路线','Confirm route','confirm',pending.id,true):'';
 const notice=pending&&!pending.validation.passed?`<p>${L('部分地点尚未匹配','Some stops still need a match')}</p>`:'';
 const message=`<p class="mine-message" role="status">${e(c.message||'')}</p>`;
 const map='<div id="mine-map"></div>';
 if(inWalk){
  const unit=c.state?.distanceUnit,stopId=s.current_node||(!s.position?first?.node_id:null),nextName=name(s.nodes[stopId]||(!walk?anchor:null));
  const sheet=walkSheet({t,lang:c.state?.lang,active:walk,next:nextName,arrive:!walk?btn('我已到达','I’m here','sheet-arrive','',true):'',controls:
    btn('地图','Map','sheet-map')+btn(walk?t('currentStop'):'Smart Start',walk?t('currentStop'):'Smart Start','sheet-plan')+btn(t('itinerary'),t('itinerary'),'sheet-list')});
  const heading=walkHeading({eyebrow:t(walk?'activeWalk':'routeLabel'),title:[name(anchor),name(s.nodes[stops.at(-1)?.node_id])].filter(Boolean).join(' → '),description:t('routeDescription'),
   metrics:[[formatDistance(checks?.distance_m,unit),t('walking')],[minutes(checks?.total_minutes??checks?.walking_minutes,t),t('totalTime')],[stops.length,t('stops')]],
   extra:checks?.passed?`<span class="route-data-status">✓ ${e(t('liveWalking'))}</span>`:''});
  const current=walk?walkCurrentStop({label:t('currentStop'),name:nextName,action:stopId?btn('在地图上查看','Show on map','focus',stopId):''}):'';
  const b=s.branch;
  const branch=b&&b.kind!=='start_access'?`<section class="walk-section mine-branch"><h2>${b.phase==='returning'?L('返回主线','Returning to your walk'):L('探索支线','Detour')}</h2><p>${Math.round(b.segments[0].distance_m)} m · ${minutes(b.segments[0].minutes,t)}</p><div class="walk-section-actions">${b.reentry?btn('返回主线','Return to walk','return'):''}${btn('继续主线','Resume walk','cancel_branch')}</div></section>`:'';
  const rows=stops.map(({node_id:id,extra_stay_minutes:stayMinutes},i)=>{
   const n=s.nodes[id],photo=n.attributes.photo?.value,local=c.state?.data?.pois?.find(p=>p.name_zh===n.name),visited=s.progress?.includes(id);
   const image=photo?`<span class="image-slot"><img src="${e(photo)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>`:local&&c.placePhoto?c.placePhoto(local.id):'';
   return {id,name:name(n),image,visited,past:visited,selected:c.selected===id,stayMinutes,
    category:({segment:L('街段','Street'),area:L('区域','Area'),point:L('地点','Place')})[n.kind],
    status:visited?t('completed'):n.kind==='segment'?L('沿街步行','Walk the street'):t('visit'),
    leg:intervals[i],action:`data-mine="focus" data-id="${e(id)}"`};
  });
  return walkWorkspace({t,sheet,heading,sidebar:smart+current+discovery+branch+(walk?message:'')+(notice?`<div class="walk-section">${notice}</div>`:''),
   itinerary:walkItinerary({stops:rows,t,unit,trailing}),
   footer:confirm+(walk?btn('结束漫游','End walk','end'):'')+btn('返回路线预览','Back to route preview','back-preview')+debug,
   mapClass:'mine-map-shell',mapBody:map+chatLauncher(c.state?.lang,c.chatOpen,'data-mine="chat-toggle"')+(s.simulation_of?`<span class="mine-sim-badge">${L('模拟漫游','Simulation')}</span>`:''),chat});
 }
 const begin=s.mine_status!=='ended'&&s.active_version&&!pending?btn('开始漫游','Start walk','start','',true):'';
 return `<main id="main" class="mine-page mine-has-route"><header class="mine-heading"><h1>${L('攻略路线','Your guide')}</h1><p>${names(stops)}</p></header>${message}
 <section class="workspace mine-workspace"><div class="mine-map-shell">${map}</div><aside class="itinerary-panel mine-panel"><div class="sheet-handle" tabindex="0" role="slider" aria-label="${L('面板高度','Panel height')}"></div>
 <div class="mine-panel-body">${stats}${notice}${stops.filter(x=>s.nodes[x.node_id].status!=='verified').map(x=>resolve(s.nodes[x.node_id])).join('')}
 ${s.extraction_review?btn('查看识别文字','Show extracted text','ocr-view')+btn('已核对识别文字','Confirm extracted text','ocr'):''}
 ${adjust}${prefs}${previewDetails}<div class="mine-start">${confirm}${begin}${btn('导入新攻略','Import a new guide','new')}</div>${debug}</div></aside></section></main>`;
}
