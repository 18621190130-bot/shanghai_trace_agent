"""Task-scoped trusted state. Models may propose IDs; only backend writes facts."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import uuid
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


def now(): return datetime.now(timezone.utc).isoformat()
def uid(prefix): return prefix+'_'+uuid.uuid4().hex[:16]
def digest(value): return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)

class Stop(Strict):
    node_id:str
    extra_stay_minutes:int=Field(default=20,ge=0,le=180)
    direction:Literal['forward','reverse']='forward'

class Operation(Strict):
    action:Literal['keep','remove','move','insert','replace','stay']
    node_id:str
    target_id:str|None=None
    index:int|None=Field(default=None,ge=0,le=30)
    minutes:int|None=Field(default=None,ge=0,le=180)

class ProposalInput(Strict):
    operations:list[Operation]=Field(max_length=30)


def task(minutes=240):
    return dict(id=uid('task'),revision=0,pool_revision=0,preference_revision=0,created_at=now(),
        nodes={},evidence={},original=[],original_sealed=False,versions=[],active_version=None,proposals={},
        preferences={'include':[],'exclude':[],'text':'','adjacent':True,'willing_detour':False,'hard_minutes':None},
        minutes=minutes,date=None,position=None,progress=[],visit_state='walking',active_discovery=True,
        history=[],recommendations=[],comparisons=[],trace=[],usage=[],walking_cache={},last_discovery=None,
        cooldown_until=0,job=None,notices=[],extraction_review=False)


def evidence(s,text,source='user_text',nature='reported',**metadata):
    eid=uid('ev');s['evidence'][eid]=dict(id=eid,text=text,source=source,nature=nature,retrieved_at=now(),**metadata)
    return eid


def attribute(s,value,eid,status='known',nature=None):
    ev=s['evidence'][eid]
    return dict(value=value,source=ev['source'],evidence_ref=eid,retrieved_at=ev['retrieved_at'],status=status,nature=nature or ev['nature'])


def add_mention(s,name,kind,eid,quote):
    if kind not in ('point','segment','area') or not name or quote not in s['evidence'][eid]['text'] or name not in quote:
        raise ValueError('mention_not_grounded')
    n=dict(node_id=uid('node'),task_id=s['id'],kind=kind,status='pending',revision=0,verified_at=None,
           name=name,source_refs=[eid],quote=quote,attributes={},spatial={},candidates=[],valid_until=None)
    s['nodes'][n['node_id']]=n;s['pool_revision']+=1
    return n


def pool_node(s,nid):
    n=s['nodes'].get(nid)
    if not n or n.get('task_id')!=s['id']:raise ValueError('unknown_or_foreign_node')
    return n


def update_node(s,n,status):
    if status not in ('pending','verified','ambiguous','unresolved','expired'):raise ValueError('invalid_status')
    n['status']=status;n['revision']+=1;s['pool_revision']+=1
    n['verified_at']=now() if status=='verified' else None


def fingerprint(s):
    return digest({k:s[k] for k in ('nodes','pool_revision','preference_revision','preferences','active_version','progress','date','position')})

ROUTE_LIMITS=('hard_minutes','target_minutes','max_walking_m','start_id','destination_id','avoid_streets')


def proposal_fingerprint(s,stops):
    ids={x['node_id'] for x in [*planning_stops(s),*stops]}
    ids.update(anchor for nid in tuple(ids) for anchor in s['nodes'].get(nid,{}).get('spatial',{}).get('anchor_ids',[]))
    prefs=s['preferences']
    constraint_keys=(*(k for k in ROUTE_LIMITS if k!='start_id' or prefs.get(k) is not None),'unresolved_constraints')
    return digest({'active':s['active_version'],'progress':s['progress'],'reached':s.get('arrived_nodes',[]),'date':s['date'],
        'constraints':{k:prefs.get(k) for k in constraint_keys},
        'exclude':prefs.get('route_exclude',prefs.get('exclude')), 'avoid':prefs.get('route_avoid_terms',prefs.get('avoid_terms')),
        'nodes':{nid:s['nodes'].get(nid) for nid in ids}})


def active_stops(s):
    return next((deepcopy(v['stops']) for v in s['versions'] if v['id']==s['active_version']),[])


def planning_stops(s):
    """The imported, unconfirmed original is reviewable, never a live walk."""
    return active_stops(s) or (deepcopy(s['original']) if s.get('mine_status')=='review' else [])


def planning_next_stop(s):
    return next((x for x in planning_stops(s) if x['node_id'] not in s['progress']),None)


def apply_operations(s,operations):
    stops=active_stops(s) or deepcopy(s['original'])
    for op in operations:
        pool_node(s,op.node_id)
        i=next((j for j,x in enumerate(stops) if x['node_id']==op.node_id),None)
        if op.action in ('remove','replace','move','stay') and op.node_id in s['progress']+s.get('arrived_nodes',[]):raise ValueError('completed_node_protected')
        if op.action=='keep':
            if i is None:raise ValueError('node_not_in_route')
        elif op.action=='insert':
            if i is not None:raise ValueError('duplicate_node')
            stops.insert(len(stops) if op.index is None else op.index,dict(node_id=op.node_id,extra_stay_minutes=op.minutes if op.minutes is not None else 0 if s.get('free_roam') else 20))
        elif op.action=='remove':
            if i is None:raise ValueError('node_not_in_route')
            stops.pop(i)
        elif op.action=='move':
            if i is None or op.index is None:raise ValueError('invalid_move')
            stops.insert(op.index,stops.pop(i))
        elif op.action=='replace':
            if i is None or not op.target_id:raise ValueError('invalid_replace')
            pool_node(s,op.target_id);stops[i]={**stops[i],'node_id':op.target_id}
        elif op.action=='stay':
            if i is None or op.minutes is None:raise ValueError('invalid_stay')
            stops[i]['extra_stay_minutes']=op.minutes
    return stops

def reverse_remaining(s):
    protected=set(s['progress']+s.get('arrived_nodes',[]))
    stops=active_stops(s) or deepcopy(s['original']);done=[x for x in stops if x['node_id'] in protected]
    rest=[x for x in stops if x['node_id'] not in protected]
    return done+[{**x,'direction':'reverse' if x.get('direction','forward')=='forward' else 'forward'} for x in reversed(rest)]


class Validator:
    def __init__(self,maps):self.maps=maps
    def walk(self,s,a,b):
        if a and b and a.get('coordinate_system')==b.get('coordinate_system') and abs(a['lat']-b['lat'])<1e-7 and abs(a['lng']-b['lng'])<1e-7:
            return {'status':'verified','minutes':0.,'distance_m':0.,'polyline':[[a['lng'],a['lat']],[b['lng'],b['lat']]],'roads':[],'basis':'identical_coordinates','retrieved_at':now()}
        key=digest([a,b]);cached=s['walking_cache'].get(key)
        if cached and datetime.now(timezone.utc).timestamp()-cached['cached_at']<1800:return cached['result']
        result=self.maps.walk(a,b)
        if result.get('status')=='verified':s['walking_cache'][key]={'cached_at':datetime.now(timezone.utc).timestamp(),'result':result}
        return result

    @staticmethod
    def uses_street(leg,node):
        steps=leg.get('steps')
        if steps:
            named=sum(step.get('distance_m') or 0 for step in steps if step.get('road')==node['name'])
            if named>22:return True
            if all(step.get('road') for step in steps):return False
        elif node['name'] in leg.get('roads',[]):return True
        # Amap may omit a road label on a step. Check actual overlap with the skipped segment.
        from .mine_walk import project,route_point
        from .lab_maps import distance
        street=node['spatial'].get('route',{}).get('polyline',[])
        line=leg.get('polyline',[])
        if len(street)<2 or len(line)<2:return False
        length=sum(distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]}) for a,b in zip(line,line[1:]))
        close=[]
        for metres in range(0,min(round(length),3500),15):
            p=project(route_point(line,metres),street)
            if p['gap']<13:close.append(p['along'])
        return len(close)>=4 and max(close)-min(close)>=40

    def around_streets(self,s,a,b,leg,avoided,neighbours):
        from .lab_maps import distance
        from .mine_walk import project
        def usable(path):
            return (path.get('status')=='verified' and (path.get('roads') or path.get('distance_m', 9999)<=22)
                    and not any(self.uses_street(path,node) for node in avoided))
        if usable(leg):return leg
        points=[node['spatial']['entry'] for node in s['nodes'].values()
                if node.get('junction_key') and node['status']=='verified' and node['spatial'].get('entry')]
        roads = list(dict.fromkeys([*(node['name'] for node in neighbours if node and node['kind']=='segment'),
                                    *(leg.get('roads') or ()), *(node['name'] for node in avoided)]))
        for road in roads[:4]:
            key='nearby_junctions:'+road
            cache=s.setdefault('route_waypoints',{})
            if key not in cache:
                cache[key]=[r['location'] for r in self.maps.search(road+' 路口') if r.get('location')
                            and road in r['name'] and ('交叉口' in r['name'] or '路口' in r['name'])]
            points.extend(cache[key])
        unique={digest(p):p for p in points}
        close=[p for p in unique.values() if distance(a,p)>25 and distance(b,p)>25 and distance(a,p)+distance(b,p)<1800
               and all((project(p,n['spatial'].get('route',{}).get('polyline',[])) or {}).get('gap',9999)>25 for n in avoided)]
        close.sort(key=lambda p:distance(a,p)+distance(b,p))
        paths=[]
        reachable_start=[];reachable_end=[]
        def combine(parts):
            return {'status':'verified','polyline':[point for part in parts for point in part['polyline']],
                    'roads':[name for part in parts for name in part.get('roads',[])],
                    'steps':[step for part in parts for step in part.get('steps',[])],
                    'minutes':sum(part['minutes'] for part in parts),'distance_m':sum(part['distance_m'] for part in parts),
                    'basis':'amap_walking_via_named_junction','retrieved_at':now(),'origin':a,'destination':b}
        for point in close[:5]:
            first=self.walk(s,a,point)
            second=self.walk(s,point,b)
            first_ok,second_ok=usable(first),usable(second)
            if first_ok and second_ok:paths.append(combine([first,second]))
            elif first_ok:reachable_start.append((point,first))
            elif second_ok:reachable_end.append((point,second))
        if not paths:
            for left,first in reachable_start[:2]:
                for right,second in reachable_end[:2]:
                    middle=self.walk(s,left,right)
                    if usable(middle):paths.append(combine([first,middle,second]))
        return min(paths,key=lambda x:x['minutes']) if paths else {'status':'unknown','error':'skipped_street_still_on_path'}

    def validate(self,s,stops,avoid_segments=(),constraints=None,start_from_position=False):
        errors=[];warnings=[];legs=[];total_walk=0.;total_distance=0.;stay=0.;previous=None;seen=[]
        prior=None
        current=planning_stops(s)
        existing_pairs={(a['node_id'],b['node_id']) for a,b in zip(current,current[1:])}
        old_version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
        old_legs={(x['to_node'],x['kind']):x for x in (old_version or {}).get('validation',{}).get('legs',[])}
        previous_links={x['to_node']:x for x in (old_version or {}).get('validation',{}).get('legs',[])
                        if x['kind']=='connector' and (x.get('basis')=='amap_walking_via_named_junction' or
                                                       (s.get('published_walk') and x.get('status')=='verified'))}
        constraints=constraints or {}
        limits={key:constraints.get(key,s['preferences'].get(key)) for key in ROUTE_LIMITS}
        avoided=[pool_node(s,nid) for nid in avoid_segments]
        named_avoided=[{'name':name,'kind':'segment','spatial':{}} for name in limits['avoid_streets'] or ()]
        progress=set(s['progress']+s.get('arrived_nodes',[]));future_stay=0
        actual_origin=None
        if start_from_position and s.get('mine_status')=='walking':
            from .mine_walk import usable_fix
            if usable_fix(s,100):actual_origin=s['position']['location']
        first_future=next((x['node_id'] for x in stops if x['node_id'] not in progress),None)
        def error(code,nid=None):errors.append(dict(code=code,node_id=nid,severity='error'))
        if not stops:error('empty_route')
        if s['preferences'].get('unresolved_constraints'):error('explicit_constraints_unverified')
        for raw in stops:
            try:
                stop=Stop.model_validate(raw);n=pool_node(s,stop.node_id)
            except ValueError:error('invalid_node_or_fields');continue
            nid=n['node_id'];seen.append(nid);stay+=stop.extra_stay_minutes
            if nid not in progress:future_stay+=stop.extra_stay_minutes
            if nid not in progress and n['valid_until'] and n['valid_until']<now():error('node_expired',nid)
            if n['status']!='verified':error('node_not_verified',nid);continue
            if not n['source_refs'] or any(x not in s['evidence'] for x in n['source_refs']):error('missing_evidence',nid)
            sp=n['spatial'];entry=sp.get('entry');exit_=sp.get('exit',entry)
            if n['kind']=='segment' and stop.direction=='reverse':entry,exit_=exit_,entry
            if not entry:error('entry_unknown',nid);continue
            if n['kind']=='point' and not sp.get('entry_basis'):error('point_entry_unverified',nid)
            if n['attributes'].get('typecode',{}).get('value')=='150500' and sp.get('entry_basis')!='provider_entrance':error('metro_entrance_unverified',nid)
            if n['kind']=='area':
                if not sp.get('entry_basis'):error('area_entry_unverified',nid)
                if sp.get('boundary_status')!='verified':
                    if sp.get('polygon'):error('fabricated_area_boundary',nid)
                    warnings.append(dict(code='area_internal_distance_unknown',node_id=nid))
                event=n['attributes'].get('event_dates')
                if event:
                    if event['status']!='known' or not s['date']:error('event_date_unknown',nid)
                    elif not event['value']['start']<=s['date']<=event['value']['end']:error('event_not_active',nid)
            if nid not in progress and n['attributes'].get('open_status',{}).get('value')=='closed':error('known_closed',nid)
            if nid not in progress and n['attributes'].get('category',{}).get('value') in s['preferences'].get('route_exclude',s['preferences'].get('exclude',[])):error('excluded_category',nid)
            if nid not in progress and n.get('classic_id') in s.get('planning_constraints',{}).get('avoid_poi_ids',[]) and not n.get('must_go'):error('excluded_place',nid)
            fact_name=n['attributes'].get('name',{}).get('value',n['name'])
            if nid not in progress and any(t.casefold() in fact_name.casefold() for t in s['preferences'].get('route_avoid_terms',s['preferences'].get('avoid_terms',[]))):error('explicit_term_excluded',nid)
            if n['attributes'].get('opening_hours',{}).get('status')!='known':warnings.append(dict(code='opening_unknown',node_id=nid))
            link_origin=actual_origin if nid==first_future and actual_origin else previous
            if link_origin:
                preserved=previous_links.get(nid,{})
                unchanged=bool(prior and (prior['node_id'],nid) in existing_pairs and link_origin==previous)
                historical=old_legs.get((nid,'connector')) if unchanged and nid in progress else None
                leg=historical or (preserved if unchanged and preserved.get('origin')==link_origin and preserved.get('destination')==entry else self.walk(s,link_origin,entry))
                protected_streets = ([] if unchanged else avoided) + named_avoided
                if protected_streets and nid not in progress:
                    leg=self.around_streets(s,link_origin,entry,leg,protected_streets,[prior,n])
                legs.append({**leg,'to_node':nid,'kind':'connector','origin':leg.get('origin',link_origin) if historical else link_origin,'destination':entry})
                if leg.get('status')!='verified' and not (historical and leg.get('status')=='estimate'):
                    error(leg.get('error','walking_unavailable'),nid)
                else:total_walk+=leg['minutes'];total_distance+=leg['distance_m']
            if n['kind']=='segment':
                internal=sp.get('route',{})
                anchor_ids=sp.get('anchor_ids',[])
                if not anchor_ids or [s['nodes'].get(x,{}).get('revision') for x in anchor_ids]!=sp.get('anchor_revisions'):error('segment_anchor_changed',nid)
                if any(s['nodes'].get(x,{}).get('status')!='verified' or (s['nodes'].get(x,{}).get('valid_until') or '9999')<now() for x in anchor_ids):error('segment_anchor_unverified_or_expired',nid)
                if stop.direction=='reverse' and anchor_ids:
                    anchors=[s['nodes'].get(x,{}).get('spatial',{}).get('entry') for x in reversed(anchor_ids)]
                    pieces=[self.walk(s,a,b) for a,b in zip(anchors,anchors[1:]) if a and b]
                    if len(pieces)!=len(anchors)-1 or any(p.get('status')!='verified' or n['name'] not in p.get('roads',[]) for p in pieces):error('reverse_segment_unverified',nid)
                    else:internal={'status':'verified','minutes':sum(p['minutes'] for p in pieces),'distance_m':sum(p['distance_m'] for p in pieces),'polyline':[pt for p in pieces for pt in p['polyline']],'roads':[r for p in pieces for r in p.get('roads',[])]}
                if not exit_ or exit_==entry or internal.get('status')!='verified' or not sp.get('target_street_verified'):
                    error('segment_not_verified',nid)
                else:
                    # Street geometry is independently checked again, not just trusted by status.
                    roads=internal.get('roads',[])
                    if not any(n['name']==r for r in roads):error('segment_target_street_missing',nid)
                    if not internal.get('polyline') or not sp.get('via_verified'):error('segment_geometry_missing',nid)
                    if nid not in progress and n['name'] in (limits['avoid_streets'] or ()):error('skipped_street_still_on_path',nid)
                    total_walk+=internal['minutes'];total_distance+=internal['distance_m']
                    legs.append({'to_node':nid,'kind':'segment',**internal})
            previous=exit_;prior=n
        if len(set(seen))!=len(seen):error('duplicate_node')
        last=max((i for i,x in enumerate(current) if x['node_id'] in progress),default=-1)
        old_completed=current[:last+1]
        if old_completed and stops[:len(old_completed)]!=old_completed:error('completed_prefix_protected')
        required=constraints.get('required',[x['node_id'] for x in current if s['nodes'][x['node_id']].get('must_go')])
        for nid in required:
            if nid not in seen:error('must_go_removed',nid)
        if limits['start_id'] and not progress and (not seen or seen[0]!=limits['start_id']):
            error('specified_start_changed',limits['start_id'])
        if limits['destination_id'] and (not seen or seen[-1]!=limits['destination_id']):
            error('specified_destination_changed',limits['destination_id'])
        incomplete=any(w['code']=='area_internal_distance_unknown' for w in warnings)
        total=round(total_walk+stay,1) if not errors and not incomplete else None
        future=[leg for leg in legs if leg['to_node'] not in progress and leg.get('status')=='verified']
        future_minutes=sum(leg['minutes'] for leg in future)+future_stay
        future_m=sum(leg['distance_m'] for leg in future)
        incomplete_future=any(w['code']=='area_internal_distance_unknown' and w['node_id'] not in progress for w in warnings)
        if limits['hard_minutes'] is not None:
            if incomplete_future:error('hard_budget_unknown_area_distance')
            elif not errors and future_minutes>limits['hard_minutes']+1e-6:error('hard_budget_exceeded')
        if limits['max_walking_m'] is not None:
            if incomplete_future:error('max_walking_distance_unknown')
            elif not errors and future_m>limits['max_walking_m']+1e-6:error('max_walking_distance_exceeded')
        if limits['target_minutes'] is not None and not errors and future_minutes>limits['target_minutes']:
            warnings.append({'code':'preferred_duration_exceeded'})
        if limits['target_minutes'] is None and not s.get('free_roam') and total is not None and total>s['minutes']:
            warnings.append({'code':'preferred_duration_exceeded'})
        return dict(passed=not errors,errors=errors,warnings=warnings,legs=legs,
                    walking_minutes=round(total_walk,1) if not errors else None,
                    distance_m=round(total_distance) if not errors else None,stay_minutes=stay,total_minutes=total,
                    remaining_walking_minutes=round(future_minutes-future_stay,1) if not errors else None,
                    remaining_distance_m=round(future_m) if not errors else None,
                    remaining_total_minutes=round(future_minutes,1) if not errors and not incomplete_future else None,
                    duration_complete=not incomplete,internal_area_distance='unknown' if incomplete else 'not_applicable',
                    validated_at=now())
    def propose(self,s,stops,origin='user_request',avoid_segments=(),constraints=None):
        # Even a failed proposal is reviewable, but cannot be applied.
        parsed=[Stop.model_validate(x).model_dump() for x in stops]
        result=self.validate(s,parsed,avoid_segments,constraints,start_from_position=origin=='walk_assistant_request');pid=uid('proposal')
        proof=proposal_fingerprint(s,parsed) if s.get('mode')=='make_it_mine' else fingerprint(s)
        s['proposals'][pid]=dict(id=pid,stops=parsed,origin=origin,validation=result,fingerprint=proof,
                                 route_fingerprint=s.get('mode')=='make_it_mine',avoid_segments=list(avoid_segments),
                                 constraints=deepcopy(constraints or {}),created_at=now())
        return s['proposals'][pid]
    def confirm(self,s,pid):
        p=s['proposals'].get(pid)
        if not p:raise ValueError('proposal_not_found')
        proof=proposal_fingerprint(s,p['stops']) if p.get('route_fingerprint') else fingerprint(s)
        if p['fingerprint']!=proof:raise ValueError('stale_proposal_revalidate')
        constraints=p.get('constraints',{})
        result=self.validate(s,p['stops'],p.get('avoid_segments',[]),constraints,
                             start_from_position=p.get('origin')=='walk_assistant_request')
        if not result['passed']:raise ValueError('validation_failed')
        if 'required' in constraints:
            for stop in [*planning_stops(s),*p['stops']]:
                node=pool_node(s,stop['node_id'])
                node['must_go']=stop['node_id'] in constraints['required']
        if updates:= {key:constraints[key] for key in ROUTE_LIMITS if key in constraints}:
            s['preferences'].update(updates);s['preference_revision']+=1
        v=dict(id=uid('version'),stops=deepcopy(p['stops']),validation=result,created_at=now(),previous=s['active_version'],
               constraints=deepcopy(constraints))
        s['versions'].append(v);s['active_version']=v['id'];s['proposals']={}
        return v
