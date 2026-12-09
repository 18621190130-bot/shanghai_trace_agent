"""Automatic verification and task-scoped route roles; production POIs stay read-only."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import re
from pydantic import Field
from .lab_domain import Strict,evidence,attribute,add_mention,update_node,active_stops,Validator
from .lab_ai import Mention
from .lab_maps import Maps,distance,select_point,verify_segment

class Experience(Mention):
    anchor_name:str|None=None
class Experiences(Strict):
    items:list[Experience]=Field(default_factory=list,max_length=30)

def canonical(name):
    name=re.sub(r'[（(]\s*[Pp]\d+\s*[）)]+','',name)
    name=re.sub(r'[（(][^（）()]*店[）)]','',name)
    return re.sub(r'[\s·（）()\-]','',name).replace('地铁站','站').replace('站站','站').casefold()

def same_place(name,row):
    branch=re.search(r'[（(]([^（）()]*店)[）)]',name)
    if branch and branch.group(1) not in row['name']:return False
    a,b=canonical(name),canonical(row['name'])
    return a==b or (name.endswith('站') and a.removesuffix('站')==b.removesuffix('站'))

def metro_exit(row):
    """An exit POI is itself the entrance. A station centroid is not."""
    if str(row.get('typecode')) != '150501' or not row.get('location'):
        return None
    match = re.fullmatch(r'(.+?)站([A-Z]?\d+[A-Z]?)号?(?:出入口|入口|出口|口)', canonical(row['name']), re.I)
    return match.groups() if match else None

def grounded_point(s,n,row,basis):
    """Only called after a backend identity + entrance/path check."""
    e=evidence(s,json.dumps(row,ensure_ascii=False),'amap','objective')
    n['source_refs'].append(e);n['provider_id']=row['poi_id']
    for key in ('name','address','rating','cost','opening_hours','category','typecode','tags','open_status','photo','opentime_today'):
        val=row.get(key);n['attributes'][key]=attribute(s,val,e,status='unknown' if val is None or val=='unknown' else 'known')
    if isinstance(row.get('official_name_en'),str) and row['official_name_en'].strip():
        n['attributes']['official_name_en']=attribute(s,row['official_name_en'].strip(),e)
    n['spatial']={'entry':row.get('entry') or row['location'],'entry_basis':basis,'map_location':row['location'],'boundary_status':'unknown'}
    if n['kind']=='area' and any(word in n['name'] for word in ('市集','圣诞','艺术节','音乐节','汉堡节')) and 'event_dates' not in n['attributes']:
        n['attributes']['event_dates']=attribute(s,None,n['source_refs'][0],status='unknown',nature='reported')
    n['valid_until']=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat();update_node(s,n,'verified')

class AutoVerifier:
    def __init__(self,maps):self.maps=maps
    def point(self,s,n,context=None,anchor=None):
        rows=n.get('candidates') or self.maps.search(n['name']);n['candidates']=rows
        exact=[r for r in rows if same_place(n['name'],r) and r.get('location')]
        if context:exact=[r for r in exact if distance(context,r['location'])<3500]
        if anchor and anchor['status']=='verified' and anchor['kind']=='segment':
            from .mine_walk import project
            line=anchor.get('spatial',{}).get('route',{}).get('polyline',[])
            # A map name may add a bilingual name or a venue descriptor. Require a
            # matching street address as independent evidence and exclude ancillary facilities.
            key=canonical(n['name'])
            if not exact and len(key)>=2 and n['kind']=='point':
                for r in rows:
                    label=canonical(r['name'])
                    ancillary=any(x in label and x not in key for x in ('停车','售票','游客中心','门卫','出入口'))
                    alias=(label.startswith(key) and label[len(key):] in ('循环商店','商店','上海旗舰店','纪念馆',canonical(anchor['name'])+'店'))
                    bilingual=not key.isascii() and ((label.endswith(key) and label[:-len(key)].isascii()) or (label.startswith(key) and label[len(key):].isascii()))
                    if not ancillary and (alias or bilingual) and anchor['name'] in (r.get('address') or '') and r.get('location'):exact.append(r)
            exact=[r for r in exact if (project(r['location'],line) or {}).get('gap',9999)<=200]
        if len(exact)!=1:update_node(s,n,'ambiguous' if rows else 'unresolved');return False
        r=exact[0]
        if r.get('open_status')=='closed':update_node(s,n,'unresolved');return False
        if r.get('entry'):grounded_point(s,n,r,'provider_entrance');return True
        if n['kind']=='point' and metro_exit(r):grounded_point(s,n,r,'provider_metro_exit');return True
        if str(r.get('typecode'))=='150500':update_node(s,n,'ambiguous');return False
        origin=context or next((x['location'] for x in rows if x.get('location') and 30<distance(x['location'],r['location'])<1000),None)
        if not origin:update_node(s,n,'pending');return False
        path=self.maps.walk(origin,r['location']);geometry=path.get('polyline',[])
        if path.get('status')!='verified' or not geometry:update_node(s,n,'pending');return False
        if distance({'lng':geometry[-1][0],'lat':geometry[-1][1]},r['location'])>50:update_node(s,n,'pending');return False
        e=evidence(s,json.dumps(path,ensure_ascii=False),'amap_walking','objective');n['source_refs'].append(e)
        grounded_point(s,n,r,'amap_walking_arrival_with_unique_identity');return True
    def junction(self,s,a,b):
        key='交叉口:'+':'.join(sorted([a,b]))
        existing=next((n for n in s['nodes'].values() if n.get('junction_key')==key),None)
        if existing:return existing if existing['status']=='verified' else None
        rows=self.maps.search(a+'与'+b+'交叉口')
        matched=[r for r in rows if a in r['name'] and b in r['name'] and ('交叉口' in r['name'] or '路口' in r['name'])]
        if len(matched)!=1:return None
        row=matched[0];e=evidence(s,json.dumps(row,ensure_ascii=False),'amap','objective')
        n=add_mention(s,row['name'],'point',e,row['name']);n['junction_key']=key
        grounded_point(s,n,row,'provider_named_street_junction');return n
    def run(self,s):
        spine=[s['nodes'][x['node_id']] for x in s['original']]
        for n in spine:
            if not n.get('candidates'):n['candidates']=self.maps.search(n['name'])
        # Use only map-supplied context; no model-created coordinates.
        centers=[r['location'] for n in spine for r in n['candidates'] if same_place(n['name'],r)]
        context=centers[0] if centers else None
        for n in spine:
            if n['kind']!='segment' and n['status']!='verified':
                nearby=next((p for p in centers if context and distance(p,(n['candidates'][0]['location'] if n['candidates'] else context))>30),context)
                self.point(s,n,nearby)
        joints={}
        for i,(a,b) in enumerate(zip(spine,spine[1:])):
            if a['kind']==b['kind']=='segment':joints[i]=self.junction(s,a['name'],b['name'])
        for i,n in enumerate(spine):
            if n['kind']!='segment':continue
            left=joints.get(i-1) or (spine[i-1] if i>0 and spine[i-1]['kind']=='point' else None)
            right=joints.get(i) or (spine[i+1] if i+1<len(spine) and spine[i+1]['kind']=='point' else None)
            if not left or not right or left['status']!='verified' or right['status']!='verified':continue
            try:
                verify_segment(s,n['node_id'],left['node_id'],right['node_id'],[],self.maps)
                n['spatial']['scope']='context_derived_local_walk';n['spatial']['scope_note']='按攻略顺序及相邻街道推导的局部漫步范围'
            except ValueError:
                # A final POI may sit off the street. Derive a bounded local street walk
                # to a real named junction, then let the validator connect to the POI.
                if right['kind']=='point' and i+1==len(spine)-1:
                    rows=self.maps.search(n['name']+' 路口')
                    rows=[r for r in rows if n['name'] in r['name'] and ('交叉口' in r['name'] or '路口' in r['name']) and distance(left['spatial']['entry'],r['location'])>40]
                    rows.sort(key=lambda r:distance(r['location'],right['spatial']['entry']))
                    for r in rows[:3]:
                        eid=evidence(s,json.dumps(r,ensure_ascii=False),'amap','objective');end=add_mention(s,r['name'],'point',eid,r['name']);grounded_point(s,end,r,'provider_named_street_junction')
                        try:verify_segment(s,n['node_id'],left['node_id'],end['node_id'],[],self.maps)
                        except ValueError:continue
                        n['spatial']['scope']='context_derived_local_walk';n['spatial']['scope_note']='按相邻主线推导至真实路口的局部漫步，之后步行前往终点';break
        for n in spine:
            if n['kind']!='segment' or n['status']!='verified':continue
            sources=[r for r in n['candidates'] if r.get('photo') and r['name']==n['name'] and r.get('location') and distance(r['location'],n['spatial']['entry'])<2500]
            if len(sources)==1:
                row=sources[0];eid=evidence(s,json.dumps(row,ensure_ascii=False),'amap','objective')
                n['attributes']['photo']=attribute(s,row['photo'],eid)
        for role in s.get('roles',[]):
            if role['role']!='optional_experience':continue
            n=s['nodes'][role['node_id']];anchor=s['nodes'].get(role.get('anchor_id'),{})
            center=anchor.get('spatial',{}).get('entry') or context
            if n['status']!='verified':self.point(s,n,center,anchor)
            if n['status']=='verified' and center:
                from .mine_walk import project
                line=anchor.get('spatial',{}).get('route',{}).get('polyline',[])
                projection=project(n['spatial']['entry'],line) if line else None
                gap=projection['gap'] if projection else distance(center,n['spatial']['entry'])
                role['association']={'status':('near_segment' if projection else 'near_area_entry' if anchor.get('kind')=='area' else 'near_anchor') if gap<=200 else 'source_reported_spatially_uncertain','distance_m':round(gap)}
        # Low-confidence text on unrelated decorative photos must not force a review
        # of a spine extracted from the note's original text and verified by maps.
        s['extraction_review']=any(s['evidence'].get(n['source_refs'][0],{}).get('source')=='ocr' and s['evidence'][n['source_refs'][0]].get('needs_review') for n in spine)
        s['proposals']={k:p for k,p in s['proposals'].items() if p['origin']!='automatic_import_review'}
        return Validator(self.maps).propose(s,s['original'],'automatic_import_review')

def initialize_mine(s,ai):
    s['mode']='make_it_mine';s['free_roam']=True;s['roles']=[];s['chat']=[];s['branch']=None
    s['mine_status']='review';s['spine_progress_m']=0.;s['clock']={'mode':'real','now':None}
    for stop in s['original']:
        stop['extra_stay_minutes']=0
        s['roles'].append({'node_id':stop['node_id'],'role':'route_anchor','anchor_id':None,'association':None})
    payload=[{'id':e['id'],'text':e['text'][:20000]} for e in s['evidence'].values() if e['source'] in ('justoneapi','user_text','ocr')]
    try:
        out=ai.structured(s,'optional_experiences',Experiences,{'sources':payload,'spine':[s['nodes'][x['node_id']]['name'] for x in s['original']]},
            '忠实提取原攻略沿途推荐而非必须停靠的店铺和体验。不得把它们加入主线。名称及引用逐字存在。anchor_name仅引用已有主线名称；没有明确关系返回null。不得从店名编造特色。')
    except (RuntimeError,ValueError):
        s['notices'].append('沿途体验提取暂不可用，继续核验原攻略主线。');return
    for item in out.items:
        if item.evidence_ref not in s['evidence'] or item.quote not in s['evidence'][item.evidence_ref]['text'] or item.name not in item.quote:continue
        if any(n['name']==item.name for n in s['nodes'].values()):continue
        n=add_mention(s,item.name,item.kind,item.evidence_ref,item.quote)
        anchor=next((x['node_id'] for x in s['original'] if s['nodes'][x['node_id']]['name']==item.anchor_name),None)
        s['roles'].append({'node_id':n['node_id'],'role':'optional_experience','anchor_id':anchor,'association':{'status':'source_reported'} if anchor else None})
