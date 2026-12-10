"""Offline end-to-end discovery replay; no API keys, live requests or account writes.

Run from the repository: python scripts/replay_serendipity.py
The synthetic provider and deterministic semantic response are shared by both arms.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from research.lab_discovery import LEGACY_LOOKAHEAD_WEIGHTS, filter_candidate
from research.mine_walk import WalkDiscovery, business_time, geometry, route_point
from research.serendipity import DiscoveryPolicy, early_value_filter, rating_of, evaluation, history_entry, score, value_filter
from tests.test_serendipity import DAY, NIGHT, PREFS, make_replay, set_pose


class LegacyReplay(WalkDiscovery):
    """Historical recall/decision scheduler, kept offline for a true cost replay."""
    def fetch_candidates(self,s,cats,manual):
        if manual:return super().fetch_candidates(s,cats,True)
        line,_=geometry(s);front=self.forward_progress(s)
        horizon=min(self.timing.lookahead_max_m,max(self.timing.lookahead_min_m,self.speed(s)*self.timing.horizon_s))
        center=route_point(line,front+horizon*.8)
        radius=int(horizon*.76)
        s.setdefault('lookahead',{})['search']={'origin_m':front,'center':center,'horizon_m':horizon,
            'corridor_m':180,'legacy_radius_m':radius,'radius_m':radius,'anchors':[center],'at':business_time(s)}
        return self.maps.nearby(center,cats,radius)

    def schedule(self,s,visible_ms=0):
        config=self.timing;clock=business_time(s);front=self.forward_progress(s)
        if s.get('recommendations'):
            item=s['recommendations'][0]
            self.assess_card(s,item,item['detour']['timing'],front,visible_ms)
        if front is None or s.get('recommendations'):return
        pool=s.get('lookahead',{}).get('candidates',{})
        eligible=[]
        for nid,item in list(pool.items()):
            plan=item['detour']['timing'];seconds=(plan['turn_m']-front)/self.speed(s)
            if (item['route_version']!=s['active_version'] or clock-item['searched_at']>config.candidate_lifetime_s
                or filter_candidate(item['row'],s,clock) or seconds<(-8 if plan['on_spine'] else config.minimum_window_s)):
                del pool[nid];continue
            if seconds>config.preferred_max_s or (not plan['on_spine'] and seconds<config.preferred_min_s):continue
            metrics={**item['metrics'],'timing':self.timing_score(seconds,plan['on_spine'])}
            value=sum(LEGACY_LOOKAHEAD_WEIGHTS[k]*v*(-1 if k=='detour' else 1) for k,v in metrics.items())
            eligible.append({**item,'metrics':metrics,'score':round(value,5),'decision_seconds':round(seconds)})
        if not eligible:return
        best=max(eligible,key=lambda x:x['score']);nid=best['node_id']
        del pool[nid]
        best['shown_real']=time.time()
        s['recommendations']=[best]
        s.setdefault('discovery_log',{})[nid]={**history_entry(best,'shown',clock),'status':'shown',
                'candidate_found_m':best['detour']['timing']['front_m'],'displayed_m':front,
                'decision_seconds':best['decision_seconds']}


def replay(base,clock,legacy,rows):
    # Exact same initial route, business clock, preferences, candidate corpus
    # and GPS trajectory; only recommendations/exposure histories can diverge.
    s=deepcopy(base)
    _,maps,prototype=make_replay(clock,rows)
    # Isolate all map and semantic call counters from route setup.
    maps.calls=maps.nearby_calls=maps.walk_calls=maps.search_calls=0
    d=LegacyReplay(maps,prototype.ai,prototype.validator) if legacy else prototype
    before=deepcopy(s['versions'])
    exposures={};filter_counts=Counter();batches=0
    start=time.perf_counter()
    for metres in range(50,1751,50):
        set_pose(s,metres,clock.timestamp()+(metres-50)/1.25)
        if s['recommendations']:
            item=s['recommendations'][0];exposures.setdefault(item['poi_id'],deepcopy(item))
        d.schedule(s,visible_ms=15000)
        if d.ready(s,False,business_time(s)) is None:
            snapshot=d.collect(s,False,comparison=legacy)
            if snapshot['status']=='ok':
                batches+=1
                result=d.rank(s,snapshot,'legacy' if legacy else 'hybrid')
                filter_counts.update(x['reason'] for x in result['rejections'])
                d.cache_candidates(s,result)
                d.schedule(s,visible_ms=15000)
        if s['recommendations']:
            item=s['recommendations'][0];exposures.setdefault(item['poi_id'],deepcopy(item))
    assert s['versions']==before, 'Discovery must not mutate the spine'
    items=list(exposures.values())
    return {'algorithm':'legacy' if legacy else 'serendipity_v2',
            'evaluation':evaluation(items,PREFS,d.policy),'batches':batches,
            'map_calls':maps.calls,'nearby_calls':maps.nearby_calls,'walking_calls':maps.walk_calls,
            'brand_search_calls':maps.search_calls,'model_calls':len(s['usage']),
            'local_replay_seconds':round(time.perf_counter()-start,4),'filter_counts':dict(filter_counts),
            'displayed':[{'name':x['row']['name'],'category':x['category'],'rating':x['row'].get('rating'),
                          'brand_category':x['brand']['category'],'extra_minutes':x['detour']['extra_minutes'],
                          'decision_seconds':x.get('decision_seconds'),'score':x['score']} for x in items]}


def recorded_regression():
    """Optional real Amap snapshot from the earlier local acceptance.

    The four recorded rows are all below 3.5, so the new production gate decides
    before any routing or LLM call. Do not copy raw provider payloads to Git.
    """
    path=ROOT/'.runtime/research/mine-live-acceptance.json'
    if not path.exists():return None
    data=json.loads(path.read_text(encoding='utf-8'))
    rows=data['snapshot']['rows']
    old=next((r for r in data['results'] if r['mode']=='hybrid' and r.get('cache_mode')=='cold'),None)
    if old is None:return None
    prefs={'include':['cafe','bookshop','fashion'],'exclude':[],'adjacent':True}
    reasons=[early_value_filter(row,prefs) for row in rows]
    if not all(reason=='rating_below_minimum' for reason in reasons):return None
    return {'basis':'recorded_2026_12_07_Amap_snapshot_same_candidate_gate',
            'candidates':len(rows),'candidate_ratings':sorted(r['rating'] for r in rows),
            'legacy':{'evaluation':evaluation(old['items'],prefs),'map_calls':old['map_calls'],
                      'model_calls':old['model_calls'],'seconds':old['seconds']},
            'serendipity_v2':{'evaluation':evaluation([],prefs),'map_calls_after_recall':0,'model_calls':0,
                              'filter_counts':dict(Counter(reasons))}}


def recorded_cards(db):
    """Explicit opt-in: read only the latest local simulation's shown cards.

    This is a gate replay of old surfaced items, not a reconstruction of the
    full older candidate universe or the new LLM/ETA/path stages. Export only
    aggregate counts, never the actual user's route, GPS fixes or identifiers.
    """
    path=Path(db).resolve()
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        record=conn.execute("""SELECT updated,data FROM lab_tasks
          WHERE json_extract(data,'$.clock.mode')='simulation'
            AND json_type(data,'$.discovery_log')='object'
            AND EXISTS (SELECT 1 FROM json_each(data,'$.discovery_log'))
          ORDER BY updated DESC LIMIT 1""").fetchone()
    if not record:return None
    updated,raw=record
    s=json.loads(raw);prefs=deepcopy(s['preferences'])
    if not prefs.get('include'):prefs['include']=['cafe','bookshop','restaurant']
    reasons=Counter();items=[];unknown=0
    for nid,entry in s['discovery_log'].items():
        n=s['nodes'].get(nid,{})
        rows=n.get('candidates',[])
        row=next((r for r in rows if r.get('poi_id')==n.get('provider_id')),None)
        if not row or not row.get('category') or entry.get('extra_minutes') is None:
            unknown+=1;continue
        extra=entry['extra_minutes']
        parts=score(row,prefs,None,[],extra)
        items.append({**parts,'row':row,'category':row['category'],'detour':{'extra_minutes':extra}})
        rating=rating_of(row)
        if rating is not None and rating<3.5:
            reasons['rating_below_minimum']+=1
        elif parts['brand']['category']=='mass_chain' and not parts['chain_exception_evidence'] and not parts['explicit_brand_request']:
            reasons['mass_chain_without_exception_evidence']+=1
        else:
            # Rule-only version of the remaining value checks. These are not a
            # definitive rejection if new grounded semantic data later exists.
            reasons['rule_only:'+str(value_filter(row,parts,prefs,extra) or 'eligible')]+=1
    return {'basis':'read_only_latest_local_simulation_displayed_card_gate_replay',
            'snapshot_updated_at':updated,'recorded_cards':len(items),'unavailable_rows':unknown,
            'legacy_evaluation':evaluation(items,prefs),'new_gate_counts':dict(reasons),
            'definitive_low_rating_or_ordinary_chain_exclusions':reasons['rating_below_minimum']+reasons['mass_chain_without_exception_evidence']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recorded-card-db',help='Optional read-only local simulation SQLite path; aggregate gate replay only')
    args=parser.parse_args()
    from tests.test_serendipity import replay_rows
    rows=replay_rows()
    results={}
    for label,clock in (('afternoon',DAY),('night',NIGHT)):
        base,_,_=make_replay(clock,rows)
        results[label]=[replay(base,clock,True,rows),replay(base,clock,False,rows)]
    result={'basis':'synthetic_shared_grid_and_deterministic_semantics_no_live_API',
            'candidate_count':len(rows),'trace_samples':35,'start_m':50,'end_m':1750,'speed_m_s':1.25,
            'policy':asdict(DiscoveryPolicy.configured()),'results':results,'recorded_real_regression':recorded_regression()}
    if args.recorded_card_db:result['recorded_user_card_regression']=recorded_cards(args.recorded_card_db)
    output=ROOT/'.runtime/research/serendipity-replay.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
