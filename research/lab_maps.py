"""Research-only map normalization and backend verification; official typecodes only."""
import os
import math
import re
from urllib.parse import urlsplit
from dataclasses import asdict
from datetime import datetime,timezone,timedelta
from src.providers.amap.client import AmapClient
from src.providers.amap.world import AmapPoiProvider
from src.providers.amap.walking import AmapWalkingProvider
from src.walking_models import Location
from src.poi_repository import POIRepository
from .lab_domain import evidence,attribute,update_node,pool_node,now,digest

# Amap_poicode V1.06, downloaded from the official taxonomy on 2026-12-07.
CATEGORY_TYPES={'restaurant':['050100','050200'], 'cafe':['050500'],
 'snack':['050300','050400'], 'dessert':['050600','050700','050800','050900'], 'bookshop':['061205'],
 'craft':['061202'], 'fashion':['061100'],'art':['140200','140400'],
 'architecture':['140100','110204','110205','110206','110207'],'photography':['110209','110105'],
 'nightlife':['080304','080602','080603']}
ADJACENT={'snack':['restaurant','dessert'],'restaurant':['cafe','dessert','nightlife'],'cafe':['dessert','bookshop'],'dessert':['cafe'],
          'bookshop':['craft','cafe','art'],'craft':['bookshop','fashion'],'fashion':['craft'],
          'art':['bookshop','architecture','nightlife'],'architecture':['art','photography'],'photography':['architecture','cafe'],
          'nightlife':['restaurant','art']}


def classify(code):
    codes=str(code or '').split('|');matches=[]
    for category,values in CATEGORY_TYPES.items():
        if any(c==v or (v.endswith('00') and c.startswith(v[:4])) for c in codes for v in values):matches.append(category)
    # Mixed food / retail records require explicit clarification, never pick one silently.
    if any(c.startswith('05') for c in codes) and any(c.startswith('06') for c in codes):return None
    return matches[0] if len(matches)==1 else None


def distance(a,b):
    return 6371000*2*math.asin(min(1,math.sqrt(math.sin(math.radians(b['lat']-a['lat'])/2)**2+math.cos(math.radians(a['lat']))*math.cos(math.radians(b['lat']))*math.sin(math.radians(b['lng']-a['lng'])/2)**2)))


def location(raw):
    try:
        if isinstance(raw,str):lng,lat=map(float,raw.split(','));raw={'lat':lat,'lng':lng,'coordinate_system':'GCJ02'}
        return asdict(Location(**raw))
    except Exception:return None


