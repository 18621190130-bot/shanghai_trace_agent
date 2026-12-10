"""The same imported guide, using recorded AMap place and pedestrian responses."""
import json
from copy import deepcopy
from pathlib import Path

from research.lab_domain import Validator, active_stops, add_mention, attribute, evidence, task, update_node
from research.lab_service import Store
from research.mine_verification import AutoVerifier


FIXTURE = Path(__file__).parent / 'fixtures' / 'wukang_guide_verification.json'


class ReplayMap:
    def __init__(self, recorded):
        self.recorded = recorded
        self.searches = []
        self.walks = []

    def search(self, name):
        self.searches.append(name)
        return deepcopy(self.recorded['search'][name])

    def walk(self, origin, destination):
        self.walks.append((origin, destination))
        return deepcopy(next(x['path'] for x in self.recorded['walking']
                             if x['origin'] == origin and x['destination'] == destination))


def setup_guide(data):
    s = task()
    s.update(mode='make_it_mine', free_roam=True, original_sealed=True, mine_status='review')
    # The guide's extracted references, only the place names needed for routing.
    text = ' → '.join(stop['name'] for stop in data['stops'])
    for stop in data['stops']:
        ref = evidence(s, text, stop['source'], url=data['source_url'])
        node = add_mention(s, stop['name'], stop['kind'], ref, stop['name'])
        s['original'].append({'node_id': node['node_id'], 'extra_stay_minutes': 0})
    return s


def verify_result(s, validation, expected):
    assert validation['passed'], validation['errors']
    for stop, result in zip(s['original'], expected['stops'], strict=True):
        node = s['nodes'][stop['node_id']]
        for key in ('name', 'kind', 'status', 'provider_id'):
            assert node.get(key) == result[key]
        for key in ('entry', 'exit'):
            assert node['spatial'].get(key) == result[key]
        assert node['spatial'].get('entry_basis') == result['basis']
        if node['kind'] == 'segment':
            assert node['spatial']['target_street_verified']
            assert node['name'] in node['spatial']['route']['roads']
            assert len(node['spatial']['route']['polyline']) > 2
    assert validation['distance_m'] == expected['distance_m']
    assert validation['walking_minutes'] == expected['walking_minutes']
    assert [{key: leg[key] for key in ('kind', 'status', 'distance_m')} for leg in validation['legs']] == expected['legs']


def test_cold_verification_uses_real_exits_street_paths_and_guide_order():
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    maps = ReplayMap(data)
    s = setup_guide(data)
    proposal = AutoVerifier(maps).run(s)
    verify_result(s, proposal['validation'], data['expected'])
    assert '上海图书馆地铁站 出入口' in maps.searches
    assert len(maps.walks) >= 8
    assert s['nodes'][s['original'][-1]['node_id']]['attributes']['name']['value'] == '上海图书馆地铁站2号口'


def test_cache_restore_reuses_verified_geometry_without_provider_calls(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    maps = ReplayMap(data)
    s = setup_guide(data)
    proposal = AutoVerifier(maps).run(s)
    Validator(maps).confirm(s, proposal['id'])
    store = Store(tmp_path / 'walks.db')
    store.create(s)
    recovered = store.get(s['id'])
    class Offline:
        def walk(self, *_):
            raise AssertionError('Cached confirmed route did not retain its map evidence')
    verify_result(recovered, Validator(Offline()).validate(recovered, active_stops(recovered)), data['expected'])


def test_reverification_replaces_cached_station_centroid_and_recovers_dependent_segment(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    maps = ReplayMap(data)
    s = setup_guide(data)
    for stop, (name, kind, status) in zip(s['original'], data['legacy']['regression'], strict=True):
        node = s['nodes'][stop['node_id']]
        assert (node['name'], node['kind']) == (name, kind)
        node['candidates'] = maps.search(name)
        if status != 'verified':
            update_node(s, node, status)
    old_station = s['nodes'][s['original'][-1]['node_id']]
    ref = evidence(s, 'Old map record used the station centroid', 'amap', 'objective')
    old_station['attributes']['typecode'] = attribute(s, data['legacy']['station_typecode'], ref)
    old_station['spatial'] = {'entry': data['legacy']['station_entry'], 'entry_basis': data['legacy']['station_basis']}
    update_node(s, old_station, 'verified')
    store = Store(tmp_path / 'previous.db')
    store.create(s)
    recovered = store.get(s['id'])
    maps.searches.clear()
    proposal = AutoVerifier(maps).run(recovered)
    verify_result(recovered, proposal['validation'], data['expected'])
    assert '上海图书馆地铁站 出入口' in maps.searches
    assert old_station['spatial']['entry'] != recovered['nodes'][old_station['node_id']]['spatial']['entry']
