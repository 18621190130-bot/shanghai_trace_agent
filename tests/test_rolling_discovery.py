"""End-to-end rolling recall, scheduling and per-member lifecycle regressions."""
from copy import deepcopy
from dataclasses import replace
from threading import Event

import pytest

from research.discovery_comparison import FrozenRecallMaps
from research.lab_domain import Validator, active_stops
from research.lab_maps import Maps, distance
from research.mine_service import CardExposure, MineLab
from research.lab_service import Store
from research.mine_walk import business_time, geometry, update_progress
from research.rolling_discovery import RollingConfig, RollingWalkDiscovery, spine_interval_minutes
from tests.test_serendipity import DAY, NIGHT, loc, make_replay, poi, set_pose


def bundle_rows():
    return [
        poi('coffee','巷间咖啡','cafe',tags='自家烘焙;单品咖啡',x=350,y=260,hours='09:00-18:00'),
        poi('books','古籍书房','bookshop',tags='独立书店;古籍;二手书',x=385,y=-270,hours='09:00-23:00',rating=None),
        poi('craft','非遗工坊','craft',tags='非遗;手工艺;陶艺体验',x=410,y=290,hours='09:00-23:00'),
        poi('dinner','本帮食堂','restaurant',tags='本帮菜;老字号',x=810,y=-280,hours='17:00-23:00'),
        poi('chain','瑞幸咖啡(测试店)','cafe',rating=4.9,x=380,y=10),
        poi('low','低分杂货店','craft',rating=3.1,tags='手工艺',x=390,y=100),
    ]


def fixture(rows=None,clock=DAY,**overrides):
    rows=bundle_rows() if rows is None else rows
    s,provider,old=make_replay(clock,rows)
    maps=FrozenRecallMaps(provider,rows)
    real=[100000.]
    d=RollingWalkDiscovery(maps,old.ai,Validator(maps),replace(RollingConfig(),**overrides),
                           old.policy,lambda:real[0])
    return s,maps,d,real


def pose(s,metres,elapsed,accuracy=5,y=0):
    set_pose(s,metres,business_time(s)+elapsed)
    if accuracy!=5 or y:
        s['position'].update(location=loc(metres,y),accuracy=accuracy)
        update_progress(s)


def test_amap_polygon_batches_real_category_codes_and_page():
    class Client:
        def get(self,endpoint,args):
            self.request=(endpoint,args)
            return {'pois':[{'id':'P','name':'测试咖啡','location':'121.4,31.2','typecode':'050500',
                             'business':{'rating':'4.8','opentime_today':'09:00-18:00'}}]}
    m=Maps.__new__(Maps);m.client=Client();m.calls=0
    result=m.polygon([loc(-100,100),loc(100,-100)],['cafe','bookshop'],2)
    endpoint,args=m.client.request
    assert endpoint=='/v5/place/polygon' and args['page_num']==2 and args['page_size']==25
    assert len(args['polygon'].split('|'))==2 and '050500' in args['types'].split('|')
    assert result[0]['rating']==4.8 and result[0]['opentime_today']=='09:00-18:00' and m.calls==1


def test_initial_coverage_and_real_api_budget_not_virtual_time():
    s,m,d,real=fixture(minimum_pool=2)
    assert d.ready(s,False,business_time(s)) is None
    plan=d.plan_search(s)
    assert 800<=plan['end_m']-plan['front_m']<=1200
    assert len(plan['queries'])<=d.config.search_calls_per_job
    assert all(q['width_m']==400 for q in plan['queries'])
    result=d.prefetch(s)
    assert result['all_scores'] and m.polygon_calls>0 and m.nearby_calls==0
    assert s['discovery_api_budget']['map_calls']<=24 and s['discovery_api_budget']['model_calls']<=2
    assert {x['reason'] for x in result['rejections']} >= {'rating_below_minimum','mass_chain_without_exception_evidence'}
    calls=m.calls
    pose(s,65,301);d.schedule(s)
    assert d.ready(s,False,business_time(s))=='api_cooldown' and m.calls==calls
    real[0]+=19
    assert d.ready(s,False,business_time(s))=='coverage_sufficient'
    pose(s,1000,750);d.schedule(s)
    plan=d.plan_search(s)
    assert plan and plan['coverage_ahead_m']<400
    assert all(q['cell']>=3 for q in plan['queries'])


