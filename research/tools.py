"""Validated single-agent tools. Evidence is recorded by code, not invented by LLM."""
from datetime import datetime, timezone
from dataclasses import asdict
import hashlib
import json
import re
import math
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict
from .providers import valid_source, PLATFORMS, SourceRouter
from src.providers.amap.client import AmapClient
from src.providers.amap.world import AmapPoiProvider
from src.providers.amap.walking import AmapWalkingProvider
from src.walking_models import Location
from src.poi_repository import POIRepository


def now():return datetime.now(timezone.utc).isoformat()
def canonical(url):
    from urllib.parse import urlsplit
    u=urlsplit(url)
    return u.hostname+'/'+u.path.rstrip('/').split('/')[-1]


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class Search(Strict):
    platform:Literal['xiaohongshu','douyin']
    query:str=Field(min_length=2,max_length=100)


class Read(Strict):
    source_id:str=Field(min_length=1,max_length=60)


class Stop(Strict):
    name:str=Field(min_length=1,max_length=80)
    source_id:str
    quote:str=Field(min_length=2,max_length=350)
    stay_minutes:int=Field(default=20,ge=5,le=120)


class Route(Strict):
    title:str=Field(min_length=1,max_length=80)
    kind:Literal['original','integrated']
    stops:list[Stop]=Field(min_length=2,max_length=10)
    explanation:str=Field(max_length=600)


class Revise(Route):
    route_id:str


class MatchPlace(Strict):
    name:str=Field(min_length=2,max_length=80)
    provider_id:str=Field(min_length=1,max_length=40)
    anchor_name:str=Field(min_length=2,max_length=80)
    source_id:str
    quote:str=Field(min_length=2,max_length=350)
    explanation:str=Field(min_length=5,max_length=300)


class Food(Strict):
    name:str=Field(min_length=1,max_length=80)
    source_id:str
    quote:str=Field(min_length=2,max_length=350)
    recommendation:str=Field(max_length=300)


class Evaluate(Strict):
    route_id:str
    food_ids:list[str]=Field(default_factory=list,max_length=3)


class Finish(Strict):
    summary:str=Field(min_length=1,max_length=1500)


DEFINITIONS={
 'collect_routes':(Search,'从指定平台搜索路线材料并读取最多4条正文；返回有来源编号的文本证据。'),
 'collect_food':(Search,'从指定平台搜索美食、咖啡、甜品，读取最多4条正文；不要把没有读到的店铺编入路线。'),
 'read_source':(Read,'读取已有搜索结果中的一条详情；只接受来源编号。'),
 'record_route':(Route,'记录网友原路线或智能体整合路线；每个地点必须有真实原文摘录，original必须同一来源且原文顺序一致。'),
 'record_food':(Food,'记录可选美食停留，必须含店名的原文摘录与来源。价格营业信息只能引用证据。'),
 'evaluate_route':(Evaluate,'地图核验路线地点与逐段步行时间，检查时间预算和证据；计算选填美食绕行。'),
 'match_place':(MatchPlace,'仅从evaluate_route已返回的地图候选中消歧。name必须是原路线/美食中已有的原文名称，不能改为地图候选名称；provider_id才选择候选。需要原文证据、地图候选ID、已确认的附近锚点。不得选择与名称无关或距锚点超过3km的候选。街道仅选代表点，不表示完整走完街道。'),
 'revise_route':(Revise,'根据评测修订已有整合路线一次，不能修改网友原路线。更改顺序或地点后必须重新evaluate_route。'),
 'finish_research':(Finish,'结束研究，概括真实发现和限制；至少尝试两个平台，所有路线均需先评测。')}


def schemas():return [{'type':'function','function':{'name':name,'description':desc,'parameters':model.model_json_schema()}} for name,(model,desc) in DEFINITIONS.items()]


def initial_state(request):
    return dict(request=request, sources={}, routes=[], foods=[], trace=[], usage=[], messages=[],
                platforms={}, search_counts={}, read_counts={}, evaluated={}, places={}, legs={},
                model_rounds=0, tool_calls=0, elapsed_s=0, summary='', resume_count=0)


