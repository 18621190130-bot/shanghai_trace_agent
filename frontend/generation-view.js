import {escapeHTML as e} from './lib.js';

// Shared by every planner and by the asynchronous Route Preview handoff.
// Use the existing route animation rather than a second import-only spinner.
export function generationView(t,mode){
 const guide=mode==='make_it_mine';
 return `<main id="main" class="generation-page" aria-busy="true"><div class="route-loader" aria-hidden="true"><svg viewBox="0 0 320 140"><path d="M25 110C65 110 40 35 100 35S180 120 220 85 240 30 290 30"/><circle cx="25" cy="110" r="7"/><circle cx="100" cy="35" r="7"/><circle cx="220" cy="85" r="7"/><circle cx="290" cy="30" r="7"/></svg></div><span class="eyebrow">${e(t('generationStage'))}</span><h1>${e(t('generationTitle')).replaceAll('\n','<br>')}</h1><p>${e(t(guide?'generationGuideCopy':'generationCopy'))}</p><span class="loading-line"></span><p class="small muted" role="status">${e(t(guide?'generationGuideWait':'generationWait'))}</p></main>`;
}
