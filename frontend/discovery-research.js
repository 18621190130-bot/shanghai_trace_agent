// Focused, read-only diagnostics for the existing developer panel.
export function discoveryResearchReport(task){
 const ranking=task.last_ranking, snapshot=task.last_snapshot;
 const item=x=>({name:x.row?.name,poi_id:x.poi_id,category:x.category,rating:x.row?.rating,
   score:x.score,selection_score:x.selection_score,metrics:x.metrics,novelty_components:x.novelty_components,
   brand:x.brand,brand_penalty:x.brand_penalty,quality_basis:x.quality_basis,rating_missing:x.rating_missing,
   feature_evidence:x.feature_evidence,time_context:x.time_context,detour_cost_basis:x.detour_cost_basis,uncertainty:x.uncertainty,
   extra_minutes:x.detour?.extra_minutes,detour_band:x.detour_band,timing:x.detour?.timing,alternatives:x.detour?.alternatives?.map(a=>({timing:a.timing,extra_minutes:a.extra_minutes,access_geometry:a.access_geometry})),access_geometry:x.detour?.access_geometry,diversity:x.diversity,off_route:x.off_route});
 const result=r=>({algorithm:r.algorithm,mode:r.mode,evaluation:r.evaluation,map_calls:r.map_calls,
   recall_count:r.recall_count,simulated_recall_queries:r.simulated_recall_queries,actual_ranking_map_calls:r.actual_ranking_map_calls,
   ranked_opportunities:r.ranked_opportunities?.map(item),ranked_evaluation:r.ranked_evaluation,scheduling:r.scheduling,
   semantic_cache_hits:r.semantic_cache_hits,semantic_new_candidates:r.semantic_new_candidates,
   model_calls:r.model_calls,model_usage:r.model_usage,monetary_cost:r.monetary_cost,
   seconds:r.seconds,brand_searches:r.brand_searches,walking_candidates_checked:r.walking_candidates_checked,
   degraded:r.degraded,items:(r.items||[]).map(item),candidate_evaluations:r.candidate_evaluations,rejections:r.rejections});
 return {
  current_business_clock:snapshot?.business_clock,preferences:snapshot?.preferences,
  recall:snapshot?{search:snapshot.search,count:snapshot.recall_count,map_calls:snapshot.collect_map_calls,
   seconds:snapshot.collect_seconds,weights:snapshot.weights,candidates:snapshot.candidate_diagnostics}:null,
  ranking:ranking?result(ranking):null,
  rolling_search:task.lookahead?.rolling_version===3?{
   direction:task.lookahead.direction,generation:task.lookahead.generation,coverage:task.lookahead.coverage,
   search_plan:task.lookahead.search,raw_candidates:Object.keys(task.lookahead.catalog||{}).length,
   pool:Object.values(task.lookahead.candidates||{}).map(item),missed_windows:task.lookahead.missed_windows||[],
   assessments:task.lookahead.assessments,recall_filtered:task.lookahead.recall_filtered,
   api_budget:task.discovery_api_budget,prefetch:task.discovery_prefetch,job_history:task.discovery_jobs,
   paused:task.discovery_paused_ui
  }:null,
  scheduling:task.lookahead?.last_schedule||null,
  active_bundle:task.discovery_bundle||null,bundle_events:Object.values(task.discovery_events||{}),
  bundle_exposure:task.bundle_exposure_ms||{},member_exposure:task.card_exposure_ms||{},
  retained_discoveries:(task.discovery_hints||[]).map(item),
  shown_history:Object.values(task.discovery_log||{}),
  assistant_search:{
   searches:(task.trace||[]).filter(x=>x.stage==='assistant_local_search').slice(-30),
   tools:(task.trace||[]).filter(x=>x.stage==='assistant').slice(-60),
   turns:(task.trace||[]).filter(x=>x.stage==='assistant_turn').slice(-30),
   model_usage:(task.usage||[]).filter(x=>x.stage==='walk_assistant').slice(-60)
  },
  latest_comparison:task.comparisons?.length?{
   ...Object.fromEntries(Object.entries(task.comparisons.at(-1)).filter(([k])=>!['snapshot','results','feedback'].includes(k))),
   candidate_count:task.comparisons.at(-1).snapshot?.recall_count,
   results:task.comparisons.at(-1).results.map(result)
  }:null
 };
}
