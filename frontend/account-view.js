import {escapeHTML as e,poiName} from './lib.js';
import {icon,imageSlot} from './components.js';
import {resolvePoiImage,safePoiImageUrl} from './poi-images.js';



export function favoriteButton(state,kind,target,{compact=false}={}){
 const saved=state.account?.favorites?.some(f=>f.kind===kind&&f.target===target),zh=state.lang==='zh';
 const label=zh?(saved?'取消收藏':'收藏'):(saved?'Remove favorite':'Favorite');
 return `<button class="button secondary favorite-button ${compact?'favorite-icon':''}" data-action="account-favorite" data-value="${e(kind+':'+target)}" aria-label="${label}" aria-pressed="${!!saved}" ${state.accountBusy?'disabled':''}>${icon('heart')}${compact?'':`<span>${zh?(saved?'已收藏':'收藏'):(saved?'Saved':'Favorite')}</span>`}</button>`;
}

export function accountView(state){
 const editorialTitle=id=>zh&&state.content?.home_walks?.[id]?.title?.zh;
 const a=state.account||{},zh=state.lang==='zh',txt=(en,cn)=>zh?cn:en,auth=state.auth||{};
 function currentTaskCard(){
  const version=mine.versions?.find(v=>v.id===mine.active_version);
  const nodes=(version?.stops||[]).map(stop=>mine.nodes[stop.node_id]).filter(Boolean);
  const label=n=>zh?n.name:n.attributes?.official_name_en?.value||n.name;
  const title=editorialTitle(mine.published_walk?.id||mine.curated_walk_id)||mine.published_walk?.title?.[state.lang]||[...new Set([nodes[0],nodes.at(-1)])].filter(Boolean).map(label).join(' → ');
  const cover=nodes.map(n=>safePoiImageUrl(n.attributes?.photo?.value,'AMAP')||
   (n.core_poi_id&&resolvePoiImage(n.core_poi_id,{manifest:state.imageManifest,curated:state.content?.pois,lang:state.lang}).src)).find(Boolean);
  const done=version?.stops.filter(stop=>mine.progress?.includes(stop.node_id)).length||0;
  const ready=mine.mine_status==='ready',metres=version?.validation?.distance_m;
  return `<article class="account-current-card account-task">
   ${cover?`<div class="account-current-cover image-slot"><img src="${e(cover)}" alt="" referrerpolicy="no-referrer"></div>`:''}
   <div class="account-current-copy"><span class="account-status">${ready?txt('Ready to walk','待出发'):txt('In progress','进行中')}</span>
   <h3>${e(title)}</h3><p>${done} / ${nodes.length} ${txt('stops','站')}${Number.isFinite(metres)?' · '+(metres/1000).toFixed(1)+txt(' km','公里'):''}</p>
   <progress max="${nodes.length||1}" value="${done}"></progress>
   <a href="#route" class="button primary" data-action="account-open-current">${ready?txt('Open walk','查看漫游'):txt('Continue walk','继续漫游')}${icon('arrow')}</a></div></article>`;
 }
 const user=a.user,profile=user||a.guest_profile||{},draft={...profile,...state.profileDraft};
 const name=id=>poiName(state.data.pois.find(p=>p.id===id),state.lang)||id;
 const walks=state.curated||[],history=a.history||[],favorites=a.favorites||[];
 const savedRoutes=favorites.filter(f=>f.kind!=='poi'),savedPlaces=favorites.filter(f=>f.kind==='poi');
 const stats=a.stats||{walks:history.length,saved_routes:savedRoutes.length,saved_places:savedPlaces.length};
 const trip=state.trip,current=trip&&['PLANNED','ACTIVE'].includes(trip.status)?{
  id:trip.trip_id,status:trip.status,created_at:trip.created_at,visited:trip.visited_poi_ids.length,
  stops:trip.active_route.ordered_pois.map(s=>s.poi_id),curated_id:trip.curated_walk_id
 }:null;
 const imported=state.mineHistory||[];
 const mine=state.mineCurrent,showMine=mine&&['ready','walking'].includes(mine.mine_status)&&!current;
 const previous=history.filter(row=>row.id!==current?.id),activeTab=state.accountTab||'routes';
 const title=row=>{
  const names=row.route_names?.map(x=>x[state.lang])||row.stops.map(name);
  return editorialTitle(row.curated_id)||walks.find(w=>w.id===row.curated_id)?.title[state.lang]||[...new Set([names[0],names.at(-1)])].filter(Boolean).join(' → ');
 };
 const status=value=>({PLANNED:txt('Ready to walk','待出发'),ACTIVE:txt('In progress','进行中'),COMPLETED:txt('Completed','已完成'),ABANDONED:txt('Ended','已结束'),CANCELLED:txt('Cancelled','已取消')})[value]||value;
 const picture=(id,cls='account-thumb',cover=null)=>{
  const poi=state.data.pois.find(p=>p.id===id);
  return imageSlot(cover?.src?{src:cover.src,alt:cover.alt?.[state.lang],theme:'stone'}:resolvePoiImage(id,{manifest:state.imageManifest,poi,lang:state.lang}),'',cls);
 };
 const date=value=>new Date(value).toLocaleDateString(zh?'zh-CN':'en-GB',{month:'short',day:'numeric',year:'numeric'});
 const rowCard=row=>`<article class="account-walk account-list-row">
  <button class="account-row-open" data-action="account-restore" data-value="${e(row.id)}">
   ${picture(row.stops[0], 'account-thumb',walks.find(w=>w.id===row.curated_id)?.cover)}
   <span class="account-row-copy"><strong>${e(title(row))}</strong><small>${e(status(row.status))} · ${row.stops.length} ${txt('stops','站')}<br>${e(date(row.created_at))}</small></span>
   ${icon('chevron')}
  </button>${favoriteButton(state,'trip',row.id,{compact:true})}
 </article>`;
 const recordCard=row=>`<article class="account-walk account-list-row"><button class="account-row-open" data-action="account-record" data-value="${e(row.id)}">
  <span class="account-row-copy"><strong>${e(editorialTitle(row.published_walk?.id||row.curated_walk_id)||row.published_walk?.title?.[state.lang]||(row.route_names?.map(x=>x[state.lang])||row.stops).join(' → '))}</strong>
  <small>${row.kind==='simulation'?txt('Simulation','模拟漫游')+' · ':''}${e(status(row.status))} · ${row.visited_count??row.visited_stops?.length??0}/${row.total_stops??row.stops.length} ${txt('visited','已到访')}
  ${row.elapsed_minutes!=null?' · '+e(row.elapsed_minutes)+' min':''}<br>${Number.isFinite(row.ended_at)?e(date(row.ended_at*1000)):txt('Date unavailable','结束日期未知')}</small></span>${icon('chevron')}</button></article>`;
 const empty=(heading,copy,href,label)=>`<div class="account-empty"><strong>${heading}</strong><p>${copy}</p>${href?`<a class="text-link" href="${href}">${label}${icon('arrow')}</a>`:''}</div>`;
 const heading=(symbol,label,aside='')=>`<div class="account-section-title"><h2>${icon(symbol)}${label}</h2>${aside?`<span>${aside}</span>`:''}</div>`;
 const nickname=user?profile.nickname:profile.nickname&&profile.nickname!=='City Walker'?profile.nickname:txt('Guest explorer','游客');
 const avatar=value=>typeof value==='string'&&value.startsWith('data:image/jpeg;base64,')?`<img src="${e(value)}" alt="${txt('Profile photo','个人头像')}">`:icon('user');

 const savedMarkup=activeTab==='places'?savedPlaces.map(f=>{
  const poi=state.data.pois.find(p=>p.id===f.target);
  return `<article class="account-place account-list-row"><button class="account-row-open" data-action="gallery-poi" data-value="${e(f.target)}">${picture(f.target)}<span class="account-row-copy"><strong>${e(name(f.target))}</strong><small>${e(poi?.[zh?'zone_zh':'zone_en']||'Shanghai')}</small></span>${icon('chevron')}</button>${favoriteButton(state,'poi',f.target,{compact:true})}</article>`;
 }).join('')||empty(txt('Keep a place in mind','记下心仪的地点'),txt('Tap the heart on a place to find it here.','在地点卡片点击收藏，下次在这里找到它。'),'#explore',txt('Explore places','探索地点')):
 savedRoutes.map(f=>{
  if(f.kind==='shanghai_now'){
   const walk=(a.favorite_now||[]).find(w=>w.id===f.target);
   const label={upcoming:txt('Upcoming','即将开始'),paused:txt('Paused','暂停推荐'),expired:txt('Expired','已过期'),
    cancelled:txt('Cancelled','已取消'),archived:txt('Archived','已归档')}[walk?.availability?.status];
   return `<article class="account-list-row"><button class="account-row-open" data-action="account-now" data-value="${e(f.target)}"><span class="account-row-copy"><strong>${e(editorialTitle(f.target)||walk?.title?.[state.lang]||f.target)}</strong><small>${txt('Shanghai Now','此刻上海')}${label?' · '+e(label):''}</small></span>${icon('chevron')}</button>${favoriteButton(state,'shanghai_now',f.target,{compact:true})}</article>`;
  }
  if(f.kind==='mine'){
   const guide=(state.favoriteGuides||[]).find(row=>row.id===f.target);
   if(!guide)return '';
   return `<article class="account-list-row"><button class="account-row-open" data-action="open-saved-guide" data-value="${e(f.target)}"><span class="account-row-copy"><strong>${e(guide.stops.filter((_,index)=>index===0||index===guide.stops.length-1).join(' → '))}</strong><small>${txt('Imported guide','导入的攻略')}</small></span>${icon('chevron')}</button>${favoriteButton(state,'mine',f.target,{compact:true})}</article>`;
  }
  if(f.kind==='trip'){
   const row=[...history,...(a.favorite_trips||[])].find(r=>r.id===f.target);
   return row?rowCard(row):`<article class="account-list-row"><button class="account-row-open" data-action="account-restore" data-value="${e(f.target)}"><span>${txt('Your saved route','你收藏的路线')}</span>${icon('chevron')}</button>${favoriteButton(state,'trip',f.target,{compact:true})}</article>`;
  }
  const walk=walks.find(w=>w.id===f.target);
  return `<article class="account-list-row"><button class="account-row-open" data-action="account-curated" data-value="${e(f.target)}">${picture(walk?.stops[0]?.poi_id,'account-thumb',walk?.cover)}<span class="account-row-copy"><strong>${e(editorialTitle(f.target)||walk?.title[state.lang]||f.target)}</strong><small>${txt('Curated walk','精选漫游')} · ${walk?.stops.length||0} ${txt('stops','站')}</small></span>${icon('chevron')}</button>${favoriteButton(state,'curated',f.target,{compact:true})}</article>`;
 }).join('')||empty(txt('A route worth returning to','收藏值得再走的路线'),txt('Save your own routes or a walk from our collection.','自己生成的路线和平台精选路线，都可以收藏在这里。'),'#curated',txt('Discover curated walks','发现精选漫游'));

 return `<main id="main" class="account-page">
 <h1 class="sr-only">${txt('My','我的')}</h1>
 <section class="account-identity" aria-label="${txt('Personal profile','个人资料')}">
  <div class="account-profile"><span class="account-avatar" aria-hidden="true">${avatar(profile.avatar)}</span><div class="account-profile-copy"><h2>${e(nickname)}${zh&&!user&&nickname==='游客'?'':`<span class="account-badge">${txt(user?'Member':'Guest',user?'已登录':'游客')}</span>`}</h2><p>${e(profile.signature||txt('Your personal city walk space','我的漫游'))}</p></div></div>
  <details class="account-editor"><summary>${txt('Edit profile','修改个人资料')}${icon('chevron')}</summary><div class="account-editor-body">
   <form id="profile-form" class="account-form"><label>${txt('Nickname','昵称')}<input id="account-nickname" name="nickname" maxlength="40" required value="${e(draft.nickname||'')}"></label><label class="account-signature-field">${txt('Signature','个性签名')}<input id="account-signature" name="signature" maxlength="120" value="${e(draft.signature||'')}" placeholder="${txt('A few words about you','用一句话介绍自己')}"></label><div class="account-avatar-field"><span>${txt('Avatar','头像')}</span><div class="account-avatar-picker"><span class="account-avatar account-avatar-preview">${avatar(draft.avatar)}</span><label class="button secondary" for="account-avatar-upload">${txt('Upload photo','上传头像')}</label><input class="sr-only" id="account-avatar-upload" type="file" accept="image/jpeg,image/png,image/webp"><button type="button" class="text-link" data-action="account-avatar-reset">${txt('Use default','使用默认头像')}</button></div><small>${txt('JPG, PNG or WebP · Up to 10 MB · Cropped to a square','JPG、PNG 或 WebP · 最大 10 MB · 自动居中裁剪为正方形')}</small></div><button type="submit" class="button primary" ${(state.accountBusy||state.avatarBusy)?'disabled':''}>${txt('Save changes','保存修改')}</button></form>
   ${user?`<div class="account-signout"><span>${e(user.email)}</span><button class="text-link" data-action="account-logout">${txt('Sign out','退出登录')}</button></div>`:''}
  </div></details>
  ${!user?`<details class="account-signin"><summary>${txt('Sign in to sync across devices','登录后可跨设备同步')}<span>${txt('Optional','可选')}</span>${icon('chevron')}</summary><div class="account-editor-body"><p>${txt('Your first verified email creates an account. Guest walks and favorites move with you.','第一次验证邮箱后会自动注册，并把游客行程和收藏合并到账号里。')}</p><form id="email-form" class="account-form"><label>${txt('Email','邮箱')}<input id="account-email" name="email" type="email" autocomplete="email" required maxlength="254" value="${e(auth.email||'')}"></label><button class="button secondary" ${state.accountBusy?'disabled':''}>${txt('Send code','发送验证码')}</button></form><form id="code-form" class="account-form"><label>${txt('6-digit code · Valid for 10 minutes','6 位验证码 · 10 分钟内有效')}<input id="account-code" name="code" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required value="${e(auth.code||'')}"></label><button class="button primary" ${state.accountBusy?'disabled':''}>${txt('Verify & sign in','验证并登录')}</button></form>${!a.mail_available?`<p class="muted">${txt('Email sign-in is being configured. All guest walking features remain available.','邮箱登录暂不可用，你可以先以游客身份漫游。')}</p>`:''}</div></details>`:''}
  ${state.accountMessage?`<p role="status" class="account-message">${e(Array.isArray(state.accountMessage)?state.accountMessage[zh?1:0]:state.accountMessage)}</p>`:''}
  <dl class="account-stats">${[[stats.walks+imported.filter(w=>w.kind!=='simulation').length+(showMine?1:0),txt('My walks','漫游次数')],[stats.saved_routes,txt('Saved routes','收藏路线')],[stats.saved_places,txt('Saved places','收藏地点')]].map(([count,label])=>`<div><dt>${label}</dt><dd>${String(count).padStart(2,'0')}</dd></div>`).join('')}</dl>
 </section>
 <section class="account-current account-section" aria-labelledby="account-current-title">
  ${heading('route',`<span id="account-current-title">${txt('Current walk','当前路线')}</span>`,txt('Saved automatically','自动保存'))}
  ${showMine?currentTaskCard():current?`<article class="account-current-card account-walk">${picture(current.stops[0],'account-current-cover',walks.find(w=>w.id===current.curated_id)?.cover)}<div class="account-current-copy"><span class="account-status">${e(status(current.status))}</span><h3>${e(title(current))}</h3><p>${current.stops.length} ${txt('stops','站')} <span>·</span> ${current.visited} ${txt('visited','已游览')}</p><div class="account-progress" aria-label="${current.visited}/${current.stops.length} ${txt('visited','已游览')}"><span style="width:${current.visited/current.stops.length*100}%"></span></div><div class="account-current-actions"><button class="button primary" data-action="account-restore" data-value="${e(current.id)}">${current.status==='ACTIVE'?txt('Continue walk','继续漫游'):txt('Open walk','查看路线')}${icon('arrow')}</button>${favoriteButton(state,'trip',current.id,{compact:true})}</div></div></article>`:empty(txt('Your next walk starts here','下一段漫游，从这里开始'),txt('Plan a route or choose a curated walk. We’ll save it for you.','选一条精选路线，或自己规划。行程会自动保存在这里。'),'#plan',txt('Plan a walk','规划漫游'))}
 </section>
 <div class="account-collections">
  <section class="account-section account-history">${heading('history',txt('Walk history','漫游记录'),String(previous.length+imported.length))}<div class="account-history-list">${imported.map(recordCard).join('')+previous.map(rowCard).join('')||empty(txt('More streets, more stories','走过的路'),txt('Previous routes stay here when you start your next walk.','开始新的漫游后，上一条路线会保存在这里。'))}</div></section>
  <section class="account-section account-saved">${heading('heart',txt('Saved routes & places','收藏路线 / 地点'))}<div class="account-tabs" role="tablist" aria-label="${txt('Favorites','收藏分类')}">${[['routes',txt('Routes','路线'),savedRoutes.length],['places',txt('Places','地点'),savedPlaces.length]].map(([id,label,count])=>`<button role="tab" id="account-tab-${id}" aria-selected="${activeTab===id}" aria-controls="account-saved-content" data-action="account-tab" data-value="${id}">${label}<span>${count}</span></button>`).join('')}</div><div id="account-saved-content" role="tabpanel" aria-labelledby="account-tab-${activeTab}">${savedMarkup}</div></section>
 </div>
 <p class="account-footnote">${user?txt('Every generated route is saved automatically. Your walks follow your account.','每条生成的路线都会自动保存，登录同一账号即可在其他设备查看。'):txt('Guest walks reopen in this browser on the same site. Sign in for other devices; clearing cookies or changing the temporary domain creates a new guest session.','游客路线可在同一浏览器、同一网址恢复。跨设备请登录；清除 Cookie 或更换临时域名会建立新的游客会话。')}</p>
 </main>`;
}

export function emptyWalk(lang){
 const zh=lang==='zh';
 return `<main id="main" class="empty-walk"><span class="empty-walk-symbol">${icon('route')}</span><span class="eyebrow">${zh?'上海，等你出发':'SHANGHAI, AT YOUR PACE'}</span><h1>${zh?'下一段漫游，从这里开始':'Your next walk starts here'}</h1><p>${zh?'规划自己的路线，或从精选路线中找到灵感。生成后，这里会为你保留地图、下一站和漫游进度。':'Plan your own route or find inspiration in our curated walks. Your map, next stop and progress will be waiting here.'}</p><a class="button primary" href="#plan">${zh?'规划漫游':'Plan a walk'}${icon('arrow')}</a><a class="text-link" href="#curated">${zh?'查看精选漫游':'Explore curated walks'}${icon('chevron')}</a></main>`;
}
