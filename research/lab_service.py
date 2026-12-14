"""Research-only SQLite task persistence and orchestration; never writes production state."""
from copy import deepcopy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import base64
import re
import json
import sqlite3
import threading
import time
from pathlib import Path
from .lab_domain import *
from .lab_maps import Maps,candidates,select_point,verify_segment,CATEGORY_TYPES
from .lab_import import Importer
from .lab_ai import AI
from .lab_discovery import Discovery,business_time
from .serendipity import DiscoveryPolicy, history_entry, time_context
from .providers import ROOT

class Store:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:c.execute('CREATE TABLE IF NOT EXISTS lab_tasks(id TEXT PRIMARY KEY,revision INTEGER NOT NULL,data TEXT NOT NULL,updated TEXT NOT NULL)')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10)
        try:
            with c:yield c
        finally:c.close()
    def create(self,s):
        with self.db() as c:c.execute('INSERT INTO lab_tasks VALUES(?,?,?,?)',(s['id'],s['revision'],json.dumps(s,ensure_ascii=False),now()))
    def get(self,tid):
        with self.db() as c:row=c.execute('SELECT data FROM lab_tasks WHERE id=?',(tid,)).fetchone()
        if not row:raise KeyError('task_not_found')
        return json.loads(row[0])
    def save(self,s,expected):
        s['revision']=expected+1
        with self.db() as c:
            count=c.execute('UPDATE lab_tasks SET revision=?,data=?,updated=? WHERE id=? AND revision=?',(s['revision'],json.dumps(s,ensure_ascii=False),now(),s['id'],expected)).rowcount
            if count!=1:raise ValueError('stale_task_revision')
    def recent(self):
        with self.db() as c:rows=c.execute('SELECT id,revision,updated FROM lab_tasks ORDER BY updated DESC LIMIT 20').fetchall()
        return [dict(id=x[0],revision=x[1],updated=x[2]) for x in rows]

