"""Regression coverage for shared chat, protected routes, and actual node progress."""
import json
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from research.lab_domain import active_stops, add_mention, evidence
from research.mine_assistant import converse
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

    def test_station_choice_and_short_followup_still_work_without_gps(self):
        s=self.s
        first,last=[x['node_id'] for x in active_stops(s)]
        station={**row(),'name':'常熟路(地铁站)','typecode':'150500','poi_id':'station'}
        one={**row(),'name':'常熟路地铁站1号口','typecode':'150501','poi_id':'one'}
        two={**row(),'name':'常熟路地铁站2号口','typecode':'150501','poi_id':'two'}
        with patch.object(self.lab.maps,'search',return_value=[station,one,two]):
            class Client:
                def complete(_,messages,tools):
                    if messages[-1]['role']=='user':
                        query='常熟路地铁站' if '终点' in messages[-1]['content'] else '1号口'
                        return reply('search_place',{'name':query})
                    out=json.loads(messages[-1]['content'])
                    if out['status']=='found':
                        return reply('propose_route',{'operations':[{'action':'replace','node_id':last,
                                                                    'target_id':out['place']['node_id']}]})
                    return {'role':'assistant','content':'想从哪个出口结束？' if out['status']=='choose_entrance'
                            else '我已经画好终点是 1 号口的路线。确认后生效。'},{}
            self.lab.ai.client=Client()
            converse(self.lab,s,'把终点改成常熟路地铁站')
            self.assertEqual(len(s['assistant_choices']),2)
            self.assertIsNone(s['assistant_proposal'])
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
        with patch.object(self.lab.maps,'services',create=True,side_effect=TimeoutError), patch.object(self.lab.maps,'nearby',return_value=[cafe]):
            streamed=[]
            converse(self.lab,s,'厕所查不到的话就帮我找附近咖啡馆',lambda action,data:streamed.append((action,data)))
        self.assertEqual(s['chat'][-1]['text'],'厕所暂时查不到。附近有家咖啡馆。')
        self.assertEqual([name for name,_ in streamed],['progress','progress','delta','delta'])
        self.assertEqual(len(s['assistant_places']),1)

    def test_a_route_preview_survives_position_changes_but_not_new_progress(self):
        s=self.s
        proposal=self.lab.validator.propose(s,active_stops(s))
        s['position']={'location':row()['location'],'accuracy':10}
        self.lab.validator.confirm(s,proposal['id'])
        proposal=self.lab.validator.propose(s,active_stops(s))
        s['arrived_nodes']=[s['original'][0]['node_id']]
        with self.assertRaisesRegex(ValueError,'stale_proposal'):
            self.lab.validator.confirm(s,proposal['id'])
