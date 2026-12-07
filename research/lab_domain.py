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


def active_stops(s):
    return next((deepcopy(v['stops']) for v in s['versions'] if v['id']==s['active_version']),[])


def apply_operations(s,operations):
    stops=active_stops(s) or deepcopy(s['original'])
    for op in operations:
        pool_node(s,op.node_id)
        i=next((j for j,x in enumerate(stops) if x['node_id']==op.node_id),None)
        if op.action in ('remove','replace','move','stay') and op.node_id in s['progress']:raise ValueError('completed_node_protected')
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
    stops=active_stops(s) or deepcopy(s['original']);done=[x for x in stops if x['node_id'] in s['progress']]
    rest=[x for x in stops if x['node_id'] not in s['progress']]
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
    def validate(self,s,stops):
        errors=[];warnings=[];legs=[];total_walk=0.;total_distance=0.;stay=0.;previous=None;seen=[]
        def error(code,nid=None):errors.append(dict(code=code,node_id=nid,severity='error'))
        if not stops:error('empty_route')
        if s['preferences'].get('unresolved_constraints'):error('explicit_constraints_unverified')
        for raw in stops:
            try:
                stop=Stop.model_validate(raw);n=pool_node(s,stop.node_id)
            except ValueError:error('invalid_node_or_fields');continue
            nid=n['node_id'];seen.append(nid);stay+=stop.extra_stay_minutes
            if n['valid_until'] and n['valid_until']<now():error('node_expired',nid)
            if n['status']!='verified':error('node_not_verified',nid);continue
            if not n['source_refs'] or any(x not in s['evidence'] for x in n['source_refs']):error('missing_evidence',nid)
            sp=n['spatial'];entry=sp.get('entry');exit_=sp.get('exit',entry)
            if n['kind']=='segment' and stop.direction=='reverse':entry,exit_=exit_,entry
            if not entry:error('entry_unknown',nid);continue
            if n['kind']=='point' and not sp.get('entry_basis'):error('point_entry_unverified',nid)
            if n['kind']=='area':
                if not sp.get('entry_basis'):error('area_entry_unverified',nid)
                if sp.get('boundary_status')!='verified':
                    if sp.get('polygon'):error('fabricated_area_boundary',nid)
                    warnings.append(dict(code='area_internal_distance_unknown',node_id=nid))
                event=n['attributes'].get('event_dates')
                if event:
                    if event['status']!='known' or not s['date']:error('event_date_unknown',nid)
                    elif not event['value']['start']<=s['date']<=event['value']['end']:error('event_not_active',nid)
            if n['attributes'].get('open_status',{}).get('value')=='closed':error('known_closed',nid)
            if n['attributes'].get('category',{}).get('value') in s['preferences'].get('exclude',[]):error('excluded_category',nid)
            fact_name=n['attributes'].get('name',{}).get('value',n['name'])
            if any(t.casefold() in fact_name.casefold() for t in s['preferences'].get('avoid_terms',[])):error('explicit_term_excluded',nid)
            if n['attributes'].get('opening_hours',{}).get('status')!='known':warnings.append(dict(code='opening_unknown',node_id=nid))
            if previous:
                leg=self.walk(s,previous,entry);legs.append({'to_node':nid,'kind':'connector',**leg})
                if leg.get('status')!='verified':error('walking_unavailable',nid)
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
                    total_walk+=internal['minutes'];total_distance+=internal['distance_m']
                    legs.append({'to_node':nid,'kind':'segment',**internal})
            previous=exit_
        if len(set(seen))!=len(seen):error('duplicate_node')
        current=active_stops(s)
        old_completed=[x for x in current if x['node_id'] in s['progress']]
        if old_completed and stops[:len(old_completed)]!=old_completed:error('completed_prefix_protected')
        for x in current:
            n=s['nodes'][x['node_id']]
            if n.get('must_go') and x['node_id'] not in seen:error('must_go_removed',x['node_id'])
        incomplete=any(w['code']=='area_internal_distance_unknown' for w in warnings)
        total=round(total_walk+stay,1) if not errors and not incomplete else None
        hard=s['preferences'].get('hard_minutes')
        if hard is not None and incomplete:error('hard_budget_unknown_area_distance')
        if total is not None and hard is not None and total>hard:error('hard_budget_exceeded')
        if not s.get('free_roam') and total is not None and total>s['minutes']:warnings.append({'code':'preferred_duration_exceeded'})
        return dict(passed=not errors,errors=errors,warnings=warnings,legs=legs,
                    walking_minutes=round(total_walk,1) if not errors else None,
                    distance_m=round(total_distance) if not errors else None,stay_minutes=stay,total_minutes=total,
                    duration_complete=not incomplete,internal_area_distance='unknown' if incomplete else 'not_applicable',
                    validated_at=now())
    def propose(self,s,stops,origin='user_request'):
        # Even a failed proposal is reviewable, but cannot be applied.
        parsed=[Stop.model_validate(x).model_dump() for x in stops]
        result=self.validate(s,parsed);pid=uid('proposal')
        s['proposals'][pid]=dict(id=pid,stops=parsed,origin=origin,validation=result,fingerprint=fingerprint(s),created_at=now())
        return s['proposals'][pid]
    def confirm(self,s,pid):
        p=s['proposals'].get(pid)
        if not p:raise ValueError('proposal_not_found')
        if p['fingerprint']!=fingerprint(s):raise ValueError('stale_proposal_revalidate')
        result=self.validate(s,p['stops'])
        if not result['passed']:raise ValueError('validation_failed')
        v=dict(id=uid('version'),stops=deepcopy(p['stops']),validation=result,created_at=now(),previous=s['active_version'])
        s['versions'].append(v);s['active_version']=v['id'];s['proposals']={}
        return v
