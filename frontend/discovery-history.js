import {escapeHTML as e,minutes} from './lib.js';
import {safePoiImageUrl} from './poi-images.js';

const statusLabels={
 shown:['已推荐','Discovered'],collapsed:['已收起','Saved'],deferred:['稍后查看','Saved for later'],
 later:['稍后查看','Saved for later'],accepted:['已选择','Selected'],reject:['不感兴趣','Dismissed'],
 passed:['已走过','Passed'],no_longer_on_route:['路线已变化','Route changed']
};

export function discoveryTime(value,lang){
 if(!Number.isFinite(value))return '';
 return new Intl.DateTimeFormat(lang==='en'?'en-GB':'zh-CN',{timeZone:'Asia/Shanghai',
  month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value*1000));
}

export function groupedDiscoveries(log){
 const groups=new Map();
 const rows=Object.values(log||{}).sort((a,b)=>(b.at||0)-(a.at||0)||(a.bundle_index||0)-(b.bundle_index||0));
 for(const row of rows){
  const key=row.bundle_id||row.node_id;
  if(!groups.has(key))groups.set(key,{key,at:row.at,rows:[]});
  groups.get(key).rows.push(row);
 }
 return [...groups.values()];
}

function snapshotFor(s,record){
 if(record.snapshot)return record.snapshot;
 const n=s.nodes[record.node_id],attrs=n?.attributes||{};
 const place=Object.fromEntries(Object.entries(attrs).map(([key,v])=>[key,v.value]));
 return {place:{...place,name:record.name||n?.name,category:record.category||place.category},
  extra_minutes:record.extra_minutes,reason:null,legacy:true,open_at_arrival:record.time_context?.open_at_arrival};
}

