"""Universal, evidence-backed POI search for user-initiated requests."""
from datetime import datetime, timezone
import math
import re
from typing import Literal

from pydantic import Field, model_validator

from src.amap_category_mapping import AmapCategoryMapping
from .lab_domain import Strict, planning_stops as active_stops, planning_next_stop as next_stop, add_mention, evidence, pool_node
from .lab_maps import CATEGORY_TYPES, distance
from .mine_verification import canonical, grounded_point, needs_verification, choose_entrance
from .mine_walk import usable_fix, business_time, geometry, project, route_point
from .serendipity import opening_at, rating_of


# Hints come from the existing reviewed Amap taxonomy. An unknown category
# remains a valid keyword search and does not need a mapping or a new tool.
SERVICES = {'mall': 'MALL', 'toilet': 'RESTROOM', 'convenience': 'CONVENIENCE_STORE',
            'tea': 'TEA_DRINK'}
SERVICE_MAPPING = AmapCategoryMapping()
TYPE_HINTS = {**CATEGORY_TYPES, **{k: SERVICE_MAPPING.query_types(v).split('|') for k, v in SERVICES.items()}}
TYPE_HINTS['restaurant'] = list(dict.fromkeys(TYPE_HINTS['restaurant'] + TYPE_HINTS['snack']))
KNOWN_TYPE_CODES = {code for codes in TYPE_HINTS.values() for code in codes}
LOCAL_CATEGORIES = tuple(TYPE_HINTS)
ALIASES = {
    'shopping mall': 'mall', 'shopping center': 'mall', 'shopping centre': 'mall',
    '商场': 'mall', '购物中心': 'mall', '商业综合体': 'mall', '大型商场': 'mall',
    '餐厅': 'restaurant', '餐馆': 'restaurant', '餐饮': 'restaurant', '美食': 'restaurant',
    '咖啡馆': 'cafe', '咖啡': 'cafe', '小吃': 'snack', '书店': 'bookshop',
    '厕所': 'toilet', '洗手间': 'toilet', 'restroom': 'toilet', '便利店': 'convenience',
    '奶茶': 'tea', '茶饮': 'tea', '服装店': 'fashion',
}


class SearchAnchor(Strict):
    anchor: Literal['current', 'next_stop', 'route_stop', 'place', 'along_route'] = 'current'
    anchor_node_id: str | None = Field(default=None, max_length=64,
        description='route_stop 或 place 使用已知地点 ID')
    anchor_name: str | None = Field(default=None, max_length=100,
        description='route_stop 也可使用行程中明确的地点名')


class Search(SearchAnchor):
    keywords: str | None = Field(default=None, min_length=1, max_length=80,
        description='自主生成的地图关键词，如药店、鲜花、摄影器材、行李寄存、川菜或品牌名；不要传整句需求')
    category: str | None = Field(default=None, min_length=1, max_length=80,
        description='可选提示映射: '+', '.join(LOCAL_CATEGORIES)+'；其他类别可自由填写地图关键词')
    query: str | None = Field(default=None, min_length=1, max_length=80,
        description='keywords 的兼容字段，优先使用 keywords')
    types: list[str] | None = Field(default=None, max_length=8,
        description='可选的真实高德编码，必须来自 lookup_poi_types；省略则按 category 推导，传空数组则只用关键词')
    radius: int = Field(default=800, ge=100, le=3000)
    page: int = Field(default=1, ge=1, le=3)
    page_size: int = Field(default=25, ge=1, le=25)
    provider_sort: Literal['distance', 'weight'] = 'distance'
    sort_by: Literal['nearest', 'best_match'] = 'best_match'
    max_walk_minutes: float | None = Field(default=None, gt=0, le=60, allow_inf_nan=False,
        description='用户明确给出步行限制时使用；缺省比较合理附近步行范围')
    min_rating: float | None = Field(default=None,ge=0,le=5,allow_inf_nan=False,
        description='用户明确要求的最低高德评分；缺省不做评分硬过滤')
    require_open: bool = Field(default=False,description='用户明确要求预计到达时营业时，排除未能核实营业状态的候选')

    @model_validator(mode='after')
    def validate_query(self):
        if self.types is not None and set(self.types) - KNOWN_TYPE_CODES:
            raise ValueError('unknown_typecode_use_lookup_or_keywords')
        if not any(x and x.strip() for x in (self.category, self.keywords, self.query)) and not self.types:
            raise ValueError('local_search_query_required')
        if self.keywords and self.query and self.keywords != self.query:
            raise ValueError('conflicting_keywords')
        return self