def test_only_changed_context_reanalyzes_and_reuses_verified_paths():
    s,m,d,real=fixture(minimum_pool=2,api_cooldown_real_s=0)
    d.prefetch(s)
    first_model=len(s['usage']);first_walk=m.provider.walk_calls;first_polygon=m.polygon_calls
    s['preference_revision']+=1  # Same effective interest values, new edit revision.
    d.sync_context(s)
    plan=d.plan_search(s)
    assert plan and not plan['queries']
    result=d.prefetch(s)
    assert result['semantic_cache_hits']>=2 and len(s['usage'])==first_model
    assert m.provider.walk_calls==first_walk and m.polygon_calls==first_polygon
    assert len(d.state(s)['catalog'])==len({x['row']['poi_id'] for x in d.state(s)['catalog'].values()})


def test_missing_detail_is_filled_once_and_entrance_is_used():
    s,m,d,_=fixture(rows=bundle_rows()[:1],api_cooldown_real_s=0)
    details=[]
    def detail(pid):
        details.append(pid);m.provider.calls+=1
        return {**bundle_rows()[0],'entry':loc(350,245)}
    m.provider.detail=detail
    result=d.prefetch(s);item=result['all_scores'][0]
    assert details==['coffee']
    assert item['detour']['destination']==loc(350,245)
    assert item['detour']['access_geometry']['entry_basis']=='provider_entrance'
    s['preference_revision']+=1;d.sync_context(s)
    d.prefetch(s)
    assert details==['coffee']


def test_polygon_failure_uses_bounded_fallback_and_budget_is_strict():
    s,m,d,_=fixture(map_calls_per_job=4,map_calls_per_walk=4,search_calls_per_job=3,api_cooldown_real_s=0)
    def unavailable(*args):
        m.recall_calls+=1;m.polygon_calls+=1
        raise ValueError('polygon_unavailable')
    m.polygon=unavailable
    d.prefetch(s)
    assert m.polygon_calls==1 and m.nearby_calls>0
    assert s['discovery_api_budget']['map_calls']<=4
    if s['discovery_api_budget']['map_calls']==4:
        assert d.ready(s,False,business_time(s))=='api_budget_exhausted'


def test_spine_baseline_respects_verified_step_durations():
    s,_,_,_=fixture()
    leg=s['versions'][-1]['validation']['legs'][0]
    start,mid,end=[loc(x) for x in (0,925,1850)]
    leg['polyline']=[[p['lng'],p['lat']] for p in (start,mid,end)]
    leg['minutes']=30
    leg['steps']=[
        {'polyline':leg['polyline'][:2],'duration_s':600},
        {'polyline':leg['polyline'][1:],'duration_s':1200}]
    halfway=distance(start,mid)
    assert spine_interval_minutes(s,0,halfway)==pytest.approx(10,abs=.01)
    assert spine_interval_minutes(s,0,halfway,-1)==pytest.approx(20,abs=.01)


def test_three_in_window_are_one_event_and_partial_expiry_preserves_others():
    s,m,d,real=fixture()
    d.prefetch(s);calls=m.calls;before=deepcopy(s['versions'])
    pose(s,80,24);d.schedule(s)
    assert not s['recommendations']
    pose(s,200,96);d.schedule(s)
    event=s['discovery_bundle']
    assert event['initial_count']==3 and event['required_ms']==25000
    assert {x['poi_id'] for x in s['recommendations']}=={'coffee','books','craft'}
    assert all(60<=x['decision_seconds']<=180 for x in s['recommendations'])
    scores=[x['score'] for x in s['recommendations']]
    assert max(scores)-min(scores)<=d.config.score_delta
    for item in s['recommendations']:
        path=item['detour']
        assert path['extra_minutes']==pytest.approx(max(0,sum(x['minutes'] for x in path['legs'])-path['baseline_minutes']),abs=.01)
        assert path['access_geometry']['verified']
        assert item['novelty_components']['discovery_value']>0
    pose(s,395,156,accuracy=80);d.schedule(s,2000)
    assert not any(x.get('off_route') for x in s['recommendations'])
    pose(s,400,8);d.schedule(s,14999)
    pose(s,405,4);d.schedule(s,24999)
    assert len(s['recommendations'])==3
    passed=next(x for x in s['recommendations'] if x['poi_id']=='coffee')
    assert passed['off_route']['reason'].startswith('passed') and passed['off_route']['extra_minutes']>0
    d.finalize_bundle(s,25000,{passed['node_id']:8000})
    assert s['discovery_log'][passed['node_id']]['status']=='passed'
    assert s['discovery_bundle']['status']=='collapsed'
    assert len(s['recommendations'])==2 and s['history']==[]
    assert m.calls==calls and s['versions']==before


