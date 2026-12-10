import {escapeHTML as e,minutes} from './lib.js';

const modes={plan_for_me:['为我规划','Plan for me'],places_in_mind:['心有所往','Places in mind'],make_it_mine:['我的攻略','Make it mine']};

export function previewMode(s){return s?.planning_mode||(!s?.classic_trip_id?'make_it_mine':'plan_for_me');}
export function previewProposal(s){
 const proposals=s?.proposals||{};
 return proposals[s?.assistant_proposal]||Object.values(proposals).at(-1)||null;
}
export function previewVersion(s){return previewProposal(s)||s?.versions?.find(v=>v.id===s.active_version)||null;}

// A short editorial title, grounded in this version's actual nodes. No extra
// model call or invented English place names is needed for every adjustment.
const themeNames={architecture:['建筑漫步','Architecture walk'],art:['艺术漫步','Art walk'],history:['城市记忆','City stories'],
 photography:['街头摄影','Street photography'],local_life:['街巷漫游','Neighborhood wander'],parks:['绿意漫步','Green spaces'],gardens:['园林漫步','Garden walk'],waterfront:['滨水漫步','Waterfront walk'],
 literature:['书香漫步','Literary walk'],food:['食味漫游','Food walk'],coffee:['咖啡漫步','Coffee walk'],shopping_lifestyle:['街巷小店','Local shops'],
 industrial_heritage:['工业记忆','Industrial heritage'],modern_china_history:['城市记忆','City stories'],modern_city:['都市漫步','Cityscapes']};
export function routeTheme(s,stops,lang,catalogue,name){
 const L=(zh,en)=>lang==='zh'?zh:en;
 const nodes=stops.map(x=>s.nodes[x.node_id]).filter(Boolean);
 const street=nodes.find(n=>n.kind==='segment');
 if(street)return `${name(street)} · ${L('街巷漫游','Street wander')}`;
 const rows=nodes.map(n=>catalogue.find(p=>p.id===n.classic_id||p.name_zh===n.name)).filter(Boolean);
 const counts=new Map();
 for(const row of rows)for(const tag of new Set(row.interest_tags||[]))if(themeNames[tag])counts.set(tag,(counts.get(tag)||0)+1);
 const theme=[...counts].sort((a,b)=>b[1]-a[1]||Number((s.planning_interests||[]).includes(b[0]))-Number((s.planning_interests||[]).includes(a[0])))[0]?.[0];
 const zones=new Set(rows.map(p=>p.zone_id));
 const label=zones.size===1&&rows.length===nodes.length?rows[0]?.[lang==='zh'?'zone_zh':'zone_en']:null;
 const landmark=nodes.find(n=>!/(地铁站|地铁.*口|metro station|\bexit\s\d)/i.test(name(n)))||nodes[0];
 const anchor=label||name(landmark);
 const subtitle=theme?L(...themeNames[theme]):L('城市漫步','City walk');
 return anchor?`${anchor} · ${subtitle}`:L('我的城市漫步','A walk of your own');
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
 return `<section class="preview-interests"><h2>${L('沿途想发现什么？（选填）','What would you like to discover? (optional)')}</h2><p class="small">${L('这里只影响沿途发现，不改变主路线。留空时也会筛选值得探索的多种地点。','These interests shape discoveries, not your route. Leave them empty for a quality-filtered mix of places.')}</p><label class="preview-toggle preview-toggle-main"><input type="checkbox" id="mine-active" ${s.active_discovery?'checked':''}>${L('开启沿途发现','Suggest places along the way')}</label>${suggested?`<p class="small preview-interest-note">${L('已参考路线规划兴趣作为初始建议，可独立修改。','Your planning interests inform initial suggestions; change them independently.')}</p>`:''}<div class="mine-chips">${Object.entries(interests).map(([k,v])=>`<label><input type="checkbox" name="mine-interest" value="${e(k)}" ${(s.preferences.include||[]).includes(k)?'checked':''}>${L(...v)}</label>`).join('')}</div><label class="preview-toggle"><input type="checkbox" id="mine-willing" ${s.preferences.willing_detour||s.preferences.explicit_long_detour?'checked':''}>${L('愿意额外步行 25–30 分钟探索','Willing to walk 25–30 extra minutes to explore')}</label><p class="small">${L('关闭主动探索后，仍可使用 AI 漫游助手主动查找地点。','You can still ask the AI walk assistant to find places with suggestions turned off.')}</p></section>`;
}

