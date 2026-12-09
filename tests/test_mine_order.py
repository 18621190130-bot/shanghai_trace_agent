"""Imported order wins over proximity; assistant edits remain proposals."""
import json
import unittest
from copy import deepcopy
from unittest.mock import Mock
from tests import test_mine_walk as fixtures
from research.lab_domain import active_stops
from research.mine_assistant import converse

class ImportedOrderTests(unittest.TestCase):
    setUp=fixtures.WalkTests.setUp
    tearDown=fixtures.WalkTests.tearDown
    def test_smart_start_near_last_stop_still_connects_to_first(self):
        s=self.s
        original=deepcopy(s['original']);active=active_stops(s)
        s['position']={'location':deepcopy(s['nodes'][active[-1]['node_id']]['spatial']['entry']),'accuracy':8}
        self.lab.dispatch(s,'access',{})
        self.assertEqual(s['branch']['destination'],s['nodes'][active[0]['node_id']]['spatial']['entry'])
        self.assertEqual(active_stops(s),active)
        self.assertEqual(s['original'],original)
        self.assertFalse(s['proposals'])

    def test_assistant_reorder_requires_confirmation_and_smart_start_respects_it(self):
        s=self.s;original=deepcopy(s['original']);active=active_stops(s)
        def response(name,args):
            return {'role':'assistant','content':None,'tool_calls':[{'id':name,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]},{}
        self.lab.ai.client=Mock(spec=['complete'])
        self.lab.ai.client.complete.side_effect=[response('propose_route',{'operations':[{'action':'move','node_id':active[-1]['node_id'],'index':0}]}),({'role':'assistant','content':'已把新的顺序放到地图上，确认后即可改用这条路线。'}, {})]
        converse(self.lab,s,'请交换这两站的顺序')
        self.assertEqual(active_stops(s),active)
        proposal=next(iter(s['proposals'].values()))
        self.assertTrue(proposal['validation']['passed'])
        self.lab.dispatch(s,'confirm',{'proposal_id':proposal['id']})
        self.assertEqual(active_stops(s)[0]['node_id'],active[-1]['node_id'])
        s['position']={'location':deepcopy(s['nodes'][active[0]['node_id']]['spatial']['entry']),'accuracy':8}
        self.lab.dispatch(s,'access',{})
        self.assertEqual(s['branch']['destination'],s['nodes'][active[-1]['node_id']]['spatial']['entry'])
        self.assertEqual(s['original'],original)
