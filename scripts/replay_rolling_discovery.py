"""Same synthetic provider corpus + continuous Walk Simulator trajectory.

No live API keys, network, user data or fabricated measured billing. Real UI
milliseconds and business-clock seconds advance independently.
"""
from collections import Counter
from copy import deepcopy
import argparse
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from research.discovery_comparison import FrozenRecallMaps
from research.lab_domain import Validator
from research.mine_walk import WalkDiscovery, business_time
from research.rolling_discovery import RollingWalkDiscovery
from research.serendipity import evaluation, score, time_context, value_filter
from tests.test_serendipity import DAY, NIGHT, PREFS, make_replay, set_pose, loc, poi, replay_rows


def corpus():
    rows=replay_rows()
    # Three distinct shops can share one actual decision junction; there is
    # no waiting just to fabricate a multi-place event.
    for i,x in enumerate((260,770,1280)):
        for key,name,category,y,tags,hours in [
                ('coffee','巷口自烘咖啡','cafe',230,'自家烘焙;单品咖啡','09:00-18:00'),
                ('books','古籍阅读空间','bookshop',-250,'独立书店;古籍;二手书','09:00-19:00'),
                ('craft','非遗体验工坊','craft',290,'非遗;陶艺体验;手工艺','10:00-23:30'),
                ('food','弄堂本帮馆','restaurant',-300,'本帮菜;老字号','17:00-02:00')]:
            rows.append(poi(f'junction-{i}-{key}',f'{name}{i}',category,x=x,y=y,
                            rating=None if key=='books' else 4.8,tags=tags,hours=hours))
    return rows