class TypeLookup(Strict):
    category: str = Field(min_length=1,max_length=80)


class PlaceLookup(Strict):
    node_id: str | None = Field(default=None,max_length=64)
    poi_id: str | None = Field(default=None,max_length=64)

    @model_validator(mode='after')
    def one_identity(self):
        if bool(self.node_id)==bool(self.poi_id):raise ValueError('one_place_identity_required')
        return self


class CalculateRoute(SearchAnchor, PlaceLookup):
    # Unclassified provider results can be interpreted by the same Agent
    # using a grounded quote, without expanding a developer-maintained list.
    evidence_field: Literal['name','type','tags','aliases','keytag','rectag'] | None = None
    evidence_quote: str | None = Field(default=None,min_length=1,max_length=120)


def category_hint(value):
    label=(value or '').strip().casefold()
    return ALIASES.get(label,label)


def lookup_types(args):
    category=category_hint(args.category)
    return {'status':'ok','category':category,'types':TYPE_HINTS.get(category,[]),
            'keyword_search_available':True}


def normalized_query(args):
    category=category_hint(args.category)
    keywords=(args.keywords or args.query or '').strip()
    if not category and category_hint(keywords) in TYPE_HINTS:
        category=category_hint(keywords)
    if category not in TYPE_HINTS:
        keywords=keywords or (args.category or '').strip()
        category=None
    types=TYPE_HINTS.get(category,[]) if args.types is None else args.types
    if not category and types:
        inferred=[label for label,codes in TYPE_HINTS.items() if set(types)<=set(codes)]
        if len(inferred)==1:category=inferred[0]
    if not types and not keywords and category:
        keywords=next((k for k,v in ALIASES.items() if v==category and re.search(r'[\u3400-\u9fff]',k)),category)
    return category,keywords,list(dict.fromkeys(types))


def place(node):
    attrs=node['attributes']
    return {'node_id':node['node_id'],'name':node['name'],'kind':node['kind'],
            'address':attrs.get('address',{}).get('value'),
            'english_name':attrs.get('official_name_en',{}).get('value'),
            'entrance_ready':node['status']=='verified'}


def existing_provider_node(s,poi_id):
    return next((n for n in s['nodes'].values() if poi_id and n.get('provider_id')==poi_id
                 and n['kind']=='point' and not needs_verification(n)),None)


def provider_node(s,row):
    existing=existing_provider_node(s,row['poi_id'])
    if existing:return existing
    return add_mention(s,row['name'],'point',evidence(s,row['name'],'amap','objective'),row['name'])


def checked_walk(lab,s,origin,destination):
    if not origin or not destination:return None
    path=lab.validator.walk(s,origin,destination)
    line=path.get('polyline') or []
    if path.get('status')!='verified' or path.get('minutes') is None or not line:return None
    for point,anchor in ((line[0],origin),(line[-1],destination)):
        if distance({'lng':point[0],'lat':point[1]},anchor)>50:return None
    return path


def boundary(node,stop):
    return node['spatial'].get('exit' if node['kind']=='segment' and stop.get('direction')=='reverse' else 'entry')


