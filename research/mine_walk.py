"""Free-walk progress, optional branches and a business clock independent of API time."""
from dataclasses import dataclass,field
from datetime import datetime,timezone,timedelta
import math
import time
from .lab_domain import active_stops,pool_node,update_node,now,evidence
import json
from itertools import chain
from .lab_maps import distance
from .lab_discovery import Discovery,filter_candidate

def business_time(s):return s.get('clock',{}).get('now') if s.get('clock',{}).get('mode')=='simulation' else time.time()
def geometry(s):
    v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
    if not v:return [],[]
    pts=[];ends=[];length=0.
    for leg in v['validation']['legs']:
        for p in leg.get('polyline',[]):
            if pts and p!=pts[-1]:length+=distance({'lng':pts[-1][0],'lat':pts[-1][1]},{'lng':p[0],'lat':p[1]})
            if not pts or p!=pts[-1]:pts.append(p)
        if leg.get('kind')=='segment' or s['nodes'].get(leg.get('to_node'),{}).get('kind')!='segment':ends.append((leg.get('to_node'),length))
    return pts,ends
def project(point,polyline):
    best=None;along=0.
    for a,b in zip(polyline,polyline[1:]):
        scale=math.cos(math.radians(point['lat']));dx=(b[0]-a[0])*scale;dy=b[1]-a[1]
        t=max(0,min(1,(((point['lng']-a[0])*scale)*dx+(point['lat']-a[1])*dy)/(dx*dx+dy*dy))) if dx or dy else 0
        loc={'lng':a[0]+(b[0]-a[0])*t,'lat':a[1]+(b[1]-a[1])*t,'coordinate_system':'GCJ02'}
        length=distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]});gap=distance(point,loc)
        if best is None or gap<best['gap']:best={'location':loc,'gap':gap,'along':along+t*length}
        along+=length
    return {**best,'total':along} if best else None

def next_stop(s):
    reached=set(s['progress'])
    return next((x for x in active_stops(s) if x['node_id'] not in reached),None)

def usable_fix(s,accuracy=50):
    fix=s.get('position')
    if not fix or fix['accuracy']>accuracy:return False
    if s.get('clock',{}).get('mode')=='simulation' or not fix.get('at'):return True
    return time.time()-datetime.fromisoformat(fix['at']).timestamp()<=45

def record_walking(s):
    """Accumulate trusted movement, including detours, on the walk's own clock."""
    fix=s['position'];clock=business_time(s)
    if fix['accuracy']>50:
        s.pop('metric_anchor',None);return
    last=s.get('metric_anchor')
    if not last:
        s['metric_anchor']={'fix':fix,'clock':clock};return
    elapsed=clock-last['clock']
    if elapsed<=0:return
    delta=distance(last['fix']['location'],fix['location'])
    uncertainty=max(8,min(24,math.hypot(last['fix']['accuracy'],fix['accuracy'])))
    if elapsed>75 or delta>elapsed*3.2+uncertainty:
        s['metric_anchor']={'fix':fix,'clock':clock};return
    if delta<uncertainty:
        if elapsed>20:s['metric_anchor']={'fix':fix,'clock':clock}
        return
    metrics=s.setdefault('walk_metrics',{'distance_m':0.,'seconds':0.})
    metrics['distance_m']+=delta
    metrics['seconds']+=min(elapsed,delta/.65)
    s['metric_anchor']={'fix':fix,'clock':clock}

