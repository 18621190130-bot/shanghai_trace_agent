import test from 'node:test';
import assert from 'node:assert/strict';
import {discoveryResearchReport} from '../discovery-research.js';

test('developer report supports empty and older persisted walks',()=>{
 const report=discoveryResearchReport({});
 assert.equal(report.ranking,null);
 assert.equal(report.latest_comparison,null);
 assert.deepEqual(report.shown_history,[]);
 assert.deepEqual(report.assistant_search.turns,[]);
});

test('developer report includes bounded universal searches, path comparisons and turn costs',()=>{
 const search={stage:'assistant_local_search',keywords:'花店',radius:800,compared:[{name:'示例花店',walk_minutes:3,typecode:'060000'}]};
 const turn={stage:'assistant_turn',map_calls:4,tool_calls:2,model_calls:3,estimated_cost_cny:null};
 const report=discoveryResearchReport({trace:[search,{stage:'assistant',tool:'add_to_route',status:'needs_confirmation'},turn],
  usage:[{stage:'walk_assistant',prompt_tokens:5}]});
 assert.deepEqual(report.assistant_search.searches,[search]);assert.deepEqual(report.assistant_search.turns,[turn]);
 assert.equal(report.assistant_search.tools[0].status,'needs_confirmation');
 assert.equal(report.assistant_search.model_usage[0].prompt_tokens,5);
});

test('developer report preserves diagnostic parts, ETA, filters and comparison costs',()=>{
 const item={poi_id:'p',row:{name:'测试书店',rating:null,raw:'private provider payload'},
  category:'bookshop',score:.8,metrics:{relevance:1,novelty:.7,quality:.65,context:.8,detour:.2},
  novelty_components:{user_novelty:.6,place_uniqueness:.8,discovery_value:.7},
  brand:{category:'independent'},time_context:{open_at_arrival:'open',meal_period:'afternoon_tea'},
  quality_basis:'attribute_proxy_rating_unknown',detour:{extra_minutes:5,timing:{turn_m:300}}};
 const ranking={mode:'hybrid',algorithm:'serendipity_v2',items:[item],map_calls:4,model_calls:1,seconds:1,
  rejections:[{poi_id:'bad',reason:'rating_below_minimum'}]};
 const report=discoveryResearchReport({last_ranking:ranking,last_snapshot:{recall_count:9,candidate_diagnostics:[]},
  lookahead:{last_schedule:{selected:'node'}},comparisons:[{common_recall_map_calls:3,snapshot:{recall_count:9},results:[ranking],feedback:[]}]});
 assert.equal(report.ranking.items[0].brand.category,'independent');
 assert.equal(report.ranking.items[0].novelty_components.place_uniqueness,.8);
 assert.equal(report.ranking.items[0].time_context.open_at_arrival,'open');
 assert.equal(report.ranking.rejections[0].reason,'rating_below_minimum');
 assert.equal(report.latest_comparison.common_recall_map_calls,3);
 assert.equal(report.scheduling.selected,'node');
 assert.ok(!JSON.stringify(report).includes('private provider payload'));
});
