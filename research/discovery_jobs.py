"""A bounded background worker for rolling discovery; no GPS job waits on it."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

from .lab_domain import Validator, active_stops
from .lab_discovery import filter_candidate
from .mine_walk import business_time, geometry, project
from .rolling_discovery import RollingWalkDiscovery


class DiscoveryJobs:
    def __init__(self,lab):
        self.lab=lab
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='discovery-prefetch')
        self.inflight=set()
        self.completed={}
        self.closed=False

    def launch(self,tid):
        lab=self.lab
        with lab.lock:
            if self.closed or tid in self.inflight or tid in lab.busy or len(self.inflight)>=4:return False
            s=lab.store.get(tid)
            if s.get('mine_status')!='walking':return False
            s['discovery_paused_ui']=lab.ui_paused(tid)
            reason=lab.discovery.ready(s,False,business_time(s))
            if reason:return False
            s['discovery_prefetch']={'status':'running','context_key':lab.discovery.context_key(s),
                                     'started_real':lab.discovery.real_clock()}
            if not s.get('recommendations'):s['discovery_status']='prefetching'
            lab.store.save(s,s['revision'])
            self.inflight.add(tid)
            self.executor.submit(self.run,s)
            return True

    def run(self,base):
        lab=self.lab;tid=base['id'];work=deepcopy(base)
        # In production the background provider owns its own call counter and
        # client; the SQLite response cache remains shared.
        error=None
        try:
            maps=lab.prefetch_maps()
            discovery=RollingWalkDiscovery(maps,lab.ai,Validator(maps),lab.discovery.config,lab.discovery.policy,lab.discovery.real_clock)
            discovery.prefetch(work)
        except Exception as exc:error=type(exc).__name__
        with lab.lock:
            self.completed[tid]=(base,work,error)
            self.drain(tid)

    def drain(self,tid):
        lab=self.lab
        with lab.lock:
            if tid in lab.busy or tid not in self.completed:return False
            base,work,error=self.completed.pop(tid)
            try:self.merge(base,work,error)
            finally:self.inflight.discard(tid)
            return True

    def merge(self,base,work,error=None):
        lab=self.lab;d=lab.discovery
        s=lab.store.get(base['id']);expected=s['revision']
        key=(base.get('discovery_prefetch') or {}).get('context_key')
        d.sync_context(s)
        # Charge even discarded/failed jobs; never let a preference edit reset
        # the per-walk real-request budget.
        budget=s.setdefault('discovery_api_budget',{})
        old=base.get('discovery_api_budget',{});new=work.get('discovery_api_budget',{})
        for field in ('map_calls','model_calls'):
            budget[field]=budget.get(field,0)+max(0,new.get(field,0)-old.get(field,0))
        budget['last_job_real']=max(budget.get('last_job_real',0),new.get('last_job_real',(base.get('discovery_prefetch') or {}).get('started_real',0)))
        s['usage'].extend(deepcopy(work['usage'][len(base['usage']):]))
        jobs=work.get('discovery_jobs',[])
        if jobs and (not base.get('discovery_jobs') or jobs[-1]!=base['discovery_jobs'][-1]):
            s.setdefault('discovery_jobs',[]).append(deepcopy(jobs[-1]));s['discovery_jobs']=s['discovery_jobs'][-80:]
        stale=(s.get('mine_status')!='walking' or s.get('route_completion') or not s.get('active_discovery') or key!=d.context_key(s))
        if stale or error:
            s['discovery_prefetch']={'status':'discarded' if stale else 'failed','reason':'context_changed' if stale else error}
            s['trace'].append({'stage':'rolling_prefetch_discarded','reason':s['discovery_prefetch']['reason']})
            if not s.get('recommendations'):s['discovery_status']='route_finished' if s.get('route_completion') else 'upcoming' if stale else 'service_error'
            lab.store.save(s,expected);return
        live=d.state(s);fetched=d.state(work)
        v=next((x for x in s['versions'] if x['id']==s['active_version']),None)
        new_v=next((x for x in work['versions'] if x['id']==s['active_version']),None)
        if v and new_v and not v['validation']['passed'] and new_v['validation']['passed']:
            # Upgrade a Classic route's estimated geometry without committing a
            # GPS arrival from the old worker snapshot.
            v['validation']=deepcopy(new_v['validation'])
            live.update(generation=live['generation']+1,coverage={},candidates={},assessments={},path_cache={})
            live['trigger']='route_geometry_verified'
            s.pop('route_fix',None);s['spine_progress_m']=0.
            if s.get('position'):s['projection']=project(s['position']['location'],geometry(s)[0])
            s['walking_cache'].update(deepcopy(work['walking_cache']))
            s['discovery_prefetch']={'status':'done','reason':'route_geometry_verified'}
            lab.store.save(s,expected);return
        # Never replace the GPS, current direction tracker, user feedback,
        # routes or active bundle with the older prefetch snapshot.
        for field in ('coverage','catalog','assessments','semantic_cache','path_cache','detail_cache','search','polygon_retry_real','off_route_search','recall_filtered'):
            if field in fetched:live[field]=deepcopy(fetched[field])
        live.pop('trigger',None)
        route_ids={x['node_id'] for x in active_stops(s)}
        live_by_provider={n.get('provider_id'):nid for nid,n in s['nodes'].items() if n.get('provider_id')}
        accepted=set();conflicts=[]
        for nid,node in work['nodes'].items():
            prior=base['nodes'].get(nid)
            if node==prior:
                if s['nodes'].get(nid)==prior:accepted.add(nid)
                else:conflicts.append(node.get('provider_id'))
                continue
            if nid in route_ids or (nid in s['nodes'] and s['nodes'][nid]!=prior) or (
                    nid not in s['nodes'] and node.get('provider_id') in live_by_provider):
                conflicts.append(node.get('provider_id'));continue
            s['nodes'][nid]=deepcopy(node);accepted.add(nid);s['pool_revision']+=1
            if node.get('provider_id'):live_by_provider[node['provider_id']]=nid
        for eid,value in work['evidence'].items():
            if eid not in base['evidence']:s['evidence'][eid]=value
        for cache_key,value in work['walking_cache'].items():
            if value.get('cached_at',0)>s['walking_cache'].get(cache_key,{}).get('cached_at',0):
                s['walking_cache'][cache_key]=value
        for nid,item in list(live['candidates'].items()):
            row=live['catalog'].get(item['poi_id'])
            if not row or row['signature']!=item.get('data_signature') or filter_candidate(item['row'],s,business_time(s),d.preferences(s)):
                del live['candidates'][nid]
        # Merge only still-unshown, current-context, verified new results.
        prior_pool=base.get('lookahead',{}).get('candidates',{})
        for nid,item in fetched['candidates'].items():
            # The scheduler may already have passed or displayed an old
            # candidate while this worker was running.
            if nid in prior_pool and item.get('verified_real',0)<=prior_pool[nid].get('verified_real',0):continue
            if nid not in accepted or nid not in s['nodes'] or s['nodes'][nid]['status']!='verified':continue
            if filter_candidate(item['row'],s,business_time(s),d.preferences(s)):continue
            if item.get('context_key')!=key:continue
            live['candidates'][nid]=deepcopy(item)
        for pid in conflicts:live['assessments'].pop(pid,None)
        if len(live['candidates'])>d.config.max_pool:
            front=d.travel_geometry(s)[1] or 0
            items=sorted(live['candidates'].values(),key=lambda x:(x['detour']['timing']['turn_m']>=front,x['score']),reverse=True)[:d.config.max_pool]
            live['candidates']={x['node_id']:x for x in items}
        if work.get('last_snapshot') is not None:s['last_snapshot']=work['last_snapshot']
        if work.get('last_ranking') is not None:s['last_ranking']=work['last_ranking']
        s['trace'].extend(deepcopy(work['trace'][len(base['trace']):]))
        s['last_discovery']=work.get('last_discovery',s.get('last_discovery'))
        job_error=jobs[-1].get('error') if jobs else None
        s['discovery_prefetch']={'status':'done','merged_real':d.real_clock(),'conflict_count':len(conflicts),'error':job_error}
        s['discovery_paused_ui']=lab.ui_paused(s['id'])
        d.schedule(s,lab.bundle_exposure(s))
        if job_error and not s.get('recommendations') and not live['candidates']:
            s['discovery_status']='service_error'
        lab.store.save(s,expected)

    def shutdown(self):
        with self.lab.lock:self.closed=True
        self.executor.shutdown(wait=True,cancel_futures=True)