def resolve_anchor(lab,s,args):
    if args.anchor=='current':
        if not usable_fix(s,100):return None,'location_needed'
        return {'kind':'current','location':s['position']['location'],'at':business_time(s),'node_id':None,'name':None},None
    stops=active_stops(s)
    if args.anchor=='next_stop':
        stop=next_stop(s)
        if not stop:return None,'no_next_stop'
    elif args.anchor=='route_stop':
        def matches(stop):
            n=s['nodes'][stop['node_id']]
            if args.anchor_node_id:return n['node_id']==args.anchor_node_id
            names=[n['name'],n['attributes'].get('official_name_en',{}).get('value')]
            return args.anchor_name and any(label and canonical(label)==canonical(args.anchor_name) for label in names)
        found=[stop for stop in stops if matches(stop)]
        if len(found)!=1:return None,'route_anchor_needed'
        stop=found[0]
    elif args.anchor=='place':
        if not args.anchor_node_id:return None,'verified_anchor_needed'
        stop={'node_id':args.anchor_node_id}
    else:
        return None,'route_corridor_requires_search'
    node=pool_node(s,stop['node_id']);loc=boundary(node,stop)
    if not loc or node['status']!='verified':return None,'verified_anchor_needed'
    arrival=None
    if usable_fix(s,100):
        path=checked_walk(lab,s,s['position']['location'],loc)
        if path:arrival=business_time(s)+path['minutes']*60
    return {'kind':args.anchor,'location':loc,'at':arrival,'node_id':node['node_id'],'name':node['name']},None


def remaining_corridor(s,radius):
    if not next_stop(s):return None
    line,ends=geometry(s)
    if not line and s.get('mine_status')=='review':
        # Search around the automatically verified imported original, not an
        # unconfirmed AI proposal (and never synthesize a street geometry).
        original=active_stops(s)
        review=next((p for p in s['proposals'].values() if p['validation']['passed']
                     and [x['node_id'] for x in p['stops']]==[x['node_id'] for x in original]),None)
        if review:
            line,ends=geometry({**s,'active_version':review['id'],'versions':[review]})
    if len(line)<2:return None
    # Use the last disposed route boundary and current projection, while
    # retaining the confirmed direction and avoiding already-walked streets.
    front=max((metres for nid,metres in ends if nid in s['progress']),default=0.)
    if usable_fix(s,100):
        projected=project(s['position']['location'],line)
        if projected and projected['gap']<=80:front=max(front,projected['along'])
    start=route_point(line,front)
    remaining=[[start['lng'],start['lat']]]
    along=0.
    for a,b in zip(line,line[1:]):
        along+=distance({'lng':a[0],'lat':a[1]},{'lng':b[0],'lat':b[1]})
        if along>front:remaining.append(list(b))
    if len(remaining)<2:return None
    total=along-front
    desired=max(1,math.ceil(total/max(radius,100)))
    count=min(4,desired)
    centers=[route_point(remaining,total*(i+.5)/count) for i in range(count)]
    return {'kind':'along_route','location':centers[0],'at':None,'node_id':None,'name':None,
            'centers':centers,'line':remaining,'length_m':round(total),'complete_sampling':desired<=4}


def matches_types(row,types):
    if not types:return True
    codes=str(row.get('typecode') or '').split('|')
    def matches(value,query):
        prefix=query[:2] if query.endswith('0000') else query[:4] if query.endswith('00') else query
        return value.startswith(prefix)
    return any(matches(code,query) for code in codes for query in types)


def category_matches(row,category,types):
    if category in SERVICES:
        return SERVICES[category] in SERVICE_MAPPING.classify(row.get('typecode'),row.get('type'),
            structured_category=row.get('tags'),name=row.get('name'))
    if category=='restaurant':
        return row.get('category') in ('restaurant','snack') or matches_types(row,TYPE_HINTS[category])
    if category in CATEGORY_TYPES:
        return row.get('category')==category or matches_types(row,TYPE_HINTS[category])
    return matches_types(row,types)


def keyword_matches(row,keywords,category):
    if not keywords or category and category_hint(keywords)==category:return True
    fields=canonical(' '.join(str(row.get(k) or '') for k in (
        'name','type','tags','brand','official_name_en','aliases','keytag','rectag')))
    return all(canonical(word) in fields for word in re.split(r'\s+',keywords) if canonical(word))


