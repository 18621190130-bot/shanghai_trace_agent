"""Replay street and address verification without credentials or note content."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from research.lab_domain import Validator, task, add_mention, evidence
from research.lab_maps import Maps
from research.mine_verification import AutoVerifier, VERIFICATION_VERSION
from tests.test_wukang_guide_regression import ReplayMap


def guide():
    data = json.loads((Path(__file__).parent / 'fixtures/xinle_streets.json').read_text(encoding='utf8'))
    maps = ReplayMap(data)
    s = task()
    s.update(mode='make_it_mine', free_roam=True, original_sealed=True, mine_status='review')
    nodes = []
    for name in ['新乐路', '新乐路82号', '东湖路', '延庆路', '华亭路']:
        node = add_mention(s, name, 'point' if name.endswith('号') else 'segment', evidence(s, name), name)
        nodes.append(node)
        s['original'].append(dict(node_id=node['node_id'], extra_stay_minutes=0))
    return s, maps, nodes


def test_open_streets_and_building_recover_old_review():
    s, maps, nodes = guide()
    s['automatic_verification_version'] = 2
    nodes[1].update(status='ambiguous', candidates=maps.search('新乐路82号')[:1])
    search = maps.recorded['search']
    search['延庆路与东湖路交叉口'] = search['东湖路与延庆路交叉口']
    search['东湖路与延庆路交叉口'] = []
    proposal = AutoVerifier(maps).run(s)
    assert s['automatic_verification_version'] == VERIFICATION_VERSION > 2
    assert proposal['validation']['passed']
    assert proposal['validation']['distance_m'] == 1127
    assert nodes[1]['attributes']['name']['value'] == '新乐路82号住宅'
    assert '陕西南路' in nodes[0]['spatial']['scope_note']
    assert '淮海中路' in nodes[-1]['spatial']['scope_note']
    assert len(maps.walks) == 4
    Validator(maps).confirm(s, proposal['id'])
    assert s['active_version']


@pytest.mark.parametrize('failure', ['no_entry', 'conflicting_address', 'wrong_road', 'no_crossing'])
def test_no_guesses_when_map_evidence_conflicts(failure):
    s, maps, nodes = guide()
    rows = maps.recorded['search']['新乐路82号']
    if failure == 'no_entry':
        rows[3]['entry'] = None
    elif failure == 'conflicting_address':
        rows[4]['location']['lat'] += .01
    elif failure == 'wrong_road':
        maps.walk = lambda a, b: dict(status='verified', roads=['别的路'])
    else:
        maps.recorded['search']['华亭路 路口'] = []
    assert not AutoVerifier(maps).run(s)['validation']['passed']
    assert not s['active_version']


def test_exact_geocode_requires_unique_number_and_matching_walking_road():
    s = task()
    maps = Maps.__new__(Maps)
    maps.client = Mock()
    maps.calls = 0
    result = dict(city='上海市', street='示例路', number='6号', level='门址',
                  location='121.45,31.21', formatted_address='上海市示例路6号')
    maps.client.get.return_value = dict(geocodes=[result, result])
    assert maps.house_number('示例路', '6号') is None
    maps.client.get.return_value = dict(geocodes=[result])
    assert maps.house_number('示例路', '16号') is None
    n = add_mention(s, '示例路6号', 'point', evidence(s, '示例路6号'), '示例路6号')
    maps.search = lambda name: []
    origin = dict(lng=121.451, lat=31.21, coordinate_system='GCJ02')
    path = dict(status='verified', minutes=1, polyline=[[121.451,31.21],[121.45,31.21]], roads=['其他路'])
    maps.walk = lambda a, b: path
    assert not AutoVerifier(maps).point(s, n, origin)
    path['roads'] = ['示例路']
    assert AutoVerifier(maps).point(s, n, origin)
    assert n['spatial']['entry_basis'] == 'amap_house_number_walking_arrival'
