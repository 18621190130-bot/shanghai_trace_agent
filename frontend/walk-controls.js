import {escapeHTML as e,walkSummary,distance} from './lib.js';
import {button} from './components.js';
import {discoveryHistory} from './discovery-history.js';

function duration(seconds){
 if(!Number.isFinite(seconds))return '—';
 const h=Math.floor(seconds/3600),m=Math.floor(seconds%3600/60);
 return `${h?h+'h ':''}${m}m ${Math.floor(seconds%60)}s`;
}

export function settlementPage({trip,t,explored=[],record=null,lang='en',hasCurrent=false}) {
 const zh=lang==='zh',L=(cn,en)=>zh?cn:en;
 const s=record?{seconds:record.elapsed_seconds,visited:record.visited_count,total:record.total_stops,
  rate:record.completion_rate,explored:[...new Set([...explored,...(record.kind==='simulation'?[]:record.core_visited||[])])]}:
  walkSummary(trip,explored);
 const stops=record?.route_snapshot?.stops||[],discoveries=record?.discovery_records||{};
 const itinerary=record?`<details class="arrived-history settlement-route"><summary>${L('本次漫游路线','Walk route')} <span>${stops.length}</span></summary>
  ${stops.map((stop,i)=>`<div class="history-place settlement-stop"><span>${String(i+1).padStart(2,'0')} · ${e(zh?stop.name_zh:stop.name_en)}</span><small>${e(stop.visit_status==='visited'?t('completed'):stop.visit_status==='skipped'?t('skipped'):L('未到访','Not visited'))}</small></div>`).join('')}
 </details>`:'';
 const discoveriesMarkup=Object.keys(discoveries).length?`<details class="arrived-history settlement-route"><summary>${L('本次发现记录','Discoveries')} <span>${Object.keys(discoveries).length}</span></summary>${discoveryHistory({state:{lang},expandedHistory:new Set()},
  {mine_status:'ended',discovery_log:discoveries,nodes:{}},{L,t,name:n=>n?.name||'',btn:()=>'',categoryName:k=>k||'',readOnly:true})}</details>`:'';
 // Preserve the original three-card settlement layout and its statistics.
 return `<main id="main" class="settlement-page"><span class="eyebrow">TRACEMATE / ${e(t('completed'))}${record?.kind==='simulation'?' / '+L('模拟漫游','SIMULATION'):''}</span><h1>${e(t('summaryTitle'))}</h1><p>${e(t('summaryEnd'))}</p><div class="settlement-metrics"><section><strong>${duration(s.seconds)}</strong><span>${e(t('actualDuration'))}</span></section><section><strong>${s.rate}%</strong><span>${e(t('completionRate'))}</span><small>${s.visited} / ${s.total}</small></section><section><strong>${s.explored.length}</strong><span>${e(t('exploredTotal'))}</span></section></div><p class="summary-note">${e(t('summaryBasis'))}</p><p class="summary-note">${e(t('localTotal'))}</p>
 ${record?`<p class="summary-note">${L('实际步行距离','Measured walking distance')} · ${e(distance(record.distance_m))} &nbsp; ${L('实际步行时间','Time walking')} · ${duration(record.walking_seconds)} &nbsp; ${L('接受的沿途探索','Discoveries accepted')} · ${record.discoveries??0}</p>
 ${record.kind==='simulation'?`<p class="summary-note">${L('本记录来自独立模拟会话，不计入真实地点到访。','This is an independent simulation; its visits are not counted as real exploration.')}</p>`:''}${itinerary}${discoveriesMarkup}`:''}
 <div class="settlement-actions">${button(t('newWalk'),'plan')}<a class="button secondary" href="#me">${L('查看历史路线','View walk history')}</a><a class="button secondary" href="#home">${L('返回首页','Back to home')}</a>${hasCurrent?button(L('继续当前漫游','Resume current walk'),'account-open-current','secondary'):''}</div></main>`;
}