class Maps:
    fields='business,navi,photos'
    def __init__(self):
        if not os.getenv('AMAP_WEB_SERVICE_KEY') and os.getenv('AMAP_API_KEY'):os.environ['AMAP_WEB_SERVICE_KEY']=os.environ['AMAP_API_KEY']
        self.client=AmapClient(timeout_s=8);self.poi=AmapPoiProvider(self.client);self.walking=AmapWalkingProvider(self.client)
        self.calls=0
    def search(self,name):
        self.calls+=1
        try:
            data=self.client.get('/v5/place/text',{'keywords':name,'region':'上海','city_limit':'true','page_size':10,'page_num':1,'show_fields':self.fields})
            return [self.normalize(x) for x in data.get('pois',[]) if self.normalize(x)]
        except Exception:return []
    def house_number(self, street, number):
        """Only return a unique Shanghai door address, never a road centroid."""
        self.calls += 1
        try:
            data = self.client.get('/v3/geocode/geo', {'address': '上海市' + street + number, 'city': '上海'})
            matches = [r for r in data.get('geocodes', []) if r.get('city') == '上海市'
                       and r.get('level') in ('门址', '门牌号')
                       and r.get('street') == street and r.get('number') == number]
            if len(matches) == 1:
                loc = location(matches[0].get('location'))
                if loc:
                    return dict(name=street + number, address=matches[0]['formatted_address'],
                                location=loc, poi_id=None, source='amap_geocode', level=matches[0]['level'])
        except Exception:
            return None

    def normalize(self,x):
        if not isinstance(x,dict):return None
        loc=location(x.get('location'))
        if not loc or not x.get('id') or not x.get('name'):return None
        b=x.get('business') if isinstance(x.get('business'),dict) else {}
        def num(key,max_=100000):
            try:
                v=float(b.get(key));return v if math.isfinite(v) and 0<=v<=max_ else None
            except (ValueError,TypeError):return None
        photos=[p.get('url') for p in x.get('photos',[]) if isinstance(p,dict)] if isinstance(x.get('photos'),list) else []
        photo=next((u for u in photos if isinstance(u,str) and urlsplit(u).scheme in ('http','https') and any((urlsplit(u).hostname or '').endswith('.'+h) for h in ('amap.com','autonavi.com'))),None)
        aliases=next((v for v in (b.get('alias'),x.get('alias')) if isinstance(v,str) and v.strip()),None)
        navigation=x.get('navi') if isinstance(x.get('navi'),dict) else {}
        return dict(poi_id=x['id'],name=x['name'],parent_id=x.get('parent') or None,official_name_en=x.get('official_name_en'),location=loc,address=x.get('address') if isinstance(x.get('address'),str) else None,photo=photo.replace('http:','https:',1) if photo else None,
                    typecode=x.get('typecode'),type=x.get('type'),category=classify(x.get('typecode')),
                    rating=num('rating',5),cost=num('cost'),opening_hours=b.get('opentime_week') or b.get('opentime_today') or None,
                    open_status='closed' if re.search(r'[（(](暂停营业|已关闭|已停业|已歇业)[）)]$',x['name']) else 'unknown',
                    opentime_today=b.get('opentime_today'),opentime_week=b.get('opentime_week'),
                    brand=next((v for v in (b.get('brand'),x.get('brand')) if isinstance(v,str) and v.strip()),None),
                    tags=b.get('tag') if isinstance(b.get('tag'),str) else '',entry=location(x.get('entr_location') or navigation.get('entr_location')),
                    aliases=aliases,keytag=b.get('keytag') if isinstance(b.get('keytag'),str) else None,
                    rectag=b.get('rectag') if isinstance(b.get('rectag'),str) else None,
                    retrieved_at=now())
    def nearby(self,origin,categories,radius=800):
        types=[v for c in categories for v in CATEGORY_TYPES.get(c,[])]
        if not types:return []
        try:
            return self.search_around(origin,types='|'.join(types),radius=radius)
        except ValueError:
            if getattr(self,'report_nearby_errors',False):raise ValueError('nearby_unavailable') from None
            return []
    def search_around(self,origin,*,keywords=None,types=None,radius=800,page=1,page_size=25,sort='distance'):
        """Shared POI 2.0 adapter. Policy limits belong to the calling feature."""
        if not (keywords or types) or keywords and len(keywords)>80 or not 1<=radius<=50000 or not (
                1<=page and 1<=page_size<=25 and (page-1)*page_size<200) or sort not in ('distance','weight'):
            raise ValueError('invalid_local_search')
        params={'location':Location(**origin).amap_value(),'radius':radius,'show_fields':self.fields,
                'page_size':page_size,'page_num':page,'sortrule':sort}
        if keywords:params['keywords']=keywords
        if types:params['types']=types
        self.calls+=1
        try:
            data=self.client.get('/v5/place/around',params)
            rows=data.get('pois')
            if not isinstance(rows,list):raise ValueError('invalid_poi_response')
            return [row for raw in rows if (row:=self.normalize(raw))]
        except Exception:raise ValueError('nearby_unavailable') from None
    def polygon(self,bounds,categories,page=1):
        """POI 2.0 rectangular polygon (NW/SE corners); distinguish failure from empty."""
        types=sorted({v for c in categories for v in CATEGORY_TYPES.get(c,[])})
        if not types:return []
        if len(bounds)!=2 or not 1<=page<=8:raise ValueError('invalid_polygon_query')
        self.calls+=1
        try:
            data=self.client.get('/v5/place/polygon',{
                'polygon':'|'.join(Location(**p).amap_value() for p in bounds),
                'types':'|'.join(types),'show_fields':self.fields,'page_size':25,'page_num':page})
            return [row for x in data.get('pois',[]) if (row:=self.normalize(x))]
        except Exception:raise ValueError('polygon_unavailable') from None
    def detail(self,pid):
        self.calls+=1
        try:
            d=self.client.get('/v5/place/detail',{'id':pid,'show_fields':self.fields})
            return next((self.normalize(x) for x in d.get('pois',[]) if x.get('id')==pid),None)
        except Exception:return None
    def walk(self,a,b):
        self.calls+=1
        try:
            r=self.walking.get_walking_route(Location(**a),Location(**b))
            return dict(status='verified',minutes=round(r.duration_s/60,2),distance_m=r.distance_m,
                        polyline=r.polyline,roads=[x.road for x in r.steps if x.road],steps=[asdict(x) for x in r.steps],retrieved_at=r.fetched_at)
        except Exception:return {'status':'unknown','minutes':None,'distance_m':None,'polyline':[]}
    def convert(self,pos):
        self.calls+=1
        return asdict(self.walking.normalize_location_for_amap(Location(**pos)))