def result_facts(row):
    return {key:row[key] for key in ('name','poi_id','category','type','typecode','address','rating','cost',
        'opening_hours','opentime_today','opentime_week','tags','photo','retrieved_at','aliases','parent_id',
        'keytag','rectag','official_name_en','entry_basis','open_status') if row.get(key) is not None}


def search_rows(lab,center,category,keywords,types,args):
    # Preserve existing typed entry points and their cache. They delegate to
    # the same universal provider internally.
    simple=args.page==1 and args.page_size==25 and args.provider_sort=='distance' and args.types is None
    if simple and not keywords and category in CATEGORY_TYPES:
        cats=['restaurant','snack'] if category=='restaurant' else [category]
        return lab.maps.nearby(center,cats,args.radius)
    return lab.maps.search_around(center,keywords=keywords or None,types='|'.join(types) or None,
        radius=args.radius,page=args.page,page_size=args.page_size,sort=args.provider_sort)


def approach_for(row,anchor):
    if anchor['kind']!='along_route':return anchor['location'],distance(anchor['location'],row['location'])
    projected=project(row.get('entry') or row['location'],anchor['line'])
    return projected['location'],projected['gap']


def anchor_facts(anchor):
    return {k:v for k,v in anchor.items() if k not in ('line','at')}


def walk_candidate(lab,s,row,anchor,category,*,gate=False):
    # A displayed walking time must lead to the same entry the later route
    # action will use. Merely searching must not relocate an existing stop.
    existing=existing_provider_node(s,row.get('poi_id'))
    entry_basis=row.get('entry_basis') or ('provider_entrance' if row.get('entry') else 'amap_walking_endpoint')
    if existing and (entry:=existing['spatial'].get('entry')):
        on_route=any(x['node_id']==existing['node_id'] for x in active_stops(s))
        basis=existing['spatial'].get('entry_basis')
        if on_route or not row.get('entry') and basis not in (None,'amap_walking_endpoint'):
            row={**row,'entry':entry};entry_basis=basis;gate=False
    origin,_=approach_for(row,anchor)
    destination=row.get('entry') or row['location']
    path=None
    # The existing venue entrance verifier supplies at most three checked
    # gates for a small number of parent-venue candidates.
    if gate and not row.get('entry'):
        entrances=choose_entrance(lab.maps,row['name'],[row],before=origin,max_paths=3)
        if entrances:
            entrance,entry_basis,paths=entrances[0]
            row={**row,'entry':entrance.get('entry') or entrance['location']}
            destination=row['entry'];path=paths[0]
    path=path or checked_walk(lab,s,origin,destination)
    if not path:return None,'walking_unverified'
    row.setdefault('hours_observed_at',datetime.fromtimestamp(business_time(s),timezone.utc).isoformat())
    arrival=anchor.get('at')
    open_state=opening_at(row,datetime.fromtimestamp(arrival+60*path['minutes'],timezone.utc)) if arrival is not None else 'unknown'
    if row.get('open_status')=='closed' or open_state=='closed':return None,'known_closed_at_arrival'
    row['entry_basis']=entry_basis
    uncertain=bool(category=='mall' and entry_basis in (None,'amap_walking_endpoint') or category=='toilet' and
                   any(x in row['name'] for x in ('医院','楼','院','校','内部')))
    return {'name':row['name'],'row':row,'path':path,'walk_minutes':path['minutes'],'walking_distance_m':path['distance_m'],
            'anchor_name':anchor.get('name'),'anchor_kind':anchor['kind'],'anchor_node_id':anchor.get('node_id'),
            'approach_location':origin,'open_at_arrival':open_state,'access_uncertain':uncertain},None


def candidate_catalog(s):
    return s.setdefault('assistant_context',{}).setdefault('candidate_catalog',{})


def show_item(s,item):
    row=item['row'];node=provider_node(s,row)
    if needs_verification(node) or node['spatial'].get('entry')!=(row.get('entry') or row['location']):
        grounded_point(s,node,row,row.get('entry_basis') or
                       ('provider_entrance' if row.get('entry') else 'amap_walking_endpoint'))
    item['node_id']=node['node_id']
    return item


