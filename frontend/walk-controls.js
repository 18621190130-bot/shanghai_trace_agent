import {escapeHTML as e,walkSummary} from './lib.js';
import {button} from './components.js';

export function settlementPage({trip,t,explored}) {
 const s=walkSummary(trip,explored),h=Math.floor(s.seconds/3600),m=Math.floor(s.seconds%3600/60),seconds=s.seconds%60;
 return `<main id="main" class="settlement-page"><span class="eyebrow">TRACEMATE / ${e(t('completed'))}</span><h1>${e(t('summaryTitle'))}</h1><p>${e(t('summaryEnd'))}</p><div class="settlement-metrics"><section><strong>${h?h+'h ':''}${m}m ${seconds}s</strong><span>${e(t('actualDuration'))}</span></section><section><strong>${s.rate}%</strong><span>${e(t('completionRate'))}</span><small>${s.visited} / ${s.total}</small></section><section><strong>${s.explored.length}</strong><span>${e(t('exploredTotal'))}</span></section></div><p class="summary-note">${e(t('summaryBasis'))}</p><p class="summary-note">${e(t('localTotal'))}</p>${button(t('newWalk'),'plan')}</main>`;
}