def candidates(s,n,maps):
    rows=maps.search(n['name']);n['candidates']=rows
    # Also show the existing catalog without writing to it.
    try:
        for p in POIRepository().get_all_pois():
            if n['name'] in (p.name_zh,p.name_en) and p.coordinates:
                n['catalog_reference']={'id':p.id,'name':p.name_zh,'location':{'lat':p.coordinates[0],'lng':p.coordinates[1],'coordinate_system':'GCJ02'}}
    except Exception:pass
    update_node(s,n,'ambiguous' if rows else 'unresolved')
    return rows


def select_point(s,nid,pid,entry_confirmed=False):
    n=pool_node(s,nid)
    if n['kind']=='segment':raise ValueError('segment_requires_endpoints')
    c=next((x for x in n['candidates'] if x['poi_id']==pid),None)
    if not c:raise ValueError('candidate_not_returned')
    if c.get('typecode')=='150500' and not c.get('entry'):raise ValueError('metro_entrance_unverified')
    # Human selection is explicit; an Agent cannot assert an entrance exists.
    clean=lambda x:re.sub(r'[^a-z0-9\u4e00-\u9fff]','',x.lower())
    a,b=clean(n['name']),clean(c['name'])
    if not (a in b or b in a):raise ValueError('name_identity_uncertain')
    if '05' in str(c.get('typecode',''))[:2] and not c.get('category'):raise ValueError('category_uncertain')
    if str(c.get('typecode','')).count('|') and any(x.startswith('05') for x in c['typecode'].split('|')) and any(x.startswith('06') for x in c['typecode'].split('|')):raise ValueError('mixed_category_ambiguous')
    eid=evidence(s,str(c),source='amap',nature='objective',poi_id=pid)
    n['source_refs'].append(eid)
    for key in ('name','address','rating','cost','opening_hours','category','typecode','tags','open_status'):
        val=c.get(key)
        n['attributes'][key]=attribute(s,val,eid,status='known' if val is not None and val!='unknown' else 'unknown')
    n['provider_id']=pid
    entry=c.get('entry') or (c['location'] if entry_confirmed else None)
    n['spatial']={'entry':entry,'entry_basis':'provider_entrance' if c.get('entry') else 'user_confirmed_map_entrance' if entry_confirmed else None,
                  'map_location':c['location'],'boundary_status':'unknown'}
    if entry_confirmed:
        confirm=evidence(s,'用户确认所选地图位置是可使用的到达入口','user_confirmation','reported')
        n['source_refs'].append(confirm)
    n['valid_until']=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat()
    update_node(s,n,'verified' if entry else 'pending');return n


def verify_segment(s,nid,start_id,end_id,via_ids,maps):
    n=pool_node(s,nid)
    if n['kind']!='segment':raise ValueError('not_segment')
    anchors=[pool_node(s,x) for x in [start_id,*via_ids,end_id]]
    if any(x['kind']!='point' or x['status']!='verified' for x in anchors):raise ValueError('verified_point_anchors_required')
    if any(x.get('valid_until') and x['valid_until']<now() for x in anchors):raise ValueError('segment_anchor_expired')
    if start_id==end_id:raise ValueError('distinct_segment_endpoints_required')
    if anchors[0]['spatial']['entry']==anchors[-1]['spatial']['entry']:raise ValueError('distinct_segment_coordinates_required')
    pieces=[maps.walk(a['spatial']['entry'],b['spatial']['entry']) for a,b in zip(anchors,anchors[1:])]
    if any(p['status']!='verified' or n['name'] not in p.get('roads',[]) for p in pieces):
        update_node(s,n,'unresolved');raise ValueError('path_does_not_verify_target_street')
    route={'status':'verified','minutes':sum(p['minutes'] for p in pieces),'distance_m':sum(p['distance_m'] for p in pieces),
           'polyline':[x for p in pieces for x in p['polyline']], 'roads':[x for p in pieces for x in p['roads']],
           'steps':[x for p in pieces for x in p.get('steps',[])], 'retrieved_at':now()}
    eid=evidence(s,str({'street':n['name'],'anchors':[x['node_id'] for x in anchors],'route':route}),source='amap_walking',nature='objective')
    n['source_refs'].append(eid);n['spatial']={'entry':anchors[0]['spatial']['entry'],'exit':anchors[-1]['spatial']['entry'],
        'anchor_ids':[x['node_id'] for x in anchors],'anchor_revisions':[x['revision'] for x in anchors],
        'via_verified':True,'target_street_verified':True,'route':route}
    n['valid_until']=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat();update_node(s,n,'verified');return n