def test_ui_pause_has_no_provider_calls_and_urgent_cooldown_can_shorten():
    s,m,d,_=fixture(rows=bundle_rows()[:1])
    d.prefetch(s);calls=m.calls
    pose(s,200,120);s['discovery_paused_ui']=True;d.schedule(s)
    assert not s['recommendations'] and s['lookahead']['last_schedule']['blocked']=='interaction_paused'
    s['discovery_paused_ui']=False
    pose(s,295,76);s['last_discovery_event_at']=business_time(s)-100
    d.schedule(s)
    assert s['recommendations'] and 30<=s['recommendations'][0]['decision_seconds']<60
    assert m.calls==calls


def test_urgent_cooldown_is_predictive_instead_of_waiting_until_too_late():
    s,m,d,_=fixture(rows=bundle_rows()[:1])
    d.prefetch(s)
    pose(s,150,80)
    s['last_discovery_event_at']=business_time(s)-100
    d.schedule(s)
    assert s['recommendations'] and 60<=s['recommendations'][0]['decision_seconds']<=180


def test_bundle_diversity_considers_every_member_of_previous_event():
    from research.discovery_bundle import select_bundle
    from research.serendipity import history_entry
    from tests.test_serendipity import ranked_item
    rows=bundle_rows()
    past=[ranked_item(rows[0],7),ranked_item(rows[1],7)]
    ref=[{**history_entry(item,'shown',DAY.timestamp()-120),'bundle_id':'previous','bundle_index':i}
         for i,item in enumerate(past)]
    similar=ranked_item(poi('similar','另一间自烘咖啡','cafe',tags=rows[0]['tags'],y=260),7)
    distinct=ranked_item(rows[2],7)
    s,_,d,_=fixture()
    selected,skipped=select_bundle([similar,distinct],ref,DAY.timestamp(),d.policy,d.config)
    assert [x['poi_id'] for x in selected]==['craft']
    assert any(x['poi_id']=='similar' and x['reason']=='consecutive_high_similarity' for x in skipped)


def test_confirmed_direction_and_corridor_changes_do_not_rewrite_route():
    s,m,d,_=fixture()
    before=deepcopy(s['versions'])
    d.sync_context(s)
    for metres,dt in ((120,56),(200,64),(155,36),(110,36)):
        pose(s,metres,dt);d.sync_context(s)
    assert d.state(s)['direction']==-1 and d.state(s)['trigger']=='direction_changed'
    pose(s,105,8,y=130);d.sync_context(s)
    assert not d.state(s)['off_route']
    pose(s,100,8,y=145);d.sync_context(s)
    assert d.state(s)['off_route'] and d.state(s)['trigger']=='left_corridor'
    assert d.plan_search(s)['queries'][0]['local']
    pose(s,100,8,y=10);d.sync_context(s)
    pose(s,95,8,y=10);d.sync_context(s)
    assert not d.state(s)['off_route']
    assert s['versions']==before


def test_later_verified_departure_rescues_an_opportunity():
    s,m,d,_=fixture(rows=bundle_rows()[:1])
    original=m.provider.walk
    def walk(a,b):
        path=original(a,b)
        if abs(b['lat']-loc(0)['lat'])>.001 and distance(a,b)>275 and abs(a['lng']-b['lng'])>.0008:
            path['polyline']=[[a['lng'],a['lat']],[a['lng'],b['lat']],[b['lng'],b['lat']]]
        return path
    m.provider.walk=walk
    result=d.prefetch(s)
    item=result['all_scores'][0];plans=item['detour']['alternatives']
    assert len(plans)==2
    turns=sorted(p['timing']['turn_m'] for p in plans)
    assert turns[1]-turns[0]>60
    front=turns[0]+20;pose(s,front,(front-50)/1.25)
    calls=m.calls;d.schedule(s)
    assert s['recommendations'] and s['recommendations'][0]['detour']['timing']['turn_m']==turns[1]
    assert m.calls==calls


