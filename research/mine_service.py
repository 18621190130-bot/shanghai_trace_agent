"""Make it mine adapter: shared research services, independent task persistence."""
from copy import deepcopy
import hashlib
import json
import time
from urllib.parse import urlsplit
from .lab_service import Lab,Store
from .lab_maps import Maps
from .lab_domain import evidence,active_stops,pool_node,now
from .mine_verification import AutoVerifier,initialize_mine
from .providers import ROOT
from .mine_walk import WalkDiscovery,update_progress,update_motion,business_time,geometry
from .lab_server import Command,Position,Compare
from pydantic import Field
from typing import Literal

class AccessFix(Position):
    mode:Literal['gps']='gps'

class StartSearch(Command):
    query:str=Field(min_length=1,max_length=100)
class StartPlace(Command):
    poi_id:str=Field(min_length=1,max_length=100)

class WalkStart(Command):
    manual:bool=False
class BranchCommand(Command):
    node_id:str
class WalkPosition(Position):
    elapsed:float=Field(default=0,ge=0,le=120,allow_inf_nan=False)
class Simulate(Command):
    operation:Literal['fork','reset']='fork'
class WalkChat(Command):
    language:Literal['en','zh']='zh'
    request_id:str|None=Field(default=None,max_length=80)
    text:str=Field(min_length=1,max_length=1500)

class CachedMaps(Maps):
    report_nearby_errors=True
    fields='business,photos,navi'
    def __init__(self,store):super().__init__();self.store=store
    def cached(self,kind,args,fn,ttl=86400):
        if not getattr(self,'cache_enabled',True):return fn()
        key=hashlib.sha256(json.dumps([kind,args],sort_keys=True).encode()).hexdigest()
        with self.store.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS mine_map_cache(key TEXT PRIMARY KEY,payload TEXT,at REAL)')
            row=c.execute('SELECT payload,at FROM mine_map_cache WHERE key=?',(key,)).fetchone()
        if row and time.time()-row[1]<ttl:return json.loads(row[0])
        result=fn()
        if result and (not isinstance(result,dict) or result.get('status')!='unknown'):
            with self.store.db() as c:c.execute('INSERT OR REPLACE INTO mine_map_cache VALUES(?,?,?)',(key,json.dumps(result,ensure_ascii=False),time.time()))
        return result
    def search(self,name):return self.cached('search',name,lambda:super(CachedMaps,self).search(name))
    def walk(self,a,b):return self.cached('walk',[a,b],lambda:super(CachedMaps,self).walk(a,b),1800)
    def detail(self,pid):return self.cached('detail',pid,lambda:super(CachedMaps,self).detail(pid))
    def nearby(self,*args):return self.cached('nearby',args,lambda:super(CachedMaps,self).nearby(*args),300)
    def services(self,origin,category):
        def request():
            self.calls+=1
            data=self.client.get('/v5/place/around',{'location':f"{origin['lng']},{origin['lat']}",'types':{'toilet':'200300','convenience':'060200'}[category],'radius':1000,'page_size':10,'sortrule':'distance','show_fields':self.fields})
            return [r for x in data.get('pois',[]) if (r:=self.normalize(x))]
        return self.cached('services',[origin,category],request,300)

