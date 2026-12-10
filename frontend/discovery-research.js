// Focused, read-only diagnostics for the existing developer panel.
export function discoveryResearchReport(task){
 const ranking=task.last_ranking, snapshot=task.last_snapshot;
 const item=x=>({name:x.row?.name,poi_id:x.poi_id,category:x.category,rating:x.row?.rating,
   score:x.score,selection_score:x.selection_score,metrics:x.metrics,novelty_components:x.novelty_components,
   brand:x.brand,brand_penalty:x.brand_penalty,quality_basis:x.quality_basis,rating_missing:x.rating_missing,
   feature_evidence:x.feature_evidence,time_context:x.time_context,detour_cost_basis:x.detour_cost_basis,uncertainty:x.uncertainty,
   extra_minutes:x.detour?.extra_minutes,detour_band:x.detour_band,timing:x.detour?.timing,diversity:x.diversity});
 const result=r=>({algorithm:r.algorithm,mode:r.mode,evaluation:r.evaluation,map_calls:r.map_calls,
   model_calls:r.model_calls,seconds:r.seconds,brand_searches:r.brand_searches,walking_candidates_checked:r.walking_candidates_checked,
   degraded:r.degraded,items:(r.items||[]).map(item),candidate_evaluations:r.candidate_evaluations,rejections:r.rejections});
 return {
  current_business_clock:snapshot?.business_clock,preferences:snapshot?.preferences,
  recall:snapshot?{search:snapshot.search,count:snapshot.recall_count,map_calls:snapshot.collect_map_calls,
   seconds:snapshot.collect_seconds,weights:snapshot.weights,candidates:snapshot.candidate_diagnostics}:null,
  ranking:ranking?result(ranking):null,
  scheduling:task.lookahead?.last_schedule||null,
  shown_history:Object.values(task.discovery_log||{}),
  latest_comparison:task.comparisons?.length?{
   ...Object.fromEntries(Object.entries(task.comparisons.at(-1)).filter(([k])=>!['snapshot','results','feedback'].includes(k))),
   candidate_count:task.comparisons.at(-1).snapshot?.recall_count,
   results:task.comparisons.at(-1).results.map(result)
  }:null
 };
}
