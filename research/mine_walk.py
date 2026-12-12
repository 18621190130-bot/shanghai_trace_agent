"""Free-walk progress, optional branches and a business clock independent of API time."""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
import math
import time
from .lab_domain import active_stops,pool_node,update_node,now,evidence,uid
import json
from itertools import chain
from .lab_maps import distance
from .lab_discovery import Discovery,filter_candidate
from .serendipity import (
    score, time_context, value_filter, references, rerank, history_entry,
)

def business_time(s):return s.get('clock',{}).get('now') if s.get('clock',{}).get('mode')=='simulation' else time.time()
def geometry(s):
    v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
    if not v:return [],[]
    pts=[];ends=[];length=0.
    first=(v['stops'] or [{}])[0].get('node_id')
    if first and s['nodes'][first]['kind']!='segment':ends.append((first,0.))
    for leg in v['validation']['legs']:
        for p in leg.get('polyline',[]):
            if pts and p!=pts[-1]:length+=distance({'lng':pts[-1][0],'lat':pts[-1][1]},{'lng':p[0],'lat':p[1]})
            if not pts or p!=pts[-1]:pts.append(p)
        if leg.get('kind')=='segment' or s['nodes'].get(leg.get('to_node'),{}).get('kind')!='segment':ends.append((leg.get('to_node'),length))
    if not pts and first and (entry:=s['nodes'][first]['spatial'].get('entry')):
        pts=[[entry['lng'],entry['lat']]]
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

def next_stop_distance(s):
    """Display only. Measure the active verified path, never advance the walk."""
    if s.get('mine_status') != 'walking' or not usable_fix(s):
        return None
    branch = s.get('branch')
    if branch:
        legs = branch.get('segments', [])
        if branch.get('availability') != 'AVAILABLE' or not legs or any(
                leg.get('status') != 'verified' or len(leg.get('polyline', [])) < 2 for leg in legs):
            return None
        p = project(s['position']['location'], [point for leg in legs for point in leg['polyline']])
        return round(p['total'] - p['along']) if p and p['gap'] <= 60 else None
    target = next_stop(s)
    version = next((v for v in s['versions'] if v['id'] == s['active_version']), None)
    if not target or not version or not s.get('projection'):
        return None
    line, ends = geometry(s)
    nid = target['node_id']
    end = dict(ends).get(nid)
    p = project(s['position']['location'], line)
    if not p or end is None or p['gap'] > 60 or p['along'] > end + 15:
        return None
    for leg in version['validation']['legs']:
        if leg.get('status') != 'verified' or not leg.get('polyline'):
            return None
        if leg.get('to_node') == nid and (s['nodes'][nid]['kind'] != 'segment' or leg.get('kind') == 'segment'):
            break
    if s['nodes'][nid]['kind'] == 'segment':
        entry = end - segment_length(s, nid)
        if p['along'] < entry - 10:
            end = entry
    return round(max(0, end - p['along']))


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

def sync_route_progress(s):
    """A shared next stop and a persistent, individually dismissible arrival."""
    remaining=next_stop(s)
    s['current_node']=remaining['node_id'] if remaining else None
    current=s['nodes'].get(s['current_node'],{})
    if s['visit_state'] in ('walking','segment'):
        s['visit_state']='segment' if current.get('kind')=='segment' else 'walking'
    stops=active_stops(s)
    final=stops[-1]['node_id'] if stops else None
    arrival=next((x for x in reversed(s.get('arrival_records',[])) if x['node_id']==final),None)
    if remaining or not arrival:
        s.pop('route_completion',None)
    else:
        if not s.get('route_completion') or s['route_completion']['node_id']!=final:
            s['route_completion']={'id':uid('arrival'),'node_id':final,'at':arrival.get('at')}
        s.update(remaining_distance_m=0.,remaining_minutes_estimate=0.)


def record_arrival(s,nid,clock,source):
    if nid in s['progress']:return
    for stop in active_stops(s):
        previous=stop['node_id']
        if previous==nid:break
        if previous not in s['progress']:
            s['progress'].append(previous)
            s.setdefault('passed_unvisited',[]).append(previous)
    s['progress'].append(nid)
    s.setdefault('arrival_records',[]).append({'node_id':nid,'at':clock,'source':source})
    s['assistant_proposal']=None
    if (s.get('branch_preview') or {}).get('before_next'):s['branch_preview']=None


