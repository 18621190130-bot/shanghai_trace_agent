"""Make it mine adapter: shared research services, independent task persistence."""
from copy import deepcopy
import hashlib
import json
import time
from urllib.parse import urlsplit
from .lab_service import Lab,Store
from .lab_maps import Maps,distance
from .lab_domain import Strict,ROUTE_LIMITS,evidence,active_stops,pool_node,now
from .mine_verification import AutoVerifier
from . import mine_imports
from .lab_import import Importer, PRIVATE
from .providers import ROOT
from .mine_walk import (next_stop_distance,update_progress,update_motion,business_time,geometry,record_walking,next_stop,
                        usable_fix,project,sync_route_progress,reconcile_legacy_simulation)
from .rolling_discovery import RollingWalkDiscovery,RollingConfig
from .discovery_jobs import DiscoveryJobs
from .serendipity import history_entry,time_context
from .discovery_bundle import select_bundle
from .discovery_records import preserve_records
from .serendipity import references
from .lab_server import Command,Position,Compare
from pydantic import Field,model_validator
from typing import Literal

class AccessFix(Position):
    mode:Literal['gps']='gps'

class StartSearch(Command):
    query:str=Field(min_length=1,max_length=100)
class StartPlace(Command):
    poi_id:str=Field(min_length=1,max_length=100)

class WalkStart(Command):
    pass
class BranchCommand(Command):
    node_id:str
class SimulationStep(Strict):
    route_version:str
    from_m:float=Field(ge=0,allow_inf_nan=False)
    to_m:float=Field(ge=0,allow_inf_nan=False)
class WalkPosition(Position):
    elapsed:float=Field(default=0,ge=0,le=120,allow_inf_nan=False)
    simulation_step:SimulationStep|None=None
    @model_validator(mode='after')
    def check_simulation(self):
        if self.simulation_step and self.mode!='simulation':raise ValueError('simulation_step_requires_simulation')
        return self
class Simulate(Command):
    operation:Literal['fork','reset','smart_start']='fork'
class WalkChat(Command):
    language:Literal['en','zh']='zh'
    request_id:str|None=Field(default=None,pattern=r'^[a-zA-Z0-9_-]{1,80}$')
    text:str=Field(min_length=1,max_length=1500)

class CardExposure(Strict):
    node_id:str|None=Field(default=None,min_length=1,max_length=64)
    bundle_id:str|None=Field(default=None,min_length=1,max_length=64)
    milliseconds:int=Field(ge=1,le=3_600_000)
    members:dict[str,int]=Field(default_factory=dict,max_length=3)
    @model_validator(mode='after')
    def check_target(self):
        if bool(self.node_id)==bool(self.bundle_id):raise ValueError('one_exposure_target_required')
        if self.node_id and self.members or any(not (1<=len(k)<=64 and 0<=v<=self.milliseconds) for k,v in self.members.items()):
            raise ValueError('invalid_exposure_members')
        return self

class DiscoveryUI(Strict):
    paused:bool

class CachedMaps(Maps):
    report_nearby_errors=True
    fields='business,photos,navi'
    def __init__(self,store):super().__init__();self.store=store
    def cached(self,kind,args,fn,ttl=86400,cache_empty=False):
        if not getattr(self,'cache_enabled',True):return fn()
        key=hashlib.sha256(json.dumps([kind,args],sort_keys=True).encode()).hexdigest()
        with self.store.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS mine_map_cache(key TEXT PRIMARY KEY,payload TEXT,at REAL)')
            row=c.execute('SELECT payload,at FROM mine_map_cache WHERE key=?',(key,)).fetchone()
        if row and time.time()-row[1]<ttl:return json.loads(row[0])
        result=fn()
        if (result or cache_empty and isinstance(result,list)) and (not isinstance(result,dict) or result.get('status')!='unknown'):
            with self.store.db() as c:c.execute('INSERT OR REPLACE INTO mine_map_cache VALUES(?,?,?)',(key,json.dumps(result,ensure_ascii=False),time.time()))
        return result
    def search(self,name):return self.cached('search_entrances_v2',name,lambda:super(CachedMaps,self).search(name))
    def house_number(self, street, number):
        return self.cached('house_number', [street, number], lambda: super(CachedMaps, self).house_number(street, number))
    def walk(self,a,b):return self.cached('walk',[a,b],lambda:super(CachedMaps,self).walk(a,b),1800)
    def detail(self,pid):return self.cached('detail_entrances_v2',pid,lambda:super(CachedMaps,self).detail(pid))
    def nearby(self,*args):return self.cached('nearby',args,lambda:super(CachedMaps,self).nearby(*args),300)
    def search_around(self,origin,*,keywords=None,types=None,radius=800,page=1,page_size=25,sort='distance'):
        params={'keywords':keywords,'types':'|'.join(sorted(set(types.split('|')))) if types else None,
                'radius':radius,'page':page,'page_size':page_size,'sort':sort}
        return self.cached('around_v5',[origin,params],lambda:super(CachedMaps,self).search_around(origin,**params),300)
    def assistant_detail(self,pid):
        return self.cached('assistant_detail_v1',pid,lambda:super(CachedMaps,self).detail(pid),300)
    def polygon(self,bounds,categories,page=1):
        return self.cached('polygon_v5',[bounds,sorted(categories),page],
            lambda:super(CachedMaps,self).polygon(bounds,categories,page),1200,cache_empty=True)
    def services(self,origin,category):
        def request():
            return self.search_around(origin,types={'toilet':'200300','convenience':'060200'}[category],
                                      radius=1000,page_size=10)
        return self.cached('services',[origin,category],request,300)

