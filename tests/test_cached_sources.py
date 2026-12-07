import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from research.cached_sources import CachedSources

class CachedSourcesTests(unittest.TestCase):
    def test_replay_no_network_and_platform_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'xhs_detail.json').write_text(json.dumps({'code':0,'data':[{'note_list':[{'id':'fixture','desc':'测试店铺位于安福路'}]}]}))
            with patch('urllib.request.urlopen',side_effect=AssertionError('network')):
                s=CachedSources([p]);r=s.call('xiaohongshu','search',query='food')
                self.assertEqual(len(r['items']),1)
                url=r['items'][0]['url'];self.assertEqual(s.call('xiaohongshu','read',url=url)['transport'],'justoneapi_cached')
                self.assertEqual(s.call('douyin','read',url=url)['status'],'no_readable_content')
                self.assertEqual(s.call('douyin','search',query='food')['items'],[])
                self.assertEqual(s.call('xiaohongshu','login')['status'],'disabled')
    def test_failed_response_not_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'xhs_detail.json').write_text('{"code":301,"data":null}')
            self.assertFalse(CachedSources([p]).records)

    def test_mixed_retail_candidate_cannot_be_confirmed_as_food(self):
        from research.tools import ResearchTools,initial_state
        from tests.test_research import Maps,REQUEST
        s=initial_state(REQUEST.copy());s['foods']=[{'id':'f1','name':'bijou'}]
        s['sources']['food']={'id':'food','content':'bijou 安福路'}
        s['places']['bijou']={'status':'ambiguous','food_identity':True,'candidates':[{'provider_id':'store','name':'BIJOU','poi_type':'购物服务;服装店|餐饮服务;餐饮相关','location':{'lat':31.2,'lng':121.4,'coordinate_system':'GCJ02'}}]}
        s['places']['安福路']=Maps().resolve('安福路')
        t=ResearchTools(s,lambda:None,lambda:None,maps=Maps())
        with self.assertRaisesRegex(ValueError,'restaurant_category'):
            t.invoke('match_place',{'name':'bijou','provider_id':'store','anchor_name':'安福路','source_id':'food','quote':'bijou 安福路','explanation':'同名位于附近仍不能确定餐厅身份'})
    def test_food_identity_recheck_removes_stale_walking_estimates(self):
        from tests.test_research import ToolsTests
        helper=ToolsTests();helper.setUp();t=helper.t
        r=t.invoke('record_route',helper.route())
        f=t.invoke('record_food',{'name':'测试咖啡','source_id':helper.sid,'quote':'测试咖啡','recommendation':'fixture'})
        t.invoke('evaluate_route',{'route_id':r['id'],'food_ids':[f['id']]})
        t.maps.resolve_food=lambda name:{'status':'ambiguous','food_identity':True,'candidates':[]}
        v=t.invoke('evaluate_route',{'route_id':r['id'],'food_ids':[f['id']]})
        self.assertIsNone(v['food_options'][0]['insertion'])
        self.assertIsNone(v['food_options'][0]['total_with_food_minutes'])
