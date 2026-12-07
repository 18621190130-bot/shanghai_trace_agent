import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from research.providers import BrowserSource, SourceRouter, LocalMCP
from research.data_provider import UserMaterialProvider
from research.server import create_research_app, RunInput
from research.agent import Store, Runner
from research.tools import initial_state, ResearchTools
from tests.test_research import Maps

class SafetyTests(unittest.TestCase):
    def test_retired_providers_do_not_access_network_or_browser(self):
        with patch('subprocess.run', side_effect=AssertionError('process')), patch('urllib.request.urlopen', side_effect=AssertionError('network')):
            for cls in (BrowserSource, SourceRouter):
                for platform in ('xiaohongshu', 'douyin'):
                    for action in ('search', 'read', 'login'):
                        self.assertEqual(cls().call(platform, action)['status'], 'disabled')
            with self.assertRaises(ValueError): LocalMCP('xiaohongshu', 'http://localhost:18060/mcp')
            with self.assertRaises(ValueError): object.__new__(LocalMCP).rpc('initialize', {})
    def test_login_endpoint_retired(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'runs.sqlite3')
            with TestClient(create_research_app(store),base_url='http://localhost') as c:
                self.assertEqual(c.post('/api/login/xiaohongshu',json={}).status_code,410)
                self.assertNotIn('data-login',c.get('/').text)
    def test_material_link_is_not_fetched(self):
        p=UserMaterialProvider()
        with patch('urllib.request.urlopen',side_effect=AssertionError('network')):
            self.assertEqual(p.fetch('https://www.xiaohongshu.com/explore/test').status,'needs_user_text')
            e=p.ingest('武康大楼 → 武康路')
            self.assertEqual(e.text,'武康大楼 → 武康路')
    def test_material_passes_existing_route_and_map_tools(self):
        e=UserMaterialProvider().ingest('武康大楼 → 武康路，可选咖啡。')
        s=initial_state(RunInput(prompt='武康路一下午',material_text=e.text).model_dump())
        s['sources'][e.id]=dict(id=e.id,platform='user_material',url='',content=e.text)
        t=ResearchTools(s,lambda:None,lambda:None,maps=Maps())
        r=t.invoke('record_route',dict(title='用户路线',kind='original',explanation='测试',stops=[dict(name=n,source_id=e.id,quote=n) for n in ('武康大楼','武康路')]))
        t.invoke('evaluate_route',dict(route_id=r['id']))
        self.assertEqual(t.invoke('finish_research',dict(summary='仅用户提供文字，非平台检索'))['status'],'finished')
    def test_material_runner_ingests_without_social_calls(self):
        class Model:
            def complete(self,messages,tools):
                import json
                return {'role':'assistant','tool_calls':[{'id':'done','type':'function','function':{'name':'finish_research','arguments':json.dumps({'summary':'材料已导入，尚未提取路线'})}}]},{}
        class NoSocial:
            def call(self,*args,**kwargs):raise AssertionError('social call')
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'runs.sqlite3');r=Runner(store,client=Model(),source=NoSocial(),maps=Maps())
            s=initial_state(RunInput(prompt='武康路一下午',material_text='武康大楼 → 武康路').model_dump())
            r.lock.acquire();r.run('manual',s)
            self.assertTrue(any(x['platform']=='user_material' for x in store.get('manual')['state']['sources'].values()))