def replay(clock,rolling,rows,playback_speed):
    s,provider,prototype=make_replay(clock,rows)
    provider.calls=provider.nearby_calls=provider.walk_calls=provider.search_calls=0
    maps=FrozenRecallMaps(provider,rows);validator=Validator(maps);real=[100000.]
    d=(RollingWalkDiscovery(maps,prototype.ai,validator,policy=prototype.policy,real_clock=lambda:real[0])
       if rolling else WalkDiscovery(maps,prototype.ai,validator,policy=prototype.policy))
    original=deepcopy(s['versions']);start=time.perf_counter()
    displayed={};events={};recalled=set();qualified=set();missed=set();reasons=Counter();jobs=0
    last_metres=50;last_event=None;last_visible=0

    def register():
        if not s['recommendations']:return None
        event=s.get('discovery_bundle') if rolling else None
        key=event['id'] if event else s['recommendations'][0]['node_id']
        if key not in events:
            items=deepcopy(s['recommendations']);ids=[x['poi_id'] for x in items]
            events[key]={'members':ids,'count':len(ids),'required_ms':event['required_ms'] if event else 15000,
                         'visible_ms':0,'displayed_m':s['projection']['along'],'shown_at':business_time(s)}
            for item in items:displayed[item['poi_id']]=item
        return key

    for metres in range(50,1811,20):
        dt=(metres-last_metres)/1.25;real[0]+=dt/playback_speed;last_metres=metres
        if last_event:
            e=events[last_event]
            e['visible_ms']=min(e['required_ms'],e['visible_ms']+round(dt/playback_speed*1000))
            last_visible=e['visible_ms']
            if rolling and s.get('discovery_bundle') and s['discovery_bundle']['id']==last_event:
                # Model confirmed visible idle time, not simulated walking time.
                members=s['discovery_bundle']['member_ids']
                d.finalize_bundle(s,last_visible,{n:last_visible//len(members) for n in members})
        set_pose(s,metres,clock.timestamp()+(metres-50)/1.25)
        d.schedule(s,last_visible if last_event else 0)
        next_event=register()
        if next_event!=last_event:last_visible=events[next_event]['visible_ms'] if next_event else 0
        if d.ready(s,False,business_time(s)) is None:
            jobs+=1
            if rolling:
                result=d.prefetch(s)
                recalled.update(d.state(s)['catalog'])
            else:
                snapshot=d.collect(s,False)
                result=d.rank(s,snapshot,'hybrid') if snapshot['status']=='ok' else None
                if result:d.cache_candidates(s,result)
                recalled.update(r['poi_id'] for r in snapshot.get('candidate_diagnostics',[]))
            if result:
                qualified.update(x['poi_id'] for x in result['all_scores'])
                reasons.update(x['reason'] for x in result['rejections'])
            d.schedule(s,last_visible if next_event else 0)
        last_event=register()
        last_visible=events[last_event]['visible_ms'] if last_event else 0
        look=s.get('lookahead',{})
        schedule=look.get('last_schedule') or {}
        if schedule.get('at')==business_time(s):
            missed.update(r.get('poi_id') for r in schedule.get('rejections',[]) if
                          r.get('reason') in ('decision_window_passed','too_late_for_ordinary_candidate'))
        missed.update(r['poi_id'] for r in look.get('missed_windows',[]))

    assert s['versions']==original, 'Discovery must not mutate the confirmed spine'
    # The fixture's roads are Manhattan. Independent quality/arrival proxy,
    # not ground truth about Shanghai or an estimate of real user enjoyment.
    oracle=set()
    for row in rows:
        y=abs(row['location']['lat']-loc(0)['lat'])*111195
        x=(row['location']['lng']-loc(0)['lng'])/(loc(1)['lng']-loc(0)['lng'])
        if not 50<x<1850:continue
        eta=(x-50+y)/75;extra=2*y/75
        context=time_context(row,PREFS,clock.timestamp(),eta,basis='verified_fixture_grid')
        if not value_filter(row,score(row,PREFS,None,[],extra,context=context),PREFS,extra):oracle.add(row['poi_id'])
    items=list(displayed.values());timings=[x['decision_seconds'] for x in items]
    complete=sum(e['visible_ms']>=e['required_ms'] for e in events.values())
    return {'algorithm':'serendipity_v3' if rolling else 'serendipity_v2',
            'evaluation':evaluation(items,PREFS,d.policy),'jobs':jobs,'map_calls':maps.calls,
            'polygon_calls':maps.polygon_calls,'nearby_calls':maps.nearby_calls,
            'walking_calls':provider.walk_calls,'brand_search_calls':provider.search_calls,'model_calls':len(s['usage']),
            'local_replay_seconds':round(time.perf_counter()-start,4),
            'qualified_fixture_proxy_count':len(oracle),'qualified_proxy_recalled':len(oracle&recalled),
            'qualified_proxy_recall_share':round(len(oracle&recalled)/len(oracle),4) if oracle else None,
            'verified_unique_candidates':len(qualified),'verified_never_shown':len(qualified-set(displayed)),
            'observed_missed_windows':len(missed-{None}),
            'event_count':len(events),'bundle_size_counts':dict(Counter(e['count'] for e in events.values())),
            'allotted_exposure_completed':complete,'mean_decision_seconds':round(sum(timings)/len(timings),1) if timings else None,
            'ideal_window_share':round(sum(60<=t<=180 for t in timings)/len(timings),4) if timings else None,
            'filter_counts':dict(reasons),'events':list(events.values()),
            'displayed':[{'poi_id':x['poi_id'],'name':x['row']['name'],'category':x['category'],'score':x['score'],
                          'decision_seconds':x['decision_seconds'],'extra_minutes':x['detour']['extra_minutes'],
                          'open_at_arrival':x.get('time_context',{}).get('open_at_arrival')} for x in items],
            'billing':'unknown_synthetic_provider_no_live_network'}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--speeds',type=int,nargs='+',default=[1,20],choices=[1,5,10,20])
    parser.add_argument('--output',type=Path,default=ROOT/'.runtime/research/rolling-discovery-replay.json')
    args=parser.parse_args();rows=corpus()
    reports=[]
    for speed in args.speeds:
        for label,clock in [('day',DAY),('night',NIGHT)]:
            arms=[replay(clock,rolling,rows,speed) for rolling in (False,True)]
            reports.append({'period':label,'playback_speed':speed,'arms':arms})
            for arm in arms:
                e=arm['evaluation'];print(json.dumps({
                    'period':label,'speed':speed,'algorithm':arm['algorithm'],'shown':e['count'],
                    'bundles':arm['bundle_size_counts'],'recall':arm['qualified_proxy_recall_share'],
                    'missed':arm['observed_missed_windows'],'extra':e['mean_extra_minutes'],
                    'ideal_window':arm['ideal_window_share'],'completed_exposure':arm['allotted_exposure_completed'],
                    'map_calls':arm['map_calls'],'model_calls':arm['model_calls'],
                },ensure_ascii=False))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({'basis':'same_synthetic_corpus_route_trajectory_preferences_clock',
                                      'corpus_count':len(rows),'reports':reports},ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Saved: {args.output}')


if __name__=='__main__':main()
