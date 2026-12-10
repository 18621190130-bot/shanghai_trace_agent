"""Serendipity scoring, provider evidence, ETA, recall and actual push regressions."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import math

import pytest

from research.lab_ai import AI
from research.lab_domain import Validator, active_stops, add_mention, evidence, task, update_node
from research.lab_maps import distance
from research.mine_walk import WalkDiscovery, route_point, geometry, update_progress
from research.serendipity import (
    DiscoveryPolicy, brand_profile, closed_through_window, early_value_filter, evaluation,
    feature_evidence, history_entry, map_brand_observation, opening_at, rerank,
    score, time_context, value_filter, explicit_detour_limit, long_detour_opt_in, requested_needs,
)
from research.mine_assistant import nearby
from src.services.opening_hours import SHANGHAI


POLICY=DiscoveryPolicy()
PREFS={'include':['cafe','bookshop','restaurant','dessert','craft'],'exclude':[],'adjacent':False}
DAY=datetime(2026,12,10,15,0,tzinfo=SHANGHAI)
NIGHT=DAY.replace(hour=22)
LAT,LNG=31.20,121.40


def loc(x,y=0):
    return {'lng':LNG+x/(111195*math.cos(math.radians(LAT))), 'lat':LAT+y/111195,
            'coordinate_system':'GCJ02'}


def poi(pid='poi', name='测试店', category='cafe', *, rating=4.7, tags='', x=330, y=0, hours=None):
    return {'poi_id':pid,'name':name,'category':category,'rating':rating,'tags':tags,
            'typecode':{'cafe':'050500','bookshop':'061205','restaurant':'050100','dessert':'050600','craft':'061202'}[category],
            'type':'测试分类','address':'上海测试街巷','location':loc(x,y),'opentime_today':hours,
            'opening_hours':hours,'open_status':'unknown','retrieved_at':DAY.isoformat(),
            'route_context':{'gap_m':abs(y)}}


def assessment(row, extra, *, prefs=PREFS, clock=DAY, semantic=None):
    context=time_context(row,prefs,clock.timestamp(),5,semantic,basis='verified_walk_eta')
    return score(row,prefs,semantic,[],extra,context=context)


def rejection(row, extra, prefs=PREFS, clock=DAY):
    return value_filter(row,assessment(row,extra,prefs=prefs,clock=clock),prefs,extra)


def test_value_formula_is_normalized_and_timing_independent():
    row=poi(tags='独立书店;二手书',category='bookshop',rating=None,y=400)
    parts=assessment(row,11)
    n=parts['novelty_components']
    m=parts['metrics']
    assert m['novelty']==pytest.approx(.30*n['user_novelty']+.45*n['place_uniqueness']+.25*n['discovery_value'])
    assert parts['score']==pytest.approx(.30*m['relevance']+.25*m['novelty']+.30*m['quality']+.15*m['context']-.10*m['detour'],abs=1e-5)
    assert set(m)=={'relevance','novelty','quality','context','detour'}
    assert all(0<=v<=1 for v in [*n.values(),*m.values()])
    assert parts['rating_missing'] and m['quality']>0
    assert parts['quality_basis']=='attribute_proxy_rating_unknown'
    assert rejection(row,11) is None
    generic=assessment(poi(name='从未见过的陌生名字',rating=None),2)
    assert generic['novelty_components']['place_uniqueness']<.4
    assert generic['metrics']['quality']<m['quality']


@pytest.mark.parametrize('name',['瑞幸咖啡（安福路店）','Luckin Coffee(上海店)','蜜雪冰城(甲店)','肯德基','麦当劳','星巴克'])
def test_major_chains_do_not_become_surprises_from_high_rating(name):
    row=poi(name=name,rating=4.9,tags='咖啡')
    assert brand_profile(row)['category']=='mass_chain'
    assert early_value_filter(row,PREFS)=='mass_chain_without_exception_evidence'
    assert rejection(row,5)=='mass_chain_without_exception_evidence'


def test_local_independent_unknown_and_chain_exception_evidence():
    assert brand_profile(poi(name='沈大成(测试店)',category='dessert'))['category']=='local_featured'
    assert brand_profile(poi(name='未知书店',category='bookshop'))['category']=='unknown'
    assert brand_profile(poi(name='某书店',category='bookshop',tags='独立书店;旧书'))['category']=='independent'
    chain=poi(name='星巴克(特殊店)',tags='历史建筑;咖啡烘焙工坊',rating=4.9,y=280)
    assert early_value_filter(chain,PREFS) is None
    parts=assessment(chain,7)
    assert parts['chain_exception_evidence'] and parts['brand_penalty']>0
    assert rejection(chain,7) is None
    ordinary=poi(name='瑞幸咖啡(测试店)',rating=4.9)
    assert rejection(ordinary,1,{**PREFS,'text':'我现在想喝瑞幸咖啡'}) is None
    assert rejection(ordinary,1,{**PREFS,'text':'我不想喝瑞幸咖啡'})=='mass_chain_without_exception_evidence'


def test_map_branch_observation_and_unproven_llm_brand():
    row=poi(name='虚构品牌(一店)')
    profile=brand_profile(row,{'brand_category':'independent','brand_name':'虚构品牌',
                               'brand_evidence':[{'field':'name','quote':'虚构品牌'}]})
    assert profile['category']=='unknown'
    matches=[poi(str(i),f'虚构品牌({i}店)',x=500+i*300) for i in range(6)]
    observed=map_brand_observation(row,profile,matches)
    assert observed['category']=='mass_chain'
    assert observed['evidence'][0]['distinct_store_count']==6
    assert map_brand_observation(row,profile,matches[:1])['category']=='unknown'
    hallucination={'feature_evidence':[{'field':'name','quote':'虚构品牌'},
                                      {'field':'tags','quote':'百年老店'}]}
    assert feature_evidence(row,hallucination)==[]


@pytest.mark.parametrize('rating,tags,reason',[
    (3.49,'独立书店;古籍','rating_below_minimum'),
    (3.5,'普通书店','mid_rating_requires_distinctiveness_and_interest'),
    (3.5,'独立书店;古籍',None),
    (4.19,'普通书店','mid_rating_requires_distinctiveness_and_interest'),
    (4.2,'独立书店;古籍',None),
    (4.5,'独立书店;古籍',None),
])
def test_quality_thresholds(rating,tags,reason):
    row=poi(category='bookshop',rating=rating,tags=tags,y=300)
    assert rejection(row,8)==reason


def test_detour_bands_and_explicit_opt_in():
    common=poi(rating=4.9,tags='咖啡烘焙工坊;自家烘焙',y=500)
    assert rejection(common,3) is None
    assert rejection(common,15) is None
    assert rejection(common,25) is None
    assert rejection(common,25.01)=='requires_explicit_long_detour_request'
    willing={**PREFS,'willing_detour':True}
    assert rejection(common,28,willing) is None
    assert rejection(common,31,willing)=='extra_walk_limit'
    assert rejection(common,31,{**PREFS,'explicit_long_detour':True,'extra_walk_limit_minutes':40}) is None
    assert rejection(poi(rating=4.2,tags='自家烘焙'),18)=='long_detour_requires_high_quality_interest_and_distinctiveness'
    assert rejection(poi(rating=4.9),2)=='short_detour_without_clear_experience'
    assert explicit_detour_limit('我愿意多走半小时')==30
    assert long_detour_opt_in('我愿意额外步行30分钟以上')
    assert not long_detour_opt_in('我不愿意多走30分钟')
    assert explicit_detour_limit('额外步行不超过10分钟')==10
    assert DiscoveryPolicy.configured().weights==POLICY.weights


def test_arrival_not_now_and_shanghai_date_boundaries():
    row=poi(hours='17:00-22:00',tags='自家烘焙')
    current=DAY.replace(hour=16,minute=58)
    assert opening_at(row,current)=='closed'
    assert not closed_through_window(row,current.timestamp(),20)
    context=time_context(row,PREFS,current.timestamp(),7)
    assert context['open_at_arrival']=='open'
    assert context['arrival_local_time'].endswith('+08:00')
    row['opentime_today']='10:00-17:00'
    assert opening_at(row,current)=='open'
    context=time_context(row,PREFS,current.timestamp(),7)
    assert context['open_at_arrival']=='closed'
    assert value_filter(row,score(row,PREFS,None,[],5,context=context),PREFS,5)=='known_closed_at_arrival'
    assert opening_at(row,current+timedelta(days=1))=='unknown'
    row['opentime_today']='17:00-02:00'
    assert opening_at(row,DAY.replace(hour=1)+timedelta(days=1))=='open'
    assert opening_at(row,DAY.replace(hour=3)+timedelta(days=1))=='unknown'
    row['opentime_today']='09:00-12:00 18:00-22:00'
    assert opening_at(row,DAY)=='closed'
    assert opening_at(row,DAY.replace(hour=19))=='open'


def test_time_preference_not_category_ban_and_explicit_current_need():
    cafe=poi(tags='自家烘焙',hours='00:00-24:00')
    dinner=poi(category='restaurant',tags='本帮菜',hours='00:00-24:00')
    assert assessment(cafe,5)['metrics']['context']>assessment(dinner,5)['metrics']['context']
    assert assessment(cafe,5,clock=NIGHT)['metrics']['context']<assessment(dinner,5,clock=NIGHT)['metrics']['context']
    need={**PREFS,'current_need':['cafe']}
    assert assessment(cafe,5,prefs=need,clock=NIGHT)['metrics']['context']>=.97
    assert rejection(cafe,5,clock=NIGHT) is None
    assert requested_needs('我现在想喝咖啡')==['cafe']
    assert requested_needs('我饿了')==['restaurant']
    assert requested_needs('我不想喝咖啡')==[]


def test_model_receives_eta_and_must_quote_real_attributes():
    class Client:
        def complete(self,messages,tools):
            payload=json.loads(messages[-1]['content'])
            row=payload['candidates'][0]
            assert row['estimated_context']['arrival_local_time'].endswith('+08:00')
            item={'node_id':row['node_id'],'poi_id':row['poi_id'],'relevance':.9,'matched_interests':['cafe'],
                  'evidence_refs':['ev'],'brand_category':'independent','brand_evidence':[{'field':'name','quote':'不存在'}],
                  'distinctiveness':1.,'feature_evidence':[{'field':'tags','quote':'百年老店'}],'context_fit':.8}
            return {'role':'assistant','tool_calls':[{'id':'x','function':{'name':'submit_semantics','arguments':json.dumps({'items':[item]})}}]},{}
    s=task();s['preferences']['include']=['cafe']
    row=poi(tags='咖啡')
    row.update(node_id='node',evidence_refs=['ev'],estimated_context=time_context(row,PREFS,DAY.timestamp(),8))
    value=AI(Client()).semantic(s,[row])['node']
    assert value['brand_evidence']==[] and value['feature_evidence']==[]
    assert brand_profile(row,value)['category']=='unknown'
    assert assessment(row,8,semantic=value)['novelty_components']['place_uniqueness']<.4


def ranked_item(row, extra):
    return {**assessment(row,extra),'row':row,'category':row['category'],'node_id':row['poi_id'],
            'poi_id':row['poi_id'],'detour':{'extra_minutes':extra}}


def test_diversity_uses_shown_history_and_target_is_soft():
    one=ranked_item(poi('one','同源书店(一店)','bookshop',tags='独立书店;古籍',y=300),8)
    two=ranked_item(poi('two','同源书店(二店)','bookshop',tags='独立书店;古籍',y=300),8)
    three=ranked_item(poi('three','手冲咖啡','cafe',tags='自家烘焙',y=250),7)
    recent=[history_entry(one,'shown',DAY.timestamp()-60)]
    picked,skipped=rerank([two,three],recent,DAY.timestamp(),limit=1)
    assert picked[0]['poi_id']=='three'
    assert any(x['reason']=='consecutive_same_brand' for x in skipped)
    assert picked[0]['score']==three['score']
    short=ranked_item(poi('short','地图展馆','craft',tags='非遗;手工艺'),1)
    assert rerank([short],[],DAY.timestamp(),limit=1)[0]  # no forced 60% quota
    assert not rerank([two],recent,DAY.timestamp(),limit=1)[0]
    other_brand=ranked_item(poi('four','另一书店','bookshop',tags='独立书店;古籍',y=300),8)
    picked,skipped=rerank([other_brand,three],recent,DAY.timestamp(),limit=1)
    assert picked[0]['poi_id']=='three'
    assert any(x['reason']=='consecutive_high_similarity' for x in skipped)


# Reproducible, expressly synthetic Shanghai-street grid. All algorithms see
# the same coordinates, hours, ratings, categories and pedestrian paths.
class ReplayMap:
    def __init__(self,rows):
        self.rows=deepcopy(rows);self.calls=0;self.nearby_calls=0;self.walk_calls=0;self.search_calls=0
    def nearby(self,origin,categories,radius):
        self.calls+=1;self.nearby_calls+=1
        return deepcopy(sorted((r for r in self.rows if r['category'] in categories and distance(origin,r['location'])<=radius),
                               key=lambda r:distance(origin,r['location']))[:25])
    def walk(self,a,b):
        self.calls+=1;self.walk_calls+=1
        mid={**a,'lng':b['lng']}
        length=distance(a,mid)+distance(mid,b)
        return {'status':'verified','minutes':length/75,'distance_m':length,
                'polyline':[[p['lng'],p['lat']] for p in (a,mid,b)],'roads':['合成测试街']}
    def search(self,name):
        self.calls+=1;self.search_calls+=1
        return [deepcopy(r) for r in self.rows if name in r['name']]


class ReplayAI:
    def semantic(self,s,rows):
        s['usage'].append({'stage':'submit_semantics','source':'deterministic_replay'})
        return {r['node_id']:{'relevance':1. if r['category'] in s['preferences']['include'] else .65,
                             'matched_interests':[r['category']] if r['category'] in s['preferences']['include'] else [],
                             'evidence_refs':r['evidence_refs'],'uncertainty':[]} for r in rows}


def replay_rows():
    rows=[]
    for batch,offset in enumerate((0,510,1020)):
        def p(key,name,cat,**kw):
            x=kw.pop('x',330)+offset
            return poi(f'{batch}-{key}',name,cat,x=x,**kw)
        rows.extend([
            p('chain',f'瑞幸咖啡({batch}号街店)','cafe',rating=4.9,tags='咖啡;coffee',x=340),
            p('low',f'测试低分杂货{batch}','craft',rating=3.1,tags='工艺;珠宝;饰品',x=305),
            p('mixue',f'蜜雪冰城({batch}号街店)','dessert',rating=4.8,tags='奶茶;冰淇淋',x=380),
            p('side-coffee',f'巷内烘焙{batch}','cafe',rating=4.8,tags='自家烘焙;单品咖啡',y=280,hours='09:00-18:00'),
            p('books',f'侧巷独立书屋{batch}','bookshop',rating=None,tags='独立书店;古籍;二手书',x=375,y=410,hours='10:00-19:00'),
            p('night',f'晚间本帮食堂{batch}','restaurant',rating=4.8,tags='本帮菜;老字号',x=335,y=-310,hours='17:00-02:00'),
            p('night-craft',f'夜间工艺空间{batch}','craft',rating=4.6,tags='非遗;手工艺',x=350,y=190,hours='18:00-23:59'),
            p('far',f'深巷手作工坊{batch}','craft',rating=4.8,tags='手工艺;手作体验',x=405,y=-710,hours='10:00-20:00'),
            p('weak',f'陌生咖啡馆{batch}','cafe',rating=4.8,tags='coffee',x=320),
        ])
    return rows


def make_replay(clock=DAY, rows=None):
    maps=ReplayMap(replay_rows() if rows is None else rows)
    validator=Validator(maps);discovery=WalkDiscovery(maps,ReplayAI(),validator)
    s=task()
    s.update(free_roam=True,clock={'mode':'simulation','now':clock.timestamp()},
             spine_progress_m=0.,mine_status='walking',walk_started_at=clock.timestamp())
    s['preferences'].update(deepcopy(PREFS))
    for i,x in enumerate((0,1850)):
        name=f'合成路线节点{i}'
        ref=evidence(s,name,'fixture')
        n=add_mention(s,name,'point',ref,name)
        n['spatial']={'entry':loc(x),'entry_basis':'fixture'}
        update_node(s,n,'verified')
        s['original'].append({'node_id':n['node_id'],'extra_stay_minutes':0})
    validator.confirm(s,validator.propose(s,s['original'])['id'])
    s['progress']=[s['original'][0]['node_id']]
    set_pose(s,50,clock.timestamp())
    return s,maps,discovery


def set_pose(s,metres,clock):
    line,_=geometry(s)
    s['clock']['now']=clock
    s['position']={'location':route_point(line,metres),'accuracy':5,'mode':'simulation'}
    update_progress(s)
    s['motion']={'status':'moving','speed':1.25}


def test_shared_recalled_universe_real_increment_and_lookahead():
    s,maps,d=make_replay()
    before=active_stops(s)
    snapshot=d.collect(s,False,comparison=True)
    assert snapshot['collect_map_calls']==3
    assert snapshot['search']['corridor_m']>180
    assert any(r['route_context']['gap_m']>180 for r in snapshot['rows'])
    assert all(r['route_context']['gap_m']<=180 for r in snapshot['legacy_rows'])
    assert any(x['reason']=='rating_below_minimum' for x in snapshot['rejections'])
    old=d.rank(deepcopy(s),snapshot,'legacy')
    new=d.rank(s,snapshot,'hybrid')
    assert new['items']
    assert new['evaluation']['mass_chain_count']==new['evaluation']['low_rating_count']==0
    assert old['evaluation']['mass_chain_count']+old['evaluation']['low_rating_count']>0
    assert new['evaluation']['moderate_detour_share']>old['evaluation']['moderate_detour_share']
    assert new['walking_candidates_checked']<=d.policy.fallback_path_limit
    assert new['brand_searches']<=d.policy.brand_search_limit
    for item in new['all_scores']:
        path=item['detour'];a,b=path['legs']
        assert path['extra_minutes']==pytest.approx(max(0,a['minutes']+b['minutes']-path['baseline_minutes']),abs=.01)
        assert 'timing' not in item['metrics']
        assert path['timing']['cost_curve']
        assert item['time_context']['time_basis']=='verified_walk_eta'
    assert active_stops(s)==before
    d.cache_candidates(s,new)
    assert not s['recommendations']
    set_pose(s,180,DAY.timestamp()+104)
    d.schedule(s)
    assert s['recommendations']
    item=s['recommendations'][0]
    assert 60<=item['decision_seconds']<=180
    assert item['algorithm']=='serendipity_v2'
    assert s['discovery_log'][item['node_id']]['brand']['category']!='mass_chain'
    assert active_stops(s)==before


def test_night_result_and_actual_eta_closed_candidate():
    # Arrival-window screening must not exclude a shop that opens in time.
    now=DAY.replace(hour=16,minute=59)
    opening=poi('opening','即将营业的本帮店','restaurant',tags='本帮菜;老字号',y=300,hours='17:00-23:00')
    closing=poi('closing','即将打烊的咖啡店',tags='自家烘焙',y=300,hours='10:00-17:00')
    s,_,d=make_replay(now,[opening,closing])
    snapshot=d.collect(s,False,comparison=True)
    assert {r['poi_id'] for r in snapshot['rows']}=={'opening','closing'}
    result=d.rank(s,snapshot,'rules')
    assert [x['poi_id'] for x in result['items']]==['opening']
    assert any(r['poi_id']=='closing' and r['reason']=='known_closed_at_arrival' for r in result['rejections'])
    day,_,d1=make_replay(DAY)
    night,_,d2=make_replay(NIGHT)
    day_result=d1.rank(day,d1.collect(day,False),'hybrid')
    night_result=d2.rank(night,d2.collect(night,False),'hybrid')
    assert 'cafe' in {x['category'] for x in day_result['items']}
    assert 'restaurant' in {x['category'] for x in night_result['items']}
    assert 'cafe' not in {x['category'] for x in night_result['items']}


def test_scheduler_rechecks_eta_and_discards_old_cache():
    shop=poi('closing','晚点会关门的书店','bookshop',tags='独立书店;古籍',y=300,hours='10:00-15:12')
    s,_,d=make_replay(DAY,[shop])
    result=d.rank(s,d.collect(s,False),'hybrid')
    assert result['items']
    d.cache_candidates(s,result)
    set_pose(s,180,DAY.timestamp()+104+8*60)  # same projection, slower arrival
    d.schedule(s)
    assert not s['recommendations']
    assert s['lookahead']['last_schedule']['rejections'][0]['reason']=='known_closed_at_arrival'
    assert not s['lookahead']['candidates']
    item=deepcopy(result['items'][0]);item['algorithm']='legacy'
    s['lookahead']['candidates']={item['node_id']:{**item,'route_version':s['active_version'],
        'preference_revision':s['preference_revision'],'searched_at':s['clock']['now']}}
    d.schedule(s)
    assert s['lookahead']['last_schedule']['rejections'][0]['reason']=='stale_discovery_algorithm'


def test_partial_side_search_failure_keeps_verified_center_candidates(monkeypatch):
    s,maps,d=make_replay(rows=[poi('a','巷内体验','cafe',tags='自家烘焙',y=250)])
    original=maps.nearby
    counter=0
    def nearby_with_failure(*args):
        nonlocal counter
        counter+=1
        if counter==2:
            maps.calls+=1
            raise ValueError('nearby_unavailable')
        return original(*args)
    monkeypatch.setattr(maps,'nearby',nearby_with_failure)
    snapshot=d.collect(s,False)
    assert snapshot['status']=='ok' and snapshot['rows']
    assert len(snapshot['search']['failed_anchors'])==1
    assert snapshot['collect_map_calls']==3


def test_supplemental_brand_search_detects_unknown_multi_store_chain():
    shops=[poi('chain','多门店咖啡(一店)',rating=4.8,tags='coffee',y=250)]
    shops += [poi(str(i),f'多门店咖啡({i}店)',rating=4.8,tags='coffee',x=2000+i*300) for i in range(2,8)]
    s,maps,d=make_replay(rows=shops)
    snapshot=d.collect(s,False)
    result=d.rank(s,snapshot,'hybrid')
    assert maps.search_calls==1
    assert result['brand_searches']==1
    assert not result['items']
    entry=next(r for r in result['rejections'] if r['poi_id']=='chain')
    assert entry['reason']=='mass_chain_without_exception_evidence'
    assert entry['brand']['source']=='map_branch_search'


def test_compare_job_uses_independent_arms_without_consuming_live_window(tmp_path):
    from research.lab_service import Lab,Store
    from research.lab_import import Importer
    s,maps,d=make_replay()
    lab=Lab(Store(tmp_path/'tasks.db'),maps,d.ai,Importer(tmp_path/'imports'))
    lab.discovery=d;lab.validator=d.validator
    before=active_stops(s);s['last_discovery']={'at':s['clock']['now']-20,'location':s['position']['location']}
    saved=deepcopy(s['last_discovery']);s['lookahead']={'test_marker':'untouched'}
    try:
        lab.dispatch(s,'compare',{'manual':True,'mode':'hybrid','suite':'serendipity','cache_mode':'cold'})
        comparison=s['comparisons'][-1]
        assert [r['mode'] for r in comparison['results']]==['legacy','hybrid']
        assert comparison['snapshot']['lookahead']
        assert s['last_discovery']==saved and s['lookahead']=={'test_marker':'untouched'}
        assert active_stops(s)==before and not s['recommendations']
        assert comparison['common_recall_map_calls']==3
    finally:lab.executor.shutdown()


def test_functional_nearby_does_not_apply_surprise_brand_filter():
    s,maps,d=make_replay(rows=[poi('chain','瑞幸咖啡(测试店)',rating=3.2,x=70)])
    s['assistant_places']=[]
    class LabView:
        discovery=d
        validator=d.validator
    lab=LabView();lab.maps=maps
    # A direct functional search remains useful, even for a non-surprise brand.
    output=nearby(lab,s,'cafe')
    assert output['status']=='ok'
    assert output['items'][0]['name']=='瑞幸咖啡(测试店)'
    assert not s.get('discovery_log')
    maps.rows[0]['opentime_today']='09:00-14:00'
    assert nearby(lab,s,'cafe')['status']=='not_found'
