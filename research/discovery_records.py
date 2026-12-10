"""Keep the original recommendation facts apart from later route decisions."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta

FACTS=('poi_id','name','category','typecode','type','address','photo','rating','cost',
       'opening_hours','opentime_today','opentime_week','open_status','tags','location','entry',
       'retrieved_at','hours_observed_at','official_name_en')
LABELS={
    'restaurant':('餐厅','restaurants'),'snack':('小吃','snacks'),'cafe':('咖啡','coffee'),
    'dessert':('甜品','desserts'),'bookshop':('书店','bookshops'),'craft':('文创','crafts'),
    'fashion':('时尚服饰','fashion'),'art':('艺术','art'),'architecture':('建筑','architecture'),
    'photography':('摄影','photography'),'nightlife':('夜间体验','nightlife')}


def recommendation_reason(s,item,*,legacy=False):
    if item.get('recommendation_reason'):return item['recommendation_reason']
    row=item.get('row',{});category=item.get('category') or row.get('category')
    interests=[x for x in (item.get('semantic') or {}).get('matched_interests',[]) if x in LABELS]
    if not legacy and not interests and category in LABELS and category in s['preferences'].get('include',[]):interests=[category]
    zh=[];en=[]
    features=list(dict.fromkeys(x.get('quote') for x in item.get('feature_evidence',[])
                                if x.get('quote') and x.get('strength')!='weak'))[:3]
    if features:
        zh.append('地图资料中的特色：'+'、'.join(features)+'。')
        en.append('Map-listed features: '+', '.join(features)+'.')
    if interests:
        zh.append('符合你当时对'+'、'.join(LABELS[x][0] for x in interests)+'的探索兴趣。')
        en.append('Matches your interest in '+', '.join(LABELS[x][1] for x in interests)+'.')
    elif (item.get('brand') or {}).get('category')=='local_featured':
        zh.append('根据已有资料，属于具有本地特色的品牌。')
        en.append('Available evidence suggests a locally distinctive brand.')
    if isinstance(row.get('rating'),(int,float)) and row['rating']>=4.5:
        zh.append(f"推荐时高德评分为 {row['rating']} 分。")
        en.append(f"Amap rating when recommended: {row['rating']}/5.")
    if not zh:
        if legacy:return None
        zh.append('结合当时的路线、兴趣和已有地点资料，值得考虑的附近体验。')
        en.append('A nearby experience selected using your route, interests and available place information.')
    return {'zh':''.join(zh),'en':' '.join(en)}


def capture(s,item,*,legacy=False):
    row=item.get('row',{})
    node=s['nodes'].get(item['node_id'],{})
    attrs=node.get('attributes',{})
    facts={key:deepcopy(row[key]) for key in FACTS if row.get(key) is not None}
    for key in FACTS:
        if key not in facts and attrs.get(key,{}).get('value') is not None:
            facts[key]=deepcopy(attrs[key]['value'])
    reason=recommendation_reason(s,item,legacy=legacy)
    if reason:item['recommendation_reason']=reason
    return {'place':facts,'reason':deepcopy(reason),
            'extra_minutes':item.get('detour',{}).get('extra_minutes'),
            'walking_minutes':(item.get('detour',{}).get('legs') or [{}])[0].get('minutes'),
            'open_at_arrival':(item.get('time_context') or {}).get('open_at_arrival'),
            'feature_evidence':deepcopy(item.get('feature_evidence') or [])}


def legacy_snapshot(s,record):
    n=s['nodes'].get(record['node_id'],{});attrs=n.get('attributes',{})
    row={key:deepcopy(attrs[key]['value']) for key in FACTS if attrs.get(key,{}).get('value') is not None}
    row.update({key:value for key,value in (
        ('poi_id',record.get('poi_id') or n.get('provider_id')),('name',record.get('name') or n.get('name')),
        ('category',record.get('category') or row.get('category')),
        ('entry',n.get('spatial',{}).get('entry')),('location',n.get('spatial',{}).get('map_location') or
                                                     n.get('spatial',{}).get('entry'))) if value is not None})
    # Old logs may have outlived the card. Never manufacture its old reason.
    return {'place':row,'reason':None,'extra_minutes':record.get('extra_minutes'),
            'open_at_arrival':(record.get('time_context') or {}).get('open_at_arrival'),'legacy':True}


def preserve_records(s):
    available={x['node_id']:x for x in s.get('recommendations',[])+s.get('discovery_hints',[])}
    for nid,record in s.get('discovery_log',{}).items():
        if 'snapshot' in record:continue
        item=available.get(nid)
        if item and item.get('row') and (item.get('reasons') or item.get('recommendation_reason') or item.get('metrics')):
            record['snapshot']=capture(s,item,legacy=True)
            record['snapshot']['legacy']=True
            if 'extra_minutes' in record:record['snapshot']['extra_minutes']=record['extra_minutes']
        else:record['snapshot']=legacy_snapshot(s,record)


def records(s):
    preserve_records(s)
    return sorted(s.get('discovery_log',{}).values(),
                  key=lambda r:(r.get('at') or 0,-(r.get('bundle_index') or 0)),reverse=True)


def shanghai_stamp(clock):
    return datetime.fromtimestamp(clock,timezone.utc).astimezone(timezone(timedelta(hours=8))).isoformat() if isinstance(clock,(int,float)) else None


def history_for_assistant(s,query=None,offset=0,limit=30):
    from .assistant_places import category_hint
    needle=(query or '').strip().casefold();category=category_hint(needle)
    results=[]
    for record in records(s):
        snapshot=record['snapshot'];row=snapshot['place']
        if needle and category!=row.get('category') and needle not in ' '.join(
                str(row.get(k) or '') for k in ('name','type','category','tags')).casefold():continue
        results.append({'node_id':record['node_id'],'name':row.get('name'),'category':row.get('category'),
            'address':row.get('address'),'rating':row.get('rating'),'cost':row.get('cost'),
            'opening_hours':row.get('opening_hours'),'reason':snapshot.get('reason'),
            'feature_evidence':snapshot.get('feature_evidence',[]),'recommended_at':shanghai_stamp(record.get('at')),
            'extra_minutes_at_recommendation':snapshot.get('extra_minutes'),
            'open_at_original_arrival':snapshot.get('open_at_arrival'),'bundle_id':record.get('bundle_id'),
            'bundle_index':record.get('bundle_index'),'status':record['status'],
            'last_recheck':record.get('latest_check')})
    return {'status':'ok','historical':True,'total':len(results),
            'items':results[offset:offset+limit],'has_more':offset+limit<len(results)}