def test_accept_recalculates_latest_path_and_defers_other_members(tmp_path):
    s,m,d,_=fixture()
    lab=MineLab(Store(tmp_path/'tasks.db'),m,ai=d.ai,background_prefetch=False)
    lab.discovery=d;lab.validator=d.validator
    try:
        d.prefetch(s);pose(s,200,120);d.schedule(s)
        assert len(s['recommendations'])==3
        selected=s['recommendations'][0];nid=selected['node_id'];members={x['node_id'] for x in s['recommendations']}
        before=active_stops(s);calls=m.calls
        lab.dispatch(s,'branch',{'node_id':nid})
        assert s['branch']['origin']==s['position']['location'] and m.calls>calls
        assert set(x['node_id'] for x in s['recommendations'])==members-{nid}
        assert s['discovery_bundle']['status']=='deferred'
        lab.dispatch(s,'cancel_branch',{})
        assert s['discovery_bundle']['status']=='collapsed' and not s['branch']
        assert active_stops(s)==before and s['discovery_log'][nid]['status']=='accepted'
    finally:lab.shutdown()


def test_background_job_deduplicates_does_not_block_position_and_drops_stale_result(tmp_path):
    s,m,d,_=fixture()
    lab=MineLab(Store(tmp_path/'tasks.db'),m,ai=d.ai,background_prefetch=False)
    lab.discovery=d;lab.validator=d.validator;lab.store.create(s)
    entered=Event();release=Event();polygon=m.polygon
    def slow(*args):
        entered.set();assert release.wait(5)
        return polygon(*args)
    m.polygon=slow
    try:
        assert lab.discovery_jobs.launch(s['id'])
        assert entered.wait(2) and not lab.discovery_jobs.launch(s['id'])
        with lab.lock:
            latest=lab.store.get(s['id'])
            lab.dispatch(latest,'position',{'mode':'simulation','elapsed':120,'location':loc(200),'accuracy':5})
            latest['preference_revision']+=1;latest['preferences']['include']=['bookshop']
            lab.store.save(latest,latest['revision'])
        release.set()
        lab.discovery_jobs.executor.shutdown(wait=True)
        final=lab.store.get(s['id'])
        assert final['position']['location']==loc(200) and final['preferences']['include']==['bookshop']
        assert final['discovery_prefetch']['status']=='discarded'
        assert final['discovery_api_budget']['map_calls']>0 and not final['recommendations']
    finally:
        release.set();lab.shutdown()


def test_exposure_storage_validates_members_and_compare_keeps_live_pool(tmp_path):
    s,m,d,_=fixture()
    lab=MineLab(Store(tmp_path/'tasks.db'),m,ai=d.ai,background_prefetch=False)
    lab.discovery=d;lab.validator=d.validator
    try:
        d.prefetch(s);pose(s,200,120);d.schedule(s)
        lab.store.create(s)
        event=s['discovery_bundle'];nid=event['member_ids'][0]
        lab.record_exposure(s['id'],CardExposure(bundle_id=event['id'],milliseconds=25000,members={nid:12000}))
        stored=lab.store.get(s['id'])
        assert stored['discovery_bundle']['status']=='collapsed'
        assert lab.exposure_data(stored)['visible_member_ms'][nid]==12000
        with pytest.raises(KeyError):lab.record_exposure(s['id'],CardExposure(bundle_id=event['id'],milliseconds=1,members={'foreign':1}))
        before=deepcopy(stored['lookahead']);shown=deepcopy(stored['recommendations'])
        lab.dispatch(stored,'compare',{'manual':True,'mode':'hybrid','cache_mode':'cold'})
        result=stored['comparisons'][-1]
        assert [r['algorithm'] for r in result['results']]==['serendipity_v2','serendipity_v3']
        assert result['common_corpus_count']>0
        assert stored['lookahead']==before and stored['recommendations']==shown
    finally:lab.shutdown()