def public_item(s,item):
    return {**place(s['nodes'][item['node_id']]),**result_facts(item['row']),
            **{key:item.get(key) for key in ('walk_minutes','walking_distance_m','anchor_name','anchor_kind',
                'anchor_node_id','approach_location','open_at_arrival','access_uncertain','match_evidence')}}


def search_rank(item,sort_by,max_minutes):
    walk=item['walk_minutes'];rating=rating_of(item['row'])
    quality=.55 if rating is None else max(0,(rating-2.5)/2.5)
    if sort_by=='nearest':return walk,-quality
    return -(.48*quality+.52*(1-min(1,walk/max_minutes))),walk


def nearby(lab,s,args):
    if isinstance(args,str):args=Search(category=args)  # Older Python callers.
    category,keywords,types=normalized_query(args)
    if args.anchor=='along_route':
        anchor=remaining_corridor(s,args.radius);error=None if anchor else 'no_remaining_route_geometry'
    else:anchor,error=resolve_anchor(lab,s,args)
    if error:return {'status':error}
    centers=anchor.get('centers') or [anchor['location']]
    raw={};searches=[];rejections=[];failures=0;budget_exhausted=False
    for center in centers:
        try:
            rows=search_rows(lab,center,category,keywords,types,args)
        except ValueError as exc:
            if str(exc)=='assistant_map_budget_exhausted':
                budget_exhausted=True;break
            if str(exc)!='nearby_unavailable':raise
            searches.append({'location':center,'status':'unavailable'});failures+=1;break
        searches.append({'location':center,'rows':len(rows),'poi_ids':[r.get('poi_id') for r in rows]})
        for row in rows:
            if row.get('poi_id') and row.get('name') and row.get('location') and distance(center,row['location'])<=args.radius+2:
                raw[row['poi_id']]=row
            elif row.get('poi_id') and row.get('location'):
                rejections.append({'poi_id':row['poi_id'],'name':row.get('name'),'reason':'outside_search_area'})
    catalog=candidate_catalog(s)
    eligible=[];uncertain=[]
    for row in raw.values():
        pid=row['poi_id'];origin,gap=approach_for(row,anchor)
        if gap>args.radius:
            rejections.append({'poi_id':pid,'name':row['name'],'reason':'outside_search_area'});continue
        match=category_matches(row,category,types)
        rating=rating_of(row)
        reason=('category_mismatch' if not match else 'known_closed' if row.get('open_status')=='closed'
                else 'rating_requirement_unmet' if args.min_rating is not None and (rating is None or rating<args.min_rating)
                else 'keyword_evidence_missing' if not keyword_matches(row,keywords,category) else None)
        catalog[pid]={'row':row,'category':category,'keywords':keywords,'types':types,
            'anchor':{**anchor_facts(anchor),'at':anchor.get('at'),'location':origin},'reason':reason,
            'max_walk_minutes':args.max_walk_minutes or 30,'min_rating':args.min_rating,'require_open':args.require_open}
        if reason:
            rejections.append({'poi_id':pid,'name':row['name'],'typecode':row.get('typecode'),'reason':reason})
            if reason in ('keyword_evidence_missing','category_mismatch'):
                uncertain.append({**result_facts(row),'match_status':reason})
            continue
        # Keep all map-supported results available to the Agent; comparison
        # walks are bounded independently of discovery's ranking policy.
        eligible.append(row)
    if len(catalog)>100:
        for pid in list(catalog)[:-100]:del catalog[pid]
    eligible.sort(key=lambda row:approach_for(row,anchor)[1])
    max_minutes=args.max_walk_minutes or 30
    if args.sort_by=='best_match' and len(eligible)>6:
        quality=sorted(eligible,key=lambda r:(-(rating_of(r) or 0),approach_for(r,anchor)[1]))
        eligible=list({r['poi_id']:r for r in [*eligible[:5],*quality[:2],*eligible[5:]]}.values())
    options=[];walk_checks=0;gate_checks=0
    for row in eligible[:8]:
        if budget_exhausted:break
        walk_checks+=1
        row=dict(row)
        if category in SERVICES:row['category']=category
        gate=category=='mall' and not row.get('entry') and gate_checks<2
        if gate:gate_checks+=1
        try:item,reason=walk_candidate(lab,s,row,anchor,category,gate=gate)
        except ValueError as exc:
            if str(exc)!='assistant_map_budget_exhausted':raise
            budget_exhausted=True;break
        if item and item['walk_minutes']>max_minutes:reason='beyond_walking_limit'
        if item and args.require_open and item['open_at_arrival']!='open':reason='opening_requirement_unverified'
        if reason:
            rejections.append({'poi_id':row['poi_id'],'name':row['name'],'reason':reason});continue
        # Same branch/POI should not occupy two result slots. Do not merge
        # unrelated neighbouring shops just because their coordinates agree.
        if any(canonical(x['name'])==canonical(item['name']) and
               distance(x['row']['location'],item['row']['location'])<80 for x in options):continue
        options.append(item)
    ranked=sorted(options,key=lambda x:search_rank(x,args.sort_by,max_minutes))
    nearest=min(options,key=lambda x:x['walk_minutes'],default=None)
    chosen=ranked[:4]
    if nearest and nearest not in chosen:chosen=ranked[:3]+[nearest]
    items=[show_item(s,item) for item in chosen]
    for item in items:
        # Mark candidate identity with the verified task node for later
        # detail, navigation, or route-edit tools.
        if item['row']['poi_id'] in catalog:catalog[item['row']['poi_id']]['node_id']=item['node_id']
    old={item['node_id']:item for item in s.get('assistant_places',[])}
    for item in items:old.pop(item['node_id'],None)
    s['assistant_places']=(items+list(old.values()))[:12]
    full_page=any(x.get('rows',0)>=args.page_size for x in searches)
    s.setdefault('trace',[]).append({'stage':'assistant_local_search','anchor':anchor_facts(anchor),
        'category':category,'keywords':keywords,'types':types,'radius':args.radius,'page':args.page,
        'provider_sort':args.provider_sort,'sort_by':args.sort_by,'searches':searches,
        'min_rating':args.min_rating,'require_open':args.require_open,'max_walk_minutes':max_minutes,
        'budget_exhausted':budget_exhausted,
        'walking_checks':walk_checks,'venue_gate_checks':gate_checks,'rejections':rejections,
        'compared':[{'poi_id':x['row']['poi_id'],'name':x['name'],'typecode':x['row'].get('typecode'),
                     'category':x['row'].get('category'),'walk_minutes':x['walk_minutes'],
                     'walking_distance_m':x['walking_distance_m'],'origin':x['approach_location'],
                     'destination':x['row'].get('entry') or x['row']['location'],
                     'entry_basis':x['row'].get('entry_basis'),'rating':rating_of(x['row'])} for x in ranked],
        'returned_node_ids':[x['node_id'] for x in items],'nearest_node_id':nearest['node_id'] if nearest else None})
    return {'status':'ok' if items else 'budget_exhausted' if budget_exhausted else 'service_unavailable' if failures else 'not_found',
            'anchor':anchor_facts(anchor),'category':category,'keywords':keywords,'types':types,
            'radius':args.radius,'page':args.page,'items':[public_item(s,x) for x in items],
            'uncertain_candidates':uncertain[:8],'raw_count':len(raw),'compared_count':len(options),
            'nearest_node_id':nearest['node_id'] if nearest else None,'ranking':args.sort_by,
            'coverage':'bounded_local_search','partial':bool(failures or budget_exhausted or len(eligible)>8 or full_page or
                not anchor.get('complete_sampling',True)),
            'next_page':args.page+1 if full_page and args.page<3 else None,
            'suggested_radius':min(3000,args.radius*2) if len(items)<3 and args.radius<3000 else None}


