import {escapeHTML as e} from './lib.js';

export function amapDirections(origin,destination,label,mode){
 if(!destination||!Number.isFinite(destination.lng)||!Number.isFinite(destination.lat))return '';
 const url=new URL('https://uri.amap.com/navigation');
 url.search=new URLSearchParams({to:[destination.lng,destination.lat,label?.replaceAll(',',' ')].filter(x=>x!=null).join(','),src:'TraceMate',callnative:'1',mode:({walking:'walk',taxi:'car',transit:'bus',bicycle:'ride'})[mode]||'walk'});
 if(origin)url.searchParams.set('from',origin.lng+','+origin.lat);
 return url.href;
}
export function smartStart({location,search,expanded,form,link,status,arrival,lang,ready=false}){
 return `<section class="smart-start ${ready?'start-ready':''}"><div class="section-heading"><h2>Smart Start</h2></div>
 <div class="smart-origin-actions">${location}${search}</div>${expanded?form:''}${status||''}
 ${link?`<a class="button secondary" href="${e(link)}" target="_blank" rel="noopener noreferrer">${lang==='zh'?'用高德导航到首站':'Directions to first stop in Amap'}</a>`:''}
 <div class="smart-arrival-actions">${arrival}</div></section>`;
}
export function walkHeading({eyebrow,title,description,metrics,weather='',extra=''}){
 return `<div class="route-heading"><div class="route-eyebrow"><span class="eyebrow">${e(eyebrow)}</span>${weather}</div><h1>${e(title)}</h1>${description?`<p>${e(description)}</p>`:''}<div class="route-metrics">${metrics.map(([value,label])=>`<span><strong>${e(value)}</strong>${e(label)}</span>`).join('')}</div>${extra}</div>`;
}
