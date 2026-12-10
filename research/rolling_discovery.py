"""Rolling route coverage and cached, entrance-aware discovery planning.

The older fixed-window WalkDiscovery remains a genuine comparison arm.
This module only plans experiential suggestions; the confirmed spine is immutable.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import time

from .lab_discovery import Discovery, filter_candidate
from .lab_domain import Validator, active_stops, digest, evidence, now, pool_node, update_node
from .lab_maps import ADJACENT, CATEGORY_TYPES, distance
from .mine_walk import WalkDiscovery, business_time, geometry, project, route_point, usable_fix, next_stop, update_progress
from .serendipity import early_value_filter, meal_period, time_context, score, value_filter, references, rerank
from .discovery_bundle import DiscoveryBundleMixin
from src.services.opening_hours import shanghai_time


@dataclass(frozen=True)
class RollingConfig:
    horizon_min_m:int=800
    horizon_max_m:int=1200
    horizon_seconds:int=820
    cell_m:int=400
    refill_below_m:int=400
    corridor_m:int=400
    expanded_corridor_m:int=850
    minimum_pool:int=4
    max_pool:int=32
    catalog_limit:int=300
    search_calls_per_job:int=4
    pages_per_cell:int=2
    detail_checks_per_job:int=2
    api_cooldown_real_s:int=18
    coverage_ttl_real_s:int=1200
    path_ttl_real_s:int=1800
    semantic_ttl_real_s:int=1800
    map_calls_per_job:int=24
    map_calls_per_walk:int=240
    model_calls_per_walk:int=24
    model_calls_per_job:int=2
    direction_change_m:int=65
    deviation_enter_m:int=100
    deviation_exit_m:int=55
    preferred_window_min_s:int=60
    preferred_window_max_s:int=180
    minimum_window_s:int=30
    on_spine_minimum_s:int=20
    urgent_score:float=.75
    urgent_relevance:float=.8
    event_cooldown_s:int=240
    urgent_cooldown_s:int=90
    max_bundle:int=3
    score_delta:float=.08
    visible_base_ms:int=15000
    visible_per_additional_ms:int=5000
    pass_samples:int=2

    def __post_init__(self):
        if not (0<self.refill_below_m<=self.horizon_min_m<=self.horizon_max_m<=2000
                and 150<=self.cell_m<=self.horizon_min_m and 100<=self.corridor_m<=self.expanded_corridor_m<=1500
                and 1<=self.minimum_pool<=self.max_pool<=64 and self.catalog_limit>=self.max_pool
                and 1<=self.search_calls_per_job<=8 and 1<=self.pages_per_cell<=4 and 0<=self.detail_checks_per_job<=4
                and 0<=self.api_cooldown_real_s<=120 and self.map_calls_per_job>=self.search_calls_per_job
                and self.map_calls_per_walk>=self.map_calls_per_job and 1<=self.model_calls_per_job<=2
                and self.model_calls_per_walk>=self.model_calls_per_job
                and 0<self.deviation_exit_m<self.deviation_enter_m and self.direction_change_m>=30
                and 0<self.on_spine_minimum_s<=self.minimum_window_s<=self.preferred_window_min_s<=self.preferred_window_max_s
                and 0<=self.urgent_cooldown_s<=self.event_cooldown_s and 0<=self.score_delta<=1
                and 1<=self.max_bundle<=3 and self.visible_base_ms>=1000 and self.visible_per_additional_ms>=0
                and self.pass_samples>=2 and 0<=self.urgent_score<=1 and 0<=self.urgent_relevance<=1):
            raise ValueError('invalid_rolling_discovery_config')

    @classmethod
    def configured(cls):
        path=Path(__file__).with_name('rolling_discovery.json')
        return cls(**json.loads(path.read_text(encoding='utf-8'))) if path.exists() else cls()


def row_signature(row):
    # Retrieval timestamps, transient score and GPS estimates are not POI changes.
    fields=('poi_id','name','category','typecode','type','location','entry','address','rating',
            'cost','tags','brand','open_status','opentime_today','opentime_week','opening_hours')
    return digest({k:row.get(k) for k in fields})


class BudgetExhausted(ValueError):
    def __init__(self,code='rolling_map_budget_exhausted'):super().__init__(code)


class LimitedMaps:
    """Per-prefetch cap on provider calls (cache hits counted by the provider as 0)."""
    def __init__(self,maps,limit,error_code='rolling_map_budget_exhausted'):
        self.base=maps;self.limit=limit;self.start=maps.calls;self.error_code=error_code
    @property
    def calls(self):return self.base.calls
    @property
    def used(self):return self.calls-self.start
    def __getattr__(self,name):
        fn=getattr(self.base,name)
        if name not in ('nearby','polygon','walk','detail','search','convert','search_around','services','assistant_detail'):
            return fn
        def limited(*args,**kw):
            if self.used>=self.limit:raise BudgetExhausted(self.error_code)
            return fn(*args,**kw)
        return limited


def polyline_length(line):
    return sum(distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]}) for a,b in zip(line,line[1:]))


def corridor_bounds(line,start,end,width):
    """Conservative rectangular polygon per fixed route cell; postfilter exact corridor."""
    points=[route_point(line,start),route_point(line,end)]
    along=0.
    for a,b in zip(line,line[1:]):
        along+=distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]})
        if start<along<end:points.append({'lng':b[0],'lat':b[1]})
    mid=(min(p['lat'] for p in points)+max(p['lat'] for p in points))/2
    dy=width/111195;dx=width/(111195*max(.1,math.cos(math.radians(mid))))
    nw={'lng':round(min(p['lng'] for p in points)-dx,6),'lat':round(max(p['lat'] for p in points)+dy,6),'coordinate_system':'GCJ02'}
    se={'lng':round(max(p['lng'] for p in points)+dx,6),'lat':round(min(p['lat'] for p in points)-dy,6),'coordinate_system':'GCJ02'}
    return [nw,se]


def spine_interval_minutes(s,start,end,direction=1):
    """Time on the *confirmed* polyline interval, using verified leg durations.

    The interval estimate is a proportional segment of real provider paths,
    never a straight-line distance multiplied by an assumed detour factor.
    """
    version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
    if not version:return None
    legs=version['validation']['legs']
    lengths=[];previous=None
    for leg in legs:
        line=leg.get('polyline',[])
        if not line:continue
        if previous:
            gap=distance({'lng':previous[0],'lat':previous[1]},{'lng':line[0][0],'lat':line[0][1]})
            if gap>0:lengths.append((gap,None if gap>8 else 0.))
        length=polyline_length(line);previous=line[-1]
        if length<=0:continue
        minutes=leg.get('minutes') if leg.get('status')=='verified' else None
        # Where Amap provides complete walking steps, preserve their actual
        # speed differences (e.g. crossings). Only partial steps are prorated.
        step_parts=[];step_end=None
        for step in leg.get('steps') or []:
            path=step.get('polyline') or [];seconds=step.get('duration_s')
            if len(path)<2 or not isinstance(seconds,(int,float)) or seconds<0:
                step_parts=[];break
            if step_end and distance({'lng':step_end[0],'lat':step_end[1]},{'lng':path[0][0],'lat':path[0][1]})>8:
                step_parts=[];break
            step_parts.append((polyline_length(path),seconds/60));step_end=path[-1]
        step_m=sum(x[0] for x in step_parts);step_t=sum(x[1] for x in step_parts)
        if minutes is not None and step_m>0 and step_t>0 and abs(step_m-length)<=max(8,length*.03):
            lengths.extend((m*length/step_m,t*minutes/step_t) for m,t in step_parts if m>0)
        else:lengths.append((length,minutes))
    total=sum(x[0] for x in lengths)
    lo,hi=sorted((start,end))
    if direction==-1:lo,hi=total-hi,total-lo
    if lo<-.5 or hi>total+.5:return None
    along=seconds=0.
    for length,minutes in lengths:
        overlap=max(0,min(hi,along+length)-max(lo,along))
        if overlap and minutes is None:return None
        if overlap:seconds+=minutes*overlap/length
        along+=length
    return max(0,seconds)


class RollingWalkDiscovery(DiscoveryBundleMixin,WalkDiscovery):
    VERSION='serendipity_v3'
    def __init__(self,maps,ai,validator,config=None,policy=None,real_clock=None):
        super().__init__(maps,ai,validator,policy=policy)
        self.config=config or RollingConfig.configured()
        self.real_clock=real_clock or time.time

    def interval_minutes(self,s,start,end,direction=1):
        return spine_interval_minutes(s,start,end,direction)

    def discard_legacy_cache(self,s):
        self.state(s);self.expire_old_cards(s)

    def reset_route(self,s):
        for item in list(s.get('recommendations',[]))+list(s.get('discovery_hints',[])):
            self.remove_member(s,item,'route_changed')
        self.sync_context(s)

    def detour(self,s,row,planned=None,**kw):
        # A selected recommendation is recalculated from the *latest* fix to
        # its verified entrance and forward re-entry, not the old probe origin.
        row={**row,'location':row.get('entry') or row['location']}
        front=self.forward_progress(s)
        if planned and next_stop(s) and front is not None and not kw.get('before_next'):
            line,_,total=self.travel_geometry(s);direction=self.state(s)['direction']
            choices=[p for p in self.actual_plans(planned)
                     if p['timing'].get('direction')==direction and p['timing']['turn_m']>=front-20]
            if choices:
                plan=min(choices,key=lambda p:(p['extra_minutes'],-p['timing']['turn_m']))
                _,ends=geometry(s)
                unvisited={x['node_id'] for x in active_stops(s)}-set(s['progress'])
                boundary=min((a if direction==1 else total-a for nid,a in ends
                             if nid in unvisited and (a if direction==1 else total-a)>front+2),default=total)
                reentry_m=min(boundary,max(front,plan['timing']['reentry_m']))
                reentry=route_point(line,reentry_m);origin=s['position']['location'];dest=row['location']
                baseline=self.interval_minutes(s,front,reentry_m,direction)
                if baseline is not None and s['projection']['gap']>max(8,s['position']['accuracy']):
                    link=self.validator.walk(s,origin,route_point(line,front))
                    baseline=baseline+link['minutes'] if link.get('status')=='verified' else None
                a=self.validator.walk(s,origin,dest);b=self.validator.walk(s,dest,reentry)
                if baseline is not None and all(x.get('status')=='verified' and x.get('polyline') for x in (a,b)) and distance(
                        {'lng':a['polyline'][-1][0],'lat':a['polyline'][-1][1]},dest)<=50:
                    return {'status':'verified','origin':origin,'destination':dest,'reentry':reentry,
                            'reentry_node_id':(next_stop(s) or {}).get('node_id'),
                            'baseline_minutes':baseline,'inserted_minutes':a['minutes']+b['minutes'],
                            'extra_minutes':max(0,round(a['minutes']+b['minutes']-baseline,2)),
                            'legs':[a,b],'relation':plan.get('relation','optional_branch')}
        # Past/off-route candidates or functional requests must use a safe
        # current-position path, never an expired estimated shortcut.
        return super().detour(s,row,**kw)

    def state(self,s):
        look=s.setdefault('lookahead',{})
        if look.get('rolling_version')!=3:
            look.clear();look.update(rolling_version=3,direction=1,generation=0,off_route=False)
        for key in ('coverage','catalog','candidates','assessments','semantic_cache','path_cache','detail_cache'):
            look.setdefault(key,{})
        return look

    def preferences(self,s,request_text=''):
        # Preserve the user's actual selection. The old fixed-window arm
        # remains unchanged for historical comparison.
        prefs=Discovery.preferences(self,s,request_text)
        # Nightlife is adjacent to dinner/art, not a mandatory interest.
        return prefs

    def categories(self,prefs):
        # An empty selection means open exploration, not no interest in any
        # place. Continue through the same quality and diversity gates.
        cats=set(prefs['include'] or CATEGORY_TYPES)
        if prefs.get('adjacent'):cats|={x for c in list(cats) for x in ADJACENT.get(c,[])}
        return sorted(cats-set(prefs['exclude']))

    def context_key(self,s):
        look=self.state(s)
        return [s.get('active_version'),s.get('preference_revision',0),look['generation'],look['direction'],look['off_route']]

    def sync_context(self,s):
        """Detect change only after reliable, consistent movement; never reverse the main route."""
        look=self.state(s);clock=business_time(s)
        route=s.get('active_version');pref=s.get('preference_revision',0)
        if look.get('route_version')!=route:
            look.update(route_version=route,preference_revision=pref,direction=1,off_route=False,
                        generation=look['generation']+1,coverage={},candidates={},path_cache={},assessments={})
            for key in ('track','reverse_evidence','deviation_evidence'):look.pop(key,None)
            look['trigger']='route_changed'
        elif look.get('preference_revision')!=pref:
            look.update(preference_revision=pref,generation=look['generation']+1,candidates={},assessments={})
            look['trigger']='preferences_changed'
        period=meal_period(shanghai_time(datetime.fromtimestamp(clock,timezone.utc)))
        if look.get('meal_period') and look['meal_period']!=period:
            look.setdefault('trigger','time_context_changed')
        look['meal_period']=period
        p=s.get('projection');fix=s.get('position')
        if not p or not fix or not usable_fix(s,35) or s.get('branch'):return
        # Hysteresis: two observations several seconds apart; no single GPS jump.
        want_off=p['gap']>self.config.deviation_enter_m if not look['off_route'] else not p['gap']<self.config.deviation_exit_m
        if want_off!=look['off_route']:
            old=look.get('deviation_evidence',{})
            if old.get('want')!=want_off:old={'want':want_off,'count':0,'at':clock-3}
            if clock-old['at']>=3:
                old.update(count=old['count']+1,at=clock)
                look['deviation_evidence']=old
            if old['count']>=2:
                look.update(off_route=want_off,generation=look['generation']+1,candidates={},assessments={})
                look['trigger']='left_corridor' if want_off else 'returned_to_corridor'
                look.pop('deviation_evidence',None)
        else:look.pop('deviation_evidence',None)
        if p['gap']>60:return
        last=look.get('track')
        if not last:
            look['track']={'along':p['along'],'at':clock};return
        delta=p['along']-last['along'];dt=clock-last['at']
        if dt<2 or abs(delta)<max(18,fix['accuracy']*1.3):return
        look['track']={'along':p['along'],'at':clock}
        if abs(delta)>max(80,dt*3.2+fix['accuracy']):return
        sign=1 if delta>0 else -1
        if sign==look['direction']:
            look.pop('reverse_evidence',None);return
        old=look.setdefault('reverse_evidence',{'distance':0.,'count':0})
        old['distance']+=abs(delta);old['count']+=1
        if old['count']>=2 and old['distance']>=self.config.direction_change_m:
            look.update(direction=sign,generation=look['generation']+1,candidates={},assessments={})
            look.pop('reverse_evidence',None);look['trigger']='direction_changed'

    def travel_geometry(self,s):
        line,_=geometry(s)
        if not line:return [],None,0.
        look=self.state(s);p=s.get('projection')
        if not p and s.get('position'):p=project(s['position']['location'],line)
        total=polyline_length(line)
        if look['direction']==-1:line=list(reversed(line))
        front=(p['along'] if look['direction']==1 else max(0,total-p['along'])) if p else None
        return line,front,total

    def forward_progress(self,s):
        p=s.get('projection')
        if not p or not usable_fix(s) or p['gap']>60 or self.state(s)['off_route']:return None
        return self.travel_geometry(s)[1]

    def horizon(self,s):
        c=self.config
        return min(c.horizon_max_m,max(c.horizon_min_m,self.speed(s)*c.horizon_seconds))

    def expanded_width(self,prefs):
        return min(self.policy.corridor(prefs),max(self.config.expanded_corridor_m,
                    self.policy.extended_corridor_m if self.policy.max_detour(prefs)>self.policy.normal_max_minutes else 0))

    def cell_ranges(self,front,end,total):
        step=self.config.cell_m
        index=int(max(0,front)//step)
        out=[]
        while index*step<min(total,end)-1:
            a=index*step;b=min(total,(index+1)*step)
            if b>front:out.append((index,a,b))
            index+=1
        return out

    def coverage_record(self,s,index,width,cats):
        look=self.state(s);real=self.real_clock()
        valid=[x for x in look['coverage'].values() if x.get('route_version')==s['active_version']
               and x.get('direction')==look['direction'] and x.get('cell')==index and x.get('width_m',0)>=width
               and set(cats)<=set(x.get('categories',[])) and x.get('pages',0)>0
               and 0<=real-x.get('real_at',0)<self.config.coverage_ttl_real_s]
        return max(valid,key=lambda x:(x['width_m'],x['pages'])) if valid else None

    def row_geometry(self,s,row,line,front,look=None):
        look=look or self.state(s);key=[s['active_version'],look['direction']]
        record=look['catalog'].get(row['poi_id'])
        anchor=row.get('entry') or row['location']
        if record and record.get('geo_key')==key and record.get('geo'):
            q=record['geo']
        else:
            q=project(anchor,line)
            if record:record.update(geo_key=key,geo=q)
        if not q:return {}
        return {'along_m':q['along'],'gap_m':q['gap'],'front_m':front,'entry':anchor,
                'approx_arrival_minutes':(max(0,q['along']-front)+q['gap'])/self.speed(s)/60}

    def semantic_key(self,row,prefs,context):
        keys=('include','exclude','adjacent','avoid_terms','unresolved_constraints','text','current_need')
        return digest([row_signature(row),{k:prefs.get(k) for k in keys},context.get('meal_period'),context.get('request_text','')])

    def assessment_key(self,s,row,prefs,geo):
        context=time_context(row,prefs,business_time(s),geo.get('approx_arrival_minutes',0))
        return digest([row_signature(row),self.context_key(s),context['meal_period'],context['open_at_arrival'],prefs.get('current_need')])

    def pending_rows(self,s,prefs,line,front,limit_end):
        look=self.state(s);real=self.real_clock();clock=business_time(s)
        pool_by_poi={x['poi_id']:x for x in look['candidates'].values()}
        result=[]
        for rec in look['catalog'].values():
            if real-rec['observed_real']>=self.config.coverage_ttl_real_s:continue
            row=rec['row'];geo=self.row_geometry(s,row,line,front,look)
            if not geo or not front+8<geo['along_m']<=limit_end or geo['gap_m']>self.expanded_width(prefs):continue
            if reason:=filter_candidate(row,s,clock,prefs):
                look.setdefault('recall_filtered',{})[row['poi_id']]={'name':row['name'],'reason':reason}
                continue
            look.get('recall_filtered',{}).pop(row['poi_id'],None)
            current=pool_by_poi.get(row['poi_id'])
            key=self.assessment_key(s,row,prefs,geo)
            if current and current.get('data_signature')==rec['signature'] and current.get('context_key')==self.context_key(s) and current.get('assessment_key')==key and real-current.get('verified_real',0)<self.config.path_ttl_real_s:
                continue
            assessed=look['assessments'].get(row['poi_id'])
            if assessed and assessed.get('key')==key and real<assessed.get('until_real',0):continue
            result.append(deepcopy(row))
        return result

    def plan_search(self,s,prefs=None):
        """Compute a bounded job from coverage deficit, pool deficit or context change."""
        look=self.state(s);prefs=prefs or self.preferences(s);cats=self.categories(prefs)
        line,front,total=self.travel_geometry(s)
        if front is None or not cats or total-front<15:return None
        end=min(total,front+self.horizon(s))
        ranges=self.cell_ranges(front,end,total)
        covered=front;missing=[]
        for index,a,b in ranges:
            hit=self.coverage_record(s,index,self.config.corridor_m,cats)
            if not hit:missing.append((index,a,b))
            elif a<=covered+.5:covered=max(covered,b)
        pending=self.pending_rows(s,prefs,line,front,end) if not look['off_route'] else []
        pooled={x['poi_id'] for x in look['candidates'].values()}
        recheck=any(r['poi_id'] in pooled for r in pending)
        current=sum(1 for x in look['candidates'].values()
                    if x.get('context_key')==self.context_key(s) and self.real_clock()-x.get('verified_real',0)<self.config.path_ttl_real_s)
        trigger=look.get('trigger')
        queries=[]
        def query(cell,width,categories,page=1,local=False):
            index,a,b=cell
            bounds=corridor_bounds(line,a,b,width)
            if local:
                p=s['position']['location'];dy=width/111195;dx=width/(111195*math.cos(math.radians(p['lat'])))
                bounds=[{**p,'lng':round(p['lng']-dx,6),'lat':round(p['lat']+dy,6)},
                        {**p,'lng':round(p['lng']+dx,6),'lat':round(p['lat']-dy,6)}]
            return {'cell':index,'start_m':a,'end_m':b,'width_m':width,'categories':list(categories),
                    'page':page,'bounds':bounds,'local':local}
        # Stable, route-distance cells make overlap reuse deterministic.
        if look['off_route']:
            if trigger=='left_corridor' or not look.get('off_route_search'):
                queries=[query((-1,front,front),self.config.corridor_m,cats,local=True)]
            elif distance(look['off_route_search']['location'],s['position']['location'])>=self.config.corridor_m/2:
                queries=[query((-1,front,front),self.config.corridor_m,cats,local=True)]
            else:return None
            reason='off_route_recall'
        elif missing and (covered-front<self.config.refill_below_m or current<self.config.minimum_pool or trigger):
            queries=[query(cell,self.config.corridor_m,cats) for cell in missing]
            reason=trigger or ('coverage_below_threshold' if covered-front<self.config.refill_below_m else 'pool_low')
        elif pending and (current<self.config.minimum_pool or trigger or recheck):
            reason=trigger or 'cached_candidates_pending'
        elif current<self.config.minimum_pool:
            # Dense cells get one extra page; then widen only unsearched cells.
            for cell in ranges:
                hit=self.coverage_record(s,cell[0],self.config.corridor_m,cats)
                if hit and hit.get('saturated') and hit['method']=='polygon' and hit['pages']<self.config.pages_per_cell and self.real_clock()>=look.get('polygon_retry_real',0):
                    queries.append(query(cell,hit['width_m'],hit['categories'],hit['pages']+1))
            if not queries:
                # A saturated mixed-category polygon can hide niche shops.
                # Split only after its second page, and remember each subset.
                for cell in ranges:
                    hit=self.coverage_record(s,cell[0],self.config.corridor_m,cats)
                    if not hit or not hit.get('saturated') or len(cats)<=3:continue
                    for i in range(0,len(cats),3):
                        group=cats[i:i+3]
                        if any(r['cell']==cell[0] and r['direction']==look['direction'] and
                               r['route_version']==s['active_version'] and r['width_m']>=hit['width_m'] and
                               set(r['categories'])==set(group) and self.real_clock()-r['real_at']<self.config.coverage_ttl_real_s
                               for r in look['coverage'].values()):continue
                        queries.append(query(cell,hit['width_m'],group))
            if not queries:
                width=self.expanded_width(prefs)
                for cell in ranges:
                    if not self.coverage_record(s,cell[0],width,cats):
                        queries.append(query(cell,width,cats))
            reason='pool_low_expand_or_paginate'
        else:reason='coverage_sufficient'
        if not queries and not pending:return None
        if not queries and current>=self.config.minimum_pool and not trigger and not recheck:return None
        return {'reason':reason,'front_m':front,'end_m':end,'coverage_ahead_m':round(max(0,covered-front),1),
                'pool_count':current,'pending_count':len(pending),'queries':queries[:self.config.search_calls_per_job],
                'categories':cats,'context_key':self.context_key(s)}

    def ready(self,s,manual,clock):
        if manual:return Discovery.ready(self,s,True,clock)
        if s.get('branch'):return 'branch_active'
        if s.get('route_completion'):return 'route_finished'
        if not s.get('position'):return 'location_required'
        if not s.get('active_version'):return 'confirmed_route_required'
        if not s.get('active_discovery'):return 'disabled'
        if not usable_fix(s):return 'gps_accuracy_low'
        if s.get('visit_state') in ('eating','area_exploration','heading_to_discovery'):return 'activity_paused'
        if s.get('discovery_paused_ui'):return 'interaction_paused'
        self.sync_context(s)
        if s.get('motion',{}).get('status')=='stationary' and not self.state(s).get('trigger'):return 'stationary'
        budget=s.get('discovery_api_budget',{})
        if budget.get('map_calls',0)>=self.config.map_calls_per_walk:return 'api_budget_exhausted'
        if self.real_clock()-budget.get('last_job_real',-1e12)<self.config.api_cooldown_real_s:return 'api_cooldown'
        version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
        if version and not version['validation']['passed'] and s.get('classic_trip_id'):return None
        if not s.get('projection'):return 'motion_uncertain'
        plan=self.plan_search(s)
        if not plan:return 'coverage_sufficient'
        return None

    def store_rows(self,s,rows):
        look=self.state(s);real=self.real_clock()
        for row in rows:
            if not row.get('poi_id') or not row.get('location') or not row.get('name'):continue
            hit=look['detail_cache'].get(row['poi_id'])
            if hit and real-hit['real_at']<self.config.coverage_ttl_real_s and hit.get('value'):
                row=self.merge_detail(row,hit['value'])
            pid=row['poi_id'];sig=row_signature(row)
            old=look['catalog'].get(pid,{})
            if old.get('signature')==sig:
                old.update(row=deepcopy(row),observed_real=real)
            else:
                look['catalog'][pid]={'row':deepcopy(row),'signature':sig,'observed_real':real}
                look['assessments'].pop(pid,None)
                for nid,item in list(look['candidates'].items()):
                    if item['poi_id']==pid:del look['candidates'][nid]
        if len(look['catalog'])>self.config.catalog_limit:
            line,front,_=self.travel_geometry(s)
            protected={x['poi_id'] for x in look['candidates'].values()}
            def priority(rec):
                geo=self.row_geometry(s,rec['row'],line,front) if line and front is not None else {}
                along=geo.get('along_m',-1e6)
                return (rec['row']['poi_id'] in protected,along>=front-50 if front is not None else True,-abs(along-(front or 0)),rec['observed_real'])
            keep=sorted(look['catalog'].values(),key=priority,reverse=True)[:self.config.catalog_limit]
            look['catalog']={x['row']['poi_id']:x for x in keep}
            look['assessments']={k:v for k,v in look['assessments'].items() if k in look['catalog']}
            look['recall_filtered']={k:v for k,v in look.get('recall_filtered',{}).items() if k in look['catalog']}

    @staticmethod
    def merge_detail(row,detail):
        if (detail.get('poi_id')!=row['poi_id'] or detail.get('name')!=row['name'] or not detail.get('location')
                or distance(row['location'],detail['location'])>100):return row
        fields=('entry','rating','cost','opening_hours','opentime_today','opentime_week','photo','tags','brand','address')
        return {**row,**{k:detail[k] for k in fields if row.get(k) in (None,'',[]) and detail.get(k) not in (None,'',[])}}

    def enrich_pending(self,s,rows,prefs):
        if not hasattr(self.maps,'detail') or not self.config.detail_checks_per_job:return rows
        look=self.state(s);cache=look['detail_cache'];real=self.real_clock();clock=business_time(s)
        candidates=[]
        for row in rows:
            hit=cache.get(row['poi_id'])
            if hit and real-hit['real_at']<self.config.coverage_ttl_real_s:continue
            if early_value_filter(row,prefs,self.policy):continue
            if row.get('entry') and row.get('opening_hours') and row.get('tags'):continue
            geo=self.row_geometry(s,row,*self.travel_geometry(s)[:2])
            context=time_context(row,prefs,clock,geo.get('approx_arrival_minutes',0))
            parts=score(row,prefs,None,[],2*geo.get('gap_m',0)/75,policy=self.policy,context=context)
            candidates.append((parts['score']-parts.get('brand_penalty',0),row))
        for _,row in sorted(candidates,key=lambda x:-x[0])[:self.config.detail_checks_per_job]:
            try:detail=self.maps.detail(row['poi_id'])
            except Exception:detail=None
            cache[row['poi_id']]={'real_at':real,'value':detail}
            if detail:self.store_rows(s,[self.merge_detail(row,detail)])
        if len(cache)>self.config.catalog_limit:look['detail_cache']=dict(list(cache.items())[-self.config.catalog_limit:])
        return [deepcopy(look['catalog'].get(r['poi_id'],{}).get('row',r)) for r in rows]

    def fetch_candidates(self,s,cats,manual):
        if manual:return super().fetch_candidates(s,cats,True)
        look=self.state(s);plan=self.plan_search(s,s['preferences'])
        if not plan:return []
        line,front,total=self.travel_geometry(s);real=self.real_clock()
        queries=[];raw_count=0;calls=0
        polygon_allowed=hasattr(self.maps,'polygon') and real>=look.get('polygon_retry_real',0)
        for query in plan['queries']:
            if calls>=self.config.search_calls_per_job:break
            method='polygon'
            try:
                if not polygon_allowed:raise ValueError('polygon_unavailable')
                calls+=1;rows=self.maps.polygon(query['bounds'],query['categories'],query['page'])
            except BudgetExhausted:break
            except ValueError as exc:
                if str(exc)!='polygon_unavailable':raise
                polygon_allowed=False;look['polygon_retry_real']=real+300
                if calls>=self.config.search_calls_per_job:
                    queries.append({**query,'status':'polygon_unavailable'});break
                # Bounded fallback; same geometric corridor still postfiltered.
                a,b=query['bounds'];center={'lng':(a['lng']+b['lng'])/2,'lat':(a['lat']+b['lat'])/2,'coordinate_system':'GCJ02'}
                radius=max(100,int(math.ceil(distance(a,b)/2)))
                method='around_fallback'
                if query['page']>1:
                    queries.append({**query,'status':'pagination_unavailable'});continue
                try:calls+=1;rows=self.maps.nearby(center,query['categories'],radius)
                except BudgetExhausted:break
                except ValueError as error:
                    if str(error)!='nearby_unavailable':raise
                    queries.append({**query,'status':'nearby_unavailable'});continue
            raw_count+=len(rows);self.store_rows(s,rows)
            key=digest([s['active_version'],look['direction'],query['cell'],query['width_m'],query['categories']])
            record={**query,'route_version':s['active_version'],'direction':look['direction'],'real_at':real,
                    'pages':query['page'],'saturated':len(rows)>=25,'method':method,'count':len(rows)}
            if query['local']:look['off_route_search']={'location':deepcopy(s['position']['location']),'real_at':real}
            else:look['coverage'][key]=record
            queries.append({**record,'status':'ok'})
        look['coverage']={k:v for k,v in look['coverage'].items() if real-v['real_at']<self.config.coverage_ttl_real_s}
        # Old cells can remain cached for returning/reverse walks, but bounded.
        if len(look['coverage'])>80:look['coverage']=dict(list(look['coverage'].items())[-80:])
        end=plan['end_m'];covered=front
        for cell in self.cell_ranges(front,end,total):
            if cell[1]<=covered+.5 and self.coverage_record(s,cell[0],self.config.corridor_m,cats):covered=cell[2]
            else:break
        look['search']={**plan,'queries':queries,'coverage_ahead_m':round(max(0,covered-front),1),
                        'new_raw_rows':raw_count,'horizon_m':end-front,'corridor_m':self.expanded_width(s['preferences']),
                        'searched_ranges':[{'cell':x['cell'],'start_m':x['start_m'],'end_m':x['end_m'],'width_m':x['width_m'],'pages':x['pages']} for x in look['coverage'].values() if x['direction']==look['direction']],
                        'at':business_time(s)}
        look.pop('trigger',None)
        if look['off_route']:return []
        pending=self.pending_rows(s,s['preferences'],line,front,end)
        if queries and not any(x.get('status')=='ok' for x in queries) and not pending:
            raise ValueError('nearby_unavailable')
        return self.enrich_pending(s,pending,s['preferences'])

    def recall_geometry(self,s,rows,lookahead):
        if not lookahead:return super().recall_geometry(s,rows,False)
        geo=Discovery.recall_geometry(self,s,rows,lookahead)
        line,front,total=self.travel_geometry(s)
        if front is None:return geo
        end=min(total,front+self.horizon(s))
        for row in rows:
            if not row.get('location'):continue
            ctx=self.row_geometry(s,row,line,front)
            if not ctx:continue
            geo[row['poi_id']].update(ctx)
            if not front+8<ctx['along_m']<=end:geo[row['poi_id']]['recall_reason']='not_in_forward_horizon'
            elif ctx['gap_m']>self.expanded_width(s['preferences']):geo[row['poi_id']]['recall_reason']='outside_exploration_corridor'
            # Historical rank arm uses the original, narrow geometry.
            geo[row['poi_id']]['legacy_recall']=front+10<ctx['along_m']<=front+500 and ctx['gap_m']<=180
        return geo

    def collect(self,s,manual=False,*,lookahead=None,comparison=False,request_text=''):
        if manual and not (comparison or lookahead):
            return Discovery.collect(self,s,True,lookahead=False,comparison=False,request_text=request_text)
        self.sync_context(s)
        value=Discovery.collect(self,s,manual,lookahead=True,comparison=comparison,request_text=request_text)
        if value['status']=='ok':value['rolling']=True
        return value

    def shortlist(self,rows,priority,limit):
        if len(rows)<=limit:return super().shortlist(rows,priority,limit)
        # Reserve a contender in the next few minutes; a high-scoring far
        # candidate must not repeatedly displace an earlier decision window.
        near=[r for r in rows if 0<(r.get('route_context',{}).get('along_m',1e9)-r.get('route_context',{}).get('front_m',0))<420]
        first=sorted(near,key=lambda r:-priority[r['poi_id']])[:min(2,max(1,limit//2))]
        other=super().shortlist([r for r in rows if r not in first],priority,max(0,limit-len(first))) if limit>len(first) else []
        return first+other

    def timing_score(self,seconds,on_spine=False):
        c=self.config;low,high=c.preferred_window_min_s,c.preferred_window_max_s
        if low<=seconds<=high:return 1.
        if seconds<low:return max(0.,seconds/low)
        return max(0.,1-(seconds-high)/max(1,c.horizon_seconds-high))

    def semantic_batch(self,s,ai_view,rows,snapshot):
        if not snapshot.get('rolling') or ai_view.get('_legacy_discovery'):
            return super().semantic_batch(s,ai_view,rows,snapshot)
        look=self.state(s);cache=look['semantic_cache'];real=self.real_clock();out={};pending=[]
        keys={}
        for row in rows:
            key=self.semantic_key(row,ai_view['preferences'],row.get('estimated_context',{}));keys[row['node_id']]=key
            hit=cache.get(key)
            if hit and real-hit['real_at']<self.config.semantic_ttl_real_s:
                if hit['value']:
                    out[row['node_id']]={**deepcopy(hit['value']),'node_id':row['node_id'],'poi_id':row['poi_id'],'evidence_refs':row['evidence_refs']}
            else:pending.append(row)
        left=snapshot.get('model_allowance',self.config.model_calls_per_job)
        if pending and left>0:
            ai_view['_semantic_max_attempts']=left
            try:
                values=self.ai.semantic(ai_view,pending)
            except Exception:
                # Failed calls are separately charged; no fabricated semantics.
                for row in pending:cache[keys[row['node_id']]]={'value':None,'real_at':real-self.config.semantic_ttl_real_s+120}
                snapshot['semantic_degraded']=True
            else:
                for row in pending:
                    value=values.get(row['node_id'])
                    cache[keys[row['node_id']]]={'value':deepcopy(value),'real_at':real}
                    if value:out[row['node_id']]=value
        if len(cache)>self.config.catalog_limit*2:
            look['semantic_cache']=dict(list(cache.items())[-self.config.catalog_limit*2:])
        snapshot['semantic_cache_hits']=len(rows)-len(pending)
        snapshot['semantic_new_candidates']=len(pending) if left>0 else 0
        return out

    def opportunity(self,s,row,corridor=None):
        # Explicit branches still use the original geometry when no rolling
        # projection exists (e.g. a direct place query from the assistant).
        if not s.get('projection'):return super().opportunity(s,row,corridor)
        line,front,total=self.travel_geometry(s)
        if front is None or not usable_fix(s) or self.state(s)['off_route'] or s['projection']['gap']>60:return None
        p=project(s['position']['location'],line);candidate=project(row.get('entry') or row['location'],line)
        if not candidate or candidate['gap']>(corridor or self.expanded_width(self.preferences(s))) or candidate['along']<=front+8:return None
        return line,p,candidate,front

    def _path_plan(self,s,row,line,origin_m,reentry_m,goal,front):
        dest=row.get('entry') or row['location']
        origin=route_point(line,origin_m);reentry=route_point(line,reentry_m)
        direction=self.state(s)['direction']
        baseline=spine_interval_minutes(s,origin_m,reentry_m,direction)
        if baseline is None:return None
        a=self.validator.walk(s,origin,dest);b=self.validator.walk(s,dest,reentry)
        if any(x.get('status')!='verified' or not x.get('polyline') for x in (a,b)):return None
        if any(distance({'lng':leg['polyline'][-1][0],'lat':leg['polyline'][-1][1]},target)>50 for leg,target in ((a,dest),(b,reentry))):return None
        # Never plan an unexpected reverse trip as the price of a forward discovery.
        if any(q and q['gap']<25 and q['along']<origin_m-25 for leg in (a,b) for lng,lat in leg['polyline'] if (q:=project({'lng':lng,'lat':lat},line))):return None
        entry=project(dest,line);on_spine=entry['gap']<=18
        turn=origin_m;left=False;off_m=0.
        for u,v in zip(a['polyline'],a['polyline'][1:]):
            middle={'lng':(u[0]+v[0])/2,'lat':(u[1]+v[1])/2}
            q=project(middle,line);end=project({'lng':v[0],'lat':v[1]},line)
            if q and q['gap']>25:off_m+=distance({'lng':u[0],'lat':u[1]},{'lng':v[0],'lat':v[1]})
            if not left:
                if end and end['gap']<=24:turn=max(turn,end['along'])
                else:left=True
        if on_spine:turn=entry['along']
        # If a provider segment has only two vertices, estimate its off-spine
        # component from the verified entry; this is not a fabricated road name.
        off_m=max(off_m,entry['gap'] if left else 0.)
        main_roads={road for v in s['versions'] if v['id']==s['active_version'] for leg in v['validation']['legs'] for road in leg.get('roads',[]) if road}
        roads=set(a.get('roads',[]))
        access={'verified':True,'entry_gap_m':round(entry['gap'],1),'off_spine_m':round(off_m,1),
                'side_street':bool(off_m>35 and roads and main_roads and roads-main_roads),
                'entry_basis':'provider_entrance' if row.get('entry') else 'verified_walking_endpoint'}
        timing={'turn_m':round(turn,1),'poi_along_m':round(goal,1),'front_m':round(front,1),
                'probe_origin_m':origin_m,'reentry_m':reentry_m,'direction':direction,'on_spine':on_spine,
                'decision_seconds':round((turn-front)/self.speed(s)),
                'ideal_window_s':[self.config.preferred_window_min_s,self.config.preferred_window_max_s],
                'latest_window_s':self.config.on_spine_minimum_s if on_spine else self.config.minimum_window_s}
        return {'status':'verified','extra_minutes':max(0,round(a['minutes']+b['minutes']-baseline,2)),
                'baseline_minutes':baseline,'baseline_basis':'confirmed_spine_segment_duration','inserted_minutes':a['minutes']+b['minutes'],
                'origin':origin,'reentry':reentry,'destination':dest,'reentry_node_id':(next_stop(s) or {}).get('node_id'),
                'legs':[a,b],'relation':'on_spine' if on_spine else 'optional_branch','timing':timing,'access_geometry':access}

    def choose_path(self,s,plans,front):
        possible=[x for x in plans if x['timing']['turn_m']>front+max(5,self.speed(s)*8)]
        if not possible:return None
        best=min(possible,key=lambda x:(x['extra_minutes'],-x['timing']['turn_m']))
        return {**deepcopy(best),'alternatives':deepcopy(plans),'timing_score':self.timing_score((best['timing']['turn_m']-front)/self.speed(s),best['timing']['on_spine']),
                'timing':{**best['timing'],'front_m':front,'decision_seconds':round((best['timing']['turn_m']-front)/self.speed(s)),
                          'cost_curve':[{'departure_m':x['timing']['turn_m'],'probe_origin_m':x['timing']['probe_origin_m'],'extra_minutes':x['extra_minutes'],'reentry_m':x['timing']['reentry_m']} for x in plans]}}

    def candidate_detour(self,s,row,snapshot):
        if not snapshot.get('rolling') or snapshot.get('legacy'):
            return super().candidate_detour(s,row,snapshot)
        opportunity=self.opportunity(s,row,self.expanded_width(snapshot.get('preferences') or self.preferences(s)))
        if not opportunity:return {'status':'not_ahead'}
        line,_,q,front=opportunity;goal=q['along'];total=polyline_length(line)
        look=self.state(s);real=self.real_clock();key=digest([s['active_version'],look['direction'],row['poi_id'],row.get('entry') or row['location']])
        old=look['path_cache'].get(key)
        if old and real-old['real_at']<self.config.path_ttl_real_s:
            result=self.choose_path(s,old['plans'],front)
            if result:return result
            return {'status':'decision_window_passed'}
        if not next_stop(s):return {'status':'walk_finished'}
        # Probe from distinct approach points. A second approach may leave the
        # main street later, through a different actual road connection.
        early=max(100,min(250,q['gap']*.55))
        offsets=(45,) if q['gap']<=18 else (early,25)
        plans=[]
        _,ends=geometry(s)
        future=[a for nid,a in ends if nid and nid not in s['progress']]
        if look['direction']==-1:future=[total-a for a in future]
        try:
            for offset in offsets:
                origin_m=max(front,goal-offset)
                # Re-entry keeps all still-unvisited original nodes after the departure.
                boundary=min((a for a in future if a>origin_m+2),default=total)
                reentry_m=min(total,boundary,max(origin_m,goal+min(70,q['gap']*.20)))
                if reentry_m<origin_m:continue
                plan=self._path_plan(s,row,line,origin_m,reentry_m,goal,front)
                if plan and plan['timing']['turn_m']>front+6:
                    if all(abs(p['timing']['turn_m']-plan['timing']['turn_m'])>12 or abs(p['extra_minutes']-plan['extra_minutes'])>.5 for p in plans):
                        plans.append(plan)
        except BudgetExhausted:
            if not plans:return {'status':'rolling_map_budget_exhausted'}
        if not plans:return {'status':'no_decision_window_or_path'}
        dest=row.get('entry') or row['location']
        node=pool_node(s,row['node_id'])
        if node['status']!='verified' or node['spatial'].get('entry')!=dest:
            node['spatial'].update(entry=dest,entry_basis=plans[0]['access_geometry']['entry_basis'])
            node['source_refs'].append(evidence(s,json.dumps({'verified_paths':plans},ensure_ascii=False),'amap_walking','objective'))
            update_node(s,node,'verified')
        node['valid_until']=(datetime.now(timezone.utc)+timedelta(seconds=self.config.path_ttl_real_s)).isoformat()
        look['path_cache'][key]={'plans':deepcopy(plans),'real_at':real}
        if len(look['path_cache'])>self.config.catalog_limit:look['path_cache']=dict(list(look['path_cache'].items())[-self.config.catalog_limit:])
        return self.choose_path(s,plans,front) or {'status':'decision_window_passed'}

    def rank(self,s,snapshot,mode='hybrid'):
        result=super().rank(s,snapshot,mode)
        if mode=='legacy' or not snapshot.get('rolling'):
            if mode!='legacy':
                for item in result['all_scores']+result['items']:item['algorithm']=self.VERSION
                result['algorithm']=self.VERSION
            return result
        look=self.state(s);line,front,total=self.travel_geometry(s);prefs=snapshot['preferences'];real=self.real_clock()
        reasons={r['poi_id']:r['reason'] for r in result['rejections']}
        qualified={x['poi_id'] for x in result['all_scores']}
        attempts={r['poi_id'] for r in snapshot.get('candidate_diagnostics',[]) if r['reason']!='recall_budget'}
        for pid in attempts:
            rec=look['catalog'].get(pid)
            if not rec:continue
            reason=reasons.get(pid,'eligible' if pid in qualified else 'unassessed')
            if reason in ('recall_budget','walking_verification_budget','rolling_map_budget_exhausted','unassessed'):continue
            geo=self.row_geometry(s,rec['row'],line,front)
            retry=120 if reason in ('walking_unknown','no_decision_window_or_path','not_ahead') else self.config.coverage_ttl_real_s
            look['assessments'][pid]={'key':self.assessment_key(s,rec['row'],prefs,geo),'reason':reason,'until_real':real+retry}
        for item in result['all_scores']+result['items']:
            item.update(algorithm=self.VERSION,data_signature=row_signature(item['row']),context_key=self.context_key(s),verified_real=real,
                        assessment_key=self.assessment_key(s,item['row'],prefs,self.row_geometry(s,item['row'],line,front)))
        result.update(algorithm=self.VERSION,semantic_cache_hits=snapshot.get('semantic_cache_hits',0),
                      semantic_new_candidates=snapshot.get('semantic_new_candidates',0))
        if snapshot.get('semantic_degraded'):result['degraded']='semantic_unavailable_rule_fallback'
        return result

    def cache_candidates(self,s,result):
        look=self.state(s);pool=look['candidates'];front=self.travel_geometry(s)[1] or 0.
        for item in result['all_scores']:
            if item['detour'].get('timing') and item.get('algorithm')==self.VERSION:
                pool[item['node_id']]={**item,'searched_at':business_time(s),'route_version':s['active_version'],'preference_revision':s['preference_revision']}
        if len(pool)>self.config.max_pool:
            keep=sorted(pool.values(),key=lambda x:(x['detour']['timing']['turn_m']>=front,x['score'],-abs(x['detour']['timing']['turn_m']-front)),reverse=True)[:self.config.max_pool]
            look['candidates']={x['node_id']:x for x in keep}
        s['trace'].append({'stage':'rolling_prefetch','search':deepcopy(look.get('search')),
                           'pool_count':len(look['candidates']),'candidate_evaluations':result['candidate_evaluations'],
                           'rejections':result['rejections'],'map_calls':result['map_calls'],'model_calls':result['model_calls']})

    def prefetch(self,s):
        """Finite external work. The caller owns a private task snapshot."""
        self.sync_context(s)
        c=self.config;budget=s.setdefault('discovery_api_budget',{})
        start=self.real_clock();before_usage=len(s['usage'])
        allowance=min(c.map_calls_per_job,max(0,c.map_calls_per_walk-budget.get('map_calls',0)))
        model_allowance=min(c.model_calls_per_job,max(0,c.model_calls_per_walk-budget.get('model_calls',0)))
        limited=LimitedMaps(self.maps,allowance)
        child=RollingWalkDiscovery(limited,self.ai,Validator(limited),c,self.policy,self.real_clock)
        result=None;error=None
        try:
            if allowance:
                version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
                if version and not version['validation']['passed'] and s.get('classic_trip_id'):
                    validated=child.validator.validate(s,version['stops'])
                    if validated['passed']:
                        version['validation']=validated
                        s.pop('projection',None);s.pop('route_fix',None);s['spine_progress_m']=0.
                        update_progress(s)
                    else:
                        error='main_route_geometry_unverified'
                    # Merge verified geometry before prefetching POIs so a GPS
                    # job never projects onto a different route snapshot.
                    return None
                snap=child.collect(s,False);s['last_snapshot']=snap
                if snap['status']=='ok':
                    snap['model_allowance']=model_allowance
                    result=child.rank(s,snap,'hybrid');s['last_ranking']=result
                    child.cache_candidates(s,result)
        except BudgetExhausted:error='rolling_map_budget_exhausted'
        except ValueError as exc:error=str(exc)[:120]
        finally:
            model_calls=len(s['usage'])-before_usage
            budget.update(map_calls=budget.get('map_calls',0)+limited.used,model_calls=budget.get('model_calls',0)+model_calls,last_job_real=start)
            stats={'map_calls':limited.used,'model_calls':model_calls,'seconds':round(max(0,self.real_clock()-start),3),
                   'model_limit_reached':model_allowance==0,'error':error,'started_real':start}
            s.setdefault('discovery_jobs',[]).append(stats);s['discovery_jobs']=s['discovery_jobs'][-80:]
        return result