def get_details(lab,s,args):
    node=pool_node(s,args.node_id) if args.node_id else None
    pid=node.get('provider_id') if node else args.poi_id
    saved=candidate_catalog(s).get(pid)
    if not pid or not (node or saved):return {'status':'unknown_place'}
    detail=(getattr(lab.maps,'assistant_detail',None) or lab.maps.detail)(pid)
    if not detail or detail.get('poi_id')!=pid:
        return {'status':'details_unavailable','last_search':result_facts(saved['row']) if saved else place(node)}
    if saved:saved['row']={**saved['row'],**detail}
    if node and (record:=s.get('discovery_log',{}).get(node['node_id'])):
        record['latest_check']={'checked_at':business_time(s),'place':result_facts(detail),
            'details_status':'refreshed','open_at_arrival':'closed' if detail.get('open_status')=='closed' else 'unknown'}
    return {'status':'ok','place':result_facts(detail),'location':detail.get('location'),'entry':detail.get('entry')}


def calculate_route(lab,s,args):
    node=pool_node(s,args.node_id) if args.node_id else None
    saved=candidate_catalog(s).get(args.poi_id) if not node else None
    if node:
        if args.anchor=='along_route':
            anchor=remaining_corridor(s,800);error=None if anchor else 'no_remaining_route_geometry'
        else:anchor,error=resolve_anchor(lab,s,args)
        if error:return {'status':error}
        if needs_verification(node) or node['node_id'] in s.get('discovery_log',{}):
            loc=node['spatial'].get('entry')
            origin=approach_for({'location':loc},anchor)[0] if loc else anchor['location']
            row,error=navigation_row(lab,s,node['node_id'],origin)
            if error:return {'status':error}
        else:
            row={'poi_id':node.get('provider_id'),'name':node['name'],'location':node['spatial'].get('entry'),
                 'entry':node['spatial'].get('entry'),'entry_basis':node['spatial'].get('entry_basis'),
                 **{key:value.get('value') for key,value in node.get('attributes',{}).items() if key in (
                     'category','rating','cost','opening_hours','opentime_today','address','open_status')}}
    elif saved:
        row=dict(saved['row'])
        if not category_matches(row,saved['category'],saved['types']):return {'status':'category_mismatch'}
        if saved.get('min_rating') is not None and (rating_of(row) is None or rating_of(row)<saved['min_rating']):
            return {'status':'rating_requirement_unmet'}
        if not keyword_matches(row,saved['keywords'],saved['category']):
            quote=args.evidence_quote;field=args.evidence_field
            if not quote or not field or quote not in str(row.get(field) or ''):
                return {'status':'matching_evidence_required'}
        # Preserve the actual search centre for a follow-up on an uncertain
        # candidate. A model cannot substitute made-up coordinates.
        previous=saved['anchor']
        if 'anchor' in args.model_fields_set:
            if args.anchor=='along_route':
                anchor=remaining_corridor(s,800);error=None if anchor else 'no_remaining_route_geometry'
            else:anchor,error=resolve_anchor(lab,s,args)
        elif previous['kind']=='current':
            anchor,error=resolve_anchor(lab,s,SearchAnchor())
        elif previous['kind']=='along_route':
            anchor=remaining_corridor(s,800);error=None if anchor else 'no_remaining_route_geometry'
        else:
            anchor,error=resolve_anchor(lab,s,SearchAnchor(anchor='place',anchor_node_id=previous.get('node_id')))
    else:return {'status':'unknown_place'}
    if error:return {'status':error}
    if not row.get('location'):return {'status':'location_needed'}
    # An along-route candidate record contains its actual approach instead
    # of the full line, reducing stored tool context.
    if anchor['kind']=='along_route' and 'line' not in anchor:
        anchor={**anchor,'kind':'route_approach'}
    item,reason=walk_candidate(lab,s,row,anchor,row.get('category'))
    if reason:return {'status':reason}
    if saved and item['walk_minutes']>saved.get('max_walk_minutes',30):return {'status':'beyond_walking_limit'}
    if saved and saved.get('require_open') and item['open_at_arrival']!='open':return {'status':'opening_requirement_unverified'}
    if node:item['node_id']=node['node_id']
    else:
        if args.evidence_quote:item['match_evidence']={'field':args.evidence_field,'quote':args.evidence_quote}
        show_item(s,item)
        saved['node_id']=item['node_id']
    old={x['node_id']:x for x in s.get('assistant_places',[])}
    old[item['node_id']]=item;s['assistant_places']=list(old.values())[-12:]
    if record:=s.get('discovery_log',{}).get(item['node_id']):
        record['latest_check']={'checked_at':business_time(s),'place':result_facts(item['row']),
            'details_status':row.get('details_status','available'),'open_at_arrival':item['open_at_arrival'],
            'anchor_kind':item['anchor_kind'],'anchor_name':item.get('anchor_name'),
            'outbound_minutes':item['walk_minutes']}
    return {'status':'ok','place':public_item(s,item),'anchor':anchor_facts(anchor)}


