"""End Walk regression coverage for all three planning modes and simulator isolation."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import os
import tempfile
import time

from research.lab_domain import active_stops, add_mention, evidence
from research.lab_import import Importer
from research.lab_service import Store
from research.mine_assistant import AddStop, run_tool
from research.mine_service import MineLab
from research.mine_verification import grounded_point
from src.mine_api import confirm_classic
from src.mine_classic import sync_classic
from src.mine_settlement import finish_walk, recover_walk_records
from src.poi_repository import POIRepository
from src.route_entry import RouteEntryService
from src.services.walking_route_service import WalkingRouteService
from src.web_app import WebApplication
from tests.test_mine_walk import seed
from tests.test_mine_verification import World
from tests.test_web_frontend_api import intent


class SettlementTests(TestCase):
    def setUp(self):
        env=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='')
        env.start();self.addCleanup(env.stop)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name);self.apps=[]
        self.app=self.new_app()
        self.lab=MineLab(Store(self.path/'lab.sqlite3'),World(),importer=Importer(self.path/'imports'),background_prefetch=False)
        self.addCleanup(self.lab.shutdown)
        self.addCleanup(lambda:[a.database.conn.close() for a in self.apps])

    def new_app(self):
        repo=POIRepository();app=WebApplication(repository=repo,entry=RouteEntryService(repo,walking_service=WalkingRouteService()),
            db_path=self.path/'accounts.sqlite3')
        self.apps.append(app);return app

    def generate(self,session,mode):
        body=intent() if mode=='plan_for_me' else intent('places_in_mind',available_minutes=240,interest_tags=[],
            must_go_poi_ids=['p28','p5'],preferred_zone='west_bund')
        result=self.app.request_route(session,'generate',body,expected_trip_id=session.get('trip_id'))
        self.assertIsNotNone(result['trip'],result['entry'])
        return result['trip']

    def prepare(self,mode,simulated,*,live_base=False):
        token,session=self.app.session();owner=session['owner'];canonical=None
        if mode=='make_it_mine':
            base=seed(self.lab,owner)
            with self.app.database.transaction():
                self.app.database.conn.execute('UPDATE people SET mine_task=? WHERE id=?',(base['id'],owner))
                self.app.accounts.sync(session)
            if not simulated or live_base:
                first=base['nodes'][active_stops(base)[0]['node_id']]['spatial']['entry']
                base['active_discovery']=False
                self.lab.dispatch(base,'position',{'location':first,'mode':'gps','accuracy':8})
                self.lab.dispatch(base,'start',{})
                self.lab.store.save(base,base['revision'])
        else:
            canonical=self.generate(session,mode)
            if not simulated or live_base:
                canonical=self.app.request_route(session,'action',{'action':'start','revision':canonical['state_revision']},
                    expected_trip_id=canonical['trip_id'])['trip']
            base=sync_classic(self.lab,owner,canonical)
        s=self.lab.fork_simulation(base,owner) if simulated else base
        s['active_discovery']=False
        return token,session,s,canonical,base

    def visit(self,s,session,*,all_stops):
        if not all_stops and s.get('arrival_records'):return s
        pending=[x for x in active_stops(s) if x['node_id'] not in s['progress']]
        for i,stop in enumerate(pending if all_stops else pending[:1]):
            location=s['nodes'][stop['node_id']]['spatial']['entry']
            args={'location':location,'accuracy':8,'mode':'simulation' if s.get('simulation_of') else 'gps','elapsed':30}
            if s.get('classic_trip_id') and not s.get('simulation_of'):
                def commit(dispositions):
                    return self.app.request_route(session,'commit_mine_gps',{'revision':s['classic_revision'],
                        'dispositions':dispositions},expected_trip_id=s['classic_trip_id'])
                args['_commit_gps']=commit
            clock=max(time.time(),(s.get('route_fix') or {}).get('at',0))+1500
            if s.get('simulation_of'):self.lab.dispatch(s,'position',args)
            else:
                with patch('research.mine_walk.business_time',return_value=clock):self.lab.dispatch(s,'position',args)
        return s

    def append_stop(self,s,session):
        last=s['nodes'][active_stops(s)[-1]['node_id']]['spatial']['entry']
        loc={**last,'lng':last['lng']+.0008}
        name='测试新增地点';node=add_mention(s,name,'point',evidence(s,name,'amap'),name)
        grounded_point(s,node,{'poi_id':'new-after-end','name':name,'location':loc,'entry':loc,'category':'bookshop'},'provider_entrance')
        proposal=run_tool(self.lab,s,'add_to_route',AddStop(node_id=node['node_id']),'把测试新增地点加入路线')
        self.assertEqual(proposal['status'],'needs_confirmation',proposal)
        if s.get('classic_trip_id') and not s.get('simulation_of'):
            self.lab.store.save(s,s['revision'])
            s=confirm_classic(self.lab,SimpleNamespace(app=self.app),session,s,s['revision'],s['assistant_proposal'])
        else:self.lab.dispatch(s,'confirm',{'proposal_id':s['assistant_proposal']})
        self.assertFalse(s.get('route_completion'))
        self.assertEqual(s['current_node'],node['node_id'])
        return s

    def finish(self,s,session):
        self.lab.store.save(s,s['revision'])
        return finish_walk(self.lab,self.app,session,session['owner'],s['id'],s['revision'])

    def test_all_modes_normal_early_continue_and_refresh(self):
        # Both actual and independent simulated walks obey the same settlement
        # contract. The canonical real trip is never completed by simulation.
        for mode in ('plan_for_me','places_in_mind','make_it_mine'):
            for simulated in (False,True):
                for ending in ('normal','early','continue'):
                    with self.subTest(mode=mode,simulated=simulated,ending=ending):
                        token,session,s,classic,base=self.prepare(mode,simulated)
                        canonical_before=self.app.store.get(classic['trip_id']).to_dict() if classic else None
                        original_count=len(active_stops(s))
                        s=self.visit(s,session,all_stops=ending!='early')
                        if ending!='early':
                            self.assertTrue(s.get('route_completion'))
                            self.assertEqual(s['mine_status'],'walking')
                        if ending=='continue':
                            s=self.append_stop(s,session);s=self.visit(s,session,all_stops=True)
                            self.assertTrue(s.get('route_completion'))
                        # Measured-movement fixture, not route-plan estimates.
                        s['walk_metrics']={'distance_m':325.6,'seconds':270.2}
                        ended=self.finish(s,session);r=ended['settlement']
                        self.assertEqual(ended['mine_status'],'ended')
                        self.assertEqual(r['mode'],mode)
                        self.assertEqual(r['kind'],'simulation' if simulated else 'mine' if mode=='make_it_mine' else 'classic')
                        self.assertEqual(r['status'],'ABANDONED' if ending=='early' else 'COMPLETED')
                        self.assertEqual(r['total_stops'],original_count+(ending=='continue'))
                        self.assertEqual((r['distance_m'],r['walking_seconds']),(326,270))
                        self.assertEqual(r['visited_count'],len(ended['arrival_records']))
                        self.assertEqual(r['completion_rate'],int(100*r['visited_count']/r['total_stops']+.5))
                        if ending=='continue':self.assertEqual(r['route_snapshot']['stops'][-1]['name_zh'],'测试新增地点')
                        if simulated:self.assertEqual(r['core_visited'],[])
                        if classic:
                            stored=self.app.store.get(classic['trip_id']).to_dict()
                            if simulated:self.assertEqual(stored,canonical_before);self.assertEqual(stored['status'],'PLANNED')
                            else:self.assertEqual(stored['status'],r['status'])
                        fresh=self.new_app();_,restored=fresh.session(token);boot=fresh.bootstrap(restored)
                        self.assertIsNone(boot['trip']);self.assertIsNone(boot['mine_task'])
                        self.assertIsNone(boot['account']['current_trip_id']);self.assertIsNone(boot['account']['current_mine_task'])
                        self.assertEqual(boot['settlement'],r)
                        self.assertEqual(self.lab.store.get(s['id'])['settlement'],r)
                        if r['kind']=='classic':
                            entry=next(x for x in boot['account']['history'] if x['id']==r['trip_id'])
                            self.assertEqual(entry['record_id'],r['id']);self.assertEqual(len(entry['stops']),r['total_stops'])
                        else:self.assertEqual([x['id'] for x in boot['walk_history']],[r['id']])
                        fresh.database.conn.close();self.apps.remove(fresh)

    def test_new_walk_and_open_history_do_not_reactivate_ended_trip(self):
        _,session,s,classic,_=self.prepare('plan_for_me',False)
        self.visit(s,session,all_stops=False);ended=self.finish(s,session);record=ended['settlement']
        new=self.generate(session,'places_in_mind')
        self.assertIsNone(self.app.bootstrap(session)['settlement'])
        retry=finish_walk(self.lab,self.app,session,session['owner'],ended['id'],0)
        self.assertEqual(retry['settlement'],record)
        self.assertEqual(self.app.bootstrap(session)['trip']['trip_id'],new['trip_id'])
        result=self.app.account_action(session,'restore',{'trip_id':classic['trip_id']})
        self.assertEqual(result['settlement'],record)
        self.assertEqual(result['trip']['trip_id'],new['trip_id'])
        result=self.app.account_action(session,'resume_current',{})
        self.assertIsNone(result['settlement']);self.assertEqual(result['trip']['trip_id'],new['trip_id'])
        _,stranger=self.app.session()
        with self.assertRaises(ValueError):self.app.account_action(stranger,'restore_record',{'record_id':record['id']})

    def test_simulation_end_preserves_an_already_active_real_walk(self):
        for mode in ('plan_for_me','make_it_mine'):
            with self.subTest(mode=mode):
                _,session,s,classic,base=self.prepare(mode,True,live_base=True)
                before=deepcopy(self.lab.store.get(base['id']))
                canonical=self.app.current_trip(session)
                self.visit(s,session,all_stops=True);result=self.finish(s,session)
                boot=self.app.bootstrap(session)
                self.assertEqual(boot['settlement'],result['settlement'])
                self.assertEqual(boot['trip'],canonical)
                self.assertEqual(boot['mine_task'],base['id'] if mode=='make_it_mine' else None)
                self.assertEqual(self.lab.store.get(base['id']),before)

    def test_ending_an_old_simulation_cannot_detach_a_new_current_plan(self):
        _,session,s,_,_=self.prepare('plan_for_me',True)
        new=self.generate(session,'places_in_mind')
        result=self.finish(s,session)['settlement']
        boot=self.app.bootstrap(session)
        self.assertEqual(boot['trip']['trip_id'],new['trip_id'])
        self.assertIsNone(boot['settlement'])
        self.assertIn(result['id'],[x['id'] for x in boot['walk_history']])

    def test_archive_failure_does_not_leave_half_ended_classic(self):
        _,session,s,classic,_=self.prepare('plan_for_me',False)
        self.visit(s,session,all_stops=False);self.lab.store.save(s,s['revision'])
        with patch.object(self.app.accounts,'archive_walk',side_effect=RuntimeError('fixture write failure')):
            with self.assertRaises(RuntimeError):finish_walk(self.lab,self.app,session,session['owner'],s['id'],s['revision'])
        self.app.accounts.sync(session)
        self.assertEqual(self.app.current_trip(session)['status'],'ACTIVE')
        self.assertEqual(self.lab.store.get(s['id'])['mine_status'],'walking')
        self.assertEqual(self.finish(s,session)['settlement']['status'],'ABANDONED')

    def test_old_simulation_history_migrates_once_without_reending_the_plan(self):
        _,session,s,classic,base=self.prepare('plan_for_me',True)
        self.visit(s,session,all_stops=True);self.lab.dispatch(s,'end',{})
        s.pop('settlement');self.lab.store.save(s,s['revision'])
        self.assertEqual(self.app.bootstrap(session)['trip']['status'],'PLANNED')
        recover_walk_records(self.lab,self.app,session);boot=self.app.bootstrap(session)
        self.assertIsNone(boot['trip']);self.assertEqual(boot['settlement']['id'],'simulation:'+s['id'])
        self.assertEqual(self.app.store.get(classic['trip_id']).status,'PLANNED')
        self.app.account_action(session,'restore',{'trip_id':classic['trip_id']})
        self.lab.recovered_walk_owners.clear();recover_walk_records(self.lab,self.app,session)
        self.assertEqual(self.app.bootstrap(session)['trip']['trip_id'],classic['trip_id'])

    def test_manual_classic_fallback_persists_original_settlement(self):
        _,session=self.app.session();trip=self.generate(session,'plan_for_me')
        active=self.app.request_route(session,'action',{'action':'start','revision':trip['state_revision']})['trip']
        ended=self.app.request_route(session,'action',{'action':'abandon','revision':active['state_revision']})
        self.assertEqual(ended['trip']['status'],'ABANDONED')
        self.assertIsNone(self.app.bootstrap(session)['trip'])
        self.assertEqual(self.app.bootstrap(session)['settlement'],ended['settlement'])
        self.assertIsNone(ended['settlement']['distance_m'])

    def test_simulator_can_end_before_the_first_visit(self):
        _,session,s,classic,_=self.prepare('places_in_mind',True)
        result=self.finish(s,session)['settlement']
        self.assertEqual((result['visited_count'],result['completion_rate'],result['status']),(0,0,'ABANDONED'))
        self.assertIsNone(self.app.bootstrap(session)['trip'])
        self.assertEqual(self.app.store.get(classic['trip_id']).status,'PLANNED')

    def test_final_discovery_snapshots_are_immutable(self):
        _,session,s,_,_=self.prepare('make_it_mine',True)
        self.visit(s,session,all_stops=False)
        loc=s['position']['location'];name='测试独立书店'
        node=add_mention(s,name,'point',evidence(s,name,'amap'),name)
        row={'poi_id':'book','name':name,'location':loc,'entry':loc,'rating':4.8,'category':'bookshop',
             'photo':'https://photos.amap.com/book.jpg','tags':'旧书收藏'}
        grounded_point(s,node,row,'provider_entrance');s['preferences']['include']=['bookshop']
        item={'node_id':node['node_id'],'poi_id':'book','row':row,'category':'bookshop','score':.8,
              'metrics':{'relevance':.9},'feature_evidence':[{'quote':'旧书收藏','strength':'strong'}],
              'detour':{'extra_minutes':5,'legs':[{'minutes':3}]}}
        self.lab.discovery.record_event(s,[item],0.)
        s['history'].append({'node_id':node['node_id'],'action':'accept','intent':'experience'})
        snapshot=deepcopy(s['discovery_log'][node['node_id']]['snapshot'])
        ended=self.finish(s,session);record=ended['settlement']
        self.assertEqual(record['discoveries'],1)
        self.assertEqual(record['discovery_records'][node['node_id']]['snapshot'],snapshot)
        self.assertEqual(record['discovery_records'][node['node_id']]['bundle_id'],item['bundle_id'])
        with self.assertRaisesRegex(ValueError,'walk_ended'):self.lab.dispatch(ended,'position',{'mode':'simulation'})
        self.assertEqual(self.app.bootstrap(session)['settlement'],record)

    def test_archive_survives_interruption_before_lab_copy_is_saved(self):
        _,session,s,_,_=self.prepare('make_it_mine',True)
        self.visit(s,session,all_stops=False);self.lab.store.save(s,s['revision'])
        with patch.object(self.lab.store,'save',side_effect=ValueError('stale_task_revision')):
            result=finish_walk(self.lab,self.app,session,session['owner'],s['id'],s['revision'])
        self.assertEqual(self.lab.store.get(s['id'])['mine_status'],'walking')
        self.assertEqual(self.app.bootstrap(session)['settlement'],result['settlement'])
        recover_walk_records(self.lab,self.app,session)
        restored=self.lab.store.get(s['id'])
        self.assertEqual(restored['mine_status'],'ended');self.assertEqual(restored['settlement'],result['settlement'])

    def test_classic_duration_uses_original_start_and_end_events(self):
        from src.trip_state import TripState
        from src.walk_records import trip_record
        from tests.test_trip_state import load_fixture
        trip=TripState.create(*load_fixture(),created_at='2026-12-10T08:50:00+08:00')
        trip.start_trip(timestamp='2026-12-10T09:00:00+08:00')
        trip.complete_stop(trip.remaining_poi_ids[0],timestamp='2026-12-10T09:15:00+08:00',defer_completion=True)
        trip.abandon_trip(timestamp='2026-12-10T10:12:30+08:00')
        record=trip_record(trip.to_dict())
        self.assertEqual(record['elapsed_seconds'],4350)
        self.assertEqual(record['visited_count'],1)
        self.assertIsNone(record['distance_m'])

    def test_measured_motion_not_estimated_route_length_is_archived(self):
        from research.lab_maps import distance
        _,session,s,_,_=self.prepare('make_it_mine',True)
        origin=s['nodes'][active_stops(s)[0]['node_id']]['spatial']['entry']
        next_fix={**origin,'lng':origin['lng']+.0002}
        for loc in (origin,next_fix):
            self.lab.dispatch(s,'position',{'location':loc,'mode':'simulation','accuracy':8,'elapsed':20})
        record=self.finish(s,session)['settlement']
        self.assertEqual(record['elapsed_seconds'],40)
        self.assertEqual(record['distance_m'],round(distance(origin,next_fix)))
        self.assertEqual(record['walking_seconds'],20)