def update_progress(s):
    fix=s.get('position')
    if not fix or s.get('branch') or s.get('mine_status')!='walking':return
    pts,ends=geometry(s);p=project(fix['location'],pts)
    s['projection']=p
    if not usable_fix(s):return
    clock=business_time(s)
    last=s.get('route_fix')
    if p and p['gap']<=60 and last and clock>last['at'] and abs(last['along']-p['along'])>max(78,(clock-last['at'])*3.2+fix['accuracy']):
        # An isolated jump across a loop or away from the current street is not progress.
        s['projection']=None
        return
    finished=None
    stop=next_stop(s)
    if stop:
        nid=stop['node_id'];node=s['nodes'][nid];entry=node['spatial'].get('entry')
        if node['kind']=='segment' and p and p['gap']<=36:
            end=dict(ends).get(nid)
            line=node['spatial'].get('route',{}).get('polyline',[])
            length=sum(distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]}) for a,b in zip(line,line[1:]))
            if end is not None and length>0:
                start=end-length
                history=s.setdefault('segment_progress',{})
                trace=history.get(nid)
                along=min(end,max(start,p['along']))
                if not isinstance(trace,dict):
                    if start-30<=p['along']<=start+min(35,length*.28):
                        history[nid]={'through':along,'at':clock,'covered':0.}
                elif clock>trace['at'] and along>trace['through']:
                    elapsed=clock-trace['at'];advance=along-trace['through']
                    if elapsed>95 or advance>max(25,elapsed*2.8+fix['accuracy']/2):
                        history.pop(nid,None)
                    else:
                        trace.update(through=along,at=clock,covered=trace['covered']+advance)
                        if p['along']>=end+(8 if p['total']-end>12 else -8) and trace['covered']>=length*.8:
                            finished=nid
                elif isinstance(trace,dict) and trace['through']>=end-4 and trace['covered']>=length*.8 and p['along']>=end+8:
                    finished=nid
        elif entry and distance(fix['location'],entry)<=max(28,min(50,fix['accuracy']+18)):
            finished=nid
    if finished:
        s['progress'].append(finished)
        s['arrival_records']=[*s.get('arrival_records',[]),{
            'node_id':finished,'at':clock,'source':'simulation' if s.get('simulation_of') or s.get('clock',{}).get('mode')=='simulation' else 'gps'}]
    remaining=next_stop(s)
    s['current_node']=remaining['node_id'] if remaining else None
    current=s['nodes'].get(s['current_node'],{})
    if s['visit_state'] in ('walking','segment'):s['visit_state']='segment' if current.get('kind')=='segment' else 'walking'
    if not p or p['gap']>60:return
    s['route_fix']={'along':p['along'],'at':clock}
    s['spine_progress_m']=max(s.get('spine_progress_m',0),p['along'])
    s['remaining_distance_m']=max(0,p['total']-s['spine_progress_m'])
    v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
    s['remaining_minutes_estimate']=(round(v['validation']['walking_minutes']*s['remaining_distance_m']/p['total'],1) if v and p['total'] and v['validation'].get('walking_minutes') is not None else None)
    return finished

def update_motion(s):
    """Use displacement beyond GPS uncertainty to open the automatic discovery gate."""
    fix=s['position']
    clock=business_time(s)
    if fix['accuracy']>50:
        s['motion']={'status':'uncertain'}
        return
    motion=s.get('motion') or {}
    anchor=motion.get('anchor')
    if not anchor or clock-motion['last_sample_at']>60:
        s['motion']={'status':'observing','anchor':fix,'anchor_at':clock,'last_sample_at':clock}
        return
    motion['last_sample_at']=clock
    dt=clock-motion['anchor_at']
    moved=distance(anchor['location'],fix['location'])
    uncertainty=max(15,math.hypot(anchor['accuracy'],fix['accuracy']))
    if dt>=2 and moved>=uncertainty:
        motion.update(status='moving' if moved/dt<=3.5 else 'uncertain',anchor=fix,anchor_at=clock,speed=moved/dt)
    elif dt>=30:
        motion.update(status='stationary',anchor=fix,anchor_at=clock)


@dataclass(frozen=True)
class DiscoveryTiming:
    lookahead_min_m: int = 300
    lookahead_max_m: int = 500
    horizon_s: int = 360
    preferred_min_s: int = 60
    preferred_max_s: int = 180
    minimum_window_s: int = 30
    search_interval_s: int = 300
    search_movement_m: int = 300
    candidate_lifetime_s: int = 900
    card_visible_s: int = 15
    pass_samples: int = 2
    weights: dict = field(default_factory=lambda:{'relevance':.35,'novelty':.20,'quality':.15,'timing':.15,'detour':.15})


def route_point(line,metres):
    for a,b in zip(line,line[1:]):
        start={'lng':a[0],'lat':a[1],'coordinate_system':'GCJ02'}
        size=distance(start,{'lng':b[0],'lat':b[1]})
        if size and metres<=size:
            ratio=max(0,metres)/size
            return {**start,'lng':a[0]+(b[0]-a[0])*ratio,'lat':a[1]+(b[1]-a[1])*ratio}
        metres-=size
    return {'lng':line[-1][0],'lat':line[-1][1],'coordinate_system':'GCJ02'}