def segment_length(s,nid):
    version=next((x for x in s['versions'] if x['id']==s['active_version']),{})
    line=next((leg.get('polyline',[]) for leg in version.get('validation',{}).get('legs',[])
               if leg.get('kind')=='segment' and leg.get('to_node')==nid),[])
    return sum(distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]}) for a,b in zip(line,line[1:]))


def entry_matches_boundary(s,nid,line,end):
    entry=s['nodes'][nid]['spatial'].get('entry')
    return bool(entry and line and end is not None and distance(entry,route_point(line,end))<=50)


def simulated_interval(s,step,line,p,elapsed):
    if not step or not line or not p or step['route_version']!=s['active_version']:return None
    start,end=step['from_m'],step['to_m'];fix=s['position']
    if not (0<=start<=end<=p['total']+2 and end-start<=elapsed*3.2+4):return None
    previous=(s.get('route_fix') or {}).get('along',s.get('spine_progress_m',0))
    if abs(start-previous)>max(45,fix['accuracy']+20):return None
    if distance(fix['location'],route_point(line,end))>max(25,fix['accuracy']+12):return None
    return start,min(end,p['total'])


def traversed_segment(s,nid,end,p,clock,interval=None):
    length=segment_length(s,nid)
    if not length or end is None or not p or p['gap']>36:return False
    start=end-length;history=s.setdefault('segment_progress',{});trace=history.get(nid)
    if interval:
        left,right=interval
        if right<start or left>end:return False
        if not trace and left<=start+min(35,length*.28):
            trace={'through':max(start,left),'covered':0.,'at':clock};history[nid]=trace
        if trace and left<=trace['through']+8:
            advance=max(0,min(end,right)-trace['through'])
            trace.update(through=max(trace['through'],min(end,right)),covered=trace['covered']+advance,at=clock)
            return right>=end-1 and trace['covered']>=length*.8
        return False
    along=min(end,max(start,p['along']))
    if not trace:
        if start-30<=p['along']<=start+min(35,length*.28):history[nid]={'through':along,'at':clock,'covered':0.}
    elif clock>trace['at'] and along>trace['through']:
        elapsed=clock-trace['at'];advance=along-trace['through']
        if elapsed>95 or advance>max(25,elapsed*2.8+s['position']['accuracy']/2):history.pop(nid,None)
        else:trace.update(through=along,at=clock,covered=trace['covered']+advance)
    trace=history.get(nid)
    return bool(trace and trace['through']>=end-8 and trace['covered']>=length*.8
                and p['along']>=end+(8 if p['total']-end>12 else -8))