class MineLab(Lab):
    def __init__(self,store=None,maps=None,**kw):
        store=store or Store(ROOT/'data/private/make_it_mine.sqlite3')
        super().__init__(store,maps or CachedMaps(store),**kw)
        self.discovery=WalkDiscovery(self.maps,self.ai,self.validator)
        self.schemas={'start':WalkStart,'access':Command,'access_fix':AccessFix,'start_search':StartSearch,'start_place':StartPlace,'preview':BranchCommand,'branch':BranchCommand,'return':Command,'cancel_branch':Command,'end':Command,'position':WalkPosition,'simulation':Simulate,'chat':WalkChat,'compare':Compare}
        with store.db() as c:c.execute('CREATE TABLE IF NOT EXISTS mine_owners(task_id TEXT PRIMARY KEY,owner TEXT NOT NULL)')
    def owned_new(self,owner):
        s=self.new();s.update(mode='make_it_mine',free_roam=True,mine_status='importing',roles=[],chat=[],branch=None,clock={'mode':'real','now':None},spine_progress_m=0)
        self.store.save(s,s['revision'])
        with self.store.db() as c:c.execute('INSERT INTO mine_owners VALUES(?,?)',(s['id'],owner))
        return s
    def check_owner(self,owner,tid):
        with self.store.db() as c:r=c.execute('SELECT 1 FROM mine_owners WHERE owner=? AND task_id=?',(owner,tid)).fetchone()
        if not r:raise KeyError('task_not_found')
    def owned_recent(self,owner):
        with self.store.db() as c:rows=c.execute('SELECT t.id FROM lab_tasks t JOIN mine_owners o ON o.task_id=t.id WHERE o.owner=? ORDER BY t.updated DESC LIMIT 20',(owner,)).fetchall()
        return [{'id':r[0],'status':s.get('mine_status','review')} for r in rows if not (s:=self.store.get(r[0])).get('simulation_of')]
    def dispatch(self,s,action,a):
        if action=='import':
            super().dispatch(s,action,a);initialize_mine(s,self.ai);AutoVerifier(self.maps).run(s);s['mine_status']='review';return
        if action=='verify':AutoVerifier(self.maps).run(s);return
        if action=='select_point':
            super().dispatch(s,action,a)
            if s['mine_status']=='review':AutoVerifier(self.maps).run(s)
            return
        if action=='preferences':
            # Experience preferences never mutate the spine.
            before=deepcopy(s['original']);super().dispatch(s,action,a)
            assert s['original']==before
            include=s['preferences']['include'];exclude=s['preferences']['exclude']
            for role in s.get('roles',[]):
                if role['role']=='optional_experience':
                    category=s['nodes'][role['node_id']]['attributes'].get('category',{}).get('value')
                    role['preference_score']=1 if category in include else 0;role['excluded']=category in exclude
            s['active_discovery']=a.get('enabled',True)
            if s['proposals']:
                previous=list(s['proposals'].values())[-1]
                s['proposals']={}
                self.validator.propose(s,previous['stops'],previous['origin'])
            return
        if action=='confirm':
            before=active_stops(s) or s['original'];walking=s.get('mine_status')=='walking';super().dispatch(s,action,a);s['mine_status']='walking' if walking else 'ready'
            s['removed_names']=[s['nodes'][x['node_id']]['name'] for x in before if x['node_id'] not in {y['node_id'] for y in active_stops(s)}]
            s['branch_preview']=None;s['branch']=None;s['on_spine_experience']=None
            if walking:s['spine_progress_m']=0;update_progress(s)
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
            super().dispatch(s,'position',a)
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
            r=self.validator.validate(s,active_stops(s))
            if not r['passed']:raise ValueError('路线已变化，请重新核验')
            from .lab_maps import distance
            stop=active_stops(s)[0];node=s['nodes'][stop['node_id']]
            first=node['spatial']['exit' if node['kind']=='segment' and stop.get('direction')=='reverse' else 'entry']
            if not a['manual'] and (not s.get('position') or distance(s['position']['location'],first)>100):raise ValueError('请先前往起点，或主动确认从这里开始')
            s.update(mine_status='walking',walk_started_at=business_time(s),branch=None)
            if s.get('position'):s['last_discovery']={'at':business_time(s),'location':deepcopy(s['position']['location'])}
            return
        if action=='position':
            if s['clock']['mode']=='simulation':
                if a['mode']!='simulation':raise ValueError('模拟与真实会话隔离')
                s['clock']['now']+=a.get('elapsed',0)
            elif a['mode']!='gps':raise ValueError('请先创建模拟会话')
            super().dispatch(s,action,a);update_progress(s)
            if s['mine_status']=='walking':update_motion(s)
            if s['mine_status']=='walking' and not s.get('branch') and s['position']['accuracy']<=50:
                self.refresh_discoveries(s)
            if s['mine_status']=='walking' and s.get('last_discovery') is None:s['last_discovery']={'at':business_time(s),'location':deepcopy(s['position']['location'])}
            if s['mine_status']=='walking' and not s.get('branch') and time.monotonic()-s.get('last_api_trigger_real',0)>20:
                reason=self.discovery.ready(s,False,business_time(s))
                if reason:s['discovery_status']=reason
                else:
                    s['last_api_trigger_real']=time.monotonic()
                    self.dispatch(s,'discover',{'manual':False,'mode':'hybrid'})
            return
        if action=='discover':
            previous=s.get('recommendations',[])
            try:
                super().dispatch(s,action,a)
                # Do not interrupt a still-relevant card with another suggestion.
                shown=(previous or s.get('recommendations',[]))[:1]
                s['recommendations']=shown
                if shown:
                    record=s.setdefault('discovery_log',{})
                    record.setdefault(shown[0]['node_id'],{'node_id':shown[0]['node_id'],'status':'shown',
                                      'at':business_time(s),'extra_minutes':shown[0]['detour']['extra_minutes']})
                return
            except ValueError as error:
                if str(error)!='nearby_unavailable':raise
                s['discovery_status']='service_error'
                return
        if action=='state':
            # The business start time must not be replaced by wall time during simulation.
            start=s.get('walk_started_at');super().dispatch(s,action,a)
            if start is not None:s['walk_started_at']=start
            return
        if action=='preview':
            n=pool_node(s,a['node_id'])
            if n['status']!='verified':raise ValueError('place_unavailable')
            path=self.discovery.detour(s,{'location':n['spatial']['entry'],'node_id':n['node_id']},forward_only=False)
            if path['status']!='verified':raise ValueError('walking_unavailable')
            s['branch_preview']={'node_id':n['node_id'],**path}
            return
        if action=='branch':
            n=pool_node(s,a['node_id'])
            if n['status']!='verified' or (n.get('valid_until') and n['valid_until']<now()):raise ValueError('此地点需要重新核验')
            if not self.validator.validate(s,active_stops(s))['passed']:raise ValueError('主线已变化，请先重新核验')
            if n['attributes'].get('open_status',{}).get('value')=='closed':raise ValueError('此地点已知关闭')
            if n['attributes'].get('category',{}).get('value') in s['preferences']['exclude']:raise ValueError('此地点属于明确排斥类别')
            if any(term.casefold() in n['name'].casefold() for term in s['preferences'].get('avoid_terms',[])):raise ValueError('此地点符合明确排斥项')
            candidate_view=deepcopy(s);candidate_view['active_version']=None;candidate_view['progress']=[]
            if not self.validator.validate(candidate_view,[{'node_id':n['node_id'],'extra_stay_minutes':0}])['passed']:raise ValueError('探索地点的入口、活动日期或约束尚未通过核验')
            row=next((x['row'] for x in s['recommendations'] if x['node_id']==n['node_id']),None)
            if row is None:row={'node_id':n['node_id'],'poi_id':n.get('provider_id'),'location':n['spatial']['entry'],'name':n['name']}
            recommendation=any(x['node_id']==n['node_id'] for x in s['recommendations'])
            preview=s.get('branch_preview') or {}
            before_next=preview.get('node_id')==n['node_id'] and preview.get('before_next',False)
            if not recommendation and not before_next and s.get('discovery_log',{}).get(n['node_id'],{}).get('status') in ('passed','no_longer_on_route'):
                raise ValueError('discovery_passed')
            d=self.discovery.detour(s,row,forward_only=recommendation and not before_next,before_next=before_next)
            if d['status']!='verified':raise ValueError('支线路径暂不可用')
            hard=s['preferences'].get('hard_minutes')
            if hard is not None:
                update_progress(s)
                remaining=s.get('remaining_minutes_estimate')
                elapsed=max(0,(business_time(s)-s.get('walk_started_at',business_time(s)))/60)
                if remaining is None or elapsed+remaining+d['extra_minutes']>hard:raise ValueError('剩余时间不足或无法核实，未接受探索支线')
            s['branch_preview']=None
            if recommendation:
                s['recommendations']=[]
                if n['node_id'] in s.get('discovery_log',{}):s['discovery_log'][n['node_id']]['status']='accepted'
            if d['relation']=='on_spine':
                s['on_spine_experience']={'node_id':n['node_id'],'message':'就在前方主线上，按原路线继续即可'}
                s['history'].append({'node_id':n['node_id'],'poi_id':n.get('provider_id'),'action':'accept','at':business_time(s)})
                return
            s['branch']={'kind':'nearby_detour','node_id':n['node_id'],'origin':d['origin'],'destination':row['location'],'segments':[d['legs'][0]],'return_path':d['legs'][1], 'reentry':d['reentry'],'availability':'AVAILABLE','phase':'outbound','extra_minutes':d['extra_minutes']}
            s['visit_state']='heading_to_discovery';s['history'].append({'node_id':n['node_id'],'poi_id':n.get('provider_id'),'category':n['attributes'].get('category',{}).get('value'),'tags':'','action':'accept','at':business_time(s)})
            return
        if action=='return':
            b=s.get('branch')
            if not b or not b.get('reentry') or not s.get('position'):raise ValueError('没有可返回的探索支线')
            p=self.validator.walk(s,s['position']['location'],b['reentry'])
            if p['status']!='verified':raise ValueError('返回路径暂不可用，保留当前支线')
            b.update(kind='return_to_route',phase='returning',origin=s['position']['location'],destination=b['reentry'],segments=[p]);return
        if action=='cancel_branch':s['branch']=None;s['visit_state']='walking';return
        if action=='end':
            if s['mine_status']!='walking':raise ValueError('walk_not_started')
            ended=business_time(s)
            s['summary']={'ended_at':ended,'elapsed_minutes':round(max(0,ended-s['walk_started_at'])/60),
                          'progress_m':round(s['spine_progress_m']) if s.get('position') else None,
                          'discoveries':len({h['node_id'] for h in s['history'] if h.get('action')=='accept'}),
                          'stops':[s['nodes'][x['node_id']]['name'] for x in active_stops(s)]}
            s.update(mine_status='ended',branch=None,active_discovery=False)
            return
        if action=='feedback':
            if a['feedback']=='accept':return self.dispatch(s,'branch',a)
            super().dispatch(s,action,a)
            s['history'][-1]['at']=business_time(s)
            if a['node_id'] in s.get('discovery_log',{}):s['discovery_log'][a['node_id']]['status']=a['feedback']
            if a['feedback']=='reject':s['cooldown_until']=business_time(s)+600
            return
        if action=='chat':
            from .mine_assistant import converse
            s['chat_language']=a.get('language','zh')
            request_id=a.get('request_id')
            if request_id and any(m.get('request_id')==request_id and m['role']=='assistant' for m in s['chat']):return
            if request_id:s['chat']=[m for m in s['chat'] if m.get('request_id')!=request_id]
            start=len(s['chat'])
            try:return converse(self,s,a['text'])
            finally:
                for m in s['chat'][start:]:m['request_id']=request_id
        return super().dispatch(s,action,a)
    def refresh_discoveries(self,s):
        current=s.get('recommendations',[])[:1]
        if not current:return
        item=current[0];d=item['detour'];position=s['position']['location']
        from .lab_maps import distance
        status=None
        if not self.discovery.opportunity(s,item['row']):status='passed'
        elif distance(d['origin'],position)>=80:
            fresh=self.discovery.detour(s,item['row'])
            if fresh['status']=='walking_unknown':return
            if fresh['status']!='verified' or fresh['extra_minutes']>max(5,d['extra_minutes']):status='no_longer_on_route'
            else:item['detour']=fresh
        if status:
            s.setdefault('discovery_log',{})[item['node_id']]={'node_id':item['node_id'],'status':status,
                'at':business_time(s),'extra_minutes':d['extra_minutes']}
            s['recommendations']=[]

    def fork_simulation(self,s,owner):
        if not self.validator.validate(s,active_stops(s))['passed']:raise ValueError('请先确认已核验的主线再创建模拟会话')
        out=self.owned_new(owner);identity={k:out[k] for k in ('id','revision')};out=deepcopy(s);out.update(identity)
        for n in out['nodes'].values():n['task_id']=out['id']
        out.update(simulation_of=s.get('simulation_of') or s['id'],clock={'mode':'simulation','now':time.time()},progress=[],spine_progress_m=0.,history=[],motion={},discovery_log={},recommendations=[],branch=None,branch_preview=None,assistant_places=[],last_discovery=None,cooldown_until=0,job=None,proposals={},last_api_trigger_real=0)
        out['walk_started_at']=out['clock']['now'];out['mine_status']='walking';self.store.save(out,out['revision']);return out

def public_task(s,debug=False):
    out=deepcopy(s)
    if not debug:
        for key in ('walking_cache','trace','usage','evidence','last_snapshot','comparisons'):out.pop(key,None)
        for n in out['nodes'].values():
            n.pop('quote',None)
            # Expose attributable facts, not raw third-party responses.
        out.pop('import_result',None)
    return out