export function discoveryHistory(c,s,{L,name,btn,t,categoryName,readOnly=false}){
 const lang=c.state.lang,groups=groupedDiscoveries(s.discovery_log),walking=s.mine_status==='walking';
 const status=value=>statusLabels[value]?L(...statusLabels[value]):'';
 function checkStatus(value){
  return value==='open'?L('预计营业','Expected open'):value==='closed'?L('预计关闭','Expected closed'):L('营业情况待确认','Hours unconfirmed');
 }
 function card(record){
  const id=record.node_id,n=s.nodes[id],snapshot=snapshotFor(s,record),p=snapshot.place||{};
  const title=lang==='en'?(p.official_name_en||p.name||name(n)):(p.name||name(n));
  const photo=safePoiImageUrl(p.photo,'AMAP');
  const reason=snapshot.reason?.[lang]||snapshot.reason?.zh||L('旧记录未保存完整推荐理由','Original recommendation reason unavailable');
  const category=categoryName(p.category||record.category)||p.type||L('地点','Place');
  const open=c.expandedHistory?.has(id)||s.branch_preview?.node_id===id;
  const check=record.latest_check;
  const preview=s.branch_preview?.node_id===id?s.branch_preview:null;
  const pending=c.discoveryAction?.action==='history-explore'&&c.discoveryAction.id===id;
  const message=c.historyMessage?.id===id?c.historyMessage.text:'';
  return `<article class="discovery-history-card" data-history-card="${e(id)}">
   <details data-discovery-record="${e(id)}" ${open?'open':''}>
    <summary class="discovery-history-summary">
     <span class="discovery-history-photo image-slot"><span class="discovery-photo-label">${L('暂无图片','No photo')}</span>${photo?`<img src="${e(photo)}" alt="" loading="lazy" referrerpolicy="no-referrer">`:''}</span>
     <span class="discovery-history-text"><strong>${e(title)}</strong>
      <span class="discovery-history-meta">${e(category)}${p.rating>0?` · ★ ${e(p.rating)}`:''}</span>
      <span class="discovery-history-reason">${e(reason)}</span>
     </span><span class="discovery-history-chevron" aria-hidden="true">⌄</span>
    </summary>
    <div class="discovery-history-detail">
     <p class="discovery-history-label">${L('推荐时的记录','At the time of discovery')}</p>
     <p>${e(reason)}</p>
     <dl>
      ${record.at!=null?`<dt>${L('推荐时间（上海）','Discovered (Shanghai)')}</dt><dd>${e(discoveryTime(record.at,lang))}</dd>`:''}
      ${p.address?`<dt>${L('地址','Address')}</dt><dd>${e(p.address)}</dd>`:''}
      ${p.rating>0?`<dt>${L('高德评分','Amap rating')}</dt><dd>★ ${e(p.rating)} / 5</dd>`:''}
      ${p.cost>0?`<dt>${L('人均消费','Avg. per person')}</dt><dd>¥${e(p.cost)}</dd>`:''}
      ${p.opening_hours?`<dt>${L('营业时间','Opening hours')}</dt><dd>${e(p.opening_hours)}</dd>`:''}
      ${snapshot.open_at_arrival?`<dt>${L('原预计到达状态','Original arrival forecast')}</dt><dd>${checkStatus(snapshot.open_at_arrival)}</dd>`:''}
      ${Number.isFinite(snapshot.extra_minutes)?`<dt>${L('原额外步行','Original extra walking')}</dt><dd>${e(minutes(snapshot.extra_minutes,t))}</dd>`:''}
     </dl>
     ${snapshot.legacy?`<small>${L('旧记录未保存完整推荐信息，仅展示仍有据可查的资料。','Older record; only retained information is shown.')}</small>`:''}
    ${check?`<div class="discovery-history-recheck"><p class="discovery-history-label">${L('上次主动核验','Last requested check')} · ${e(discoveryTime(check.checked_at,lang))}</p>
      ${Number.isFinite(check.outbound_minutes)||Number.isFinite(check.extra_minutes)?`<p>${Number.isFinite(check.outbound_minutes)?(check.anchor_name?L('从','From ')+e(check.anchor_name)+L('步行约',' · '):check.anchor_kind==='along_route'?L('从当时沿途接近点步行约','From the checked point along your walk: '):L('从当时当前位置步行约','From the location at that check: '))+e(minutes(check.outbound_minutes,t)):''}
      ${Number.isFinite(check.extra_minutes)?' · '+L('额外步行','extra ')+e(minutes(check.extra_minutes,t)):''}</p>`:''}
      <p>${checkStatus(check.open_at_arrival)}${check.details_status==='historical_only'?' · '+L('地点详情暂未更新','Details refresh unavailable'):''}</p>
      ${check.details_status==='refreshed'?`<dl>
       ${check.place?.rating>0?`<dt>${L('核验时评分','Rating at check')}</dt><dd>★ ${e(check.place.rating)} / 5</dd>`:''}
       ${check.place?.cost>0?`<dt>${L('核验时人均','Avg. cost at check')}</dt><dd>¥${e(check.place.cost)}</dd>`:''}
       ${check.place?.opening_hours?`<dt>${L('核验时营业资料','Hours at check')}</dt><dd>${e(check.place.opening_hours)}</dd>`:''}
      </dl>`:''}</div>`:''}
    </div>
   </details>
   <div class="discovery-history-actions"><span class="discovery-history-state">${e(status(record.status))}</span>
    ${readOnly?'':`<button class="text-link" type="button" data-mine="history-place" data-id="${e(id)}">${L('地图上看','Show on map')}</button>`}
    ${!readOnly&&walking&&!s.branch?(preview&&!preview.preview_only?btn('开始探索','Start detour','branch',id,true):
      btn('去看看','Explore','history-explore',id,true)):''}
   </div>${pending?`<p class="discovery-history-note" role="status">${L('正在按最新位置计算步行路线…','Calculating from your current location…')}</p>`:''}
   ${message?`<p class="discovery-history-note" role="status">${e(message)}</p>`:''}
  </article>`;
 }
 return `<div class="mine-discovery-history">${groups.length?groups.map(g=>`<section class="discovery-history-group">
 <div class="discovery-history-group-heading"><span>${e(discoveryTime(g.at,lang))}</span>${g.rows.length>1?`<span>${L(`同次发现 · ${g.rows.length} 处`,`${g.rows.length} from one discovery`)}</span>`:''}</div>
 ${g.rows.map(card).join('')}</section>`).join(''):`<p class="discovery-history-empty">${L('本次漫游的沿途发现会保存在这里。','Discoveries from this walk will appear here.')}</p>`}</div>`;
}
