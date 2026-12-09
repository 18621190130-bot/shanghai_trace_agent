"""Free-walk progress, optional branches and a business clock independent of API time."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import math
import time
from .lab_domain import active_stops,pool_node,update_node,now,evidence
import json
from .lab_maps import distance
from .lab_discovery import Discovery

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
def update_progress(s):
    if not s.get('position') or s.get('branch') or s.get('mine_status')!='walking':return
    pts,ends=geometry(s);p=project(s['position']['location'],pts)
    if not p:return
    s['projection']=p
    if s['position']['accuracy']>50 or p['gap']>60:return
    s['spine_progress_m']=max(s.get('spine_progress_m',0),p['along'])
    s['progress']=[nid for nid,end in ends if end<s['spine_progress_m']-10]
    stops=active_stops(s)
    if stops and s['spine_progress_m']>15 and stops[0]['node_id'] not in s['progress']:s['progress'].insert(0,stops[0]['node_id'])
    s['remaining_distance_m']=max(0,p['total']-s['spine_progress_m'])
    v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
    s['remaining_minutes_estimate']=(round(v['validation']['walking_minutes']*s['remaining_distance_m']/p['total'],1) if v and p['total'] and v['validation'].get('walking_minutes') is not None else None)
    remaining=[x for x in stops if x['node_id'] not in s['progress']]
    s['current_node']=remaining[0]['node_id'] if remaining else None
    current=s['nodes'].get(s.get('current_node'),{})
    if s['visit_state'] in ('walking','segment'):s['visit_state']='segment' if current.get('kind')=='segment' else 'walking'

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
        motion.update(status='moving' if moved/dt<=3.5 else 'uncertain',anchor=fix,anchor_at=clock)
    elif dt>=30:
        motion.update(status='stationary',anchor=fix,anchor_at=clock)


class WalkDiscovery(Discovery):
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
        return result
    def ready(self,s,manual,clock):
        view=deepcopy(s)
        if s.get('free_roam') and not s.get('branch'):view['visit_state']='walking'
        elif view['visit_state']=='segment':view['visit_state']='walking'
        if s.get('branch') and not manual:return 'branch_active'
        reason=super().ready(view,manual,clock)
        status=s.get('motion',{}).get('status')
        if not manual and status and status!='moving' and reason in (None,'throttled'):
            return 'stationary' if status=='stationary' else 'motion_uncertain'
        return reason
    def opportunity(self,s,row):
        fix=s.get('position')
        if not fix or fix['accuracy']>50:return None
        pts,_=geometry(s);p=project(fix['location'],pts);candidate=project(row['location'],pts)
        if not p or not candidate or p['gap']>60 or candidate['gap']>180:return None
        front=max(p['along'],s.get('spine_progress_m',0))
        if p['along']<front-max(25,fix['accuracy']) or candidate['along']<=front+max(10,fix['accuracy']):return None
        return pts,p,candidate,front

    def detour(self,s,row,forward_only=True,before_next=False):
        if not s.get('position'):return {'status':'location_required'}
        pts,_=geometry(s);p=project(s['position']['location'],pts)
        if not p:return {'status':'route_geometry_unknown'}
        origin=s['position']['location'];reentry=p['location']
        next_stop=next((x for x in active_stops(s) if x['node_id'] not in s['progress']),None)
        if next_stop is None:return {'status':'walk_finished'}
        candidate=project(row['location'],pts)
        opportunity=self.opportunity(s,row) if forward_only else None
        if forward_only and not opportunity:return {'status':'not_ahead'}
        on_spine=bool(candidate and candidate['gap']<15 and candidate['along']>=p['along'])
        # Compare paths to the same forward re-entry when already on the spine.
        if opportunity or on_spine:reentry=candidate['location']
        if before_next:
            target_node=s['nodes'][next_stop['node_id']]
            reentry=target_node['spatial'].get('exit' if target_node['kind']=='segment' and next_stop.get('direction')=='reverse' else 'entry')
            if reentry is None:return {'status':'route_geometry_unknown'}
        base=self.validator.walk(s,origin,reentry);a=self.validator.walk(s,origin,row['location']);b=self.validator.walk(s,row['location'],reentry)
        if any(x.get('status')!='verified' for x in (base,a,b)):return {'status':'walking_unknown'}
        if not a.get('polyline') or distance({'lng':a['polyline'][-1][0],'lat':a['polyline'][-1][1]},row['location'])>50:return {'status':'entry_unverified'}
        if opportunity:
            for lng,lat in a['polyline']+b.get('polyline',[]):
                q=project({'lng':lng,'lat':lat},pts)
                if q['gap']<25 and q['along']<opportunity[3]-20:return {'status':'path_backtracks'}
        n=pool_node(s,row['node_id']);n['spatial'].update(entry=row['location'],entry_basis='amap_walking_endpoint')
        n['source_refs'].append(evidence(s,json.dumps({'outbound':a,'return':b,'reentry':reentry}),'amap_walking','objective'))
        n['valid_until']=(datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat();update_node(s,n,'verified')
        return {'status':'verified','extra_minutes':max(0,round(a['minutes']+b['minutes']-base['minutes'],2)),
            'baseline_minutes':base['minutes'],'inserted_minutes':a['minutes']+b['minutes'],'origin':origin,'reentry':reentry,
            'reentry_node_id':next_stop['node_id'],'legs':[a,b],'relation':'on_spine' if on_spine and not before_next else 'optional_branch'}
    def rank(self,s,snapshot,mode='hybrid'):
        # The shared ranker remains evidence-bound; these are branches, never spine edits.
        result=super().rank(s,snapshot,mode)
        for item in result['items']:item['route_role']='discovery';item.pop('stops',None)
        return result