def update_progress(s,simulation_step=None,elapsed=0):
    fix=s.get('position')
    if not fix or s.get('branch') or s.get('mine_status')!='walking':return
    pts,ends=geometry(s);p=project(fix['location'],pts)
    s['projection']=p
    if not usable_fix(s):return
    clock=business_time(s)
    last=s.get('route_fix')
    simulation=s.get('clock',{}).get('mode')=='simulation'
    interval=simulated_interval(s,simulation_step,pts,p,elapsed) if simulation else None
    jump=bool(p and last and clock>last['at'] and abs(last['along']-p['along'])>max(78,(clock-last['at'])*3.2+fix['accuracy']))
    boundaries=dict(ends);tolerance=max(28,min(50,fix['accuracy']+18))
    pending=[x for x in active_stops(s) if x['node_id'] not in s['progress']]
    finished=None;confirmation_seen=False
    for index,stop in enumerate(pending):
        nid=stop['node_id'];node=s['nodes'][nid];entry=node['spatial'].get('entry');end=boundaries.get(nid)
        if node['kind']=='segment':
            reached=traversed_segment(s,nid,end,p,clock,interval) if (index==0 or interval) and not (jump and not simulation) else False
        else:
            near=bool(entry and distance(fix['location'],entry)<=tolerance)
            boundary_ok=entry_matches_boundary(s,nid,pts,end)
            snapped_near=bool(boundary_ok and p and p['gap']<=tolerance and abs(p['along']-end)<=tolerance
                              and distance(fix['location'],route_point(pts,end))<=tolerance)
            crossed=bool(interval and boundary_ok and interval[0]-1<=end<=interval[1]+1)
            if interval and end is not None and not (interval[0]-50<=end<=interval[1]+50):near=False;snapped_near=False
            # The deterministic simulator knows exactly which route boundary
            # was traversed. Don't stop its playback tens of metres early.
            reached=crossed if interval and boundary_ok else near or snapped_near or crossed
            if reached and not simulation and (index>0 or jump):
                confirmation_seen=True
                confirmation=s.get('arrival_confirmation',{})
                same=confirmation.get('node_id')==nid and clock-confirmation.get('at',0)<=30 and distance(
                    fix['location'],confirmation.get('location') or fix['location'])<=50
                if not same:
                    s['arrival_confirmation']={'node_id':nid,'at':clock,'location':fix['location']};reached=False
                elif clock-confirmation['at']<2:reached=False
        if not reached:continue
        record_arrival(s,nid,clock,'simulation' if simulation else 'gps')
        s.pop('arrival_confirmation',None);finished=nid
        if not interval:break
    if not confirmation_seen:s.pop('arrival_confirmation',None)
    sync_route_progress(s)
    if jump and not interval and not (simulation or finished):
        s['projection']=None;return finished
    if not p or p['gap']>60:return
    along=interval[1] if interval else p['along']
    s['route_fix']={'along':along,'at':clock}
    s['spine_progress_m']=max(s.get('spine_progress_m',0),along)
    if s.get('route_completion'):return finished
    s['remaining_distance_m']=max(0,p['total']-s['spine_progress_m'])
    v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
    s['remaining_minutes_estimate']=(round(v['validation']['walking_minutes']*s['remaining_distance_m']/p['total'],1) if v and p['total'] and v['validation'].get('walking_minutes') is not None else None)
    return finished


