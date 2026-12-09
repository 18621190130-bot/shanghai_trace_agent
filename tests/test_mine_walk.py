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
from research.mine_walk import project,geometry,update_progress,business_time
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
    def tearDown(self):self.lab.executor.shutdown();self.tmp.cleanup()
    def test_simulation_fork_isolation(self):
        before=deepcopy(self.s);sim=self.lab.fork_simulation(self.s,'test');self.assertNotEqual(sim['id'],self.s['id']);self.assertEqual(self.s,before)
        self.assertTrue(all(n['task_id']==sim['id'] for n in sim['nodes'].values()));self.assertEqual(sim['clock']['mode'],'simulation')
    def test_virtual_clock_and_segment_exploration(self):
        sim=self.lab.fork_simulation(self.s,'test');sim['position']={'location':{'lat':31.2,'lng':121.401,'coordinate_system':'GCJ02'},'accuracy':8};sim['visit_state']='segment'
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))
        sim['last_discovery']={'at':business_time(sim),'location':deepcopy(sim['position']['location'])};self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'throttled')
        sim['clock']['now']+=301;sim['position']['location']['lng']+=.004
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))
    def test_discovery_pauses_for_stationary_motion_and_resumes_on_real_displacement(self):
        from research.mine_walk import update_motion
        sim=self.lab.fork_simulation(self.s,'test')
        sim['position']={'location':{'lat':31.2,'lng':121.403,'coordinate_system':'GCJ02'},'accuracy':8}
        update_motion(sim)
        self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'motion_uncertain')
        sim['clock']['now']+=31
        sim['position']={**sim['position'],'location':{**sim['position']['location'],'lng':121.40304}}
        update_motion(sim)
        self.assertEqual(self.lab.discovery.ready(sim,False,business_time(sim)),'stationary')
        self.assertIsNone(self.lab.discovery.ready(sim,True,business_time(sim)))
        sim['clock']['now']+=20
        sim['position']={**sim['position'],'location':{**sim['position']['location'],'lng':121.4033}}
        update_motion(sim)
        self.assertIsNone(self.lab.discovery.ready(sim,False,business_time(sim)))

    def test_progress_without_checkin(self):
        s=self.s;s['mine_status']='walking';s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':8}
        update_progress(s);self.assertGreater(s['spine_progress_m'],400);self.assertIn(s['original'][0]['node_id'],s['progress'])
    def test_bad_gps_no_progress(self):
        self.s['mine_status']='walking';self.s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':100};update_progress(self.s);self.assertEqual(self.s['spine_progress_m'],0)
    def test_branches_do_not_replace_spine(self):
        s=self.s;s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':8};before=active_stops(s)
        e=evidence(s,'支线店铺');n=add_mention(s,'支线店铺','point',e,'支线店铺');n['spatial']={'entry':{'lat':31.205,'lng':121.405,'coordinate_system':'GCJ02'},'entry_basis':'synthetic_fixture'};update_node(s,n,'verified')
        self.lab.dispatch(s,'branch',{'node_id':n['node_id']});self.assertEqual(active_stops(s),before);self.assertIsNotNone(s['branch']['reentry'])
        self.lab.dispatch(s,'return',{});self.assertEqual(s['branch']['phase'],'returning');self.lab.dispatch(s,'cancel_branch',{});self.assertEqual(active_stops(s),before)
    def test_discovery_requires_forward_route_and_archives_after_passing(self):
        s=self.s
        s['mine_status']='walking'
        pos=lambda lng:{'lng':lng,'lat':31.2,'coordinate_system':'GCJ02'}
        s['position']={'location':pos(121.405),'accuracy':8}
        update_progress(s)
        self.assertIsNone(self.lab.discovery.opportunity(s,{'location':pos(121.402)}))
        row={'location':pos(121.408)}
        self.assertIsNotNone(self.lab.discovery.opportunity(s,row))
        node_id=s['original'][1]['node_id']
        s['recommendations']=[{'node_id':node_id,'row':row,'detour':{'origin':pos(121.405),'extra_minutes':2}}]
        s['position']['location']=pos(121.409)
        update_progress(s)
        self.lab.refresh_discoveries(s)
        self.assertEqual(s['recommendations'],[])
        self.assertEqual(s['discovery_log'][node_id]['status'],'passed')
        self.assertEqual(s['history'],[])

    def test_no_position_smart_start_is_safe(self):
        with self.assertRaises(ValueError):self.lab.dispatch(self.s,'access',{})
        self.lab.dispatch(self.s,'start',{'manual':True});self.assertEqual(self.s['mine_status'],'walking')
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
            command('start',{'manual':True})
            summary=command('end',{})['summary']
            self.assertIsNone(summary['progress_m'])
            self.assertEqual(client.get('/api/mine/history').json()['walks'],[summary])
            business.account_action(session,'restore',{'trip_id':classic['trip_id']})
            self.assertIsNone(client.get('/api/bootstrap').json()['mine_task'])
            result=client.post(base+'/start',json={'revision':client.get(base).json()['revision'],'manual':True})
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
