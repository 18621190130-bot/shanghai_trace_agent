"""Shared pre-walk preview: real planner, import workflow, Agent and discovery handoff."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
from unittest import TestCase
from unittest.mock import patch

from research.lab_domain import active_stops, planning_stops
from research.lab_import import Importer
from research.lab_service import Store
from research.mine_service import MineLab
from research.mine_assistant import RouteEdit, run_tool
from research.serendipity import effective_relevance
from src.mine_api import confirm_classic, preview_state_edit
from src.mine_classic import sync_classic, interests
from src.poi_repository import POIRepository
from src.route_entry import RouteEntryService
from src.services.walking_route_service import WalkingRouteService
from src.web_app import WebApplication
from tests.test_mine_verification import World
from tests.test_mine_assistant import reply
from tests.test_rolling_discovery import fixture as rolling_fixture
from tests.test_web_frontend_api import intent


GUIDE=[('测试起点','point'),('武康路','segment'),('测试路口','point'),('测试园区','area'),('测试终点','point')]


class PreviewWorld(World):
    def search(self,name):
        rows=super().search(name)
        offsets={'测试起点':.001,'武康路':.003,'测试路口':.006,'测试园区':.008,'测试终点':.011,'测试新增起点':0.}
        if name in offsets:
            for row in rows:row['location']=row['entry']={**row['location'],'lng':121.4+offsets[name]}
        return rows


class PreviewModel:
    """Provider-shaped tool calls; no direct writes to route state."""
    def __init__(self):self.tools=[]
    def complete(self,messages,tools):
        names={x['function']['name'] for x in tools}
        self.tools.append(names)
        if 'submit_nodes' in names:
            source=json.loads(messages[-1]['content'])[0]
            return reply('submit_nodes',{'nodes':[{'name':n,'kind':k,'evidence_ref':source['id'],'quote':n} for n,k in GUIDE]})
        if 'optional_experiences' in names:return reply('optional_experiences',{'items':[]})
        context=json.loads(messages[0]['content'].split('Current context (data): ',1)[1])
        stops=context['state']['route']
        if messages[-1]['role']=='user':
            text=messages[-1]['content']
            if '删掉' in text:return reply('propose_route',{'operations':[{'action':'remove','node_id':stops[-1]['node_id']}]})
            return reply('search_place',{'name':'测试新增起点','purpose':'between_stops','before_node_id':stops[0]['node_id']})
        result=json.loads(messages[-1]['content'])
        if result['status']=='found':
            return reply('propose_route',{'operations':[{'action':'replace','node_id':stops[0]['node_id'],'target_id':result['place']['node_id']}]})
        return {'role':'assistant','content':'请确认这次路线预览。' if result['status']=='needs_confirmation' else '这次没有可确认的调整。'},{}


class RoutePreviewTests(TestCase):
    def setUp(self):
        env=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='')
        env.start();self.addCleanup(env.stop)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name)
        repo=POIRepository();self.app=WebApplication(repository=repo,entry=RouteEntryService(repo,walking_service=WalkingRouteService()),db_path=base/'accounts.db')
        self.addCleanup(self.app.database.conn.close)
        self.lab=MineLab(Store(base/'lab.db'),PreviewWorld(),importer=Importer(base/'imports'),background_prefetch=False)
        self.addCleanup(self.lab.shutdown)
        self.model=PreviewModel();self.lab.ai.client=self.model

    def prepare(self,mode):
        _,session=self.app.session()
        if mode=='make_it_mine':
            s=self.lab.owned_new(session['owner'])
            self.lab.dispatch(s,'import',{'text':' → '.join(n for n,_ in GUIDE),'share':'','images':[]})
            self.assertEqual(s['mine_status'],'review')
            self.assertEqual([s['nodes'][x['node_id']]['kind'] for x in s['original']],[kind for _,kind in GUIDE])
            self.assertTrue(next(iter(s['proposals'].values()))['validation']['passed'])
            self.lab.store.save(s,s['revision'])
            return session,s,None
        body=intent() if mode=='plan_for_me' else intent('places_in_mind',available_minutes=240,interest_tags=[],
            must_go_poi_ids=['p28','p5'],preferred_zone='west_bund')
        result=self.app.request_route(session,'generate',body,expected_trip_id=session.get('trip_id'))
        self.assertIsNotNone(result['trip'],result['entry'])
        trip=result['trip'];s=sync_classic(self.lab,session['owner'],trip)
        self.assertEqual(s['planning_mode'],mode)
        return session,s,trip

    def edit(self,s,action,**data):
        return preview_state_edit(self.lab,s['id'],s['revision'],action,data)

    def confirm(self,session,s,pid):
        if s.get('classic_trip_id'):
            return confirm_classic(self.lab,SimpleNamespace(app=self.app),session,s,s['revision'],pid)
        self.lab.dispatch(s,'confirm',{'proposal_id':pid});self.lab.store.save(s,s['revision']);return s

    def adjust(self,s,text):
        origin=s['nodes'][planning_stops(s)[0]['node_id']]['spatial']['entry']
        search=self.lab.maps.search
        def local_search(name):
            rows=search(name)
            if name=='测试新增起点':
                for row in rows:row['location']=row['entry']={**origin,'lng':origin['lng']-.0008}
            return rows
        with patch.object(self.lab.maps,'search',side_effect=local_search):
            self.lab.dispatch(s,'preview_adjust',{'text':text,'language':'zh'})
        self.lab.store.save(s,s['revision']);return s

    def test_three_modes_preview_adjust_confirm_start_and_discovery(self):
        for mode in ('plan_for_me','places_in_mind','make_it_mine'):
            with self.subTest(mode=mode):
                session,s,trip=self.prepare(mode)
                before=planning_stops(s);original=deepcopy(s['original']);initial_versions=deepcopy(s['versions'])
                if mode=='plan_for_me':
                    self.assertEqual(s['preferences']['include'],interests(trip['current_intent']['interest_tags']))
                    self.assertIn('architecture',s['preferences']['include'])
                # Real tool-calling path: a new, verified starting point replaces
                # only the first stop. The original route is untouched until confirmation.
                s=self.adjust(s,'把起点换成测试新增起点')
                self.assertIsNotNone(s.get('assistant_proposal'),s['trace'][-5:])
                p=s['proposals'][s['assistant_proposal']]
                self.assertEqual([x['node_id'] for x in p['stops'][1:]],[x['node_id'] for x in before[1:]])
                self.assertEqual(s['nodes'][p['stops'][0]['node_id']]['name'],'测试新增起点')
                self.assertEqual(s['versions'],initial_versions)
                self.assertEqual(s['original'],original)
                self.assertIn('propose_route',self.model.tools[-1]);self.assertIn('find_nearby',self.model.tools[-1])
                self.assertNotIn('preview_branch',self.model.tools[-1]);self.assertIsNone(s['position'])
                if trip:self.assertEqual(self.app.current_trip(session)['state_revision'],trip['state_revision'])
                # Checkbox changes do not re-route, invalidate proposals, or call a provider.
                maps_before=self.lab.maps.calls;proposal=deepcopy(p);calls_before=len(self.model.tools)
                s=self.edit(s,'preferences',text='',include=['bookshop'],exclude=[],adjacent=False,willing_detour=False,enabled=True)
                self.assertEqual(self.lab.maps.calls,maps_before);self.assertEqual(len(self.model.tools),calls_before)
                self.assertEqual(s['proposals'][p['id']],proposal)
                self.assertEqual(s['versions'],initial_versions)
                with self.assertRaisesRegex(ValueError,'route_not_ready'):self.edit(s,'prepare_walk')
                s=self.confirm(session,s,p['id'])
                self.assertEqual(s['mine_status'],'ready');self.assertEqual(s['original'],original)
                self.assertEqual(active_stops(s),p['stops'])
                s=self.edit(s,'prepare_walk')
                self.assertEqual(s['preview_confirmed_version'],s['active_version'])
                self.assertEqual(s['preferences']['include'],['bookshop'])
                if trip:
                    updated=self.app.current_trip(session)
                    self.assertEqual(updated['status'],'PLANNED')
                    self.assertEqual(updated['current_intent']['interest_tags'],trip['current_intent']['interest_tags'])
                    self.assertEqual(updated['original_route'],trip['original_route'])
                    self.assertEqual(updated['active_route']['ordered_pois'][0]['name_zh'],'测试新增起点')
                    self.assertEqual(updated['current_intent']['start_poi_id'],updated['active_route']['ordered_pois'][0]['poi_id'])
                    started=self.app.request_route(session,'action',{'action':'start','revision':updated['state_revision']},expected_trip_id=updated['trip_id'])['trip']
                    s=sync_classic(self.lab,session['owner'],started)
                else:
                    first=s['nodes'][active_stops(s)[0]['node_id']]['spatial']['entry']
                    self.lab.dispatch(s,'position',{'location':first,'accuracy':5,'mode':'gps','elapsed':0})
                    self.lab.dispatch(s,'start',{})
                    self.lab.store.save(s,s['revision'])
                self.assertEqual(s['mine_status'],'walking')
                self.assertEqual(self.lab.store.get(s['id'])['preferences']['include'],['bookshop'])
                # The actual rolling search planner gets the selection, not just the UI.
                sim=self.lab.fork_simulation(s,session['owner'])
                first=sim['nodes'][active_stops(sim)[0]['node_id']]['spatial']['entry']
                self.lab.dispatch(sim,'position',{'location':first,'accuracy':5,'mode':'simulation','elapsed':30})
                prefs=self.lab.discovery.preferences(sim)
                self.assertEqual(self.lab.discovery.categories(prefs),['bookshop'])
                plan=self.lab.discovery.plan_search(sim,prefs)
                self.assertIsNotNone(plan)
                self.assertTrue(all(q['categories']==['bookshop'] for q in plan['queries']))
                self.assertEqual(effective_relevance('cafe',prefs),0.)

    def test_required_stop_and_endpoint_constraints_are_explicit(self):
        session,s,_=self.prepare('places_in_mind');before=active_stops(s);first,last=[x['node_id'] for x in (before[0],before[-1])]
        s['nodes'][last]['must_go']=True
        result=run_tool(self.lab,s,'propose_route',RouteEdit.model_validate({'operations':[{'action':'remove','node_id':last}]}),'让路线更好')
        self.assertEqual(result['status'],'cannot_preview')
        self.assertEqual(active_stops(s),before)
        s['proposals']={};s['preferences']['destination_id']=last
        result=run_tool(self.lab,s,'propose_route',RouteEdit.model_validate({'operations':[{'action':'remove','node_id':last}]}),'删掉最后一站')
        self.assertEqual(result['status'],'needs_confirmation')
        self.assertNotIn(last,s['proposals'][s['assistant_proposal']]['constraints']['required'])
        self.assertIsNone(s['proposals'][s['assistant_proposal']]['constraints']['destination_id'])
        self.assertEqual(active_stops(s),before)

    def test_universal_search_can_add_and_reorder_unconfirmed_guide_without_gps(self):
        from tests.test_lab_pipeline import row
        from research.assistant_places import Search
        from research.mine_assistant import tool_guard
        session,s,_=self.prepare('make_it_mine');before=planning_stops(s);first=before[0]['node_id'];last=before[-1]['node_id']
        # "Near the start" is a route-node anchor, not a live-GPS query or
        # a request to search the entire city.
        query='在起点附近找一家书店并加入路线'
        self.assertEqual(tool_guard(s,'find_nearby',Search(keywords='书店',anchor='along_route'),query,[],planning=True)['status'],'anchor_mismatch')
        origin=s['nodes'][first]['spatial']['entry'];location={**origin,'lng':origin['lng']+.0005}
        book={**row('bookshop'),'poi_id':'preview-bookshop','name':'测试独立书店','typecode':'061205','location':location,'entry':location}
        class Client:
            def complete(_,messages,tools):
                if messages[-1]['role']=='user':return reply('find_nearby',{'category':'bookshop','keywords':'书店','anchor':'route_stop','anchor_node_id':first})
                result=json.loads(messages[-1]['content'])
                if result.get('items'):return reply('add_to_route',{'node_id':result['items'][0]['node_id'],'position':'after_stop','anchor_node_id':first})
                return {'role':'assistant','content':'已生成待确认的书店停靠方案。'},{}
        self.lab.ai.client=Client()
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[book]) as search:
            self.lab.dispatch(s,'preview_adjust',{'text':query,'language':'zh'})
        self.assertTrue(search.called)
        proposal=s['proposals'][s['assistant_proposal']];added=proposal['stops'][1]['node_id']
        self.assertEqual(s['nodes'][added]['provider_id'],'preview-bookshop')
        self.assertEqual([x['node_id'] for x in proposal['stops'] if x['node_id']!=added],[x['node_id'] for x in before])
        self.assertIsNone(s['active_version']);self.lab.store.save(s,s['revision']);s=self.confirm(session,s,proposal['id'])
        # Explicit movement to a new end retains all other stops, including
        # the imported streets and area nodes and their verified geometry.
        self.assertEqual(active_stops(s)[-1]['node_id'],last)
        area=next(x['node_id'] for x in active_stops(s) if s['nodes'][x['node_id']]['kind']=='area')
        class EndClient:
            def complete(_,messages,tools):
                if messages[-1]['role']=='user':return reply('propose_route',{'operations':[{'action':'move','node_id':area,'index':len(active_stops(s))-1}]})
                return {'role':'assistant','content':'已预览新的终点顺序。'},{}
        self.lab.ai.client=EndClient();self.lab.dispatch(s,'preview_adjust',{'text':'将测试园区设为终点','language':'zh'})
        proposal=s['proposals'][s['assistant_proposal']];self.assertEqual(proposal['stops'][-1]['node_id'],area)
        self.assertEqual(proposal['constraints']['destination_id'],area)
        self.assertEqual(active_stops(s)[-1]['node_id'],last)
        self.lab.store.save(s,s['revision']);s=self.confirm(session,s,proposal['id'])
        self.assertEqual(s['preferences']['destination_id'],area)
        self.assertEqual(active_stops(s)[-1]['node_id'],area)

    def test_empty_interests_remain_open_and_disabled_discovery_does_not_block_search(self):
        s,maps,d,_=rolling_fixture();s['preferences']['include']=[];s['preferences']['exclude']=[]
        plan=d.plan_search(s)
        self.assertGreater(len(plan['categories']),5)
        result=d.prefetch(s)
        self.assertTrue(result['all_scores'])
        self.assertGreaterEqual(len({x['category'] for x in result['all_scores']}),2)
        self.assertTrue({'rating_below_minimum','mass_chain_without_exception_evidence'}<={x['reason'] for x in result['rejections']})
        session,s,trip=self.prepare('plan_for_me')
        s=self.edit(s,'preferences',text='',include=[],exclude=[],adjacent=True,willing_detour=False,enabled=False)
        s=self.edit(s,'prepare_walk')
        started=self.app.request_route(session,'action',{'action':'start','revision':trip['state_revision']},expected_trip_id=trip['trip_id'])['trip']
        s=sync_classic(self.lab,session['owner'],started)
        self.assertFalse(s['active_discovery']);self.assertEqual(s['preferences']['include'],[])
        from research.assistant_places import Search
        with patch.object(self.lab.maps,'search_around',create=True,return_value=[] ) as query:
            answer=run_tool(self.lab,s,'find_nearby',Search(keywords='药店',anchor='next_stop'),'下一站附近找药店')
        self.assertTrue(query.called);self.assertNotEqual(answer['status'],'disabled')

    def test_smart_start_direction_keeps_confirmed_preview(self):
        for mode in ('plan_for_me','places_in_mind'):
            with self.subTest(mode=mode):
                session,s,trip=self.prepare(mode)
                self.assertIsNone(trip['direction_lock'])
                s=self.edit(s,'preferences',text='',include=['bookshop'],exclude=[],adjacent=True,willing_detour=False,enabled=False)
                s=self.edit(s,'prepare_walk')
                before=deepcopy(s)
                for direction in ('reverse','original'):
                    trip=self.app.request_route(session,'guidance_direction',
                        {'direction':direction,'revision':trip['state_revision']},expected_trip_id=trip['trip_id'])['trip']
                    # The GPS command can still own the mirrored task when
                    # the canonical direction request has already completed.
                    self.lab.busy.add(s['id'])
                    try:self.assertEqual(sync_classic(self.lab,session['owner'],trip)['active_version'],s['active_version'])
                    finally:self.lab.busy.discard(s['id'])
                    s=sync_classic(self.lab,session['owner'],trip)
                    self.assertEqual(s['preview_confirmed_version'],s['active_version'])
                    self.assertEqual(s['id'],before['id'])
                    self.assertEqual(s['mine_status'],'ready')
                    self.assertEqual(s['preferences']['include'],['bookshop'])
                    self.assertFalse(s['active_discovery'])
                    self.assertEqual([s['nodes'][x['node_id']]['classic_id'] for x in active_stops(s)],
                                     [row['poi_id'] for row in trip['active_route']['ordered_pois']])
                    self.assertEqual(self.lab.store.get(s['id'])['preview_confirmed_version'],s['active_version'])
                    # Re-reading a mirrored task must be idempotent.
                    self.assertEqual(sync_classic(self.lab,session['owner'],trip)['revision'],s['revision'])
                first=s['nodes'][active_stops(s)[0]['node_id']]['spatial']['entry']
                self.lab.dispatch(s,'position',{'location':first,'accuracy':5,'mode':'gps','elapsed':0})
                self.lab.store.save(s,s['revision'])
                started=self.app.request_route(session,'action',{'action':'start','revision':trip['state_revision']},
                                               expected_trip_id=trip['trip_id'])['trip']
                self.assertEqual(sync_classic(self.lab,session['owner'],started)['mine_status'],'walking')

    def test_only_confirmed_smart_start_lineage_can_inherit_preview(self):
        session,s,trip=self.prepare('plan_for_me')
        original_trip=deepcopy(trip)
        # An unconfirmed route is still unconfirmed after a direction change.
        trip=self.app.request_route(session,'guidance_direction',{'direction':'reverse','revision':trip['state_revision']},
                                    expected_trip_id=trip['trip_id'])['trip']
        s=sync_classic(self.lab,session['owner'],trip)
        self.assertIsNone(s.get('preview_confirmed_version'))
        s=self.edit(s,'prepare_walk');confirmed=s['active_version']
        trip=self.app.request_route(session,'guidance_direction',{'direction':'original','revision':trip['state_revision']},
                                    expected_trip_id=trip['trip_id'])['trip']
        s=sync_classic(self.lab,session['owner'],trip)
        # Repair an existing stored task left with the old confirmation by the regression.
        s['preview_confirmed_version']=confirmed;self.lab.store.save(s,s['revision'])
        repaired=sync_classic(self.lab,session['owner'],trip)
        self.assertEqual(repaired['preview_confirmed_version'],repaired['active_version'])
        # A delayed bridge request must not roll the persisted task backwards.
        self.assertEqual(sync_classic(self.lab,session['owner'],original_trip),repaired)
        # A real Agent edit still requires the final explicit confirmation.
        adjusted=self.adjust(repaired,'把起点换成测试新增起点')
        self.assertTrue(adjusted['assistant_proposal'])
        changed=self.confirm(session,adjusted,adjusted['assistant_proposal'])
        changed=sync_classic(self.lab,session['owner'],self.app.current_trip(session))
        self.assertNotEqual(changed['preview_confirmed_version'],changed['active_version'])

    def test_pending_ai_preview_does_not_inherit_confirmation_after_direction_change(self):
        session,s,trip=self.prepare('plan_for_me')
        s=self.edit(s,'prepare_walk')
        s=self.adjust(s,'把起点换成测试新增起点')
        self.assertTrue(s['assistant_proposal'])
        trip=self.app.request_route(session,'guidance_direction',{'direction':'reverse','revision':trip['state_revision']},
                                    expected_trip_id=trip['trip_id'])['trip']
        s=sync_classic(self.lab,session['owner'],trip)
        self.assertIsNone(s['preview_confirmed_version'])
        self.assertIsNone(s.get('assistant_proposal'))
        self.assertIsNone(sync_classic(self.lab,session['owner'],trip)['preview_confirmed_version'])
        s=self.edit(s,'prepare_walk')
        self.assertEqual(s['active_version'],s['preview_confirmed_version'])

    def test_stale_edits_and_discard_preserve_original(self):
        session,s,_=self.prepare('make_it_mine');before=deepcopy(s['proposals']);revision=s['revision']
        s=self.adjust(s,'把起点换成测试新增起点')
        with self.assertRaisesRegex(ValueError,'stale_task_revision'):
            preview_state_edit(self.lab,s['id'],revision,'prepare_walk',{})
        s=self.edit(s,'discard_preview')
        self.assertEqual(s['proposals'],before)
        self.assertIsNone(s['active_version'])
        s=self.confirm(session,s,next(iter(before)))
        self.assertEqual([s['nodes'][x['node_id']]['name'] for x in active_stops(s)],[n for n,_ in GUIDE])