class Lab:
    def __init__(self,store=None,maps=None,ai=None,importer=None,discovery_policy=None):
        self.store=store or Store(ROOT/'data/private/research/lab.sqlite3');self.maps=maps or Maps();self.ai=ai or AI();self.importer=importer or Importer()
        self.validator=Validator(self.maps);self.discovery=Discovery(self.maps,self.ai,self.validator,discovery_policy or DiscoveryPolicy.configured())
        self.lock=threading.RLock();self.executor=ThreadPoolExecutor(max_workers=1);self.busy=set()
        for row in self.store.recent():
            s=self.store.get(row['id'])
            if s.get('job',{} ) and s['job'].get('status') in ('queued','running'):
                s['job']['status']='interrupted';self.store.save(s,s['revision'])
    def new(self,minutes=240,date=None):
        s=task(minutes);s['date']=date;self.store.create(s);return s
    def submit(self,tid,revision,action,args):
        with self.lock:
            if tid in self.busy:raise ValueError('task_busy')
            s=self.store.get(tid)
            if s['revision']!=revision:raise ValueError('stale_task_revision')
            self.busy.add(tid);s['job']={'id':uid('job'),'action':action,'status':'queued','started_at':now()};self.store.save(s,revision)
            self.executor.submit(self.run,tid,action,args)
            return s
    def run(self,tid,action,args):
        s=self.store.get(tid);expected=s['revision'];s['job']['status']='running'
        self.store.save(s,expected);expected=s['revision'];before_calls=self.maps.calls;start=time.monotonic()
        try:
            self.dispatch(s,action,args);s['job']['status']='done'
        except Exception as exc:
            s['job']['status']='partial';s['job']['error']=str(exc)[:160] if isinstance(exc,(ValueError,KeyError)) else type(exc).__name__
        finally:
            s['job']['seconds']=round(time.monotonic()-start,2);s['job']['map_calls']=self.maps.calls-before_calls
            s['trace'].append({**s['job']})
            try:self.store.save(s,expected)
            finally:
                with self.lock:self.busy.discard(tid)
    def dispatch(self,s,action,a):
        if action=='import':
            if s['original_sealed']:raise ValueError('original_is_immutable_create_new_task')
            share=(a.get('share') or '').strip()
            text=(a.get('text') or '').strip()
            # Both paste targets accept an article. Explicit text takes priority over remote retrieval.
            if share and not re.search(r'https?://',share.replace('\\',''),re.I):
                text=(share+'\n'+text).strip()
                share=''
            if text and re.fullmatch(r'https?://\S+',text) and not share:
                share,text=text,''
            if text:
                evidence(s,text,'user_text','reported')
            elif share:
                try:
                    result=self.importer.load(share)
                except (ValueError,OSError):
                    if not a.get('images'):raise
                    s['notices'].append('未读取到链接，改用上传的截图。')
                else:
                    s['import_result']={k:v for k,v in result.items() if k!='images'}
                    evidence(s,result['text'],'justoneapi','reported',url=result['source_url'],published_at=result['published_at'])
                    for i,url in enumerate(result['images']):
                        try:
                            key=self.importer.media(url);r=self.importer.ocr(key)
                            evidence(s,r['text'],'ocr','reported',image_id=key,image_index=i,lines=r['lines'],needs_review=r['needs_review'])
                            s['extraction_review'] |= r['needs_review']
                        except Exception as exc:s['notices'].append('图片文字未取得：'+type(exc).__name__)
            for data in a.get('images',[]):
                key=self.importer.image(base64.b64decode(data,validate=True))
                try:
                    r=self.importer.ocr(key)
                except ImportError:
                    if not any(e['text'].strip() for e in s['evidence'].values()):raise ValueError('guide_ocr_unavailable') from None
                    s['notices'].append('截图识别暂不可用，已使用正文。')
                    continue
                evidence(s,r['text'],'ocr','reported',image_id=key,lines=r['lines'],needs_review=r['needs_review']);s['extraction_review'] |= r['needs_review']
            if not any(e['text'].strip() for e in s['evidence'].values()):raise ValueError('readable_material_required')
            self.ai.extract(s)
            for n in s['nodes'].values():candidates(s,n,self.maps)
        elif action=='preferences':
            self.ai.preferences(s,a['text'],a['include'],a['exclude']);s['preferences'].update(adjacent=a['adjacent'],willing_detour=a['willing_detour'])
        elif action=='search_node':
            eid=evidence(s,a['name'],'user_request','reported');n=add_mention(s,a['name'],a['kind'],eid,a['name']);candidates(s,n,self.maps)
        elif action=='select_point':select_point(s,a['node_id'],a['poi_id'],a['entry_confirmed'])
        elif action=='segment':verify_segment(s,a['node_id'],a['start_id'],a['end_id'],a['via_ids'],self.maps)
        elif action=='validate_original':self.validator.propose(s,s['original'],'original_navigation_review')
        elif action=='improve':
            result=self.ai.improve(s,a['text'],self.maps,self.validator)
            if not result:raise ValueError('no_valid_proposal')
        elif action=='propose':
            ops=[Operation.model_validate(x) for x in a['operations']];self.validator.propose(s,apply_operations(s,ops),'manual_edit')
        elif action=='confirm':
            if s['extraction_review']:raise ValueError('ocr_review_required')
            self.validator.confirm(s,a['proposal_id'])
        elif action=='review_ocr':
            # Corrections are a new source; original OCR remains preserved.
            if a.get('text'):evidence(s,a['text'],'user_correction','reported')
            s['extraction_review']=False;s['pool_revision']+=1;s['notices'].append('用户已核对OCR；如地点名称需要修正，请新增正确节点并替换，不覆盖原攻略。')
        elif action=='position':
            pos=a['location'];loc=self.maps.convert(pos) if pos['coordinate_system']=='WGS84' else pos
            s['position']={'location':loc,'accuracy':a['accuracy'],'mode':a['mode'],'at':now()}
        elif action=='state':
            s['visit_state']=a['state'];s['active_discovery']=a['enabled']
            if a['state']=='walking' and s['active_version'] and not s.get('walk_started_at'):s['walk_started_at']=time.time()
        elif action=='complete':
            remaining=[x['node_id'] for x in active_stops(s) if x['node_id'] not in s['progress']]
            if not remaining or a['node_id']!=remaining[0]:raise ValueError('only_next_node_can_complete')
            s['progress'].append(a['node_id']);s['visit_state']='walking'
        elif action=='undo':
            current=next((v for v in s['versions'] if v['id']==s['active_version']),None)
            if not current or not current.get('previous'):raise ValueError('no_previous_version')
            prev=next(v for v in s['versions'] if v['id']==current['previous'])
            p=self.validator.propose(s,prev['stops'],'undo_review');self.validator.confirm(s,p['id']);s['visit_state']='walking'
        elif action in ('discover','compare'):
            if action=='compare':
                # Do not consume the live prefetch window or replace a card
                # merely because a developer ran a comparison.
                original_last=deepcopy(s.get('last_discovery'));original_lookahead=deepcopy(s.get('lookahead',{}))
                try:snapshot=self.discovery.collect(s,a['manual'],comparison=True)
                finally:s['last_discovery']=original_last;s['lookahead']=original_lookahead
            else:snapshot=self.discovery.collect(s,a['manual'])
            s['last_snapshot']=snapshot
            if snapshot['status']!='ok':
                s['discovery_status']=snapshot['status']
                if not s.get('free_roam'):s['recommendations']=[]
                return
            if action=='compare':
                # Rank all arms from independent copies of the identical initial pool/history.
                base=deepcopy(s);results=[];warmup_calls=0
                modes=('legacy','hybrid') if a.get('suite')=='serendipity' else ('distance','rules','legacy','hybrid','agent')
                if a.get('cache_mode','warm')=='warm':
                    view=deepcopy(base);view['walking_cache']=s['walking_cache'];before_warmup=self.maps.calls
                    self.validator.validate(view,active_stops(view))
                    for legacy in (False,True):
                        for row in snapshot.get('legacy_rows' if legacy else 'rows',[]):
                            self.discovery.candidate_detour(view,row,{**snapshot,'legacy':legacy})
                    warmup_calls=self.maps.calls-before_warmup
                for mode in modes:
                    view=deepcopy(base);view['walking_cache']=s['walking_cache'] if a.get('cache_mode','warm')=='warm' else {}
                    enabled=getattr(self.maps,'cache_enabled',True)
                    try:
                        if a.get('cache_mode')=='cold':self.maps.cache_enabled=False
                        result=self.discovery.rank(view,snapshot,mode)
                    finally:self.maps.cache_enabled=enabled
                    result['cache_mode']=a.get('cache_mode','warm');results.append(result)
                    s['usage'].extend(view['usage'][len(base['usage']):])
                    s['evidence'].update({k:v for k,v in view['evidence'].items() if k not in base['evidence']})
                s['comparisons'].append({'id':uid('comparison'),'snapshot':snapshot,'results':results,'feedback':[],
                    'suite':a.get('suite','all'),'cache_mode':a.get('cache_mode','warm'),'warmup_map_calls':warmup_calls,
                    'common_recall_map_calls':snapshot.get('collect_map_calls'),
                    'common_recall_seconds':snapshot.get('collect_seconds'),
                    'comparison_basis':'one_recalled_universe_legacy_and_v2_shortlists_independent_ranking'})
                if not s.get('recommendations'):s['discovery_status']='comparison_ready'
                return
            result=self.discovery.rank(s,snapshot,a['mode']);s['recommendations']=result['items'];s['last_ranking']=result;s['discovery_status']='ready' if result['items'] else 'no_suitable_candidates'
            for item in result['items']:
                s['history'].append(history_entry(item,'shown',business_time(s)))
            s['recommendation_fingerprint']=fingerprint(s)
        elif action=='feedback':
            item=next((x for x in s['recommendations'] if x['node_id']==a['node_id']),None)
            if not item:raise ValueError('recommendation_not_found')
            if a['feedback']=='accept':
                if s.get('recommendation_fingerprint')!=fingerprint(s):raise ValueError('recommendation_stale_refresh')
                fresh=self.discovery.detour(s,item['row'])
                if fresh['status']!='verified':raise ValueError('detour_revalidation_failed')
                if abs(fresh['extra_minutes']-item['detour']['extra_minutes'])>1:raise ValueError('detour_changed_refresh_and_confirm')
                if time_context(item['row'],self.discovery.preferences(s),business_time(s),self.discovery.arrival_minutes(s,fresh))['open_at_arrival']=='closed':
                    raise ValueError('known_closed_at_arrival')
                p=self.validator.propose(s,item['stops'],'accepted_discovery');self.validator.confirm(s,p['id']);s['visit_state']='heading_to_discovery'
            if a['feedback']=='reject':s['cooldown_until']=time.time()+600
            s['history'].append(history_entry(item,a['feedback'],business_time(s)))
            s['recommendations']=[x for x in s['recommendations'] if x['node_id']!=a['node_id']]
        elif action=='comparison_feedback':
            c=next((x for x in s['comparisons'] if x['id']==a['comparison_id']),None)
            if not c:raise ValueError('comparison_not_found')
            c['feedback'].append({k:v for k,v in a.items() if k!='comparison_id'})
        else:raise ValueError('unknown_action')