class WalkDiscovery(Discovery):
    def __init__(self,maps,ai,validator,timing=None):
        super().__init__(maps,ai,validator)
        self.timing=timing or DiscoveryTiming()

    def speed(self,s):
        speed=s.get('motion',{}).get('speed') or 1.22
        return min(2.3,max(.7,speed))

    def forward_progress(self,s):
        p=s.get('projection');fix=s.get('position')
        if not fix or fix['accuracy']>50 or not p or p['gap']>50:return None
        frontier=s.get('spine_progress_m',0)
        return p['along'] if p['along']>=frontier-max(20,fix['accuracy']) else None

    def fetch_candidates(self,s,cats,manual):
        if manual:return super().fetch_candidates(s,cats,True)
        line,_=geometry(s);front=self.forward_progress(s)
        if not line or front is None:return []
        horizon=min(self.timing.lookahead_max_m,max(self.timing.lookahead_min_m,self.speed(s)*self.timing.horizon_s))
        # Search around a future position, then constrain to the actual remaining corridor.
        center=route_point(line,front+horizon*.8)
        rows=self.maps.nearby(center,cats,int(horizon*.76))
        output=[]
        for row in rows:
            candidate=project(row['location'],line) if row.get('location') else None
            if candidate and candidate['gap']<=180 and front+10<candidate['along']<=front+horizon:
                output.append(row)
        s.setdefault('lookahead',{})['search']={'origin_m':round(front),'center':center,'horizon_m':round(horizon),'at':business_time(s)}
        return output

    def collect(self,s,manual=False):
        original=s['preferences']
        if not original['include']:s['preferences']={**original,'include':['cafe','bookshop','restaurant']}
        try:result=super().collect(s,manual)
        finally:s['preferences']=original
        known={s['nodes'][r['node_id']].get('provider_id') for r in s.get('roles',[]) if r['role']=='optional_experience'}
        if result.get('status')=='ok':
            result['rejections'] += [{'poi_id':r['poi_id'],'reason':'already_known_from_imported_guide'} for r in result['rows'] if r['poi_id'] in known]
            logged=s.get('discovery_log',{})
            result['rows']=[r for r in result['rows'] if r['poi_id'] not in known
                            and logged.get(r['node_id'],{}).get('status') not in ('passed','no_longer_on_route')]
            if not manual:result.update(lookahead=True,weights=self.timing.weights)
        return result
    def ready(self,s,manual,clock):
        view={**s,'last_discovery':None}
        if view['visit_state']=='segment':view['visit_state']='walking'
        if s.get('branch') and not manual:return 'branch_active'
        reason=super().ready(view,manual,clock)
        status=s.get('motion',{}).get('status')
        if not manual and status!='moving' and reason is None:
            return 'stationary' if status=='stationary' else 'motion_uncertain'
        if reason is None and not manual:
            if self.forward_progress(s) is None:return 'motion_uncertain'
            last=s.get('last_discovery')
            if last and (clock-last['at']<self.timing.search_interval_s or distance(last['location'],s['position']['location'])<self.timing.search_movement_m):
                reason='throttled'
        return reason
    def opportunity(self,s,row):
        fix=s.get('position')
        if not fix or fix['accuracy']>50:return None
        pts,_=geometry(s);p=project(fix['location'],pts);candidate=project(row['location'],pts)
        if not p or not candidate or p['gap']>60 or candidate['gap']>180:return None
        front=max(p['along'],s.get('spine_progress_m',0))
        if p['along']<front-max(25,fix['accuracy']) or candidate['along']<=front+max(10,fix['accuracy']):return None
        return pts,p,candidate,front

    def detour(self,s,row,forward_only=True,before_next=False,origin_override=None):
        if not s.get('position'):return {'status':'location_required'}
        pts,_=geometry(s);p=project(s['position']['location'],pts)
        if not p:return {'status':'route_geometry_unknown'}
        origin=origin_override or s['position']['location'];reentry=p['location']
        target=next_stop(s)
        if target is None and (before_next or forward_only):return {'status':'walk_finished'}
        candidate=project(row['location'],pts)
        opportunity=self.opportunity(s,row) if forward_only else None
        if forward_only and not opportunity:return {'status':'not_ahead'}
        on_spine=bool(candidate and candidate['gap']<15 and candidate['along']>=p['along'])
        # Compare paths to the same forward re-entry when already on the spine.
        if opportunity or on_spine:reentry=candidate['location']
        if before_next:
            target_node=s['nodes'][target['node_id']]
            reentry=target_node['spatial'].get('exit' if target_node['kind']=='segment' and target.get('direction')=='reverse' else 'entry')
            if reentry is None:return {'status':'route_geometry_unknown'}
        base=self.validator.walk(s,origin,reentry);a=self.validator.walk(s,origin,row['location']);b=self.validator.walk(s,row['location'],reentry)
        if any(x.get('status')!='verified' for x in (base,a,b)):return {'status':'walking_unknown'}
        if not a.get('polyline') or distance({'lng':a['polyline'][-1][0],'lat':a['polyline'][-1][1]},row['location'])>50:return {'status':'entry_unverified'}
        if opportunity:
            departure=project(origin,pts) if origin_override else p
            minimum=max(departure['along'] if departure else 0,opportunity[3])
            for lng,lat in chain(a['polyline'], b.get('polyline',())):
                q=project({'lng':lng,'lat':lat},pts)
                if q['gap']<25 and q['along']<minimum-20:return {'status':'path_backtracks'}
        n=pool_node(s,row['node_id'])
        if n['status']!='verified' or n['spatial'].get('entry')!=row['location'] or (n.get('valid_until') and n['valid_until']<now()):
            n['spatial'].update(entry=row['location'],entry_basis='amap_walking_endpoint')
            n['source_refs'].append(evidence(s,json.dumps({'outbound':a,'return':b,'reentry':reentry}),'amap_walking','objective'))
            n['valid_until']=(datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat();update_node(s,n,'verified')
        return {'status':'verified','extra_minutes':max(0,round(a['minutes']+b['minutes']-base['minutes'],2)),
            'baseline_minutes':base['minutes'],'inserted_minutes':a['minutes']+b['minutes'],'origin':origin,'reentry':reentry,
            'reentry_node_id':target['node_id'] if target else None,'legs':[a,b],'relation':'on_spine' if on_spine and not before_next else 'optional_branch'}

    def candidate_detour(self,s,row,snapshot):
        if not snapshot.get('lookahead'):return super().candidate_detour(s,row,snapshot)
        opportunity=self.opportunity(s,row)
        if not opportunity:return {'status':'not_ahead'}
        line,p,candidate,front=opportunity
        on_spine=candidate['gap']<15
        # Compare two feasible departures to the same re-entry, keeping all later route geometry.
        goal=candidate['along']
        offsets=(20,) if on_spine else (95,45)
        probes=[]
        for offset in offsets:
            metres=max(front,goal-offset)
            origin=route_point(line,metres)
            path=self.detour(s,row,origin_override=origin)
            if path['status']!='verified':continue
            departure=metres
            if not on_spine:
                for lng,lat in path['legs'][0]['polyline']:
                    q=project({'lng':lng,'lat':lat},line)
                    if q['gap']>24:break
                    departure=max(departure,min(goal,q['along']))
            else:departure=goal
            window=(departure-front)/self.speed(s)
            if not on_spine and window<self.timing.minimum_window_s:continue
            probes.append((departure,window,path))
        if not probes:return {'status':'no_decision_window_or_path'}
        turn,window,best=min(probes,key=lambda x:(x[2]['extra_minutes'],-x[0]))
        cost_curve=[{'departure_m':round(a),'extra_minutes':d['extra_minutes']} for a,_,d in probes]
        return {**best,'timing_score':self.timing_score(window,on_spine),'timing':{'turn_m':round(turn,1),'poi_along_m':round(goal,1),
                'front_m':round(front,1),'decision_seconds':round(window),'on_spine':on_spine,'cost_curve':cost_curve}}

    def timing_score(self,seconds,on_spine=False):
        if on_spine and 0<=seconds<=self.timing.preferred_max_s:return 1.
        low,high=self.timing.preferred_min_s,self.timing.preferred_max_s
        if low<=seconds<=high:return 1.
        if seconds<low:return max(0,seconds/low)
        return max(0,1-(seconds-high)/max(1,self.timing.horizon_s-high))

    def cache_candidates(self,s,result):
        pool=s.setdefault('lookahead',{}).setdefault('candidates',{})
        clock=business_time(s)
        for item in result['all_scores']:
            if 'timing' not in item['detour']:continue
            pool[item['node_id']]={**item,'searched_at':clock,'route_version':s['active_version']}
        if len(pool)>24:
            for nid in list(pool)[:-24]:del pool[nid]
        s['trace'].append({'stage':'discovery_prefetch','search':s['lookahead'].get('search'),
                           'candidates':[{'node_id':x['node_id'],'score':x['score'],**x['detour']['timing']} for x in pool.values()],
                           'rejections':result['rejections']})

    def schedule(self,s,visible_ms=0):
        config=self.timing
        clock=business_time(s)
        front=self.forward_progress(s)
        if s.get('branch') or not s['active_discovery']:return
        # GPS accuracy and elapsed observation confirm passing. Thresholds are asymmetric.
        shown=s.get('recommendations',[])[:1]
        if shown and (plan:=shown[0]['detour'].get('timing')):
            self.assess_card(s,shown[0],plan,front,visible_ms)
        if front is None:return
        if s.get('recommendations') or s.get('motion',{}).get('status')!='moving' or clock<s['cooldown_until'] or s['visit_state'] in ('eating','area_exploration','heading_to_discovery'):
            return
        pool=s.get('lookahead',{}).get('candidates',{})
        eligible=[]
        weights=config.weights
        for nid,item in list(pool.items()):
            plan=item['detour']['timing'];seconds=(plan['turn_m']-front)/self.speed(s)
            reason=filter_candidate(item['row'],s,clock)
            if reason=='outside_interests' and not s['preferences']['include']:reason=None
            if (item['route_version']!=s['active_version'] or clock-item['searched_at']>config.candidate_lifetime_s or reason
                or nid in s.get('discovery_log',{}) or seconds<(-8 if plan['on_spine'] else config.minimum_window_s)):
                del pool[nid]
                continue
            if seconds>config.preferred_max_s or (not plan['on_spine'] and seconds<config.preferred_min_s):continue
            timing=self.timing_score(seconds,plan['on_spine'])
            metrics={**item['metrics'],'timing':timing}
            score=sum(weights[k]*v*(-1 if k=='detour' else 1) for k,v in metrics.items())
            eligible.append({**item,'metrics':metrics,'score':round(score,5),'decision_seconds':round(seconds)})
        if not eligible:return
        best=max(eligible,key=lambda x:x['score']);nid=best['node_id']
        del pool[nid]
        best['shown_real']=time.time()
        s['recommendations']=[best]
        s['discovery_status']='shown'
        s.setdefault('discovery_log',{})[nid]={'node_id':nid,'status':'shown','at':clock,
             'extra_minutes':best['detour']['extra_minutes'],'candidate_found_m':best['detour']['timing']['front_m'],
             'displayed_m':round(front),'decision_seconds':best['decision_seconds']}

    def assess_card(self,s,item,plan,front,visible_ms):
        fix=s.get('position');p=s.get('projection')
        if not usable_fix(s,35) or not p:return
        tolerance=max(28,fix['accuracy']+12)
        reason='left_route_corridor' if p['gap']>100 else 'passed_departure_after_consistent_fixes' if front is not None and front>plan['turn_m']+tolerance else None
        if not reason:
            item.pop('pass_confirmations',None)
            if front is not None and front<plan['turn_m']-tolerance:
                item.pop('off_route',None)
            return
        clock=business_time(s)
        previous=item.get('pass_confirmations',{})
        if previous.get('reason')!=reason:previous={}
        if previous.get('count') and clock-previous['at']<3:return
        confirmations=previous.get('count',0)+1
        item['pass_confirmations']={'count':confirmations,'at':clock,'reason':reason}
        if confirmations<self.timing.pass_samples:return
        entry=s.setdefault('discovery_log',{}).setdefault(item['node_id'],{'node_id':item['node_id'],'extra_minutes':item['detour']['extra_minutes']})
        if not item.get('off_route'):
            entry.update(passed_at=clock,passed_m=round(front) if front is not None else None,reason=reason)
        old=item.get('off_route') or {}
        real=time.monotonic()
        refresh=not old or (real-old.get('sampled_at',0)>=8 and distance(old['origin'],fix['location'])>=25)
        if refresh and visible_ms<self.timing.card_visible_s*1000:
            route=self.detour(s,{**item['row'],'node_id':item['node_id']},forward_only=False)
            item['off_route']={'reason':reason,'origin':fix['location'],'sampled_at':real,
                               'extra_minutes':route.get('extra_minutes')}
            entry['extra_minutes']=route.get('extra_minutes')
        else:
            item.setdefault('off_route',{'reason':reason,'extra_minutes':None})
        if visible_ms>=self.timing.card_visible_s*1000:
            self.archive_card(s,item,visible_ms)

    def archive_card(self,s,item,visible_ms):
        info=item.get('off_route')
        if not info or visible_ms<self.timing.card_visible_s*1000:
            return False
        entry=s['discovery_log'][item['node_id']]
        front=self.forward_progress(s)
        entry.update(status='passed' if info['reason'].startswith('passed') else 'no_longer_on_route',
                     expired_at=business_time(s),expired_m=round(front) if front is not None else None,
                     reason=info['reason'],visible_ms=visible_ms)
        s['recommendations']=[]
        s['discovery_status']='upcoming'
        return True

    def rank(self,s,snapshot,mode='hybrid'):
        # The shared ranker remains evidence-bound; these are branches, never spine edits.
        result=super().rank(s,snapshot,mode)
        for item in result['items']:item['route_role']='discovery';item.pop('stops',None)
        return result