function adjustment({c,s,L,name,btn,t}){
 const latest=(s.chat||[]).filter(x=>x.role==='assistant').at(-1);
 const response=latest?.text;
 return `<details id="route-preview-adjust" class="preview-adjust"><summary><span><strong>${L('想怎样调整这条路线？','How would you change this route?')}</strong><small>${L('（选填） · 使用 AI 调整漫游路线','(Optional) · Adjust your route with AI')}</small></span></summary><p class="small">${L('满意当前路线，可以直接确认；只有确认后的调整才会应用。','Happy with this route? Continue as it is. Changes apply only after you confirm them.')}</p><label class="sr-only" for="mine-adjust">${L('AI 路线调整要求','AI route adjustment request')}</label><textarea id="mine-adjust" maxlength="1500" placeholder="${L('例如，去掉最后一站，或在武康路附近加一家咖啡馆','For example, remove the last stop or add a café near the route')}"></textarea>${btn('让助手预览调整','Preview changes with AI','improve')}${response?`<p class="preview-ai-reply" role="status">${e(response)}</p>`:''}${(s.assistant_choices||[]).map(x=>`<article class="preview-ai-place"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong>${btn('地图上看','On map','focus',x.node_id)}${btn('选这里','Choose this place','choose-preview-place',x.node_id)}</article>`).join('')}${(s.assistant_places||[]).filter(x=>!s.assistant_choices?.some(y=>y.node_id===x.node_id)).map(x=>`<article class="preview-ai-place"><strong>${e(name(s.nodes[x.node_id])||x.name)}</strong><small>${e(x.anchor_name||'')} ${e(minutes(x.walk_minutes,t))}</small>${btn('地图上看','On map','focus',x.node_id)}${btn('加入路线','Add to route','choose-preview-place',x.node_id)}</article>`).join('')}</details>`;
}

export function routePreview({c,s,L,name,btn,t,stops,pending,checks,stats,notice,resolve,previewDetails,interests,debug}){
 const mode=previewMode(s),catalogue=c.state?.data?.pois||[];
 const ai=!!pending&&(pending.origin==='walk_assistant_request'||!!s.active_version);
 const modebar=`<div class="preview-source" aria-label="${L('路线来源','Route source')}">${Object.entries(modes).map(([key,label])=>`<span class="${mode===key?'current':''}" ${mode===key?'aria-current="true"':''}>${L(...label)}</span>`).join('')}${s.curated_walk_id?`<span class="current">${L('精选路线','Curated walk')}</span>`:''}</div>`;
 const confirm=pending?.validation.passed?btn(ai?'确认调整':'确认路线',ai?'Confirm change':'Confirm route','confirm',pending.id,true):'';
 const begin=s.mine_status==='ready'&&s.active_version&&!pending&&!s.extraction_review?btn('确认路线并继续','Confirm route & continue','start','',true):'';
 const back=mode==='make_it_mine'?btn('导入新攻略','Import a new guide','new'):btn('返回规划','Back to planning','back-planning');
 const estimate=checks?.legs?.some(x=>x.status==='estimate');
 return `<main id="main" class="mine-page mine-has-route route-preview-page"><header class="mine-heading preview-heading"><h1>${L('路线预览','Route Preview')}</h1></header><section class="preview-summary" aria-label="${L('你的路线','Your route')}"><div class="preview-summary-top"><span class="preview-your-route">${L('你的路线','Your route')}</span>${modebar}</div><h2 class="preview-theme">${e(routeTheme(s,stops,c.state.lang,catalogue,name))}</h2>${routeTimeline({s,stops,L,name,selected:c.selected})}</section>
 <p class="mine-message" role="status">${e(c.message||'')}</p>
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
