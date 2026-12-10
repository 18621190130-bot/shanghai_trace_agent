"""User-directed lookup is independent of the discovery categories and ranking."""
import json
from copy import copy
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from research.assistant_places import (Search, TypeLookup, PlaceLookup, CalculateRoute,
    nearby, lookup_types, get_details, calculate_route)
from research.lab_domain import active_stops, Validator
from research.lab_maps import Maps, distance
from research.mine_service import CachedMaps
from research.mine_assistant import converse
from research.rolling_discovery import LimitedMaps
from tests.test_mine_assistant import reply
from tests import test_mine_walk as fixtures


def location(lng=121.4,lat=31.2):
    return {'lng':lng,'lat':lat,'coordinate_system':'GCJ02'}


def poi(pid,name,code,loc,*,kind=None,rating=None,category=None,**extra):
    return {'poi_id':pid,'name':name,'typecode':code,'type':kind,'category':category,
            'location':loc,'entry':loc,'rating':rating,'open_status':'unknown',**extra}


class UniversalSearchTests(TestCase):
    setUp=fixtures.WalkTests.setUp
    tearDown=fixtures.WalkTests.tearDown

    def test_shared_provider_supports_keywords_without_types_and_cache_reuse(self):
        class Client:
            requests=[]
            def get(self,path,params):
                self.requests.append((path,params))
                return {'pois':[{'id':'real-id','name':'测试花店','location':'121.401,31.2',
                                'typecode':'060000','business':{'alias':'测试鲜花'}}]}
        maps=CachedMaps(self.lab.store);maps.client=Client();maps.calls=0
        rows=maps.search_around(location(),keywords='花店',radius=1200,page=2,page_size=20,sort='weight')
        request=maps.client.requests[-1][1]
        self.assertEqual(request['keywords'],'花店')
        self.assertNotIn('types',request)
        self.assertEqual((request['radius'],request['page_num'],request['sortrule']),(1200,2,'weight'))
        self.assertEqual(rows[0]['aliases'],'测试鲜花')
        maps.nearby(location(),['cafe'],800)
        count=maps.calls
        maps.search_around(location(),types='050500',radius=800)
        self.assertEqual(maps.calls,count)
        self.assertTrue(lookup_types(TypeLookup(category='mall'))['types'])
        self.assertEqual(lookup_types(TypeLookup(category='摄影器材'))['types'],[])
        with self.assertRaises(ValidationError):
            Search(keywords='相机',types=['999999'])

    def test_mall_subject_and_actual_walking_ranking(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        far=poi('far','上海港汇恒隆广场','060101',location(121.428),kind='购物中心')
        near=poi('near','环贸iapm商场','060101',location(121.402),kind='购物服务;购物中心',aliases='环贸iapm')
        alternate=poi('other','测试购物中心','060101',location(121.401),kind='购物中心')
        child=poi('child','环贸iapm内服装店','061100',location(121.4015),kind='服装店',parent_id='near')
        def walk(a,b):
            minutes=3 if b==near['entry'] else 8
            return {'status':'verified','minutes':minutes,'distance_m':minutes*75,'polyline':[[a['lng'],a['lat']],[b['lng'],b['lat']]]}
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[far,child,alternate,near]) as around,patch.object(self.lab.maps,'walk',side_effect=walk):
            result=nearby(self.lab,s,Search(category='mall',sort_by='nearest',radius=1000))
        self.assertEqual(result['status'],'ok')
        self.assertEqual([x['poi_id'] for x in result['items']],['near','other'])
        self.assertEqual(result['nearest_node_id'],result['items'][0]['node_id'])
        self.assertEqual(around.call_args.args[0],s['position']['location'])
        self.assertIn('060101',around.call_args.kwargs['types'])

    def test_arbitrary_keywords_and_explicit_mass_chains(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        for index,keyword in enumerate(('药店','鲜花','银行','摄影器材','行李寄存','瑞幸','蜜雪冰城')):
            with self.subTest(keyword=keyword):
                item=poi('poi'+str(index),'测试'+keyword,'090000',location(121.401),rating=3.1)
                with patch.object(self.lab.maps,'search_around',create=True,return_value=[item]) as around:
                    result=nearby(self.lab,s,Search(keywords=keyword))
                self.assertEqual(result['status'],'ok',result)
                self.assertEqual(result['items'][0]['name'],item['name'])
                self.assertEqual(result['items'][0]['rating'],3.1)
                self.assertIsNone(around.call_args.kwargs['types'])
        # The active search didn't modify Serendipity preferences or exposure.
        self.assertEqual(s['preferences']['include'],[])
        self.assertFalse(s.get('discovery_log'))

    def test_optional_explicit_constraints_do_not_leak_into_automatic_discovery(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        good=poi('good','自助洗衣店甲','070000',location(121.401),rating=4.8,
                 opentime_today='全天营业',retrieved_at=datetime.now(timezone.utc).isoformat())
        unknown=poi('unknown','自助洗衣店乙','070000',location(121.402),rating=4.9)
        low=poi('low','自助洗衣店丙','070000',location(121.403),rating=3.2)
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[low,unknown,good]):
            result=nearby(self.lab,s,Search(keywords='洗衣',min_rating=4.5,require_open=True))
        self.assertEqual([x['poi_id'] for x in result['items']],['good'])
        rejected={x['reason'] for x in s['trace'][-1]['rejections']}
        self.assertIn('rating_requirement_unmet',rejected)
        self.assertIn('opening_requirement_unverified',rejected)
        self.assertFalse(s['preferences']['include'])

    def test_budget_returns_already_verified_candidates(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        s['walking_cache']={}
        rows=[poi(str(i),'测试花店'+str(i),'060000',location(121.401+i*.001)) for i in range(3)]
        def search(*args,**kwargs):
            self.lab.maps.calls+=1
            return rows
        bounded=copy(self.lab);bounded.maps=LimitedMaps(self.lab.maps,2,'assistant_map_budget_exhausted');bounded.validator=Validator(bounded.maps)
        with patch.object(self.lab.maps,'search_around',create=True,side_effect=search):
            result=nearby(bounded,s,Search(keywords='花店',sort_by='nearest'))
        self.assertEqual(result['status'],'ok')
        self.assertEqual(len(result['items']),1)
        self.assertTrue(result['partial'])
        self.assertEqual(bounded.maps.used,2)

    def test_lookup_does_not_relocate_an_existing_route_stop(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        stop=s['nodes'][active_stops(s)[-1]['node_id']];entry=stop['spatial']['entry'].copy()
        stop['provider_id']='existing'
        row=poi('existing','测试书店','061205',location(121.4095),category='bookshop')
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[row]):
            result=nearby(self.lab,s,Search(keywords='测试书店',radius=1500))
        self.assertEqual(result['items'][0]['node_id'],stop['node_id'])
        self.assertEqual(stop['spatial']['entry'],entry)
        self.assertEqual(s['assistant_places'][0]['path']['polyline'][-1],[entry['lng'],entry['lat']])

    def test_next_stop_and_along_route_anchors(self):
        s=self.s;first,last=active_stops(s);s['progress']=[first['node_id']]
        s['position']={'location':location(121.403),'accuracy':8}
        target=s['nodes'][last['node_id']]['spatial']['entry']
        restaurant=poi('meal','测试本帮菜','050101',location(121.4105),kind='中餐厅',rating=4.8,category='restaurant')
        with patch.object(self.lab.maps,'nearby',return_value=[restaurant]) as search:
            result=nearby(self.lab,s,Search(category='restaurant',anchor='next_stop'))
        self.assertEqual(search.call_args.args[0],target)
        self.assertEqual(result['items'][0]['anchor_node_id'],last['node_id'])
        seen=[]
        def search(center,**kwargs):
            seen.append(center)
            return [poi('flower','测试鲜花','060000',center,kind='鲜花')]
        with patch.object(self.lab.maps,'search_around',create=True,side_effect=search):
            result=nearby(self.lab,s,Search(keywords='鲜花',anchor='along_route',radius=400))
        self.assertTrue(result['items'],result)
        self.assertTrue(all(x['lng']>=121.403 for x in seen))
        self.assertEqual(result['items'][0]['anchor_kind'],'along_route')
        self.assertLessEqual(len(seen),4)

    def test_uncertain_keyword_results_require_real_evidence_and_own_identity(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        item=poi('lockers','城市存包服务','070000',location(121.401),kind='生活服务;存包处')
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[item]):
            found=nearby(self.lab,s,Search(keywords='行李寄存'))
        self.assertEqual(found['items'],[])
        self.assertEqual(found['uncertain_candidates'][0]['poi_id'],'lockers')
        with patch.object(self.lab.maps,'detail',create=True,return_value={**item,'tags':'行李存放'}):
            detail=get_details(self.lab,s,PlaceLookup(poi_id='lockers'))
        self.assertEqual(detail['status'],'ok')
        self.assertEqual(calculate_route(self.lab,s,CalculateRoute(poi_id='fake'))['status'],'unknown_place')
        self.assertEqual(calculate_route(self.lab,s,CalculateRoute(poi_id='lockers',evidence_field='tags',evidence_quote='虚构'))['status'],'matching_evidence_required')
        resolved=calculate_route(self.lab,s,CalculateRoute(poi_id='lockers',evidence_field='tags',evidence_quote='行李存放'))
        self.assertEqual(resolved['status'],'ok')
        self.assertEqual(resolved['place']['match_evidence']['quote'],'行李存放')

    def test_agent_retries_search_then_previews_an_actual_added_stop(self):
        s=self.s;s['mine_status']='walking';s['chat_language']='en'
        s['position']={'location':location(121.403),'accuracy':8}
        s['progress']=[active_stops(s)[0]['node_id']]
        candidate=poi('near-mall','环贸iapm商场','060101',location(121.404),kind='购物中心')
        class Client:
            turns=0
            def complete(self,messages,tools):
                self.turns+=1
                if self.turns==1:return reply('find_nearby',{'category':'fashion'})
                result=json.loads(messages[-1]['content'])
                if self.turns==2:
                    assert result['status']=='category_mismatch'
                    return reply('find_nearby',{'keywords':'商场','radius':800})
                if self.turns==3:
                    assert result['status']=='not_found'
                    return reply('find_nearby',{'keywords':'购物中心','radius':1600})
                if self.turns==4:return reply('add_to_route',{'node_id':result['items'][0]['node_id']})
                assert result['status']=='needs_confirmation'
                assert result['remaining_walking_minutes'] is not None
                return {'role':'assistant','content':'已准备环贸iapm商场的路线预览，请确认。'},{'prompt_tokens':40,'completion_tokens':10}
        client=Client();self.lab.ai.client=client
        before=active_stops(s)
        with patch.object(self.lab.maps,'search_around',create=True,side_effect=lambda loc,**kw:[] if kw['keywords']=='商场' else [candidate]):
            converse(self.lab,s,'附近还有什么好逛的商场，帮我加入路线')
        self.assertEqual(client.turns,5)
        self.assertEqual(active_stops(s),before)
        proposal=s['proposals'][s['assistant_proposal']]
        target=next(x for x in proposal['stops'] if x['node_id'] not in {p['node_id'] for p in before})
        new=s['nodes'][target['node_id']]
        self.assertEqual(new['provider_id'],'near-mall')
        connector=next(x for x in proposal['validation']['legs'] if x['to_node']==new['node_id'])
        self.assertEqual(connector['origin'],s['position']['location'])
        self.assertEqual(s['chat'][-1]['language'],'zh')
        self.assertEqual(s['trace'][-1]['stage'],'assistant_turn')

    def test_plain_chat_and_unverified_local_claim(self):
        s=self.s;s['position']={'location':location(),'accuracy':8}
        class Chat:
            def complete(self,messages,tools):return {'role':'assistant','content':'今天散步愉快！'},{}
        self.lab.ai.client=Chat();converse(self.lab,s,'你好，今天感觉不错')
        self.assertEqual(s['chat'][-1]['text'],'今天散步愉快！')
        self.assertEqual(s['trace'][-1]['map_calls'],0)
        converse(self.lab,s,'推荐一种咖啡冲泡方法')
        self.assertEqual(s['chat'][-1]['text'],'今天散步愉快！')
        self.assertEqual(s['trace'][-1]['tool_calls'],0)
        class Bad:
            turns=0
            def complete(self,messages,tools):
                self.turns+=1
                if self.turns==1:return reply('find_nearby',{'keywords':'银行'})
                return {'role':'assistant','content':'最近的是虚构银行，走两分钟。'},{}
        self.lab.ai.client=Bad()
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[]):
            converse(self.lab,s,'帮我找找附近的银行')
        self.assertNotIn('虚构银行',s['chat'][-1]['text'])