class MapTools:
    def __init__(self):
        client=AmapClient(timeout_s=5)
        self.pois=AmapPoiProvider(client);self.walking=AmapWalkingProvider(client)
        self.catalog=POIRepository().get_all_pois()

    def resolve(self,name):
        clean=lambda x:re.sub(r'[\s·（）()]','',x).lower()
        local=[p for p in self.catalog if clean(name) in (clean(p.name_zh),clean(p.name_en)) and p.coordinates]
        if len(local)==1:
            p=local[0]
            return {'status':'confirmed','provider_id':None,'catalog_id':p.id,'name':p.name_zh,
                    'location':asdict(Location(*p.coordinates,'GCJ02')),'source':'existing_poi_catalog'}
        try:
            candidates=self.pois.search_mapping_candidates(name)
            # Exact identity only. Similar labels are candidates, not confirmation.
            exact=[p for p in candidates if clean(p.name)==clean(name)]
            if len(exact)!=1:return {'status':'ambiguous' if candidates else 'not_found','candidates':[asdict(p) for p in candidates[:3]]}
            return {'status':'confirmed',**asdict(exact[0])}
        except Exception:return {'status':'map_unavailable'}

    def resolve_food(self,name):
        try:
            candidates=[asdict(p) for p in self.pois.search_mapping_candidates(name)]
            # A matching label alone cannot establish restaurant/branch identity.
            return {'status':'ambiguous' if candidates else 'not_found','candidates':candidates[:3],
                    'reason':'restaurant_branch_requires_evidence_and_category_check','food_identity':True}
        except Exception:return {'status':'map_unavailable','food_identity':True}

    def leg(self,a,b):
        try:
            result=self.walking.get_walking_route(Location(**a['location']),Location(**b['location']))
            return {'status':'verified','distance_m':result.distance_m,'minutes':round(result.duration_s/60,1),'provider':'amap','fetched_at':result.fetched_at}
        except Exception:return {'status':'unverified','distance_m':None,'minutes':None}


