"""Curated collections use existing POIs and the same replacement/trip contracts."""
import copy
import os
import unittest
from unittest.mock import patch
from src.web_app import WebApplication
from src.route_entry import RouteEntryService
from src.poi_repository import POIRepository
from src.intent_models import RouteMode
from src.intent_schema import route_intent_schema
from src.models import RequestValidationError, RouteRequest
from src.services.walking_route_service import WalkingRouteService


class CuratedTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',DEEPSEEK_API_KEY='')
        env.start();self.addCleanup(env.stop)
        repo=POIRepository()
        self.app=WebApplication(repository=repo,entry=RouteEntryService(repo,walking_service=WalkingRouteService()))
        _,self.session=self.app.session()

    def test_only_two_modes_and_reject_retired_contract(self):
        self.assertEqual(set(RouteMode),{'plan_for_me','places_in_mind'})
        self.assertNotIn('surprise_seed',route_intent_schema(self.app.repo)['properties'])
        for body in ({'route_mode':'surprise_me'},{'route_mode':'plan_for_me','surprise_seed':0}):
            with self.assertRaises((ValueError,RequestValidationError)):
                self.app.generate(self.session,{'intent':body})
        self.assertIsNone(self.app.current_trip(self.session))
        result=self.app.entry.engine.generate_route(RouteRequest(180,route_mode='surprise_me'))
        self.assertEqual(result.status,'validation_error')

    def test_six_routes_cover_all_zones_without_repeated_pois(self):
        rows=self.app.curated.catalogue()
        self.assertEqual(len(rows),6)
        self.assertEqual({r['zone_id'] for r in rows},set(self.app.repo.zone_order))
        ids=[s['poi_id'] for r in rows for s in r['stops']]
        self.assertEqual(len(ids),len(set(ids)))
        for r in rows:
            for lang in ('en','zh'):
                self.assertTrue(r['title'][lang]);self.assertTrue(r['introduction'][lang])
                self.assertTrue(all(s['description'][lang] for s in r['stops']))
            self.assertTrue(r['cover']['src'].startswith('/assets/'))
            self.assertEqual(len(r['route']['walking_legs']),len(r['stops'])-1)
            self.assertGreater(r['route']['walking_distance_m'],0)

    def test_every_route_starts_exactly_as_displayed_without_llm_or_gps(self):
        for row in self.app.curated.catalogue():
            result=self.app.generate(self.session,{'curated_walk_id':row['id']})
            trip=result['trip'];intent=trip['current_intent']
            self.assertEqual(trip['status'],'PLANNED')
            self.assertEqual(trip['curated_walk_id'],row['id'])
            self.assertEqual(self.app.bootstrap(self.session)['trip']['curated_walk_id'],row['id'])
            self.assertEqual(intent['route_mode'],'places_in_mind')
            self.assertEqual(intent['avoid_poi_ids'],[])
            self.assertEqual([s['poi_id'] for s in trip['active_route']['ordered_pois']],[s['poi_id'] for s in row['stops']])
            self.assertEqual(trip['visited_poi_ids'],[])
            self.assertEqual(trip['active_route']['walking_data_status'],'FALLBACK_ESTIMATE')
            self.assertEqual(trip['direction_lock'],'constrained_order' if any(s.get('reservation_required') for s in trip['active_route']['ordered_pois']) else None)

    def test_active_replacement_requires_confirmation_and_current_revision(self):
        first,second=self.app.curated.definitions[:2]
        trip=self.app.generate(self.session,{'curated_walk_id':first['id']})['trip']
        trip=self.app.action(self.session,{'action':'start','revision':trip['state_revision']})['trip']
        body={'curated_walk_id':second['id']}
        with self.assertRaisesRegex(ValueError,'active_trip_requires_replan'):
            self.app.generate(self.session,body)
        with self.assertRaisesRegex(ValueError,'stale_state_conflict'):
            self.app.generate(self.session,{**body,'replace_active':True,'expected_trip_id':trip['trip_id'],'expected_revision':-1})
        self.assertEqual(self.app.current_trip(self.session)['trip_id'],trip['trip_id'])
        result=self.app.generate(self.session,{**body,'replace_active':True,'expected_trip_id':trip['trip_id'],'expected_revision':trip['state_revision']})
        self.assertEqual(result['ended_trip']['status'],'ABANDONED')
        self.assertNotEqual(result['trip']['trip_id'],trip['trip_id'])

    def test_invalid_curated_ids_do_not_replace_saved_route(self):
        self.app.generate(self.session,{'curated_walk_id':self.app.curated.definitions[0]['id']})
        before=self.app.current_trip(self.session)
        for value in ('unknown','../plan',[],None):
            with self.assertRaises(ValueError):self.app.generate(self.session,{'curated_walk_id':value})
            self.assertEqual(self.app.current_trip(self.session),before)

    def test_catalogue_cannot_mutate_saved_templates_and_stale_snapshot_is_ignored(self):
        rows=self.app.curated.catalogue();first=rows[0]
        first['stops'].clear();first['route']['walking_legs'].clear()
        self.assertGreater(len(self.app.curated.catalogue()[0]['stops']),2)
        key=self.app.curated.definitions[0]['id']
        self.app.curated.snapshots[key]={'poi_ids':['invalid'],'coordinates':[]}
        row=self.app.curated.catalogue()[0]
        self.assertNotIn('map_image',row)
        self.assertEqual(row['route']['walking_data_status'],'FALLBACK_ESTIMATE')


if __name__=='__main__':unittest.main()
