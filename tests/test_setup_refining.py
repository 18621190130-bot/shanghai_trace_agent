"""Setup contract and engine integration, with deterministic model responses."""
import copy
import os
import unittest
from unittest.mock import Mock, patch
from src.poi_repository import POIRepository
from src.route_entry import RouteEntryService
from src.web_app import WebApplication
from src.llm_client import LLMClientError
from src.intent_parser import IntentParseError
from src.services.walking_route_service import WalkingRouteService


def candidate(**changes):
    value=dict(available_minutes=None,start_location_text=None,interest_tags=['architecture'],
        experience_tags=[],culture_tags=[],travel_pace='standard',preferred_zone=None,max_walking_km=None,
        must_go_place_names=[],avoid_tags=[],avoid_place_names=[],unresolved_negative_preferences=[])
    value.update(changes)
    return value


class SetupTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',DEEPSEEK_API_KEY='');env.start();self.addCleanup(env.stop)
        self.repo=POIRepository();self.client=Mock();self.client.structured_parse.return_value=candidate()
        self.app=WebApplication(repository=self.repo,entry=RouteEntryService(self.repo,self.client,walking_service=WalkingRouteService()))
        _,self.session=self.app.session()

    def generate(self,mode='plan_for_me',text='',explicit=None,**fields):
        return self.app.generate(self.session,dict(text=text,explicit_fields=explicit or [],intent=dict(route_mode=mode,**fields)))

    def test_text_only_keeps_default_and_raw_text(self):
        result=self.generate(text='A quiet architectural walk.',available_minutes=180,interest_tags=[])
        self.assertEqual(result['entry']['status'],'success')
        self.assertEqual(result['entry']['intent']['available_minutes'],180)
        self.assertEqual(self.client.structured_parse.call_args.kwargs['user_text'],'A quiet architectural walk.')

    def test_text_time_overrides_untouched_default(self):
        self.client.structured_parse.return_value=candidate(available_minutes=120)
        result=self.generate(text='I only have two hours.',available_minutes=240)
        self.assertEqual(result['entry']['intent']['available_minutes'],120)
        self.assertEqual(result['entry']['status'],'success')

    def test_explicit_time_conflict_resumes_without_reparse(self):
        self.client.structured_parse.return_value=candidate(available_minutes=120)
        result=self.generate(text='I only have two hours.',available_minutes=240,explicit=['available_minutes'],travel_pace='deep')
        self.assertEqual(result['entry']['status'],'needs_clarification')
        self.assertEqual([q['field'] for q in result['entry']['intent']['clarification_requests']],['available_minutes'])
        result=self.app.clarify(self.session,{'answers':{'available_minutes':120}})
        self.assertEqual(result['entry']['intent']['available_minutes'],120)
        self.assertEqual(result['entry']['intent']['travel_pace'],'deep')
        self.assertEqual(self.client.structured_parse.call_count,1)
        self.assertEqual(self.session['setup_context']['text'],'I only have two hours.')

    def test_structured_only_and_empty_preference(self):
        self.assertEqual(self.generate(interest_tags=['architecture'],available_minutes=180)['entry']['status'],'success')
        self.assertEqual(self.generate(interest_tags=[])['entry']['status'],'needs_clarification')

    def test_text_and_interests_union(self):
        result=self.generate(text='Old buildings',interest_tags=['local_life'])
        self.assertEqual(set(result['entry']['intent']['interest_tags']),{'architecture','local_life'})

    def test_vague_text_uses_safe_default(self):
        self.client.structured_parse.return_value=candidate(interest_tags=[])
        self.assertEqual(self.generate(text='A peaceful walk around Shanghai.')['entry']['status'],'success')

    def test_bad_model_output_is_service_error(self):
        self.client.structured_parse.return_value={}
        with self.assertRaises(IntentParseError):self.generate(text='A quiet walk')
        self.assertEqual(self.client.structured_parse.call_count,2)
        self.assertIsNone(self.session['pending'])

    def test_provider_failure_does_not_become_clarification(self):
        self.client.structured_parse.side_effect=LLMClientError('timeout')
        with self.assertRaises(LLMClientError):self.generate(text='A quiet walk')
        self.assertIsNone(self.session['pending'])

    def test_surprise_zero_input_and_explicit_zone(self):
        for zone in [None,'west_bund']:
            result=self.generate(mode='surprise_me',preferred_zone=zone)
            self.assertEqual(result['entry']['status'],'success')
            self.assertEqual(result['entry']['intent']['available_minutes'],120)
            self.assertEqual(result['entry']['intent']['travel_pace'],'standard')
            plan=result['entry']['route_plan']
            self.assertGreaterEqual(len(plan['ordered_pois']),3)
            self.assertEqual(len({p['walk_zone'] for p in plan['ordered_pois']}),1)
            if zone:self.assertEqual(plan['selected_zone'],zone)

    def test_surprise_variation_uses_feasible_candidates(self):
        zones=set()
        for seed in [1,2,3,4,5,6]:
            result=self.generate(mode='surprise_me',surprise_seed=seed)
            self.assertEqual(result['entry']['status'],'success')
            zones.add(result['entry']['route_plan']['selected_zone'])
        self.assertGreater(len(zones),1)

    def test_area_conflict_requires_confirmation_before_removing(self):
        result=self.generate(mode='places_in_mind',must_go_poi_ids=['p13','p28'])
        self.assertEqual(result['entry']['status'],'needs_clarification')
        self.assertEqual(result['entry']['intent']['must_go_poi_ids'],['p13','p28'])
        result=self.app.clarify(self.session,{'answers':{'preferred_zone':'west_bund'}})
        self.assertEqual(result['entry']['intent']['must_go_poi_ids'],['p28'])

    def test_places_region_and_must_go(self):
        result=self.generate(mode='places_in_mind',must_go_poi_ids=['p28','p5'],travel_pace='deep')
        self.assertEqual(result['entry']['status'],'success')
        self.assertEqual(result['entry']['intent']['preferred_zone'],'west_bund')
        self.assertTrue({'p28','p5'}<=set(s['poi_id'] for s in result['entry']['route_plan']['ordered_pois']))

    def test_impossible_time_offers_adjustment(self):
        result=self.generate(mode='places_in_mind',available_minutes=1,must_go_poi_ids=['p28','p5'])
        self.assertEqual(result['entry']['status'],'needs_clarification')
        value=result['entry']['intent']['clarification_requests'][0]['options'][0]['value']
        self.assertGreater(value,1)
        result=self.app.clarify(self.session,{'answers':{'available_minutes':value}})
        self.assertEqual(result['entry']['status'],'success')

    def test_catalogue_supplies_existing_aliases(self):
        self.assertTrue(any(p['aliases'] for p in self.app.bootstrap(self.session)['pois']))

    def test_inferred_model_value_does_not_conflict_with_explicit_selection(self):
        self.client.structured_parse.return_value=candidate(available_minutes=120,explicit_fields=[])
        result=self.generate(text='An architectural walk.',available_minutes=240,explicit=['available_minutes'])
        self.assertEqual(result['entry']['intent']['available_minutes'],240)
        self.assertNotEqual(result['entry']['status'],'needs_clarification')

    def test_explicit_zone_and_pace_conflicts_preserve_other_input(self):
        self.client.structured_parse.return_value=candidate(preferred_zone='west_bund',travel_pace='quick',
            explicit_fields=['preferred_zone','travel_pace'])
        result=self.generate(text='Highlights on the West Bund',preferred_zone='wukang_fuxing_xujiahui',
            travel_pace='deep',explicit=['preferred_zone','travel_pace'],interest_tags=['art'])
        self.assertEqual(result['entry']['status'],'needs_clarification')
        self.assertEqual(set(result['entry']['intent']['missing_fields']),{'preferred_zone','travel_pace'})
        result=self.app.clarify(self.session,{'answers':{'preferred_zone':'west_bund','travel_pace':'quick'}})
        self.assertEqual(result['entry']['intent']['interest_tags'],['architecture','art'])
        self.assertEqual(result['entry']['intent']['travel_pace'],'quick')

    def test_no_feasible_surprise_enters_quality_adjustment(self):
        result=self.generate(mode='surprise_me',available_minutes=1)
        self.assertEqual(result['entry']['status'],'needs_route_quality_clarification')
        self.assertIsNone(result['trip'])

    def test_user_gate_m_request_with_recorded_provider_spelling(self):
        self.client.structured_parse.return_value=candidate(available_minutes=180,preferred_zone='west_bund',
            interest_tags=['waterfront'],experience_tags=['riverside_walk'],
            must_go_place_names=['Gate M Dream Centre'],explicit_fields=['available_minutes','preferred_zone'],
            semantic_concepts=[{'concept':'westbund waterfront','primary':'waterfront','secondary':['riverside_walk']},
                               {'concept':'gate m dream centre','primary':'iconic_landmark','secondary':[]}])
        result=self.generate(text="I'm planning a 180 minute city walk in westbund waterfront. Make sure that gate m dream centre is in my route",
            available_minutes=180,interest_tags=[])
        self.assertEqual(result['entry']['status'],'success')
        self.assertEqual(result['entry']['intent']['must_go_poi_ids'],['p30'])
        self.assertEqual(result['entry']['route_plan']['selected_zone'],'west_bund')
        self.assertIn('p30',[p['poi_id'] for p in result['entry']['route_plan']['ordered_pois']])

    def test_shortened_name_never_guesses_ambiguous_or_unknown_place(self):
        resolver=self.app.entry.resolver
        self.assertEqual(resolver.select_pois(['gate m dream centre']),['p30'])
        self.assertEqual(resolver.select_pois(['Gate M West Bund Dream Centre']),['p30'])
        resolver.names['another dream center']={'p28'}
        for text in ['Dream Centre','unlisted imaginary place','Center']:
            with self.assertRaises(ValueError):resolver.select_pois([text])


if __name__=='__main__':unittest.main()
