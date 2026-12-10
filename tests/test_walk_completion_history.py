"""Arrival, continuation and immutable per-walk discovery history."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from research.lab_domain import active_stops, add_mention, evidence, update_node
from research.mine_assistant import AddStop, preview_branch, run_tool, state, converse
from research.mine_verification import grounded_point
from research.mine_walk import geometry, route_point, update_progress, reconcile_legacy_simulation
from research.discovery_records import history_for_assistant, preserve_records
from research.serendipity import references
from src.web_app import WebApplication
from src.mine_api import confirm_classic
from src.mine_classic import sync_classic
from src.trip_state import TripState
from tests.test_trip_state import load_fixture
from tests import test_mine_walk as fixtures


def point(lng,lat=31.2):
    return {'lng':lng,'lat':lat,'coordinate_system':'GCJ02'}


def add_point(s,name,loc):
    node=add_mention(s,name,'point',evidence(s,name,'synthetic_fixture'),name)
    node['spatial']={'entry':loc,'entry_basis':'synthetic_fixture'}
    update_node(s,node,'verified')
    return node


class WalkCompletionTests(TestCase):
    setUp=fixtures.WalkTests.setUp
    tearDown=fixtures.WalkTests.tearDown

    def route_with_snapped_museum(self):
        s=self.lab.fork_simulation(self.s,'test')
        first,last=active_stops(s)
        street=add_point(s,'武康路历史文化名街',point(121.404))
        museum=add_point(s,'上海工艺美术博物馆',point(121.408,31.2003075))
        def walk(a,b):
            # Real incident: provider endpoint roughly 34 m from the POI.
            origin=point(a['lng']) if a==museum['spatial']['entry'] else a
            end=point(b['lng']) if b==museum['spatial']['entry'] else b
            return {'status':'verified','minutes':5.,'distance_m':300.,
                    'polyline':[[origin['lng'],origin['lat']],[end['lng'],end['lat']]]}
        with patch.object(self.lab.maps,'walk',side_effect=walk):
            stops=[first,{'node_id':street['node_id'],'extra_stay_minutes':0},
                   {'node_id':museum['node_id'],'extra_stay_minutes':0},last]
            proposal=self.lab.validator.propose(s,stops)
            self.lab.validator.confirm(s,proposal['id'])
        s['active_discovery']=False
        return s

    def test_continuous_simulation_counts_snapped_and_crossed_stops_and_can_continue(self):
        s=self.route_with_snapped_museum()
        line,ends=geometry(s);total=ends[-1][1];start=0.
        while start<total:
            end=min(total,start+22.0)
            self.lab.dispatch(s,'position',{'location':route_point(line,end),'mode':'simulation','accuracy':8,'elapsed':10.,
                'simulation_step':{'route_version':s['active_version'],'from_m':start,'to_m':end}})
            if end<total-1:self.assertFalse(s.get('route_completion'))
            start=end
        stops=active_stops(s)
        self.assertEqual(s['progress'],[x['node_id'] for x in stops])
        self.assertEqual(len(s['arrival_records']),4)
        self.assertFalse(s.get('passed_unvisited'))
        self.assertEqual(s['mine_status'],'walking')
        self.assertIsNone(s['current_node'])
        self.assertIsNone(state(s)['next_stop'])
        self.assertTrue(state(s)['route_finished'])
        token=s['route_completion']['id']
        self.lab.dispatch(s,'position',{'location':route_point(line,total),'accuracy':8,'mode':'simulation','elapsed':1.})
        self.assertEqual(s['route_completion']['id'],token)
        new=add_point(s,'新增地点',point(121.411))
        s['preferences']['destination_id']=stops[-1]['node_id']
        preview=run_tool(self.lab,s,'add_to_route',AddStop(node_id=new['node_id']),'把新增地点加入路线')
        self.assertEqual(preview['status'],'needs_confirmation',preview)
        self.lab.dispatch(s,'confirm',{'proposal_id':s['assistant_proposal']})
        self.assertEqual(s['current_node'],new['node_id'])
        self.assertFalse(s.get('route_completion'))
        self.assertEqual(s['mine_status'],'walking')
        self.lab.dispatch(s,'end',{})
        self.assertEqual(s['mine_status'],'ended')
        self.assertEqual(len(s['summary']['visited_stops']),4)

    def test_jump_to_end_keeps_skipped_stops_unvisited(self):
        s=self.route_with_snapped_museum();stops=active_stops(s)
        final=stops[-1]['node_id']
        self.lab.dispatch(s,'position',{'location':s['nodes'][final]['spatial']['entry'],'accuracy':8,'mode':'simulation','elapsed':0.})
        self.assertEqual([entry['node_id'] for entry in s['arrival_records']],[final])
        self.assertEqual(s['passed_unvisited'],[x['node_id'] for x in stops[:-1]])
        self.assertIsNone(s['current_node'])
        self.assertTrue(s['route_completion'])

    def test_old_simulation_recovery_does_not_invent_the_missing_museum_visit(self):
        s=self.route_with_snapped_museum();ids=[x['node_id'] for x in active_stops(s)]
        _,ends=geometry(s);total=ends[-1][1]
        s.pop('progress_schema',None)
        s.update(progress=ids[:2],spine_progress_m=total,current_node=ids[2],
                 position={'location':point(121.407,31.207),'accuracy':8},
                 route_fix={'along':total,'at':s['clock']['now']})
        s['arrival_records']=[{'node_id':nid,'at':s['clock']['now'],'source':'simulation'} for nid in ids[:2]]
        self.assertTrue(reconcile_legacy_simulation(s))
        self.assertEqual(s['passed_unvisited'],[ids[2]])
        self.assertEqual([x['node_id'] for x in s['arrival_records']],ids[:2]+ids[-1:])
        self.assertIsNone(s['current_node'])
        self.assertFalse(reconcile_legacy_simulation(s))

    def test_real_gps_jump_needs_confirmation(self):
        s=self.s;s['mine_status']='walking';first,last=active_stops(s)
        with patch('research.mine_walk.business_time',side_effect=[100.,102.,106.]):
            s['position']={'location':s['nodes'][first['node_id']]['spatial']['entry'],'accuracy':8}
            update_progress(s)
            s['position']={'location':s['nodes'][last['node_id']]['spatial']['entry'],'accuracy':8}
            update_progress(s)
            self.assertFalse(s.get('route_completion'))
            update_progress(s)
        self.assertTrue(s['route_completion'])

    def test_classic_deferred_completion_replays_and_explicitly_finishes(self):
        trip=TripState.create(*load_fixture())
        trip.start_trip()
        for pid in list(trip.remaining_poi_ids):trip.complete_stop(pid,defer_completion=True)
        self.assertEqual(trip.status,'ACTIVE')
        self.assertIsNone(trip.current_poi_id)
        restored=TripState.from_dict(trip.to_dict())
        self.assertEqual(restored.to_dict(),trip.to_dict())
        restored.finish_trip()
        self.assertEqual(TripState.from_dict(restored.to_dict()).status,'COMPLETED')

    def test_real_classic_arrival_batch_then_append_and_explicit_end(self):
        # Exercise the canonical persisted trip and the shared walk service
        # together, without depending on a listening HTTP server.
        business=WebApplication(db_path=':memory:')
        self.addCleanup(business.database.conn.close)
        _,session=business.session()
        original=business.request_route(session,'generate',{'curated_walk_id':'city-keeps-stories'})['trip']
        trip=business.request_route(session,'action',{'action':'start','revision':original['state_revision']})['trip']
        s=sync_classic(self.lab,session['owner'],trip);s['active_discovery']=False
        nodes=[s['nodes'][x['node_id']] for x in active_stops(s)]
        def commit(dispositions):
            return business.request_route(session,'commit_mine_gps',{'revision':s['classic_revision'],
                'dispositions':dispositions},expected_trip_id=trip['trip_id'])
        def fix(node,clock):
            with patch('research.mine_walk.business_time',return_value=clock):
                self.lab.dispatch(s,'position',{'location':node['spatial']['entry'],'accuracy':8,
                    'mode':'gps','_commit_gps':commit})
        fix(nodes[0],100.)
        fix(nodes[-1],102.)
        self.assertFalse(s.get('route_completion'))
        fix(nodes[-1],106.)
        saved=business.current_trip(session)
        self.assertEqual(saved['status'],'ACTIVE')
        self.assertEqual(saved['visited_poi_ids'],[nodes[0]['classic_id'],nodes[-1]['classic_id']])
        self.assertEqual(saved['skipped_poi_ids'],[n['classic_id'] for n in nodes[1:-1]])
        self.assertEqual(saved['remaining_poi_ids'],[])
        self.assertIsNone(s['current_node'])
        self.assertTrue(s['route_completion'])
        loc={**nodes[-1]['spatial']['entry'],'lng':nodes[-1]['spatial']['entry']['lng']+.0006}
        row={'poi_id':'new-walk-stop','name':'测试新地点','location':loc,'entry':loc,'category':'bookshop'}
        node=add_point(s,row['name'],loc);grounded_point(s,node,row,'provider_entrance')
        result=run_tool(self.lab,s,'add_to_route',AddStop(node_id=node['node_id']),'帮我把新地点加入路线')
        self.assertEqual(result['status'],'needs_confirmation',result)
        self.lab.store.save(s,s['revision'])
        s=confirm_classic(self.lab,SimpleNamespace(app=business),session,s,s['revision'],s['assistant_proposal'])
        current=business.current_trip(session)
        self.assertEqual(current['remaining_poi_ids'],['amap:new-walk-stop'])
        self.assertEqual(current['original_route'],original['original_route'])
        self.assertEqual(s['current_node'],node['node_id'])
        self.assertFalse(s.get('route_completion'))
        self.assertEqual(s['mine_status'],'walking')
        fix(node,166.)
        self.assertTrue(s['route_completion'])
        self.assertEqual(business.current_trip(session)['status'],'ACTIVE')
        from src.mine_settlement import finish_walk
        self.lab.store.save(s,s['revision'])
        s=finish_walk(self.lab,business,session,session['owner'],s['id'],s['revision'])
        self.assertEqual(s['mine_status'],'ended')
        self.assertIsNone(business.current_trip(session))
        self.assertEqual(business.store.get(trip['trip_id']).status,'COMPLETED')
        self.assertEqual(business.bootstrap(session)['settlement']['route_snapshot']['stops'][-1]['classic_id'],'amap:new-walk-stop')

    def test_history_snapshot_survives_group_collapse_feedback_and_recheck(self):
        s=self.lab.fork_simulation(self.s,'test');s['position']={'location':point(121.402),'accuracy':8}
        s['preferences']['include']=['cafe','bookshop']
        items=[]
        for index,category in enumerate(('cafe','bookshop')):
            name='测试咖啡' if category=='cafe' else '测试书店'
            row={'poi_id':'place'+str(index),'name':name,'category':category,
                 'typecode':'050500' if category=='cafe' else '061205',
                 'location':point(121.405+index*.001),'rating':4.8,'cost':35,
                 'photo':'https://store.amap.com/test.jpg','opening_hours':'全天营业','open_status':'unknown',
                 'tags':'自家烘焙' if category=='cafe' else '旧书收藏'}
            node=add_point(s,name,row['location']);grounded_point(s,node,row,'amap_walking_endpoint')
            items.append({'node_id':node['node_id'],'poi_id':row['poi_id'],'row':row,'category':category,
                'score':.8,'metrics':{'relevance':.9},'detour':{'extra_minutes':6,'legs':[{'minutes':4}]},
                'feature_evidence':[{'quote':row['tags'],'strength':'strong'}],
                'time_context':{'open_at_arrival':'open'}})
        self.lab.discovery.record_event(s,items,20.)
        first,second=items;record=s['discovery_log'][second['node_id']]
        snapshot=deepcopy(record['snapshot']);bundle_id=record['bundle_id']
        self.assertEqual(s['discovery_log'][first['node_id']]['bundle_id'],bundle_id)
        self.lab.discovery.move_to_hints(s)
        self.lab.dispatch(s,'feedback',{'node_id':first['node_id'],'feedback':'later'})
        self.assertFalse(any(x.get('action')=='later' for x in references(s)))
        s['discovery_hints']=[];s['position']={'location':point(121.408),'accuracy':8}
        node=s['nodes'][second['node_id']]
        node['valid_until']=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
        fresh={**second['row'],'rating':4.3,'retrieved_at':datetime.now(timezone.utc).isoformat()}
        with patch.object(self.lab.maps,'detail',create=True,return_value=fresh):
            result=preview_branch(self.lab,s,second['node_id'])
        self.assertEqual(result['status'],'needs_confirmation',result)
        self.assertEqual(s['branch_preview']['origin'],s['position']['location'])
        self.assertEqual(record['snapshot'],snapshot)
        self.assertEqual(record['latest_check']['place']['rating'],4.3)
        history=history_for_assistant(s,'书店')
        self.assertEqual(history['items'][0]['node_id'],second['node_id'])
        self.assertEqual(history['items'][0]['rating'],4.8)
        self.assertIn('旧书收藏',history['items'][0]['reason']['zh'])

    def test_legacy_unrecoverable_reason_remains_unknown(self):
        s=self.s;node=add_point(s,'旧地点',point(121.405))
        s['discovery_log']={node['node_id']:{'node_id':node['node_id'],'status':'passed','extra_minutes':5}}
        preserve_records(s)
        self.assertIsNone(s['discovery_log'][node['node_id']]['snapshot']['reason'])
        # Current interest edits cannot be used as the historical reason.
        s['discovery_log'][node['node_id']].pop('snapshot')
        s['preferences']['include']=['cafe']
        s['discovery_hints']=[{'node_id':node['node_id'],'category':'cafe',
            'row':{'name':'旧地点','category':'cafe','rating':4.1},'metrics':{'relevance':.7},
            'detour':{'extra_minutes':5}}]
        preserve_records(s)
        self.assertIsNone(s['discovery_log'][node['node_id']]['snapshot']['reason'])

    def test_assistant_can_reselect_a_historical_discovery_by_natural_language(self):
        from tests.test_mine_assistant import reply
        import json
        s=self.lab.fork_simulation(self.s,'test')
        s['position']={'location':point(121.402),'accuracy':8}
        row={'poi_id':'old-bookshop','name':'测试旧书店','category':'bookshop','location':point(121.405),
             'rating':4.6,'tags':'旧书收藏','open_status':'unknown'}
        node=add_point(s,row['name'],row['location']);grounded_point(s,node,row,'amap_walking_endpoint')
        item={'node_id':node['node_id'],'poi_id':row['poi_id'],'row':row,'category':'bookshop','score':.8,
              'metrics':{'relevance':.9},'detour':{'extra_minutes':6,'legs':[{'minutes':4}]},
              'feature_evidence':[{'quote':'旧书收藏','strength':'strong'}]}
        self.lab.discovery.record_event(s,[item],20.)
        self.lab.discovery.move_to_hints(s);s['discovery_hints']=[]
        snapshot=deepcopy(s['discovery_log'][node['node_id']]['snapshot'])
        class Client:
            turns=0
            def complete(self,messages,tools):
                self.turns+=1
                if self.turns==1:return reply('discovery_history',{'query':'书店'})
                result=json.loads(messages[-1]['content'])
                if self.turns==2:
                    assert result['items'][0]['node_id']==node['node_id']
                    return reply('calculate_route',{'node_id':node['node_id']})
                if self.turns==3:
                    assert result['status']=='ok'
                    return reply('preview_branch',{'node_id':node['node_id']})
                assert result['status']=='needs_confirmation'
                return {'role':'assistant','content':'测试旧书店的探索路线已预览。确认后可以前往。'},{}
        self.lab.ai.client=Client()
        with patch.object(self.lab.maps,'detail',create=True,return_value={**row,'rating':4.7}):
            converse(self.lab,s,'之前推荐的书店还能去吗？我想去看看。')
        record=s['discovery_log'][node['node_id']]
        self.assertEqual(self.lab.ai.client.turns,4)
        self.assertEqual(s['branch_preview']['node_id'],node['node_id'])
        self.assertEqual(record['snapshot'],snapshot)
        self.assertEqual(record['latest_check']['place']['rating'],4.7)
