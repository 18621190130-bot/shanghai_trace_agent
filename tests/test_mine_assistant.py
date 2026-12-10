"""Regression coverage for shared chat, protected routes, and actual node progress."""
import json
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from research.lab_domain import active_stops, add_mention, evidence
from research.mine_assistant import RouteEdit, converse, run_tool
from research.lab_maps import verify_segment
from research.mine_verification import grounded_point
from src.fastapi_app import create_app
from src.web_app import WebApplication
from tests.test_lab_pipeline import row
from tests import test_mine_walk as fixtures


def reply(name, args):
    return {'role':'assistant','tool_calls':[{'id':name,'type':'function',
            'function':{'name':name,'arguments':json.dumps(args)}}]}, {}


class WalkAssistantTests(TestCase):
    setUp=fixtures.WalkTests.setUp
    tearDown=fixtures.WalkTests.tearDown

    def test_confirmation_persists_classic_route_without_making_it_a_separate_trip(self):
        business=WebApplication(db_path=':memory:')
        self.addCleanup(business.database.conn.close)
        token,session=business.session()
        result=business.request_route(session,'generate',{'curated_walk_id':'city-keeps-stories'})
        trip=result['trip']
        app=create_app(business)
        app.state.mine=self.lab
        with TestClient(app,base_url='http://localhost:8765') as client:
            client.cookies.set('tm_session',token)
            task=client.post('/api/mine/classic',json={'trip_id':trip['trip_id']}).json()
            self.assertEqual(task['classic_trip_id'],trip['trip_id'])
            tid=task['id'];path='/api/mine/tasks/'+tid
            stored=self.lab.store.get(tid)
            target=row()
            target.update(name='常熟路地铁站1号口',poi_id='verified-exit')
            ref=evidence(stored,target['name'],'amap','objective')
            node=add_mention(stored,target['name'],'point',ref,target['name'])
            grounded_point(stored,node,target,'provider_metro_exit')
            stops=active_stops(stored)
            stops.append({'node_id':node['node_id'],'extra_stay_minutes':0})
            proposal=self.lab.validator.propose(stored,stops)
            self.assertTrue(proposal['validation']['passed'])
            self.lab.store.save(stored,stored['revision'])
            boot=client.get('/api/bootstrap').json()
            self.assertEqual(boot['trip']['state_revision'],trip['state_revision'])
            self.assertIsNone(boot['mine_task'])
            accepted=client.post(path+'/confirm',json={'revision':stored['revision'],'proposal_id':proposal['id']})
            self.assertEqual(accepted.status_code,200,accepted.text)
            current=client.get('/api/bootstrap').json()
            self.assertEqual(current['trip']['trip_id'],trip['trip_id'])
            self.assertEqual(current['trip']['active_route']['ordered_pois'][-1]['poi_id'],'amap:verified-exit')
            self.assertEqual(current['trip']['original_route'],trip['original_route'])
            simulated=client.post(path+'/simulation',json={'revision':accepted.json()['revision'],'operation':'fork'})
            self.assertEqual(simulated.status_code,200,simulated.text)
            self.assertEqual(simulated.json()['simulation_of'],tid)
            self.assertEqual(client.get('/api/bootstrap').json()['trip'],current['trip'])

    def test_station_selects_best_walkable_exit_then_honors_a_specific_exit_without_gps(self):
        s=self.s
        first,last=[x['node_id'] for x in active_stops(s)]
        station={**row(),'name':'常熟路(地铁站)','typecode':'150500','poi_id':'station'}
        one={**row(),'name':'常熟路地铁站1号口','typecode':'150501','poi_id':'one','location':{**row()['location'],'lng':121.404}}
        two={**row(),'name':'常熟路地铁站2号口','typecode':'150501','poi_id':'two','location':{**row()['location'],'lng':121.408}}
        actual_walk=self.lab.maps.walk
        def walk(a,b):
            return {**actual_walk(a,b),'minutes':2 if b==two['location'] else 6}
        with patch.object(self.lab.maps,'search',return_value=[station,one,two]),patch.object(self.lab.maps,'walk',side_effect=walk):
            class Client:
                def complete(_,messages,tools):
                    if messages[-1]['role']=='user':
                        query='常熟路地铁站' if '终点' in messages[-1]['content'] else '1号口'
                        return reply('search_place',{'name':query})
                    out=json.loads(messages[-1]['content'])
                    if out['status']=='found':
                        return reply('propose_route',{'operations':[{'action':'replace','node_id':last,
                                                                    'target_id':out['place']['node_id']}]})
                    return {'role':'assistant','content':'已在地图上画好到入口的路线，确认后生效。'},{}
            self.lab.ai.client=Client()
            converse(self.lab,s,'把终点改成常熟路地铁站')
            self.assertEqual(s['assistant_choices'],[])
            preview=s['proposals'][s['assistant_proposal']]
            self.assertEqual(s['nodes'][preview['stops'][-1]['node_id']]['provider_id'],'two')
            self.assertEqual(active_stops(s)[-1]['node_id'],last)
            converse(self.lab,s,'1号口吧')
        self.assertIsNone(s['position'])
        self.assertEqual(active_stops(s)[-1]['node_id'],last)
        proposal=s['proposals'][s['assistant_proposal']]
        node=s['nodes'][proposal['stops'][-1]['node_id']]
        self.assertEqual(node['provider_id'],'one')
        self.assertEqual(node['spatial']['entry_basis'],'provider_metro_exit')
        self.lab.validator.confirm(s,proposal['id'])
        self.assertEqual([x['node_id'] for x in active_stops(s)],[first,node['node_id']])

    def test_model_can_keep_talking_and_recover_after_a_tool_fails(self):
        s=self.s
        s['position']={'location':row()['location'],'accuracy':8}
        cafe=row()
        class Client:
            def complete(_,messages,tools):
                if messages[-1]['role']=='user':return reply('find_nearby',{'category':'toilet'})
                value=json.loads(messages[-1]['content'])
                if value['status']=='service_unavailable':return reply('find_nearby',{'category':'cafe'})
                return {'role':'assistant','content':'厕所暂时查不到。可以先看看附近这家咖啡馆。'},{}
            def stream_reply(_,messages,emit):
                emit('厕所暂时查不到。');emit('附近有家咖啡馆。')
                return '厕所暂时查不到。附近有家咖啡馆。',{}
        self.lab.ai.client=Client()
        with patch.object(self.lab.maps,'search_around',create=True,side_effect=TimeoutError), patch.object(self.lab.maps,'nearby',return_value=[cafe]):
            streamed=[]
            converse(self.lab,s,'厕所查不到的话就帮我找附近咖啡馆',lambda action,data:streamed.append((action,data)))
        self.assertEqual(s['chat'][-1]['text'],'厕所暂时查不到。可以先看看附近这家咖啡馆。')
        self.assertEqual([name for name,_ in streamed],['progress','progress','delta'])
        self.assertEqual(len(s['assistant_places']),1)

    def test_explicit_final_stop_removal_is_atomic_in_both_classic_modes(self):
        requests = [
            {'route_mode':'plan_for_me','available_minutes':180,'interest_tags':['architecture'],
             'preferred_zone':'wukang_fuxing_xujiahui','must_go_poi_ids':['p13']},
            {'route_mode':'places_in_mind','available_minutes':240,'must_go_poi_ids':['p28','p5'],
             'preferred_zone':'west_bund'},
        ]
        for request in requests:
            with self.subTest(mode=request['route_mode']):
                self.check_classic_removal(request)

    def check_classic_removal(self, intent):
        business=WebApplication(db_path=':memory:')
        self.addCleanup(business.database.conn.close)
        token,session=business.session()
        trip=business.request_route(session,'generate',{'intent':intent})['trip']
        self.assertIsNotNone(trip)
        app=create_app(business);app.state.mine=self.lab
        with TestClient(app,base_url='http://localhost:8765') as client:
            client.cookies.set('tm_session',token)
            attached=client.post('/api/mine/classic',json={'trip_id':trip['trip_id']})
            self.assertEqual(attached.status_code,200,attached.text)
            s=self.lab.store.get(attached.json()['id'])
            route=active_stops(s)
            target=next(item for item in reversed(route) if s['nodes'][item['node_id']]['must_go'])
            node=s['nodes'][target['node_id']]
            edits=RouteEdit.model_validate({'operations':[{'action':'remove','node_id':node['node_id']}],
                                          'limits':[{'field':'target_minutes','value':200,'quote':'预算改为200分钟'}]})
            rejected=run_tool(self.lab,s,'propose_route',RouteEdit(operations=edits.operations),'优化路线')
            self.assertEqual(rejected['status'],'cannot_preview')
            accepted=run_tool(self.lab,s,'propose_route',edits,'删掉'+node['name']+'，预算改为200分钟')
            self.assertEqual(accepted['status'],'needs_confirmation',accepted)
            self.assertTrue(node['must_go'])
            self.assertEqual(active_stops(s),route)
            self.lab.store.save(s,s['revision'])
            result=client.post(f"/api/mine/tasks/{s['id']}/confirm",json={'revision':s['revision'],'proposal_id':s['assistant_proposal']})
            self.assertEqual(result.status_code,200,result.text)
            updated=client.get('/api/bootstrap').json()['trip']
            self.assertNotIn(node['classic_id'],updated['remaining_poi_ids'])
            self.assertEqual(updated['current_intent']['must_go_poi_ids'],[x for x in trip['current_intent']['must_go_poi_ids'] if x!=node['classic_id']])
            self.assertEqual(updated['remaining_minutes'],200)
            self.assertEqual(updated['original_route'],trip['original_route'])

    def test_imported_street_skip_preserves_other_stops_and_user_limits(self):
        s=self.s
        first,last=active_stops(s)
        ref=evidence(s,'武康路 核验路口')
        endpoint=add_mention(s,'核验路口','point',ref,'核验路口')
        grounded_point(s,endpoint,{**row(),'poi_id':'junction','location':{**row()['location'],'lat':31.2,'lng':121.403}},'provider_named_street_junction')
        street=add_mention(s,'武康路','segment',ref,'武康路')
        verify_segment(s,street['node_id'],first['node_id'],endpoint['node_id'],[],self.lab.maps)
        stop={'node_id':street['node_id'],'extra_stay_minutes':0}
        initial=self.lab.validator.propose(s,[first,stop,last]);self.lab.validator.confirm(s,initial['id'])
        street['must_go']=True
        s['preferences']['hard_minutes']=160
        original=s['original'][:]
        provider=self.lab.maps.walk
        def routing(a,b):
            path=provider(a,b)
            if a==s['nodes'][first['node_id']]['spatial']['entry'] and b==s['nodes'][last['node_id']]['spatial']['entry']:
                path['roads']=['另一条街道']
                path['polyline']=[[a['lng'],a['lat']],[a['lng'],a['lat']+.001],
                                  [b['lng'],b['lat']+.001],[b['lng'],b['lat']]]
            return path
        s['walking_cache']={}
        edit=RouteEdit.model_validate({'operations':[{'action':'remove','node_id':street['node_id']}],
                                       'limits':[{'field':'target_minutes','value':100,'quote':'只剩100分钟'}]})
        with patch.object(self.lab.maps,'walk',side_effect=routing):
            proposed=run_tool(self.lab,s,'propose_route',edit,'跳过武康路，我只剩100分钟')
            self.assertEqual(proposed['status'],'needs_confirmation',proposed)
            self.assertEqual(s['preferences']['hard_minutes'],160)
            self.assertTrue(street['must_go'])
            self.lab.validator.confirm(s,s['assistant_proposal'])
        self.assertEqual(s['original'],original)
        self.assertEqual(active_stops(s),[first,last])
        self.assertEqual(s['preferences']['hard_minutes'],100)

    def test_gps_progress_is_persisted_to_the_classic_trip(self):
        import time
        business=WebApplication(db_path=':memory:')
        self.addCleanup(business.database.conn.close)
        token,session=business.session()
        trip=business.request_route(session,'generate',{'curated_walk_id':'city-keeps-stories'})['trip']
        business.request_route(session,'action',{'action':'start','revision':trip['state_revision']})
        app=create_app(business);app.state.mine=self.lab
        with TestClient(app,base_url='http://localhost:8765') as client:
            client.cookies.set('tm_session',token)
            s=client.post('/api/mine/classic',json={'trip_id':trip['trip_id']}).json()
            next_node=s['nodes'][s['current_node']]
            base='/api/mine/tasks/'+s['id']
            denied=client.post(base+'/complete_node',json={'revision':s['revision'],'node_id':next_node['node_id']})
            self.assertEqual(denied.status_code,404)
            update=client.post(base+'/position',json={'revision':s['revision'],'location':next_node['spatial']['entry'],'mode':'gps','accuracy':8})
            self.assertEqual(update.status_code,200,update.text)
            for _ in range(50):
                saved=client.get(base).json()
                if saved['job']['status'] not in ('queued','running'):break
                time.sleep(.02)
            self.assertEqual(saved['job']['status'],'done',saved['job'])
            current=client.get('/api/bootstrap').json()['trip']
            self.assertEqual(current['visited_poi_ids'],[next_node['classic_id']])
            self.assertEqual(saved['arrival_records'][0]['source'],'gps')

    def test_a_route_preview_survives_position_changes_but_not_new_progress(self):
        s=self.s
        proposal=self.lab.validator.propose(s,active_stops(s))
        s['position']={'location':row()['location'],'accuracy':10}
        self.lab.validator.confirm(s,proposal['id'])
        proposal=self.lab.validator.propose(s,active_stops(s))
        s['arrived_nodes']=[s['original'][0]['node_id']]
        with self.assertRaisesRegex(ValueError,'stale_proposal'):
            self.lab.validator.confirm(s,proposal['id'])
