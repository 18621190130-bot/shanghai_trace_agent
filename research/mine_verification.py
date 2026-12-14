"""Automatic verification and task-scoped route roles; production POIs stay read-only."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import re
from pydantic import Field
from .lab_domain import Strict,evidence,attribute,add_mention,update_node,now,Validator
from .lab_ai import Mention
from .lab_maps import Maps,distance,select_point,verify_segment

VERIFICATION_VERSION = 3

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

HOUSE_NUMBER = re.compile(r'([一-鿿]+(?:路|街|道|巷))(\d+号)')


def address_buildings(name, rows):
    """A bare house number may name a building, never one of its tenants."""
    key = canonical(name)
    if not HOUSE_NUMBER.fullmatch(key):
        return []
    buildings = [r for r in rows if r.get('typecode') == '120300'
                 and canonical(r['name']) == key + '住宅' and r.get('location')]
    if len(buildings) != 1 or not buildings[0].get('entry'):
        return []
    building = buildings[0]
    # Require independent, exact address evidence in one local cluster.
    witnesses = [r['location'] for r in rows if r.get('location')
                 and r['poi_id'] != building['poi_id']
                 and re.sub(r'\s+', '', r.get('address') or '') == key]
    if witnesses and all(distance(pt, building['entry']) <= 60 for pt in witnesses):
        return buildings
    return []


def metro_exit(row):
    """An exit POI is itself the entrance. A station centroid is not."""
    if str(row.get('typecode')) != '150501' or not row.get('location'):
        return None
    match = re.fullmatch(r'(.+?)站([A-Z]?\d+[A-Z]?)号?(?:出入口|入口|出口|口)', canonical(row['name']), re.I)
    return match.groups() if match else None


_EXIT = re.compile(r'(.+?)站([a-z]?\d+[a-z]?)号?(?:出入口|入口|出口|口)$')
_GATE = re.compile(r'(.+?)([东西南北]{1,2}(?:侧)?门|第?\d+号门|正门|大门|主入口|步行入口|人行入口)$')
_VENUE_TYPES = {'060101', '110101', '110102', '120201', '141200', '141201'}


def metro_request(name):
    label = canonical(name)
    for index, number in enumerate('一二三四五六七八九', 1):
        label = re.sub(rf'{number}(?=号(?:口|入口|出口|出入口)$)', str(index), label)
    match = _EXIT.fullmatch(label)
    return match.groups() if match else None


def gate_request(name):
    match = _GATE.fullmatch(canonical(name))
    return match.groups() if match else None


def entrance_basis(node):
    return node.get('spatial', {}).get('entry_basis')


def needs_verification(node):
    return (node['status'] != 'verified'
            or (node.get('valid_until') or '9999') < now()
            or (node['attributes'].get('typecode', {}).get('value') == '150500'
                and entrance_basis(node) != 'provider_entrance'))


def approach_path(maps, origin, entry):
    if distance(origin, entry) < 0.1:
        return {'status': 'verified', 'minutes': 0, 'distance_m': 0, 'polyline': [(entry['lng'], entry['lat'])]}
    path = maps.walk(origin, entry)
    line = path.get('polyline') or []
    if path.get('status') != 'verified' or path.get('minutes') is None or len(line) < 2:
        return None
    for point, anchor in ((line[0], origin), (line[-1], entry)):
        if distance({'lng': point[0], 'lat': point[1]}, anchor) > 50:
            return None
    return path


def choose_entrance(maps, name, rows, before=None, after=None, max_paths=8):
    """Use provider identities and pedestrian paths. None means an ordinary point."""
    explicit_metro = metro_request(name)
    explicit_gate = gate_request(name)
    station = canonical(name).removesuffix('站')
    metro_parent = next((r for r in rows if r.get('typecode') == '150500' and same_place(name, r)), None)
    metro = explicit_metro or metro_parent or (name.endswith('站') and any((x := metro_exit(r)) and x[0] == station for r in rows))
    exact = [r for r in rows if same_place(name, r)]
    venues = [r for r in exact if _VENUE_TYPES.intersection(str(r.get('typecode')).split('|'))]
    if not (metro or explicit_gate or venues):
        return None
    if not metro and not explicit_gate and len({r['poi_id'] for r in venues}) != 1:
        return []
    if metro:
        station = explicit_metro[0] if explicit_metro else station
        query = station + '地铁站' + (explicit_metro[1] + '号口' if explicit_metro else ' 出入口')
        requested = explicit_metro
    else:
        query = name if explicit_gate else venues[0]['name'] + ' 门'
        requested = explicit_gate
    # Explicit entrance requests are never resolved to the parent or another entrance.
    merged = {r['poi_id']: r for r in [*rows, *maps.search(query)]}
    ranked = []
    for row in merged.values():
        if not row.get('location') or row.get('open_status') == 'closed':
            continue
        gate = metro_exit(row) if metro else gate_request(row['name'])
        if requested:
            if gate != requested:
                continue
        elif metro:
            if not gate or gate[0] != station:
                continue
        else:
            parent = venues[0]
            venue_gate = (gate and gate[0] == canonical(parent['name'])
                          and (row.get('parent_id') == parent['poi_id'] or row.get('typecode') in {'990000', '991400'}))
            if not (venue_gate or (row['poi_id'] == parent['poi_id'] and row.get('entry'))):
                continue
        if not metro and str(row.get('typecode', '')).startswith('1509'):
            continue
        basis = 'provider_metro_exit' if metro else 'provider_named_venue_entrance' if gate else 'provider_entrance'
        entry = row.get('entry') or row['location']
        ranked.append((row, basis, entry))

    ranked.sort(key=lambda choice: (sum(distance(p, choice[2]) for p in (before, after) if p), choice[0]['poi_id']))
    usable = []
    for row, basis, entry in ranked[:max_paths]:
        lanes = [(start, end) for start, end in ((before, entry), (entry, after)) if start and end]
        paths = [approach_path(maps, start, end) for start, end in lanes]
        if all(path is not None for path in paths):
            # Without a route context, a choice among multiple exits would be arbitrary.
            usable.append((row, basis, paths))
    usable.sort(key=lambda choice: (sum(p['minutes'] for p in choice[2]),
                                    sum(p['distance_m'] for p in choice[2]), choice[0]['poi_id']))
    return usable


def ground_entrance(s, node, choice):
    row, basis, paths = choice
    for path in paths:
        node['source_refs'].append(evidence(s, json.dumps(path, ensure_ascii=False), 'amap_walking', 'objective'))
    grounded_point(s, node, row, basis)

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
    def locate_address(self, s, n, match, before, after):
        lookup = getattr(self.maps, 'house_number', None)
        if not lookup:
            return False
        street, number = match.groups()
        row = lookup(street, number)
        if not row:
            return False
        loc = row['location']
        # A house number is a street destination, not a shop or a proven entrance.
        # Check an actual pedestrian approach, reversing direction for an onward leg.
        for a, b in ((before, loc), (loc, after)):
            if not a or not b or not 10 < distance(a, b) < 3500:
                continue
            path = approach_path(self.maps, a, b)
            if path and street in path.get('roads', []):
                ref = evidence(s, json.dumps(path, ensure_ascii=False), 'amap_walking', 'objective')
                n['source_refs'].append(ref)
                grounded_point(s, n, row, 'amap_house_number_walking_arrival')
                return True
        return False

    def point(self,s,n,context=None,anchor=None,after=None,streets=()):
        rows=n.get('candidates') or self.maps.search(n['name']);n['candidates']=rows
        entrances = choose_entrance(self.maps, n['name'], rows, before=context, after=after)
        if entrances is not None:
            if entrances and (len(entrances)==1 or context or after):
                ground_entrance(s,n,entrances[0]);return True
            update_node(s,n,'ambiguous' if rows or entrances else 'unresolved');return False
        exact=[r for r in rows if same_place(n['name'],r) and r.get('location')]
        if not exact and n['kind'] == 'point':
            exact = address_buildings(n['name'], rows)
            address = HOUSE_NUMBER.fullmatch(canonical(n['name']))
            if not exact and address and self.locate_address(s, n, address, context, after):
                return True
        if len(exact) > 1 and streets and (context or after):
            # Require both street identity and proximity, never just the first search hit.
            local = [r for r in exact if any((r.get('address') or '').startswith(st) for st in streets)
                     and all(distance(pt, r['location']) < 800 for pt in (context, after) if pt)]
            if len(local) == 1:
                exact = local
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
        if existing and not needs_verification(existing):return existing
        rows=self.maps.search(a+'与'+b+'交叉口')
        matched=[r for r in rows if a in r['name'] and b in r['name'] and ('交叉口' in r['name'] or '路口' in r['name'])]
        if not matched:
            rows = self.maps.search(b + '与' + a + '交叉口')
            matched = [r for r in rows if r.get('typecode') == '190302'
                       and r['name'] in (a + '与' + b + '交叉口', b + '与' + a + '交叉口')]
        if len(matched)!=1:return None
        return self.record_junction(s, key, matched[0], existing)

    def record_junction(self, s, key, row, existing):
        e=evidence(s,json.dumps(row,ensure_ascii=False),'amap','objective')
        n=existing or add_mention(s,row['name'],'point',e,row['name']);n['junction_key']=key
        grounded_point(s,n,row,'provider_named_street_junction');return n
    def open_end(self, s, street, anchor, reference, first):
        """Bound a guide's first/last street by a nearby real crossing."""
        origin = anchor['spatial']['entry']
        options = []
        for row in self.maps.search(street['name'] + ' 路口'):
            if row.get('typecode') != '190302' or not row.get('location'):
                continue
            roads = row['name'].removesuffix('交叉口').split('与')
            if len(roads) != 2 or street['name'] not in roads or not row['name'].endswith('交叉口'):
                continue
            gap = distance(origin, row['location'])
            if not 40 < gap <= 800:
                continue
            # Avoid walking back over the next/previous stretch of the guide.
            if reference and distance(reference, row['location']) < distance(reference, origin):
                continue
            options.append((gap, roads, row))
        for _, roads, row in sorted(options, key=lambda item: item[0])[:3]:
            key = '交叉口:' + ':'.join(sorted(roads))
            end = next((n for n in s['nodes'].values() if n.get('junction_key') == key), None)
            if end and end.get('provider_id') != row['poi_id']:
                continue
            if not end or needs_verification(end):
                end = self.record_junction(s, key, row, end)
            left, right = (end, anchor) if first else (anchor, end)
            try:
                verify_segment(s, street['node_id'], left['node_id'], right['node_id'], [], self.maps)
            except ValueError:
                continue
            street['spatial'].update(scope='context_derived_local_walk',
                scope_note='攻略未指定街段端点，按附近路口推定' + ('起点' if first else '终点') + '为' + end['name'])
            return
        update_node(s, street, 'unresolved')

    def run(self,s):
        spine=[s['nodes'][x['node_id']] for x in s['original']]
        for n in spine:
            if not n.get('candidates') or ((n.get('valid_until') or s.get('automatic_verification_version')) and needs_verification(n)):
                n['candidates']=self.maps.search(n['name'])
            exact=[r for r in n['candidates'] if same_place(n['name'],r)]
            if n['kind']!='segment' and exact and all(r.get('typecode')=='190301' for r in exact):
                n.update(kind='segment',spatial={});update_node(s,n,'pending')
        # Use only map-supplied context; no model-created coordinates.
        centers=[r['location'] for n in spine for r in n['candidates'] if r.get('location') and same_place(n['name'],r)]
        context=centers[0] if centers else None
        joints={}
        for i,(a,b) in enumerate(zip(spine,spine[1:])):
            if a['kind']==b['kind']=='segment':joints[i]=self.junction(s,a['name'],b['name'])
        for i,n in enumerate(spine):
            if n['kind']=='segment' or not needs_verification(n):continue
            # Use the previous checked node or last named junction for the arriving leg.
            previous=spine[i-1] if i else {}
            following=spine[i+1] if i+1<len(spine) else {}
            before=(previous.get('spatial',{}).get('exit') or previous.get('spatial',{}).get('entry')
                    if previous.get('status')=='verified' and not needs_verification(previous) else None)
            if not before and i>1 and joints.get(i-2):before=joints[i-2]['spatial']['entry']
            after=following.get('spatial',{}).get('entry') if following.get('status')=='verified' and not needs_verification(following) else None
            if not after and joints.get(i+1):after=joints[i+1]['spatial']['entry']
            same=n['candidates'][0].get('location') if n['candidates'] else context
            nearby=next((p for p in centers if same and distance(p,same)>30),None)
            streets = [x['name'] for x in (previous, following) if x.get('kind') == 'segment']
            if not before and not after and len(streets) == 2 and streets[0] != streets[1] and HOUSE_NUMBER.fullmatch(canonical(n['name'])):
                crossing = self.junction(s, *streets)
                if crossing:
                    after = crossing['spatial']['entry']
            self.point(s,n,before or (None if after else nearby),after=after,
                       streets=streets if before or after else ())
        for i,n in enumerate(spine):
            if n['kind']!='segment':continue
            left=joints.get(i-1) or (spine[i-1] if i>0 and spine[i-1]['kind']=='point' else None)
            right=joints.get(i) or (spine[i+1] if i+1<len(spine) and spine[i+1]['kind']=='point' else None)
            if i == 0 or i == len(spine) - 1:
                anchor = right if i == 0 else left
                if anchor and not needs_verification(anchor):
                    inner = joints.get(1 if i == 0 else i - 2)
                    reference = inner['spatial']['entry'] if inner else None
                    self.open_end(s, n, anchor, reference, i == 0)
                    continue
            if not left or not right or needs_verification(left) or needs_verification(right):
                if n['status']=='verified':update_node(s,n,'expired')
                continue
            try:
                verify_segment(s,n['node_id'],left['node_id'],right['node_id'],[],self.maps)
                n['spatial']['scope']='context_derived_local_walk';n['spatial']['scope_note']='按攻略顺序及相邻街道推导的局部漫步范围'
            except ValueError:
                # A final POI may sit off the street. Derive a bounded local street walk
                # to a real named junction, then let the validator connect to the POI.
                if i+1==len(spine)-1 and spine[i+1]['kind']=='point':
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
        review=Validator(self.maps).propose(s,s['original'],'automatic_import_review')
        s['automatic_verification_version']=VERIFICATION_VERSION
        return review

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