def navigation_row(lab,s,node_id,origin=None):
    """Refresh only a selected historical or stale POI, preserving its snapshot."""
    from .discovery_records import preserve_records
    node=pool_node(s,node_id);preserve_records(s)
    record=s.get('discovery_log',{}).get(node_id)
    attrs=node['attributes']
    row={'poi_id':node.get('provider_id'),'name':node['name'],
         'location':node['spatial'].get('map_location') or node['spatial'].get('entry'),
         'entry':node['spatial'].get('entry'),
         **{key:attrs.get(key,{}).get('value') for key in (
             'category','rating','cost','opening_hours','opentime_today','opentime_week','open_status',
             'typecode','tags','photo','address')}}
    if record:row.update(record['snapshot']['place'])
    for item in [*s.get('discovery_hints',[]),*s.get('recommendations',[]),*s.get('assistant_places',[])]:
        if item['node_id']==node_id and item.get('row'):row.update(item['row'])
    row['entry']=node['spatial'].get('entry') or row.get('entry')
    stale=needs_verification(node)
    if record or stale:
        get_detail=getattr(lab.maps,'assistant_detail',None) or getattr(lab.maps,'detail',None)
        pid=node.get('provider_id') or row.get('poi_id')
        if get_detail and pid:
            cache=s.setdefault('assistant_details',{})
            cached=cache.get(node_id);clock=datetime.now(timezone.utc).timestamp()
            fresh=cached['row'] if cached and clock-cached['at']<300 else get_detail(pid)
            if fresh and fresh.get('poi_id')==pid and fresh.get('location'):
                if not cached or clock-cached['at']>=300:cache[node_id]={'row':fresh,'at':clock}
                previous_entry=row.get('entry')
                row={**row,**fresh,'entry':fresh.get('entry')}
                for key in ('rating','cost','opening_hours','opentime_today','opentime_week','open_status'):
                    row[key]=fresh.get(key)
                if not row['entry'] and previous_entry and distance(previous_entry,fresh['location'])<=150:
                    row['entry']=previous_entry
                row['details_status']='refreshed'
                if row.get('open_status')=='closed':
                    if record:record['latest_check']={'checked_at':business_time(s),'place':result_facts(row),
                        'open_at_arrival':'closed','details_status':'refreshed'}
                    return None,'known_closed_at_arrival'
                destination=row.get('entry') or row['location']
                if not stale and any(x['node_id']==node_id for x in active_stops(s)):
                    row['entry']=node['spatial'].get('entry')
                    destination=row['entry'] or row['location']
                if stale or destination!=node['spatial'].get('entry'):
                    if not checked_walk(lab,s,origin,destination):return None,'place_revalidation_required'
                    basis='provider_entrance' if fresh.get('entry') else node['spatial'].get('entry_basis') if row.get('entry') else 'amap_walking_endpoint'
                    grounded_point(s,node,row,basis or 'amap_walking_endpoint')
                    row['entry']=node['spatial']['entry'];stale=False
            else:
                row['details_status']='historical_only'
                for key in ('opening_hours','opentime_today','opentime_week'):row[key]=None
    if stale or not row.get('location') or not row.get('entry'):return None,'place_revalidation_required'
    return {**row,'node_id':node_id,'entry_basis':node['spatial'].get('entry_basis')},None
