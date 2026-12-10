"""Independent V2 / V3 diagnostics on a single frozen, bounded POI corpus."""
from copy import deepcopy
import time

from .lab_domain import Validator, uid
from .lab_maps import distance
from .mine_walk import WalkDiscovery, business_time, geometry, project, usable_fix
from .rolling_discovery import RollingWalkDiscovery
from .serendipity import evaluation


class FrozenRecallMaps:
    """Replay provider queries against shared captured data; count virtual
    recall separately from actual walking/detail/brand provider calls.
    """
    def __init__(self,provider,rows):
        self.provider=provider;self.rows=deepcopy(rows)
        self.start=provider.calls;self.recall_calls=0;self.polygon_calls=0;self.nearby_calls=0

    @property
    def calls(self):return self.recall_calls+self.provider.calls-self.start

    def nearby(self,origin,categories,radius):
        self.recall_calls+=1;self.nearby_calls+=1
        return deepcopy(sorted((r for r in self.rows if r['category'] in categories and
                                distance(origin,r['location'])<=radius),
                               key=lambda r:(distance(origin,r['location']),r['poi_id']))[:25])

    def polygon(self,bounds,categories,page=1):
        self.recall_calls+=1;self.polygon_calls+=1
        nw,se=bounds
        center={'lng':(nw['lng']+se['lng'])/2,'lat':(nw['lat']+se['lat'])/2}
        found=sorted((r for r in self.rows if r['category'] in categories
                      and nw['lng']<=r['location']['lng']<=se['lng']
                      and se['lat']<=r['location']['lat']<=nw['lat']),
                     key=lambda r:(distance(center,r['location']),r['poi_id']))
        return deepcopy(found[(page-1)*25:page*25])

    def __getattr__(self,name):return getattr(self.provider,name)


def comparison_view(s,warm):
    view=deepcopy(s)
    view.update(lookahead={},last_discovery=None,discovery_api_budget={},recommendations=[],
                discovery_bundle=None,discovery_events={},discovery_hints=[],discovery_paused_ui=False,
                cooldown_until=0,branch=None,active_discovery=True)
    view.pop('last_discovery_event_at',None)
    if not warm:view['walking_cache']={}
    if view.get('position'):
        view['projection']=project(view['position']['location'],geometry(view)[0])
        view['motion']={'status':'moving','speed':s.get('motion',{}).get('speed') or 1.22}
        view['visit_state']='walking'
    return view


def compare_at_pose(lab,s,args):
    """Read-only diagnostic of the current pose, not a claim of live A/B trials."""
    d=lab.discovery;warm=args.get('cache_mode','warm')=='warm'
    if not usable_fix(s) or len(geometry(s)[0])<2:
        raise ValueError('location_and_confirmed_geometry_required')
    common=comparison_view(s,warm)
    enabled=getattr(lab.maps,'cache_enabled',True)
    before=lab.maps.calls;started=time.monotonic()
    try:
        if not warm:lab.maps.cache_enabled=False
        collector=RollingWalkDiscovery(lab.maps,lab.ai,Validator(lab.maps),d.config,d.policy,d.real_clock)
        snapshot=collector.collect(common,True,comparison=True)
        if snapshot['status']!='ok':raise ValueError(snapshot['status'])
        rows=[r['row'] for r in collector.state(common)['catalog'].values()]
        common_calls=lab.maps.calls-before;common_seconds=time.monotonic()-started
        results=[];warmup_calls=0
        for rolling in (False,True):
            view=comparison_view(s,warm);maps=FrozenRecallMaps(lab.maps,rows)
            validator=Validator(maps)
            arm=(RollingWalkDiscovery(maps,lab.ai,validator,d.config,d.policy,d.real_clock)
                 if rolling else WalkDiscovery(maps,lab.ai,validator,policy=d.policy))
            shot=arm.collect(view,True,lookahead=True)
            if shot['status']!='ok':
                results.append({'algorithm':'serendipity_v3' if rolling else 'serendipity_v2',
                                'mode':'hybrid','items':[],'rejections':[],'status':shot['status']})
                continue
            if warm:
                initial=lab.maps.calls
                for row in shot['rows'][:arm.policy.fallback_path_limit]:
                    arm.candidate_detour(view,row,shot)
                warmup_calls+=lab.maps.calls-initial
            start_calls=lab.maps.calls;before_usage=len(view['usage'])
            rank=arm.rank(view,shot,'hybrid')
            rank['ranked_opportunities']=deepcopy(rank['items'])
            rank['ranked_evaluation']=rank['evaluation']
            arm.cache_candidates(view,rank);arm.schedule(view)
            rank['items']=deepcopy(view['recommendations'])
            rank['evaluation']=evaluation(rank['items'],shot['preferences'],arm.policy)
            rank.update(cache_mode=args.get('cache_mode','warm'),simulated_recall_queries=maps.recall_calls,
                        actual_ranking_map_calls=lab.maps.calls-start_calls,recall_count=shot['recall_count'],
                        current_window_only=True,scheduling=view.get('lookahead',{}).get('last_schedule'))
            results.append(rank)
            s['usage'].extend(view['usage'][before_usage:])
            s['evidence'].update({k:v for k,v in view['evidence'].items() if k not in s['evidence']})
        s['evidence'].update({k:v for k,v in common['evidence'].items() if k not in s['evidence']})
        s['comparisons'].append({'id':uid('comparison'),'snapshot':snapshot,'results':results,'feedback':[],
            'suite':'rolling_v2_v3','cache_mode':args.get('cache_mode','warm'),'warmup_map_calls':warmup_calls,
            'common_recall_map_calls':common_calls,'common_recall_seconds':round(common_seconds,3),
            'common_corpus_count':len(rows),'business_clock':business_time(s),
            'comparison_basis':'same_bounded_poi_corpus_independent_v2_v3_recall_rank_and_current_window',
            'limitations':['virtual_recall_queries_not_provider_billing','current_pose_not_continuous_replay']})
        s['comparisons']=s['comparisons'][-20:]
    finally:lab.maps.cache_enabled=enabled