class MineLab(Lab):
    def __init__(self,store=None,maps=None,rolling_config=None,background_prefetch=True,**kw):
        store=store or Store(ROOT/'data/private/make_it_mine.sqlite3')
        if kw.get('importer') is None:
            # Keep the legacy local ledger. Render stores its daily budget beside
            # make_it_mine.sqlite3 on the persistent disk, not in the source tree.
            budget = None if store.path.parent == PRIVATE.parent.parent else store.path.with_name('guide_budget.sqlite3')
            kw['importer'] = Importer(budget_path=budget)
        super().__init__(store,maps or CachedMaps(store),**kw)
        mine_imports.setup(store)
        self.discovery=RollingWalkDiscovery(self.maps,self.ai,self.validator,rolling_config,policy=self.discovery.policy)
        self.background_prefetch=background_prefetch;self.discovery_jobs=DiscoveryJobs(self)
        self.chat_events={}
        self.published_walk_check=None
        self.schemas={'start':WalkStart,'access':Command,'access_fix':AccessFix,'start_search':StartSearch,'start_place':StartPlace,'preview':BranchCommand,'branch':BranchCommand,'return':Command,'cancel_branch':Command,'end':Command,'position':WalkPosition,'simulation':Simulate,'chat':WalkChat,'compare':Compare,
                      'preview_adjust':WalkChat,'discard_preview':Command,'prepare_walk':Command}
        with store.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS mine_owners(task_id TEXT PRIMARY KEY,owner TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS mine_card_exposure(task_id TEXT, node_id TEXT, milliseconds INTEGER, PRIMARY KEY(task_id,node_id))')
            c.execute('CREATE TABLE IF NOT EXISTS mine_bundle_exposure(task_id TEXT, bundle_id TEXT, milliseconds INTEGER, PRIMARY KEY(task_id,bundle_id))')
            c.execute('CREATE TABLE IF NOT EXISTS mine_discovery_ui(task_id TEXT PRIMARY KEY, paused INTEGER NOT NULL)')

    def shutdown(self):
        self.discovery_jobs.closed=True
        self.executor.shutdown()
        self.discovery_jobs.shutdown()

    def prefetch_maps(self):
        return CachedMaps(self.store) if isinstance(self.maps,CachedMaps) else self.maps

    def ui_paused(self,tid):
        with self.store.db() as c:row=c.execute('SELECT paused FROM mine_discovery_ui WHERE task_id=?',(tid,)).fetchone()
        return bool(row and row[0])

    def set_ui_paused(self,tid,paused):
        with self.store.db() as c:
            c.execute('INSERT INTO mine_discovery_ui VALUES(?,?) ON CONFLICT(task_id) DO UPDATE SET paused=excluded.paused',(tid,int(paused)))

    def position_input(self,s,a):
        """Calibrate WGS84 once locally, instead of calling Amap at every GPS fix."""
        pos=a['location']
        if pos['coordinate_system']!='WGS84':return a
        from src.geo_utils import wgs84_to_gcj02
        lat,lng=wgs84_to_gcj02(pos['lat'],pos['lng'])
        real=time.time();anchor=s.get('gps_conversion_anchor')
        if not anchor or real-anchor['at']>=900 or distance(anchor['origin'],pos)>2000:
            try:
                verified=self.maps.convert(pos)
                anchor={'origin':deepcopy(pos),'at':real,'delta_lat':verified['lat']-lat,'delta_lng':verified['lng']-lng,'verified':True}
            except Exception:
                anchor={'origin':deepcopy(pos),'at':real,'delta_lat':0.,'delta_lng':0.,'verified':False}
            s['gps_conversion_anchor']=anchor
        # Conservative accuracy margin for interpolated conversion, marked in
        # state for research. Real walking paths still use Amap GCJ02.
        loc={'lat':lat+anchor['delta_lat'],'lng':lng+anchor['delta_lng'],'coordinate_system':'GCJ02'}
        s['gps_coordinate_basis']='amap_calibrated_local' if anchor['verified'] else 'approximate_local'
        return {**a,'location':loc,'accuracy':a['accuracy']+(5 if anchor['verified'] else 12)}

    def submit(self,tid,revision,action,args):
        with self.lock:
            result=super().submit(tid,revision,action,args)
            if action=='chat' and (key:=args.get('request_id')):
                self.chat_events[tid,key]=[time.monotonic(),[]]
                if len(self.chat_events)>64:self.chat_events.pop(next(iter(self.chat_events)))
            return result

    def publish_chat(self,tid,request_id,event,value):
        with self.lock:
            entry=self.chat_events.get((tid,request_id))
            if entry and time.monotonic()-entry[0]<300:
                entry[1].append((event,value))

    def chat_updates(self,tid,request_id,offset):
        with self.lock:
            entry=self.chat_events.get((tid,request_id))
            return entry[1][offset:] if entry and time.monotonic()-entry[0]<300 else None

    def run(self,tid,action,args):
        try:super().run(tid,action,args)
        finally:
            if action=='chat':self.publish_chat(tid,args.get('request_id'),'done',None)
            if action=='position':self.finalize_exposure(tid)
            self.discovery_jobs.drain(tid)
            if self.background_prefetch and action in ('start','position','preferences','confirm','cancel_branch','chat','feedback','state'):
                self.discovery_jobs.launch(tid)

    def exposure_ms(self, tid, nid):
        with self.store.db() as conn:
            row=conn.execute('SELECT milliseconds FROM mine_card_exposure WHERE task_id=? AND node_id=?',(tid,nid)).fetchone()
        return row[0] if row else 0

    def bundle_exposure(self,s):
        event=s.get('discovery_bundle')
        if not event:return 0
        with self.store.db() as c:row=c.execute('SELECT milliseconds FROM mine_bundle_exposure WHERE task_id=? AND bundle_id=?',(s['id'],event['id'])).fetchone()
        return row[0] if row else 0

    def exposure_data(self,s):
        event=s.get('discovery_bundle')
        if not event:return {}
        return {'visible_bundle_ms':self.bundle_exposure(s),
                'visible_member_ms':{nid:self.exposure_ms(s['id'],nid) for nid in event['member_ids']}}

    def record_exposure(self,tid,item):
        s=self.store.get(tid)
        if item.bundle_id:
            event=s.get('discovery_events',{}).get(item.bundle_id)
            if not event or not set(item.members)<=set(event['member_ids']):raise KeyError('not_found')
        elif item.node_id not in s.get('discovery_log',{}):raise KeyError('not_found')
        with self.store.db() as conn:
            if item.bundle_id:
                conn.execute('''INSERT INTO mine_bundle_exposure VALUES(?,?,?) ON CONFLICT(task_id,bundle_id)
                    DO UPDATE SET milliseconds=max(mine_bundle_exposure.milliseconds,excluded.milliseconds)''',(tid,item.bundle_id,item.milliseconds))
            values=item.members if item.bundle_id else {item.node_id:item.milliseconds}
            for nid,ms in values.items():
                conn.execute('''INSERT INTO mine_card_exposure VALUES(?,?,?) ON CONFLICT(task_id,node_id)
                    DO UPDATE SET milliseconds=max(mine_card_exposure.milliseconds,excluded.milliseconds)''',(tid,nid,ms))
        self.finalize_exposure(tid)

    def finalize_exposure(self, tid):
        with self.lock:
            if tid in self.busy:return
            s=self.store.get(tid)
            if not s.get('discovery_bundle'):return
            exposure=self.exposure_data(s)
            if self.discovery.finalize_bundle(s,exposure['visible_bundle_ms'],exposure['visible_member_ms']):
                self.store.save(s,s['revision'])
    def owned_new(self,owner):
        s=self.new();s.update(mode='make_it_mine',free_roam=True,mine_status='importing',roles=[],chat=[],branch=None,clock={'mode':'real','now':None},
                              spine_progress_m=0,card_visible_ms=self.discovery.config.visible_base_ms,
                              discovery_bundle=None,discovery_events={},discovery_hints=[],discovery_api_budget={})
        self.store.save(s,s['revision'])
        with self.store.db() as c:c.execute('INSERT INTO mine_owners VALUES(?,?)',(s['id'],owner))
        return s
    def check_owner(self,owner,tid):
        with self.store.db() as c:r=c.execute('SELECT 1 FROM mine_owners WHERE owner=? AND task_id=?',(owner,tid)).fetchone()
        if not r:raise KeyError('task_not_found')
    def owned_recent(self,owner):
        with self.store.db() as c:rows=c.execute('SELECT t.id FROM lab_tasks t JOIN mine_owners o ON o.task_id=t.id WHERE o.owner=? ORDER BY t.updated DESC LIMIT 20',(owner,)).fetchall()
        return [{'id':r[0],'status':s.get('mine_status','review')} for r in rows
                if not ((s:=self.store.get(r[0])).get('simulation_of') or s.get('classic_trip_id'))]
    def reconcile_simulation(self,tid):
        with self.lock:
            s=self.store.get(tid)
            if tid not in self.busy and reconcile_legacy_simulation(s):self.store.save(s,s['revision'])
            return s

    def dispatch(self,s,action,a):
        if s.get('mine_status')=='ended':
            if action=='end' and s.get('settlement'):return
            raise ValueError('walk_ended')
        if action not in ('compare', 'debug'):
            s.pop('arrived_nodes',None)  # Legacy provisional visits do not count as GPS arrivals.
            preserve_records(s)
            reconcile_legacy_simulation(s)
        if action=='import':
            return mine_imports.import_guide(self, s, a, super().dispatch)
        if action=='verify':AutoVerifier(self.maps).run(s);return
        if action=='select_point':
            super().dispatch(s,action,a)
            if s['mine_status']=='review':AutoVerifier(self.maps).run(s)
            return
        if action=='preferences':
            # Experience preferences never mutate the spine.
            before=deepcopy(s['original'])
            old_preferences=deepcopy(s['preferences'])
            if a.get('text'):
                super().dispatch(s,action,a)
            else:
                # Checkboxes control Serendipity only. Keep the route constraints
                # (including any historical explicit exclusions) independent.
                prefs=s['preferences']
                prefs.setdefault('route_exclude',deepcopy(prefs['exclude']))
                if 'avoid_terms' in prefs:prefs.setdefault('route_avoid_terms',deepcopy(prefs['avoid_terms']))
                prefs.update(include=list(dict.fromkeys(a['include'])),exclude=list(dict.fromkeys(a['exclude'])),
                             adjacent=a['adjacent'],willing_detour=a['willing_detour'])
                s['preference_revision']+=1
            assert s['original']==before
            # A category checkbox is not a request to remove hard route limits
            # or an explicitly stated exclusion/current need from the assistant.
            if not a.get('text'):
                for key in ('hard_minutes','avoid_terms','unresolved_constraints','current_need','current_need_at'):
                    if key in old_preferences:s['preferences'][key]=old_preferences[key]
                s['preferences']['current_need']=[c for c in s['preferences'].get('current_need',[]) if c in s['preferences']['include']]
                old_willing=bool(old_preferences.get('willing_detour') or old_preferences.get('explicit_long_detour'))
                if a['willing_detour']!=old_willing:
                    s['preferences'].update(explicit_long_detour=False,extra_walk_limit_minutes=None)
            s.setdefault('lookahead',{}).pop('candidates',None)
            s['last_discovery']=None
            include=s['preferences']['include'];exclude=s['preferences']['exclude']
            for role in s.get('roles',[]):
                if role['role']=='optional_experience':
                    category=s['nodes'][role['node_id']]['attributes'].get('category',{}).get('value')
                    role['preference_score']=1 if category in include else 0;role['excluded']=category in exclude
            s['active_discovery']=a.get('enabled',True)
            # An interest-only edit does not change a route fingerprint or
            # require walking API calls. Natural-language route constraints do.
            if a.get('text') and s['proposals']:
                previous=list(s['proposals'].values())[-1]
                s['proposals']={}
                self.validator.propose(s,previous['stops'],previous['origin'],previous.get('avoid_segments',()),previous.get('constraints'))
            return
        if action=='preview_adjust':
            if s['mine_status'] not in ('review','ready') or s.get('simulation_of'):
                raise ValueError('route_preview_not_available')
            from .mine_assistant import converse
            s['chat_language']=a.get('language','zh')
            return converse(self,s,a['text'],planning=True)
        if action=='discard_preview':
            if s['mine_status'] not in ('review','ready'):raise ValueError('route_preview_not_available')
            s['proposals']={k:p for k,p in s['proposals'].items() if not s['active_version'] and p.get('origin')=='automatic_import_review'}
            s.update(assistant_proposal=None,assistant_places=[],assistant_choices=[])
            return
        if action=='prepare_walk':
            if s['mine_status']!='ready' or not s['active_version'] or s['proposals'] or s.get('extraction_review'):
                raise ValueError('route_not_ready')
            s['preview_confirmed_version']=s['active_version']
            return
        if action=='confirm':
            proposal=s['proposals'].get(a['proposal_id'])
            checked_walk=None
            if s.get('published_walk') and self.published_walk_check and proposal and proposal['validation']['passed']:
                checked_walk=deepcopy(s['published_walk'])
                self.published_walk_check({**s,'published_walk':checked_walk},proposal['stops'],proposal['validation'])
            before=active_stops(s) or s['original'];walking=s.get('mine_status')=='walking';super().dispatch(s,action,a);s['mine_status']='walking' if walking else 'ready'
            if checked_walk:s['published_walk']=checked_walk
            s['removed_names']=[s['nodes'][x['node_id']]['name'] for x in before if x['node_id'] not in {y['node_id'] for y in active_stops(s)}]
            s.update(branch_preview=None,assistant_proposal=None,on_spine_experience=None)
            self.discovery.reset_route(s)
            if not walking:s['branch']=None
            if walking:
                s['spine_progress_m']=0;s.pop('route_fix',None);s.pop('projection',None)
                s.pop('segment_progress',None);s.pop('arrival_confirmation',None)
                sync_route_progress(s)
                if usable_fix(s):
                    s['projection']=project(s['position']['location'],geometry(s)[0])
                    if s['projection'] and s['projection']['gap']<=60:s['spine_progress_m']=s['projection']['along']
            return
        if action=='start_search':
            s['start_choices']=[{k:r.get(k) for k in ('poi_id','name','address','location')}
                                for r in self.maps.search(a['query']) if r.get('poi_id') and r.get('location')][:5]
            return
        if action=='start_place':
            choice=next((r for r in s.get('start_choices',[]) if r['poi_id']==a['poi_id']),None)
            if not choice:raise ValueError('unknown_starting_point')
            return self.dispatch(s,'access',{'origin':choice['location']})
        if action=='access_fix':
            if s['clock']['mode']=='simulation' or a['accuracy']>5000:raise ValueError('gpsLowQuality')
            super().dispatch(s,'position',self.position_input(s,a))
            return self.dispatch(s,'access',{})
        if action=='access':
            if not (a.get('origin') or s.get('position')) or not active_stops(s):raise ValueError('请先定位并确认路线')
            # Smart Start connects to the confirmed first stop; never rotate or sort the imported spine.
            stops=active_stops(s)
            if not self.validator.validate(s,stops)['passed']:raise ValueError('路线已变化，请重新核验')
            first=stops[0];node=s['nodes'][first['node_id']]
            dest=node['spatial']['exit' if node['kind']=='segment' and first.get('direction')=='reverse' else 'entry']
            origin=a.get('origin') or s['position']['location']
            s.update(start_origin=origin,start_destination=dest,branch=None)
            path=self.validator.walk(s,origin,dest)
            if path['status']!='verified':raise ValueError('guidanceUnavailable')
            s['start_destination']=dest;s['branch']={'kind':'start_access','origin':origin,'destination':dest,'segments':[path],'availability':'AVAILABLE','phase':'outbound'};return
        if action=='start':
            if s['mine_status']!='ready':raise ValueError('route_not_ready')
            # Classic simulations can replay the same offline estimates as fork_simulation.
            classic_sim = s.get('simulation_of') and s.get('classic_trip_id')
            if not classic_sim:
                r = self.validator.validate(s,active_stops(s))
                if not r['passed']:raise ValueError('路线已变化，请重新核验')
            stop=active_stops(s)[0];node=s['nodes'][stop['node_id']]
            first=node['spatial']['exit' if node['kind']=='segment' and stop.get('direction')=='reverse' else 'entry']
            if not usable_fix(s) or distance(s['position']['location'],first)>100:raise ValueError('startNeedsLocation')
            if not classic_sim and s.get('published_walk') and self.published_walk_check:
                self.published_walk_check(s,active_stops(s),r,immediate=True)
            s.update(mine_status='walking',walk_started_at=business_time(s),branch=None)
            update_progress(s)
            self.discovery.sync_context(s)
            return
        if action=='position':
            if s['clock']['mode']=='simulation':
                if a['mode']!='simulation':raise ValueError('模拟与真实会话隔离')
                if a.get('simulation_step') and a['simulation_step']['route_version']!=s['active_version']:
                    raise ValueError('stale_simulation_route')
                s['clock']['now']+=a.get('elapsed',0)
            elif a['mode']!='gps':raise ValueError('请先创建模拟会话')
            super().dispatch(s,action,self.position_input(s,a))
            branch=s.get('branch')
            if branch and branch.get('phase')=='returning' and branch.get('reentry') and usable_fix(s,35):
                if distance(s['position']['location'],branch['reentry'])<=max(28,s['position']['accuracy']+15):
                    hit=branch.get('return_confirmations',{'count':0,'at':business_time(s)-3})
                    if business_time(s)-hit['at']>=3:
                        hit={'count':hit['count']+1,'at':business_time(s)};branch['return_confirmations']=hit
                    if hit['count']>=2:
                        s.update(branch=None,visit_state='walking');self.discovery.resume_bundle(s)
                else:branch.pop('return_confirmations',None)
            keys=('progress','arrival_records','passed_unvisited','route_completion','current_node','visit_state',
                  'spine_progress_m','route_fix','remaining_distance_m','remaining_minutes_estimate',
                  'segment_progress','arrival_confirmation','assistant_proposal','branch_preview')
            previous={k:deepcopy(s[k]) for k in keys if k in s}
            before_progress=list(s['progress'])
            update_progress(s,a.get('simulation_step'),a.get('elapsed',0))
            if (commit:=a.get('_commit_gps')) and len(s['progress'])>len(before_progress):
                visited={r['node_id'] for r in s.get('arrival_records',[])}
                dispositions=[{'poi_id':s['nodes'][nid]['classic_id'],'visited':nid in visited}
                              for nid in s['progress'][len(before_progress):]]
                try:
                    snapshot=commit(dispositions)
                except Exception:
                    for k in keys:s.pop(k,None)
                    s.update(previous)
                    raise
                s.update(classic_revision=snapshot['state_revision'],classic_visited=snapshot['visited_poi_ids'])
                policy=snapshot.get('interaction_policy') or {}
                s['preferences'].update(target_minutes=snapshot['remaining_minutes'],
                                        hard_minutes=snapshot['remaining_minutes'] if policy.get('time_constraint_mode')=='hard' else None)
            if s['mine_status']=='walking':record_walking(s);update_motion(s)
            if s['mine_status']=='walking':
                s['discovery_paused_ui']=self.ui_paused(s['id'])
                if s.get('route_completion') and not previous.get('route_completion') and s.get('recommendations'):
                    self.discovery.move_to_hints(s)
                self.discovery.schedule(s,self.bundle_exposure(s))
                reason=self.discovery.ready(s,False,business_time(s))
                if not s.get('recommendations') and (s.get('discovery_prefetch') or {}).get('status')!='running':
                    if reason not in (None,'coverage_sufficient','api_cooldown'):s['discovery_status']=reason
                    elif s.get('lookahead',{}).get('candidates'):s['discovery_status']='upcoming'
            return
        if action=='discover':
            try:
                manual=a.get('manual',False)
                self.discovery.discard_legacy_cache(s)
                if not manual:
                    # Explicit diagnostic dispatch only; ordinary positions
                    # enqueue a separate background job after they are saved.
                    if s['id'] not in self.discovery_jobs.inflight:
                        self.discovery.prefetch(s);self.discovery.schedule(s,self.bundle_exposure(s))
                    return
                if s.get('classic_trip_id') and not s.get('simulation_of') and s.get('position'):
                    version=next((v for v in s['versions'] if v['id']==s['active_version']),None)
                    if version and not version['validation']['passed']:
                        result=self.validator.validate(s,version['stops'])
                        if not result['passed']:
                            s['last_discovery']={'at':business_time(s),'location':deepcopy(s['position']['location'])}
                            s['discovery_status']='service_error';return
                        version['validation']=result
                        s['spine_progress_m']=0;s.pop('route_fix',None);update_progress(s)
                snapshot=self.discovery.collect(s,manual,request_text=a.get('request_text',''));s['last_snapshot']=snapshot
                if snapshot['status']!='ok':s['discovery_status']=snapshot['status'];return
                result=self.discovery.rank(s,snapshot,a['mode']);s['last_ranking']=result
                chosen,_=select_bundle(result['all_scores'],references(s),business_time(s),self.discovery.policy,self.discovery.config)
                if chosen:
                    if s.get('recommendations'):self.discovery.move_to_hints(s)
                    for item in chosen:
                        item.update(algorithm=self.discovery.VERSION,context_key=self.discovery.context_key(s),verified_real=self.discovery.real_clock())
                        item['detour']['destination']=item['row'].get('entry') or item['row']['location']
                    self.discovery.record_event(s,chosen,self.discovery.forward_progress(s),manual=True)
                elif not s.get('recommendations'):s['discovery_status']='no_suitable_candidates'
                return
            except ValueError as error:
                if str(error)!='nearby_unavailable':raise
                s['discovery_status']='service_error'
                if s.get('position'):s['last_discovery']={'at':business_time(s),'location':deepcopy(s['position']['location'])}
                return
        if action=='state':
            # The business start time must not be replaced by wall time during simulation.
            s['active_discovery']=a['enabled']
            if not s.get('branch'):s['visit_state']=a['state']
            if not s['active_discovery']:
                if s.get('recommendations'):self.discovery.move_to_hints(s)
                s['discovery_status']='disabled'
            return
        if action=='preview':
            from .mine_assistant import preview_branch
            result=preview_branch(self,s,a['node_id'])
            if result['status'] not in ('needs_confirmation','shown_on_map'):raise ValueError(result['status'])
            return
        if action=='branch':
            from .assistant_places import navigation_row,result_facts
            from .serendipity import opening_at
            from datetime import datetime,timezone
            n=pool_node(s,a['node_id'])
            if not usable_fix(s):raise ValueError('gpsLowQuality')
            row,error=navigation_row(self,s,n['node_id'],s['position']['location'])
            if error:raise ValueError(error)
            if row.get('open_status')=='closed':raise ValueError('known_closed_at_arrival')
            if n['attributes'].get('category',{}).get('value') in s['preferences']['exclude']:raise ValueError('此地点属于明确排斥类别')
            if any(term.casefold() in n['name'].casefold() for term in s['preferences'].get('avoid_terms',[])):raise ValueError('此地点符合明确排斥项')
            candidate_view={**s,'active_version':None,'progress':[],
                            'preferences':{k:v for k,v in s['preferences'].items() if k not in ROUTE_LIMITS}}
            if not self.validator.validate(candidate_view,[{'node_id':n['node_id'],'extra_stay_minutes':0}])['passed']:raise ValueError('探索地点的入口、活动日期或约束尚未通过核验')
            available=s.get('recommendations',[])+s.get('discovery_hints',[])
            recommendation=next((x for x in available if x['node_id']==n['node_id']),None)
            preview=s.get('branch_preview') or {}
            before_next=preview.get('node_id')==n['node_id'] and preview.get('before_next',False)
            d=self.discovery.detour(s,row,planned=recommendation,forward_only=False,before_next=before_next)
            if d['status']!='verified':raise ValueError('walking_unavailable')
            open_state=opening_at(row,datetime.fromtimestamp(business_time(s)+60*d['legs'][0]['minutes'],timezone.utc))
            if open_state=='closed':
                raise ValueError('known_closed_at_arrival')
            hard=s['preferences'].get('hard_minutes')
            if hard is not None:
                update_progress(s)
                remaining=s.get('remaining_minutes_estimate')
                if remaining is None or remaining+d['extra_minutes']>hard:raise ValueError('detour_budget')
            s['branch_preview']=None
            self.discovery.accept_bundle_member(s,n['node_id'])
            if record:=s.get('discovery_log',{}).get(n['node_id']):
                record.update(status='accepted',extra_minutes=d['extra_minutes'],latest_check={
                    'checked_at':business_time(s),'place':result_facts(row),'open_at_arrival':open_state,
                    'details_status':row.get('details_status','available'),'extra_minutes':d['extra_minutes'],
                    'outbound_minutes':d['legs'][0]['minutes']})
            s['branch']={'kind':'nearby_detour','node_id':n['node_id'],'origin':d['origin'],'destination':row.get('entry') or row['location'],'segments':[d['legs'][0]],'return_path':d['legs'][1] if len(d['legs'])>1 else None, 'reentry':d['reentry'],'availability':'AVAILABLE','phase':'outbound','extra_minutes':d['extra_minutes'],'relation':d.get('relation','optional_branch')}
            s['visit_state']='heading_to_discovery'
            experience=bool(recommendation or record)
            history_item=recommendation or {'node_id':n['node_id'],'poi_id':n.get('provider_id'),'category':n['attributes'].get('category',{}).get('value'),
                'row':{**row,'category':n['attributes'].get('category',{}).get('value'),'tags':n['attributes'].get('tags',{}).get('value') or ''},'detour':d}
            s['history'].append({**history_entry(history_item,'accept',business_time(s)),'intent':'experience' if experience else 'functional_request'})
            return
        if action=='return':
            b=s.get('branch')
            if not b or not b.get('reentry') or not s.get('position'):raise ValueError('没有可返回的探索支线')
            p=self.validator.walk(s,s['position']['location'],b['reentry'])
            if p['status']!='verified':raise ValueError('返回路径暂不可用，保留当前支线')
            b.update(kind='return_to_route',phase='returning',origin=s['position']['location'],destination=b['reentry'],segments=[p]);return
        if action=='cancel_branch':
            s['branch']=None;s['visit_state']='walking';self.discovery.resume_bundle(s)
            # Project the last reliable fix without falsely recording an
            # arrival; the next genuine GPS job owns main-route progress.
            if s.get('position'):s['projection']=project(s['position']['location'],geometry(s)[0])
            self.discovery.schedule(s,self.bundle_exposure(s))
            return
        if action=='end':
            if s['mine_status']!='walking':raise ValueError('walk_not_started')
            canonical=a.get('_canonical_trip')
            if canonical and not s.get('simulation_of'):
                s.update(classic_revision=canonical['state_revision'],classic_visited=canonical['visited_poi_ids'])
            if s.get('recommendations'):self.discovery.move_to_hints(s)
            from src.walk_records import task_record,summary
            record=task_record(s,canonical=canonical,ended_at=business_time(s))
            s.update(summary=summary(record),settlement=record,mine_status='ended',branch=None,
                     branch_preview=None,assistant_proposal=None,current_node=None,active_discovery=False,
                     discovery_status='disabled')
            return
        if action=='feedback':
            if a['feedback']=='accept':return self.dispatch(s,'branch',a)
            nid=a['node_id'];node=pool_node(s,nid);record=s.get('discovery_log',{}).get(nid)
            if not record:raise ValueError('discovery_not_found')
            if record['status']==a['feedback']:return
            matching=next((item for item in s.get('recommendations',[])+s.get('discovery_hints',[]) if item['node_id']==nid),None)
            if matching:
                entry=history_entry(matching,a['feedback'],business_time(s))
            else:
                entry={**record,'node_id':nid,'poi_id':node.get('provider_id'),'action':a['feedback'],'at':business_time(s)}
            s['history'].append(entry)
            s['recommendations']=[item for item in s.get('recommendations',[]) if item['node_id']!=nid]
            s['discovery_hints']=[item for item in s.get('discovery_hints',[]) if item['node_id']!=nid]
            s.get('lookahead',{}).get('candidates',{}).pop(nid,None)
            record['status']=a['feedback'];self.discovery.close_if_empty(s)
            if not s['recommendations']:s['discovery_status']='upcoming'
            return
        if action=='compare':
            from .discovery_comparison import compare_at_pose
            return compare_at_pose(self,s,a)
        if action=='chat':
            from .mine_assistant import converse
            s['chat_language']=a.get('language','zh')
            request_id=a.get('request_id')
            if request_id and any(m.get('request_id')==request_id and m['role']=='assistant' for m in s['chat']):return
            if request_id:s['chat']=[m for m in s['chat'] if m.get('request_id')!=request_id]
            start=len(s['chat'])
            try:return converse(self,s,a['text'],lambda event,value:self.publish_chat(s['id'],request_id,event,value))
            finally:
                for m in s['chat'][start:]:m['request_id']=request_id
        return super().dispatch(s,action,a)
    def fork_simulation(self,s,owner,operation='fork'):
        smart_start = operation == 'smart_start'
        if smart_start and (s.get('mine_status') != 'ready' or s.get('simulation_of')):
            raise ValueError('route_not_ready')
        if not active_stops(s) or (not s.get('classic_trip_id') and not self.validator.validate(s,active_stops(s))['passed']):
            raise ValueError('route_not_ready')
        out=self.owned_new(owner);identity={k:out[k] for k in ('id','revision')};out=deepcopy(s);out.update(identity)
        for n in out['nodes'].values():n['task_id']=out['id']
        out.update(simulation_of=s.get('simulation_of') or s['id'],clock={'mode':'simulation','now':time.time()},position=None,
                   simulation_base_version=s.get('simulation_base_version') or s['active_version'],
                   progress=[],spine_progress_m=0.,history=[],motion={},discovery_log={},lookahead={},recommendations=[],
                   discovery_bundle=None,discovery_events={},discovery_hints=[],discovery_api_budget={},discovery_jobs=[],discovery_prefetch=None,discovery_paused_ui=False,
                   branch=None,branch_preview=None,assistant_places=[],assistant_choices=[],assistant_proposal=None,
                   assistant_context={},chat=[],last_discovery=None,cooldown_until=0,job=None,proposals={},last_api_trigger_real=0,
                   progress_schema=2,passed_unvisited=[])
        for key in ('projection','remaining_distance_m','remaining_minutes_estimate','current_node','arrived_nodes','arrival_records','route_fix',
                     'segment_progress','metric_anchor','walk_metrics','last_discovery_event_at','gps_conversion_anchor',
                     'route_completion','arrival_confirmation','summary','settlement','assistant_details'):out.pop(key,None)
        sync_route_progress(out)
        if smart_start:
            out.pop('walk_started_at', None)
            first = active_stops(out)[0]
            node = out['nodes'][first['node_id']]
            reverse = node['kind'] == 'segment' and first.get('direction') == 'reverse'
            origin = node['spatial']['exit' if reverse else 'entry']
            self.dispatch(out, 'position', dict(location=origin, mode='simulation', accuracy=5, elapsed=0))
        else:
            out['walk_started_at'] = out['clock']['now']
            out['mine_status'] = 'walking'
        self.store.save(out,out['revision'])
        return out

def public_task(s,debug=False):
    out=deepcopy(s)
    out["distance_to_next_stop_m"]=next_stop_distance(s)
    preserve_records(out)
    if not debug:
        for key in ('walking_cache','trace','usage','evidence','last_snapshot','comparisons','lookahead','assistant_context','assistant_details','last_ranking','discovery_events','discovery_api_budget','discovery_jobs','gps_conversion_anchor'):out.pop(key,None)
        for n in out['nodes'].values():
            n.pop('quote',None)
            # Expose attributable facts, not raw third-party responses.
        out.pop('import_result',None)
    return out
