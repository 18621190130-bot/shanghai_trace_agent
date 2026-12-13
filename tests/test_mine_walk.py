import json
import tempfile
import unittest
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.web_app import WebApplication
from src.fastapi_app import create_app
from research.mine_service import MineLab
from research.lab_service import Store
from research.lab_import import Importer
from research.lab_domain import evidence,add_mention,update_node,active_stops
from research.mine_walk import project,geometry,update_progress,business_time,next_stop_distance
from tests.test_mine_verification import World

def seed(lab,owner='test'):
    s=lab.owned_new(owner)
    for i,name in enumerate(['测试起点','测试终点']):
        e=evidence(s,name,'synthetic_fixture');n=add_mention(s,name,'point',e,name);n['spatial']={'entry':{'lat':31.2,'lng':121.4+i*.01,'coordinate_system':'GCJ02'},'entry_basis':'synthetic_fixture'};update_node(s,n,'verified')
        s['original'].append({'node_id':n['node_id'],'extra_stay_minutes':0});s['roles'].append({'role':'route_anchor','node_id':n['node_id'],'anchor_id':None})
    s['original_sealed']=True;p=lab.validator.propose(s,s['original']);lab.validator.confirm(s,p['id']);s['mine_status']='ready';lab.store.save(s,s['revision']);return s

class WalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.lab=MineLab(Store(Path(self.tmp.name)/'tasks.db'),World(),importer=Importer(Path(self.tmp.name)/'imports'));self.s=seed(self.lab)
    def tearDown(self):self.lab.shutdown();self.tmp.cleanup()
    def test_simulated_smart_start_keeps_real_walk_ready(self):
        before = deepcopy(self.s)
        sim = self.lab.fork_simulation(self.s, 'test', 'smart_start')
        self.assertEqual(sim['mine_status'], 'ready')
        self.assertEqual(sim['position']['mode'], 'simulation')
        self.assertEqual(sim['progress'], [])
        self.lab.dispatch(sim, 'start', {})
        self.assertEqual(sim['mine_status'], 'walking')
        self.assertEqual(sim['progress'], [sim['original'][0]['node_id']])
        self.assertEqual(before, self.s)
        self.assertEqual(self.lab.store.get(self.s['id'])['mine_status'], 'ready')

    def test_simulation_fork_isolation(self):
        before=deepcopy(self.s);sim=self.lab.fork_simulation(self.s,'test');self.assertNotEqual(sim['id'],self.s['id']);self.assertEqual(self.s,before)
        self.assertTrue(all(n['task_id']==sim['id'] for n in sim['nodes'].values()));self.assertEqual(sim['clock']['mode'],'simulation')
    def test_virtual_clock_and_segment_exploration(self):
        sim=self.lab.fork_simulation(self.s,'test');sim['position']={'location':{'lat':31.2,'lng':121.401,'coordinate_system':'GCJ02'},'accuracy':8};sim['visit_state']='segment'
        update_progress(sim);sim['motion']={'status':'moving'}
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))
        real=[1000.];self.lab.discovery.real_clock=lambda:real[0]
        sim['last_discovery']={'at':business_time(sim),'location':deepcopy(sim['position']['location'])}
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))
        sim['discovery_api_budget']={'last_job_real':real[0]}
        self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'api_cooldown')
        sim['clock']['now']+=301;sim['position']['location']['lng']+=.004
        update_progress(sim);sim['motion']={'status':'moving'}
        self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'api_cooldown')
        real[0]+=self.lab.discovery.config.api_cooldown_real_s
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))
    def test_discovery_pauses_for_stationary_motion_and_resumes_on_real_displacement(self):
        from research.mine_walk import update_motion
        sim=self.lab.fork_simulation(self.s,'test')
        sim['position']={'location':{'lat':31.2,'lng':121.403,'coordinate_system':'GCJ02'},'accuracy':8}
        update_motion(sim);update_progress(sim)
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))  # Startup prefetch is allowed before movement.
        self.lab.discovery.state(sim).pop('trigger',None)
        sim['clock']['now']+=31
        sim['position']={**sim['position'],'location':{**sim['position']['location'],'lng':121.40304}}
        update_motion(sim);update_progress(sim)
        self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'stationary')
        self.assertIsNone(self.lab.discovery.ready(sim,True,business_time(sim)))
        sim['clock']['now']+=20
        sim['position']={**sim['position'],'location':{**sim['position']['location'],'lng':121.4033}}
        update_motion(sim);update_progress(sim)
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))

    def test_gps_arrival_completes_point_and_advances_goal_once(self):
        s=self.s;s['mine_status']='walking'
        first,second=[x['node_id'] for x in s['original']]
        s['position']={'location':s['nodes'][first]['spatial']['entry'],'accuracy':8}
        update_progress(s)
        self.assertEqual(s['current_node'],second)
        update_progress(s)
        self.assertEqual(s['progress'],[first])
        self.assertEqual(s['arrival_records'][0]['node_id'],first)
        self.assertEqual(s['arrival_records'][0]['source'],'gps')

    def test_next_stop_uses_only_fresh_verified_path(self):
        s=self.s
        s['mine_status']='walking'
        s['position']={'location':{'lat':31.2,'lng':121.4,'coordinate_system':'GCJ02'},'accuracy':8}
        update_progress(s)
        start=next_stop_distance(s)
        self.assertGreater(start,900)
        s['position']['location']['lng']+=.002
        s['route_fix']['at']-=130
        update_progress(s)
        self.assertAlmostEqual(next_stop_distance(s),start*.8,delta=2)
        s['position']['at']='2020-01-01T10:00:00+08:00'
        self.assertIsNone(next_stop_distance(s))
        del s['position']['at']
        s['position']['location']['lat']+=.002
        self.assertIsNone(next_stop_distance(s))
        s['position']['location']['lat']-=.002
        s['versions'][-1]['validation']['legs'][0]['status']='estimate'
        self.assertIsNone(next_stop_distance(s))

    def test_bad_gps_no_progress(self):
        self.s['mine_status']='walking';self.s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':100};update_progress(self.s);self.assertEqual(self.s['spine_progress_m'],0)

    def test_segment_counts_only_after_observed_traversal(self):
        from research.lab_maps import verify_segment
        from research.mine_walk import route_point
        s=self.lab.fork_simulation(self.s,'test')
        first,last=active_stops(s)
        ref=evidence(s,'武康路 路口','synthetic_fixture')
        end=add_mention(s,'路口','point',ref,'路口')
        end['spatial']={'entry':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'entry_basis':'fixture'}
        update_node(s,end,'verified')
        street=add_mention(s,'武康路','segment',ref,'武康路')
        nid=street['node_id']
        verify_segment(s,nid,first['node_id'],end['node_id'],[],self.lab.maps)
        proposal=self.lab.validator.propose(s,[first,{'node_id':nid,'extra_stay_minutes':0},last]);self.lab.validator.confirm(s,proposal['id'])
        line,ends=geometry(s);end_at=dict(ends)[nid]
        def sample(metres,elapsed):
            s['clock']['now']+=elapsed
            s['position']={'location':route_point(line,metres),'accuracy':8}
            update_progress(s)
        sample(0,1);sample(10,7)
        self.assertAlmostEqual(next_stop_distance(s),end_at-10,delta=1)
        for metres in range(50,round(end_at),45):sample(metres,25)
        self.assertNotIn(nid,s['progress'])
        sample(end_at+12,40)
        self.assertEqual(s['progress'],[first['node_id'],nid]);self.assertEqual(s['current_node'],last['node_id'])
    def test_branches_do_not_replace_spine(self):
        s=self.s;s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':8};before=active_stops(s)
        e=evidence(s,'支线店铺');n=add_mention(s,'支线店铺','point',e,'支线店铺');n['spatial']={'entry':{'lat':31.205,'lng':121.405,'coordinate_system':'GCJ02'},'entry_basis':'synthetic_fixture'};update_node(s,n,'verified')
        self.lab.dispatch(s,'branch',{'node_id':n['node_id']});self.assertEqual(active_stops(s),before);self.assertIsNotNone(s['branch']['reentry'])
        s['mine_status']='walking'
        self.assertGreater(next_stop_distance(s),500)
        s['position']['location']=n['spatial']['entry']
        self.lab.dispatch(s,'return',{})
        self.assertEqual(s['branch']['phase'],'returning')
        self.assertGreater(next_stop_distance(s),500)
        self.lab.dispatch(s,'cancel_branch',{})
        self.assertEqual(active_stops(s),before)

    def test_classic_discovery_rechecks_path_after_passing_and_feedback_is_idempotent(self):
        base=self.s
        base['classic_trip_id']='classic-test'
        s=self.lab.fork_simulation(base,'test')
        loc=lambda lng:{'lat':31.2,'lng':lng,'coordinate_system':'GCJ02'}
        first=loc(121.403);later=loc(121.406);dest=loc(121.405)
        s['position']={'location':first,'accuracy':8}
        f=evidence(s,'沿路咖啡馆');node=add_mention(s,'沿路咖啡馆','point',f,'沿路咖啡馆');nid=node['node_id']
        row={'node_id':nid,'poi_id':'poi-classic','location':dest,'name':node['name'],'category':'cafe'}
        provider=self.lab.maps.walk
        def mixed(a,b):
            result=provider(a,b)
            if b==dest:result['polyline']=tuple(map(tuple,result['polyline']))
            return result
        with patch.object(self.lab.maps,'walk',side_effect=mixed):
            future=self.lab.discovery.detour(s,row)
            self.assertEqual(future['status'],'verified')
            s['position']={'location':later,'accuracy':8}
            s['recommendations']=[{'node_id':nid,'row':row,'detour':future,'off_route':{'extra_minutes':7}}]
            s['discovery_log']={nid:{'node_id':nid,'status':'shown','extra_minutes':7}}
            before=active_stops(s)
            self.lab.dispatch(s,'branch',{'node_id':nid})
            self.assertEqual(s['branch']['origin'],later)
            self.assertEqual(active_stops(s),before)
            self.lab.dispatch(s,'cancel_branch',{})
        for decision in ('later','reject'):
            s['recommendations']=[{'node_id':nid,'row':row,'detour':future}]
            count=len(s['history'])
            self.lab.dispatch(s,'feedback',{'node_id':nid,'feedback':decision})
            self.lab.dispatch(s,'feedback',{'node_id':nid,'feedback':decision})
            self.assertEqual(len(s['history']),count+1)
            self.assertFalse(s['recommendations'])
            self.assertEqual(s['discovery_log'][nid]['status'],decision)
    def test_discovery_waits_for_window_then_holds_through_drift_and_simulation_speed(self):
        # Preserve the V2 single-card baseline; rolling V3 has independent bundle tests.
        from research.mine_walk import WalkDiscovery
        old=WalkDiscovery(self.lab.maps,self.lab.ai,self.lab.validator,policy=self.lab.discovery.policy)
        s=self.lab.fork_simulation(self.s,'test')
        pos=lambda lng:{'lng':lng,'lat':31.2,'coordinate_system':'GCJ02'}
        row={'poi_id':'sample','name':'前方咖啡店','category':'cafe','location':pos(121.405),
             'rating':4.8,'tags':'自家烘焙;单品咖啡','typecode':'050500','address':'测试地址'}
        ref=evidence(s,row['name']);node=add_mention(s,row['name'],'point',ref,row['name'])
        node_id=node['node_id'];row['node_id']=node_id
        plan={'turn_m':450,'front_m':10,'on_spine':False,'decision_seconds':420,'probe_origin_m':420}
        item={'algorithm':'serendipity_v2','node_id':node_id,'poi_id':row['poi_id'],'category':'cafe','row':row,
              'detour':{'timing':plan,'extra_minutes':1,'legs':[{'minutes':1}]},
              'route_version':s['active_version'],'preference_revision':s['preference_revision'],'searched_at':business_time(s)}
        s['lookahead']={'candidates':{node_id:item}}
        s['motion']={'status':'moving','speed':1.25}
        def sample(meters,elapsed,accuracy=8,exposure=0):
            s['clock']['now']+=elapsed;s['position']={'location':pos(121.4+meters/95110),'accuracy':accuracy}
            s['projection']={'gap':0,'along':meters};s['spine_progress_m']=meters
            old.schedule(s,exposure)
        sample(100,80)
        self.assertFalse(s['recommendations'])
        sample(260,128)
        shown=s['recommendations'][0]
        self.assertEqual(shown['node_id'],node_id);self.assertEqual(shown['decision_seconds'],152)
        self.assertFalse(old.opportunity(s,{'location':pos(121.401)}))
        sample(511,20,accuracy=80)
        self.assertTrue(s['recommendations'])
        sample(520,80);sample(528,5)
        self.assertTrue(s['recommendations'],'Virtual time must not end real-time protection')
        self.assertIn('off_route',shown)
        self.assertGreater(shown['off_route']['extra_minutes'],0)
        sample(532,5,exposure=14999)
        self.assertTrue(s['recommendations'])
        self.assertTrue(old.archive_card(s,shown,15000))
        self.assertFalse(s['recommendations'])
        self.assertEqual(s['discovery_log'][node_id]['status'],'passed')
        self.assertEqual(s['history'],[])

    def test_no_position_smart_start_is_safe(self):
        with self.assertRaises(ValueError):self.lab.dispatch(self.s,'access',{})
        with self.assertRaisesRegex(ValueError,'startNeedsLocation'):
            self.lab.dispatch(self.s,'start',{})
        first=self.s['original'][0]['node_id']
        self.s['position']={'location':self.s['nodes'][first]['spatial']['entry'],'accuracy':8}
        self.lab.dispatch(self.s,'start',{})
        self.assertEqual(self.s['mine_status'],'walking')
        self.assertEqual(self.s['progress'],[first])
    def test_account_switch_and_completed_guide_history(self):
        import time
        from tests.test_accounts import Mailbox
        mail=Mailbox()
        business=WebApplication(db_path=':memory:',mailer=mail)
        self.addCleanup(business.database.conn.close)
        token,guest=business.session()
        email='walker@example.com'
        business.account_action(guest,'request-code',{'email':email})
        login=business.account_action(guest,'verify',{'email':email,'code':mail.messages[-1][1]})
        token,session=business.session(login['_cookie'])
        guide=seed(self.lab,session['owner'])
        app=create_app(business);app.state.mine=self.lab
        with TestClient(app,base_url='http://localhost:8765') as client:
            client.cookies.set('tm_session',token)
            base='/api/mine/tasks/'+guide['id']
            classic=business.request_route(session,'generate',{'curated_walk_id':'city-keeps-stories'})['trip']
            self.assertEqual(client.post(base+'/activate',json={}).status_code,409)
            self.assertEqual(client.post(base+'/activate',json={'classic':classic['trip_id']}).status_code,200)
            boot=client.get('/api/bootstrap').json()
            self.assertIsNone(boot['trip']);self.assertEqual(boot['mine_task'],guide['id'])
            def command(action,extra):
                task=client.get(base).json()
                response=client.post(base+'/'+action,json={'revision':task['revision'],**extra})
                self.assertEqual(response.status_code,200,response.text)
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    task=client.get(base).json()
                    if task['job']['status']=='done':return task
                    if task['job']['status']=='partial':self.fail(task['job']['error'])
                    time.sleep(.01)
                self.fail('job did not finish')
            self.assertEqual(client.post(base+'/arrive_node',json={'revision':0,'node_id':'invalid'}).status_code,404)
            self.assertEqual(client.post(base+'/favorite',json={'saved':True}).status_code,200)
            self.assertEqual(client.get('/api/mine/history').json()['favorites'][0]['id'],guide['id'])
            first=guide['nodes'][guide['original'][0]['node_id']]['spatial']['entry']
            command('position',{'location':first,'mode':'gps','accuracy':8})
            self.assertEqual(command('start',{})['progress'],[guide['original'][0]['node_id']])
            summary=command('end',{})['summary']
            self.assertIsNone(summary['progress_m'])
            self.assertEqual(client.get('/api/mine/history').json()['walks'],[summary])
            business.account_action(session,'restore',{'trip_id':classic['trip_id']})
            self.assertIsNone(client.get('/api/bootstrap').json()['mine_task'])
            result=client.post(base+'/start',json={'revision':client.get(base).json()['revision']})
            self.assertEqual(result.status_code,409)

    def test_user_scope_api(self):
        with patch.dict('os.environ',{'AMAP_API_KEY':'','AMAP_WEB_SERVICE_KEY':'','DEEPSEEK_API_KEY':''}):
            app=create_app(WebApplication());app.state.mine=self.lab
            with TestClient(app,base_url='http://localhost:8765') as a,TestClient(app,base_url='http://localhost:8765') as b:
                s=a.post('/api/mine/tasks',json={}).json();self.assertIn('id',s)
                self.assertEqual(a.get('/api/mine/tasks/'+s['id']).status_code,200)
                self.assertEqual(b.get('/api/mine/tasks/'+s['id']).status_code,404)
                self.assertEqual(a.post('/api/mine/tasks/'+s['id']+'/start',json={'revision':s['revision'],'manual':True,'verified':True}).status_code,400)
                self.assertNotIn('evidence',a.get('/api/mine/tasks/'+s['id']).json())