class ResearchTools:
    def __init__(self,state,checkpoint,check_cancel,sources=None,maps=None):
        self.s=state;self.checkpoint=checkpoint;self.check_cancel=check_cancel
        self.sources=sources or SourceRouter();self.maps=maps or MapTools()

    def invoke(self,name,args):
        self.check_cancel()
        if name not in DEFINITIONS:raise ValueError('unknown_tool')
        model=DEFINITIONS[name][0].model_validate(args)
        if name in ('collect_routes','collect_food'):return self.collect(model,'food' if name=='collect_food' else 'route')
        if name=='read_source':return self.read(model.source_id)
        if name=='record_route':return self.record_route(model)
        if name=='record_food':return self.record_food(model)
        if name=='evaluate_route':return self.evaluate(model)
        if name=='match_place':return self.match_place(model)
        if name=='revise_route':return self.revise(model)
        if name=='finish_research':
            if not any(v.get('platform')=='user_material' for v in self.s['sources'].values()) and set(self.s['platforms'])!=set(PLATFORMS):raise ValueError('try_both_platforms_before_finishing')
            if any(r['id'] not in self.s['evaluated'] for r in self.s['routes']):raise ValueError('evaluate_routes_before_finishing')
            self.s['summary']=model.summary
            self.s['finished']=True
            return {'status':'finished'}

    def add_source(self,platform,item,purpose='route',manual=False):
        if not valid_source(item.get('url'),platform):return None
        sid=hashlib.sha256(canonical(item['url']).encode()).hexdigest()[:16]
        if sid not in self.s['sources']:
            self.s['sources'][sid]={'id':sid,'platform':platform,'url':item['url'],'title':str(item.get('title',''))[:240],
                'purpose':purpose,'manual':manual,'coverage':'link_only','content':'','published_at':None,'fetched_at':now()}
        return sid

    def collect(self,args,purpose):
        p=args.platform
        if self.s['search_counts'].get(p,0)>=3:return {'status':'search_limit','platform':p}
        if self.s['platforms'].get(p) in ('blocked','login_required','disabled'):return {'status':self.s['platforms'][p],'platform':p,'hint':'该数据源已停用或不可用，不要重试'}
        self.s['search_counts'][p]=self.s['search_counts'].get(p,0)+1
        result=self.sources.call(p,'search',query=args.query)
        self.s['platforms'][p]=result['status'];records=[]
        for item in result.get('items',[])[:10]:
            sid=self.add_source(p,item,purpose)
            if sid:records.append(sid)
        self.checkpoint()
        for sid in records[:4]:
            self.check_cancel();self.read(sid)
            if self.s['platforms'].get(p) in ('blocked','login_required','disabled'):break
        return {'platform':p,'status':self.s['platforms'][p],'reason':result.get('reason'),
                'error_type':result.get('error_type'),'sources':[self.s['sources'][sid] for sid in records]}

    def read(self,sid):
        if sid not in self.s['sources']:raise ValueError('unknown_source')
        source=self.s['sources'][sid];p=source['platform']
        if source['content']:return source
        if self.s['platforms'].get(p) in ('blocked','login_required','disabled'):
            return {'status':self.s['platforms'][p],'source_id':sid}
        if self.s['read_counts'].get(p,0)>=10:return {'status':'read_limit'}
        self.check_cancel()
        self.s['read_counts'][p]=self.s['read_counts'].get(p,0)+1
        result=self.sources.call(p,'read',url=source['url'])
        source['read_status']=result['status']
        if result['status'] in ('blocked','login_required','disabled'):self.s['platforms'][p]=result['status']
        if result['status']=='ok' and result.get('content'):
            source.update(content=result['content'][:10000],coverage=result.get('coverage','text_only'),
                          published_at=result.get('published_at'),fetched_at=now(),transport=result.get('transport','unknown'))
            if result.get('title'):source['title']=result['title'][:240]
        self.checkpoint();return source

    def evidence(self,item):
        source=self.s['sources'].get(item.source_id)
        if not source or not source['content']:raise ValueError('source_has_no_readable_content')
        if item.quote not in source['content']:raise ValueError('quote_not_in_source')
        if item.name not in item.quote:raise ValueError('place_name_must_appear_in_quote')
        return source

    def record_route(self,args):
        if len(self.s['routes'])>=4:raise ValueError('maximum_four_routes')
        if len(set(x.name for x in args.stops))!=len(args.stops):raise ValueError('duplicate_stops')
        if any(r['kind']==args.kind and [x['name'] for x in r['stops']]==[x.name for x in args.stops] for r in self.s['routes']):
            raise ValueError('duplicate_route')
        sources=[self.evidence(x) for x in args.stops]
        if args.kind=='original':
            if len(set(x['id'] for x in sources))!=1:raise ValueError('original_route_requires_one_source')
            text=sources[0]['content'];offset=-1
            for stop in args.stops:
                position=text.find(stop.name,offset+1)
                if position<0:raise ValueError('original_order_not_supported')
                offset=position
        value=args.model_dump();value['id']='r'+str(len(self.s['routes'])+1)
        self.s['routes'].append(value);return value

    def record_food(self,args):
        self.evidence(args)
        if any(f['name']==args.name for f in self.s['foods']):raise ValueError('duplicate_food')
        if len(self.s['foods'])>=6:raise ValueError('maximum_six_foods')
        value=args.model_dump();value['id']='f'+str(len(self.s['foods'])+1)
        self.s['foods'].append(value);return value

    def revise(self,args):
        index=next((i for i,r in enumerate(self.s['routes']) if r['id']==args.route_id),None)
        if index is None or self.s['routes'][index]['kind']!='integrated' or args.kind!='integrated':raise ValueError('only_integrated_route_can_be_revised')
        if args.route_id not in self.s['evaluated']:raise ValueError('evaluate_before_revising')
        if self.s.get('revision_count',0)>=1:raise ValueError('revision_limit')
        if len(set(x.name for x in args.stops))!=len(args.stops):raise ValueError('duplicate_stops')
        for stop in args.stops:self.evidence(stop)
        old=self.s['routes'][index]
        value=args.model_dump(exclude={'route_id'});value['id']=args.route_id
        value['previous_draft']={k:v for k,v in old.items() if k!='previous_draft'}
        self.s['routes'][index]=value;self.s['evaluated'].pop(args.route_id,None);self.s['revision_count']=1
        return value

    def match_place(self,args):
        self.evidence(args)
        prior=self.s['places'].get(args.name,{})
        candidate=next((p for p in prior.get('candidates',[]) if p['provider_id']==args.provider_id),None)
        if not candidate:raise ValueError('choose_only_returned_candidate')
        if any(f['name']==args.name for f in self.s['foods']):
            category=candidate.get('poi_type','')
            if not category.startswith('餐饮服务') or any(x in category for x in ('购物服务','服装','公司企业')):
                raise ValueError('restaurant_category_or_identity_uncertain')
        anchor=self.s['places'].get(args.anchor_name,{})
        if anchor.get('status')!='confirmed':raise ValueError('anchor_not_confirmed')
        clean=lambda x:re.sub(r'[^a-z0-9\u4e00-\u9fff]','',x.lower())
        a,b=clean(args.name),clean(candidate['name'])
        # Allow bilingual suffixes and branch decorations, not arbitrary semantic guesses.
        base=a.split('店')[0]
        compatible=a in b or b in a or (len(base)>=4 and base in b)
        if not compatible:raise ValueError('candidate_name_not_supported')
        x,y=anchor['location'],candidate['location']
        distance=6371000*2*math.asin(min(1,math.sqrt(math.sin(math.radians(y['lat']-x['lat'])/2)**2+math.cos(math.radians(x['lat']))*math.cos(math.radians(y['lat']))*math.sin(math.radians(y['lng']-x['lng'])/2)**2)))
        if distance>3000:raise ValueError('candidate_too_far_from_anchor')
        result={'status':'confirmed',**candidate,'identity_basis':'agent_selected_map_candidate',
                'identity_note':args.explanation,'source_id':args.source_id,'quote':args.quote,
                'anchor':args.anchor_name,'anchor_distance_m':round(distance),
                'representative_point_only':'道路名' in candidate.get('poi_type',''),
                'food_identity':bool(prior.get('food_identity'))}
        self.s['places'][args.name]=result
        # Existing estimates must not survive a changed endpoint identity.
        self.s['legs']={k:v for k,v in self.s['legs'].items() if args.name not in k.split(' → ')}
        self.s['evaluated']={k:v for k,v in self.s['evaluated'].items() if args.name not in v['places'] and not any(f['name']==args.name for f in v['food_options'])}
        return result

    def place(self,name):
        if name not in self.s['places']:
            self.check_cancel();self.s['places'][name]=self.maps.resolve(name);self.checkpoint()
        return self.s['places'][name]

    def leg(self,a,b):
        key=a+' → '+b
        if key not in self.s['legs']:
            self.check_cancel();pa,pb=self.place(a),self.place(b)
            self.s['legs'][key]=(self.maps.leg(pa,pb) if pa['status']==pb['status']=='confirmed' else {'status':'unverified','minutes':None,'distance_m':None})
            self.checkpoint()
        return {'from':a,'to':b,**self.s['legs'][key]}

    def evaluate(self,args):
        route=next((r for r in self.s['routes'] if r['id']==args.route_id),None)
        if not route:raise ValueError('unknown_route')
        for fid in args.food_ids:
            food=next((f for f in self.s['foods'] if f['id']==fid),None)
            if not food:raise ValueError('unknown_food')
            if hasattr(self.maps,'resolve_food') and not self.s['places'].get(food['name'],{}).get('food_identity'):
                self.s['places'][food['name']]=self.maps.resolve_food(food['name'])
                self.s['legs']={k:v for k,v in self.s['legs'].items() if food['name'] not in k.split(' → ')}
        names=[x['name'] for x in route['stops']]
        places={name:self.place(name) for name in names}
        legs=[self.leg(a,b) for a,b in zip(names,names[1:])]
        verified=all(x['status']=='verified' for x in legs)
        walking=round(sum(x['minutes'] for x in legs),1) if verified else None
        stay=sum(x['stay_minutes'] for x in route['stops'])
        total=round(walking+stay,1) if verified else None
        food_options=[]
        for fid in args.food_ids:
            food=next((f for f in self.s['foods'] if f['id']==fid),None)
            if not food:raise ValueError('unknown_food')
            if food['name'] in names:raise ValueError('food_already_in_main_route')
            alternatives=[]
            for base in legs:
                first=self.leg(base['from'],food['name']);second=self.leg(food['name'],base['to'])
                if all(x['status']=='verified' for x in (base,first,second)):
                    alternatives.append({'after':base['from'],'before':base['to'],
                        'extra_walk_minutes':round(max(0,first['minutes']+second['minutes']-base['minutes']),1)})
            best=min(alternatives,key=lambda x:x['extra_walk_minutes']) if alternatives else None
            food_options.append({'food_id':fid,'name':food['name'],'insertion':best,'stay_estimate_minutes':30,
                                 'opening_hours':'unknown','price':'unknown',
                                 'identity':self.s['places'].get(food['name'],{}),
                                 'total_with_food_minutes':round(total+best['extra_walk_minutes']+30,1) if total is not None and best else None})
        budget=self.s['request']['minutes']
        retraces=[]
        for previous,next_leg in zip(legs,legs[1:]):
            direct=self.leg(previous['from'],next_leg['to'])
            if all(x['status']=='verified' for x in (previous,next_leg,direct)):
                excess=previous['distance_m']+next_leg['distance_m']-direct['distance_m']
                if excess>max(250,direct['distance_m']*.6):retraces.append({'via':previous['to'],'extra_distance_m':round(excess)})
        result={'route_id':route['id'],'places':places,'legs':legs,'walking_minutes':walking,
                'stay_estimate_minutes':stay,'total_estimate_minutes':total,'budget_minutes':budget,'food_options':food_options,
                'checks':{'evidence':'passed','walkability':'passed' if verified else 'insufficient_information',
                    'time_budget':'insufficient_information' if total is None else 'passed' if total<=budget else 'risk',
                    'spatial_detour':'risk' if retraces else 'passed' if verified else 'insufficient_information',
                    'season_and_opening':'insufficient_information',
                    'food_fit':'optional_detours_available' if any(x['insertion'] for x in food_options) else 'insufficient_information'},
                'detour_warnings':retraces,
                'note':'步行是已选代表点间的路径，不等于走完整条街道。停留时间是估计；地图不证明秋色、营业或店铺质量。可选餐饮时间未计入主线，已列为主线的餐饮按该站停留时间计入。'}
        self.s['evaluated'][route['id']]=result
        return result
