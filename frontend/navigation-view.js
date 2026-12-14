import {escapeHTML as e} from './lib.js';
import {icon} from './components.js';

export function siteNavigation({state,t}){
 const zh=state.lang==='zh';
 const item=(page,desktop,mobile,symbol,extra='')=>`<a href="#${page}" class="nav-${page} ${extra}" ${page==='plan'?'data-action="plan"':''} ${state.screen===page||page==='plan'&&state.screen==='preview'?'aria-current="page"':''}>${icon(symbol)}<span class="nav-label-desktop">${e(desktop)}</span><span class="nav-label-mobile">${e(mobile)}</span></a>`;
 return `<nav aria-label="${e(t('menu'))}">
  ${item('explore',zh?'探索':t('explore'),zh?'探索':'Explore','compass')}
  ${item('plan',zh?'规划':t('plan'),zh?'规划':'Plan','sparkles')}
  ${item('route',zh?'路线':t('yourWalk'),zh?'路线':'Walk','route',zh||state.trip||state.minePresent?'':'nav-empty-walk')}
  ${item('me',zh?'我的':'My',zh?'我的':'My','user')}
 </nav>`;
}