def reconcile_legacy_simulation(s):
    """Recover an old terminal playback once, without inventing intermediate visits."""
    if s.get('clock',{}).get('mode')!='simulation' or s.get('progress_schema')==2 or s.get('branch'):return False
    if s.get('mine_status')=='walking' and usable_fix(s):
        pts,ends=geometry(s);stops=active_stops(s);last=s.get('route_fix') or {}
        if stops:
            nid=stops[-1]['node_id'];end=dict(ends).get(nid)
            if nid not in s['progress'] and end is not None and s['nodes'][nid]['kind']!='segment' and (
                    last.get('along',-1)>=end-2 and s.get('spine_progress_m',0)>=end-2
                    and entry_matches_boundary(s,nid,pts,end)):
                record_arrival(s,nid,last['at'],'simulation')
            else:update_progress(s)
            sync_route_progress(s)
    s['progress_schema']=2
    return True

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
    def __init__(self,maps,ai,validator,timing=None,policy=None):
        super().__init__(maps,ai,validator,policy)
        self.timing=timing or DiscoveryTiming()

    def preferences(self,s,request_text=''):
        prefs=super().preferences(s,request_text)
        if not prefs['include']:
            prefs['include']=['cafe','bookshop','restaurant']
        return prefs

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
        corridor=self.policy.corridor(s['preferences'])
        # Three bounded lookups: the original forward centre plus both sides of
        # the street corridor. A single larger radius with distance sorting
        # still fills Amap's first page with the nearest main-street shops.
        center=route_point(line,front+horizon*.8)
        mid=route_point(line,front+horizon*.55)
        a,b=route_point(line,front+horizon*.2),route_point(line,front+horizon*.9)
        scale=max(.1,math.cos(math.radians(mid['lat'])))
        dx=(b['lng']-a['lng'])*scale;dy=b['lat']-a['lat']
        length=math.hypot(dx,dy)
        radius=max(500,int(corridor*.75+horizon*.2))
        anchors=[center]
        if length:
            for sign in (-1,1):
                offset=sign*corridor*.52/111195
                anchors.append({**mid,'lng':mid['lng']-dy/length*offset/scale,'lat':mid['lat']+dx/length*offset})
        rows=[];failed=[]
        for anchor in anchors:
            try:rows.extend(self.maps.nearby(anchor,cats,radius))
            except ValueError as exc:
                if str(exc)!='nearby_unavailable':raise
                failed.append(anchor)
        s.setdefault('lookahead',{})['search']={'origin_m':front,'center':center,'horizon_m':horizon,
            'corridor_m':corridor,'anchors':anchors,'radius_m':radius,'failed_anchors':failed,
            'legacy_radius_m':int(horizon*.76),'at':business_time(s)}
        if len(failed)==len(anchors):raise ValueError('nearby_unavailable')
        return rows

    def recall_geometry(self,s,rows,lookahead):
        geo=super().recall_geometry(s,rows,lookahead)
        line,_=geometry(s)
        if not line:return geo
        front=self.forward_progress(s)
        search=s.get('lookahead',{}).get('search') if lookahead else None
        if front is None:
            p=project(s['position']['location'],line)
            front=p['along'] if p else None
        if front is None:return geo
        speed=self.speed(s)
        for row in rows:
            if not row.get('location'):continue
            candidate=project(row['location'],line)
            if not candidate:continue
            context=geo[row['poi_id']]
            gap=candidate['gap'];along=candidate['along']
            context.update(gap_m=round(gap,1),along_m=round(along,1),front_m=round(front,1))
            if search:
                context['approx_arrival_minutes']=(max(0,along-front)+gap)/speed/60
                if not (front+10<along<=front+search['horizon_m']):
                    context['recall_reason']='not_in_forward_horizon'
                elif gap>search['corridor_m']:context['recall_reason']='outside_exploration_corridor'
                context['legacy_recall']=(front+10<along<=front+search['horizon_m'] and gap<=180
                    and distance(search['center'],row['location'])<=search['legacy_radius_m'])
        return geo

    def collect(self,s,manual=False,*,lookahead=None,comparison=False,request_text=''):
        if lookahead is None:lookahead=not manual or (comparison and self.forward_progress(s) is not None)
        return super().collect(s,manual,lookahead=lookahead,comparison=comparison,request_text=request_text)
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
    def opportunity(self,s,row,corridor=None):
        fix=s.get('position')
        if not fix or fix['accuracy']>50:return None
        pts,_=geometry(s);p=project(fix['location'],pts);candidate=project(row['location'],pts)
        corridor=corridor if corridor is not None else self.policy.corridor(s['preferences'])
        if not p or not candidate or p['gap']>60 or candidate['gap']>corridor:return None
        front=max(p['along'],s.get('spine_progress_m',0))
        if p['along']<front-max(25,fix['accuracy']) or candidate['along']<=front+max(10,fix['accuracy']):return None
        return pts,p,candidate,front

    def detour(self,s,row,forward_only=True,before_next=False,origin_override=None,corridor=None):
        if not s.get('position'):return {'status':'location_required'}
        pts,_=geometry(s);p=project(s['position']['location'],pts)
        origin=origin_override or s['position']['location']
        target=next_stop(s)
        if target is None:
            if before_next or forward_only:return {'status':'walk_finished'}
            outbound=self.validator.walk(s,origin,row['location']);line=outbound.get('polyline') or []
            if outbound.get('status')!='verified' or not line or distance({'lng':line[-1][0],'lat':line[-1][1]},row['location'])>50:
                return {'status':'walking_unknown'}
            return {'status':'verified','origin':origin,'destination':row['location'],'reentry':None,
                    'reentry_node_id':None,'baseline_minutes':0.,'inserted_minutes':outbound['minutes'],
                    'extra_minutes':outbound['minutes'],'legs':[outbound],'relation':'after_route'}
        if not p and forward_only:return {'status':'route_geometry_unknown'}
        target_node=s['nodes'][target['node_id']]
        target_entry=target_node['spatial'].get('exit' if target_node['kind']=='segment' and target.get('direction')=='reverse' else 'entry')
        if not target_entry:return {'status':'route_geometry_unknown'}
        reentry=p['location'] if p and (forward_only or p['gap']<=60) else target_entry
        candidate=project(row['location'],pts)
        opportunity=self.opportunity(s,row,corridor) if forward_only else None
        if forward_only and not opportunity:return {'status':'not_ahead'}
        on_spine=bool(p and candidate and candidate['gap']<15 and candidate['along']>=p['along'])
        # Compare paths to the same forward re-entry when already on the spine.
        if opportunity or on_spine:reentry=candidate['location']
        if before_next:
            reentry=target_entry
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
        legacy=snapshot.get('legacy',False)
        corridor=180 if legacy else self.policy.corridor(snapshot.get('preferences') or s['preferences'])
        if not snapshot.get('lookahead'):
            return self.detour(s,row,forward_only=legacy,corridor=corridor)
        opportunity=self.opportunity(s,row,corridor)
        if not opportunity:return {'status':'not_ahead'}
        line,p,candidate,front=opportunity
        on_spine=candidate['gap']<15
        # Compare two feasible departures to the same re-entry, keeping all later route geometry.
        goal=candidate['along']
        early=95 if legacy else max(95,min(220,candidate['gap']*.45))
        offsets=(20,) if on_spine else (early,45)
        probes=[]
        for offset in offsets:
            metres=max(front,goal-offset)
            origin=route_point(line,metres)
            path=self.detour(s,row,origin_override=origin,corridor=corridor)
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
            probes.append((departure,window,path,metres))
        if not probes:return {'status':'no_decision_window_or_path'}
        turn,window,best,probe_origin=min(probes,key=lambda x:(x[2]['extra_minutes'],-x[0]))
        cost_curve=[{'departure_m':round(a),'probe_origin_m':round(m,1),'extra_minutes':d['extra_minutes']} for a,_,d,m in probes]
        return {**best,'timing_score':self.timing_score(window,on_spine),'timing':{'turn_m':round(turn,1),'poi_along_m':round(goal,1),
                'front_m':round(front,1),'probe_origin_m':probe_origin,'decision_seconds':round(window),'on_spine':on_spine,'cost_curve':cost_curve}}

    def arrival_minutes(self,s,detour):
        minutes=super().arrival_minutes(s,detour)
        plan=detour.get('timing')
        if not plan or 'probe_origin_m' not in plan:return minutes
        front=self.forward_progress(s)
        if front is None:front=plan['front_m']
        # Actual outbound leg starts at the probe origin, not at the current
        # GPS fix or necessarily at the eventual turn. Avoid double-counting
        # the part of the verified outbound walk already traversed.
        return max(0,minutes+(plan['probe_origin_m']-front)/self.speed(s)/60)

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
            pool[item['node_id']]={**item,'searched_at':clock,'route_version':s['active_version'],'preference_revision':s['preference_revision']}
        if len(pool)>24:
            for nid in list(pool)[:-24]:del pool[nid]
        s['trace'].append({'stage':'discovery_prefetch','search':s['lookahead'].get('search'),
                           'candidates':[{'node_id':x['node_id'],'score':x['score'],'metrics':x['metrics'],
                                          'novelty_components':x.get('novelty_components'),'brand':x.get('brand'),
                                          'time_context':x.get('time_context'),**x['detour']['timing']} for x in pool.values()],
                           'rejections':result['rejections']})

    def discard_legacy_cache(self,s):
        """Resume existing walks without replaying pre-upgrade push decisions."""
        pool=s.get('lookahead',{}).get('candidates',{})
        old=[nid for nid,x in pool.items() if x.get('algorithm')!='serendipity_v2']
        for nid in old:del pool[nid]
        stale=[x for x in s.get('recommendations',[]) if x.get('algorithm')!='serendipity_v2']
        for item in stale:
            if record:=s.get('discovery_log',{}).get(item['node_id']):
                record.update(status='algorithm_upgraded',reason='stale_discovery_algorithm')
        if stale:s['recommendations']=[x for x in s['recommendations'] if x not in stale]
        if old or stale:
            s['last_discovery']=None
            s['discovery_status']='upcoming'
            s['trace'].append({'stage':'discovery_cache_upgrade','discarded_candidates':len(old),'discarded_cards':len(stale)})

    def schedule(self,s,visible_ms=0):
        config=self.timing
        clock=business_time(s)
        front=self.forward_progress(s)
        if s.get('branch') or not s['active_discovery']:return
        # Visible old cards are retired. Cached candidates also undergo the
        # explicit algorithm check below (with per-candidate diagnostic reasons).
        if any(x.get('algorithm')!='serendipity_v2' for x in s.get('recommendations',[])):
            self.discard_legacy_cache(s)
        # GPS accuracy and elapsed observation confirm passing. Thresholds are asymmetric.
        shown=s.get('recommendations',[])[:1]
        if shown and (plan:=shown[0]['detour'].get('timing')):
            self.assess_card(s,shown[0],plan,front,visible_ms)
        if front is None:return
        if s.get('recommendations') or s.get('motion',{}).get('status')!='moving' or clock<s['cooldown_until'] or s['visit_state'] in ('eating','area_exploration','heading_to_discovery'):
            return
        pool=s.get('lookahead',{}).get('candidates',{})
        eligible=[];rejections=[];prefs=self.preferences(s);reference=references(s)
        for nid,item in list(pool.items()):
            plan=item['detour']['timing'];seconds=(plan['turn_m']-front)/self.speed(s)
            reason=filter_candidate(item['row'],s,clock,prefs)
            if item.get('algorithm')!='serendipity_v2':reason='stale_discovery_algorithm'
            elif item['route_version']!=s['active_version']:reason='route_version_changed'
            elif item.get('preference_revision')!=s['preference_revision']:reason='preferences_changed'
            elif clock-item['searched_at']>config.candidate_lifetime_s:reason='candidate_expired'
            elif seconds<(-8 if plan['on_spine'] else config.minimum_window_s):reason='decision_window_passed'
            if reason:
                rejections.append(self.rejection(item['row'],reason,item))
                del pool[nid]
                if reason=='stale_discovery_algorithm':s['last_discovery']=None
                continue
            eta=self.arrival_minutes(s,item['detour'])
            context=time_context(item['row'],prefs,clock,eta,item.get('semantic'),basis='updated_verified_walk_eta')
            parts=score(item['row'],prefs,item.get('semantic'),reference,item['detour']['extra_minutes'],policy=self.policy,context=context)
            reason=value_filter(item['row'],parts,prefs,item['detour']['extra_minutes'],self.policy)
            if not reason and (hard:=prefs.get('hard_minutes')) is not None:
                remaining=item.get('remaining_estimate_minutes')
                elapsed=max(0,(clock-s.get('walk_started_at',clock))/60)
                walked_since_search=max(0,front-plan['front_m'])/self.speed(s)/60
                if remaining is None or elapsed+max(item['detour']['extra_minutes'],remaining-walked_since_search)>hard:
                    reason='hard_remaining_budget_unverified_or_exceeded'
            if reason:
                rejections.append(self.rejection(item['row'],reason,parts));del pool[nid];continue
            if seconds>config.preferred_max_s or (not plan['on_spine'] and seconds<config.preferred_min_s):continue
            eligible.append({**item,**parts,'timing_score':self.timing_score(seconds,plan['on_spine']),
                             'decision_seconds':round(seconds)})
        selected,diversity_rejections=rerank(eligible,reference,clock,self.policy,1)
        if pool or eligible or rejections:
            s.setdefault('lookahead',{})['last_schedule']={'at':clock,
                'eligible':[{'node_id':x['node_id'],'score':x['score'],'metrics':x['metrics'],
                             'time_context':x['time_context'],'decision_seconds':x['decision_seconds']} for x in eligible],
                'rejections':rejections+diversity_rejections,'selected':selected[0]['node_id'] if selected else None}
        if not selected:return
        best=selected[0];nid=best['node_id']
        del pool[nid]
        best['shown_real']=time.time()
        s['recommendations']=[best]
        s['discovery_status']='shown'
        s.setdefault('discovery_log',{})[nid]={**history_entry(best,'shown',clock),'status':'shown',
             'extra_minutes':best['detour']['extra_minutes'],'candidate_found_m':best['detour']['timing']['front_m'],
             'displayed_m':round(front),'decision_seconds':best['decision_seconds'],
             'score':best['score'],'metrics':best['metrics'],'novelty_components':best['novelty_components'],
             'time_context':best['time_context'],'brand':best['brand'],'diversity':best['diversity']}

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
