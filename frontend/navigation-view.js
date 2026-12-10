import {escapeHTML as e} from './lib.js';
import {icon} from './components.js';

export function siteNavigation({state,t}){
 const zh=state.lang==='zh';
 const item=(page,desktop,mobile,symbol,extra='')=>`<a href="#${page}" class="nav-${page} ${extra}" ${page==='plan'?'data-action="plan"':''} ${state.screen===page||page==='plan'&&state.screen==='preview'?'aria-current="page"':''}>${icon(symbol)}<span class="nav-label-desktop">${e(desktop)}</span><span class="nav-label-mobile">${e(mobile)}</span></a>`;
 return `<nav aria-label="${e(t('menu'))}">
  ${item('explore',t('explore'),zh?'探索':'Explore','compass',state.screen==='curated'?'mobile-active':'')}
  ${item('curated',zh?'精选漫游':'Curated walks','','route')}
  ${item('plan',t('plan'),zh?'规划':'Plan','sparkles')}
  ${item('route',t('yourWalk'),zh?'漫游':'Walk','route',state.trip||state.minePresent?'':'nav-empty-walk')}
  ${item('me',zh?'我的':'My',zh?'我的':'My','user')}
 </nav>`;
}

export function exploreSwitcher(lang,active){
 const zh=lang==='zh';
 return `<nav class="explore-switch" aria-label="${zh?'探索分类':'Explore Shanghai'}"><a href="#explore" ${active==='places'?'aria-current="page"':''}>${zh?'探索地点':'Places'}</a><a href="#curated" ${active==='curated'?'aria-current="page"':''}>${zh?'精选路线':'Curated walks'}</a></nav>`;
}
