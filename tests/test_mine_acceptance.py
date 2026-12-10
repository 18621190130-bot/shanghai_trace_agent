import unittest
from copy import deepcopy
from datetime import datetime,timezone
from unittest.mock import patch
from tests import test_mine_walk as fixtures
from tests.test_lab_pipeline import row
from research.lab_domain import evidence,add_mention,update_node,active_stops,reverse_remaining
from research.mine_walk import business_time,update_progress

class AcceptanceTests(unittest.TestCase):
    setUp=fixtures.WalkTests.setUp
    tearDown=fixtures.WalkTests.tearDown
    def place(self,on_path=False):
        s=self.s;r=row();r['location']={'lng':121.407,'lat':31.2 if on_path else 31.205,'coordinate_system':'GCJ02'}
        e=evidence(s,'测试店');n=add_mention(s,'测试店','point',e,'测试店');n['provider_id']=r['poi_id'];n['spatial']={'entry':r['location'],'entry_basis':'fixture'};update_node(s,n,'verified');r['node_id']=n['node_id'];r['evidence_refs']=[e];return n,r
    def position(self):
        self.s['position']={'location':{'lat':31.2,'lng':121.405,'coordinate_system':'GCJ02'},'accuracy':8};self.s['mine_status']='walking'
    def test_explore_on_spine_draws_a_real_path_and_preserves_the_route(self):
        self.position();n,r=self.place(True);before=active_stops(self.s)
        self.lab.dispatch(self.s,'branch',{'node_id':n['node_id']})
        self.assertEqual(self.s['branch']['node_id'],n['node_id'])
        self.assertEqual(self.s['branch']['segments'][0]['status'],'verified')
        self.assertEqual(self.s['branch']['extra_minutes'],0)
        self.assertEqual(active_stops(self.s),before)
    def test_accept_rechecks_expiry_and_budget(self):
        self.position();n,r=self.place();n['valid_until']='2000-01-01T00:00:00+00:00'
        with self.assertRaises(ValueError):self.lab.dispatch(self.s,'branch',{'node_id':n['node_id']})
        n['valid_until']=None;self.s['preferences']['hard_minutes']=6
        with self.assertRaises(ValueError):self.lab.dispatch(self.s,'branch',{'node_id':n['node_id']})
        self.assertIsNone(self.s['branch'])
    def test_unconfirmed_route_cannot_simulate(self):
        self.s['active_version']=None
        with self.assertRaises(ValueError):self.lab.fork_simulation(self.s,'test')
    def test_latest_restoration_excludes_simulation(self):
        self.lab.fork_simulation(self.s,'test');self.assertEqual([r['id'] for r in self.lab.owned_recent('test')],[self.s['id']])
    def test_virtual_opening_hours_and_segment_trigger(self):
        self.position();s=self.s;s['visit_state']='segment';s['preferences']['include']=['cafe'];s['clock']={'mode':'simulation','now':datetime(2026,12,7,4,tzinfo=timezone.utc).timestamp()}
        n,r=self.place();r['opentime_today']='10:00-14:00';self.lab.maps.nearby=lambda *args:[deepcopy(r)]
        self.assertEqual(len(self.lab.discovery.collect(s,True)['rows']),1)
        s['clock']['now']+=4*3600
        self.assertEqual(self.lab.discovery.collect(s,True)['rows'],[])
        s['motion']={'status':'moving'};update_progress(s)
        self.assertIsNone(self.lab.discovery.ready(s,False,business_time(s)))  # Manual search does not consume the rolling coverage trigger.
        s['clock']['now']+=301;s['position']['location']['lng']+=.004;update_progress(s)
        self.assertIsNone(self.lab.discovery.ready(s,False,business_time(s)))
    def test_preferences_do_not_modify_spine(self):
        before=active_stops(self.s);original=deepcopy(self.s['original'])
        self.lab.dispatch(self.s,'preferences',{'text':'','include':['bookshop'],'exclude':['restaurant'],'adjacent':True,'willing_detour':False,'enabled':True})
        self.assertEqual(active_stops(self.s),before);self.assertEqual(self.s['original'],original)
    def test_actual_reverse_segment_path_is_checked(self):
        from research.lab_domain import task
        from research.mine_verification import initialize_mine,AutoVerifier
        from tests.test_mine_verification import Agent,World
        s=task()
        for name,kind in [('起点','point'),('武康路','segment'),('安福路','segment'),('终点','point')]:
            e=evidence(s,name);n=add_mention(s,name,kind,e,name);s['original'].append({'node_id':n['node_id'],'extra_stay_minutes':0})
        initialize_mine(s,Agent());v=self.lab.validator;p=AutoVerifier(self.lab.maps).run(s);v.confirm(s,p['id'])
        original=deepcopy(s['original']);proposal=v.propose(s,reverse_remaining(s),'assistant_reverse');self.assertTrue(proposal['validation']['passed'])
        self.assertEqual(s['original'],original)
        with patch.object(self.lab.maps,'walk',return_value={'status':'unknown'}):
            s['walking_cache']={};self.assertFalse(v.validate(s,proposal['stops'])['passed'])

    def test_area_unknown_boundary_and_event_dates_stay_unknown(self):
        from research.mine_verification import grounded_point
        s=self.s;e=evidence(s,'普通园区');n=add_mention(s,'普通园区','area',e,'普通园区');r=row();r['name']='普通园区'
        grounded_point(s,n,r,'fixture_entrance')
        view=deepcopy(s);view['active_version']=None;view['progress']=[]
        result=self.lab.validator.validate(view,[{'node_id':n['node_id'],'extra_stay_minutes':0}])
        self.assertTrue(result['passed']);self.assertIsNone(result['total_minutes']);self.assertNotIn('polygon',n['spatial'])
        e=evidence(s,'圣诞市集');n=add_mention(s,'圣诞市集','area',e,'圣诞市集');r['name']='圣诞市集';grounded_point(s,n,r,'fixture_entrance')
        self.assertEqual(n['attributes']['event_dates']['status'],'unknown')
        view=deepcopy(s);view['active_version']=None;view['progress']=[]
        self.assertFalse(self.lab.validator.validate(view,[{'node_id':n['node_id'],'extra_stay_minutes':0}])['passed'])

    def test_access_fix_rejects_imprecise_location(self):
        with self.assertRaisesRegex(ValueError,'gpsLowQuality'):
            self.lab.dispatch(self.s,'access_fix',{'accuracy':5001})
        self.assertIsNone(self.s['position'])

    def test_no_preferences_still_queries_nearby(self):
        self.position();self.s['preferences']['include']=[]
        with patch.object(self.lab.maps,'nearby',return_value=[]) as nearby:
            self.lab.discovery.collect(self.s,True)
            self.assertIn('cafe',nearby.call_args.args[1])
        self.assertEqual(self.s['preferences']['include'],[])
