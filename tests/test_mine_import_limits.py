"""Exercise real guide extraction/verification with offline provider responses."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import Mock, patch
import json
import sqlite3

import pytest

from research.lab_import import Importer
from research.lab_service import Store
from research.mine_service import MineLab
from tests.test_route_preview import GUIDE, PreviewModel, PreviewWorld

TEXT = ' → '.join(n for n, _ in GUIDE)
NOTE = '6b0973eb000000002b026d17'
URL = 'https://www.xiaohongshu.com/explore/' + NOTE
SHORT = 'https://xhslink.com/o/7PvEKikxAWq'


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv('JUSTONEAPI_TOKEN', 'offline-fixture-token')
    lab = MineLab(Store(tmp_path/'tasks.db'), PreviewWorld(), background_prefetch=False)
    lab.ai.client = PreviewModel()
    with patch('research.lab_import.resolve_public_share', return_value=URL) as redirect, patch(
            'research.lab_import.urllib.request.build_opener') as opener:
        response = opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = json.dumps(dict(code=0, data=[dict(note_list=[dict(id=NOTE,desc=TEXT)])])).encode()
        yield lab, redirect, opener.return_value.open
    lab.shutdown()


def generate(lab, owner, **args):
    s = lab.owned_new(owner)
    lab.dispatch(s, 'import', args)
    assert next(iter(s['proposals'].values()))['validation']['passed']
    return s


def test_concurrent_aliases_and_restart_share_only_extraction(service):
    lab, redirect, api = service
    links = [SHORT, SHORT+'?share=2', URL+'?xsec_token=ABC', URL.replace('explore','discovery/item')]
    with ThreadPoolExecutor(4) as pool:
        tasks = list(pool.map(lambda pair: generate(lab, pair[0], share=pair[1]), zip('aabb', links)))
    assert len({s['original'][0]['node_id'] for s in tasks}) == 4
    assert redirect.call_count == api.call_count == 1
    assert sum('submit_nodes' in tools for tools in lab.ai.client.tools) == 1
    assert sum('optional_experiences' in tools for tools in lab.ai.client.tools) == 1
    with lab.store.db() as db:
        assert db.execute('SELECT count(*) FROM guide_daily').fetchone()[0] == 2
        payload = db.execute('SELECT payload FROM guide_templates').fetchone()[0]
        assert 'xsec_token' not in payload and all(s['id'] not in payload for s in tasks)
    with pytest.raises(KeyError):
        lab.check_owner('a',tasks[-1]['id'])
    other = MineLab(Store(lab.store.path), PreviewWorld(), background_prefetch=False)
    try:
        other.ai.extract = Mock(side_effect=AssertionError('duplicate extraction'))
        generate(other, 'c', share=SHORT)
        assert api.call_count == 1 and other.importer.usage()['reserved_fen'] == 15
    finally:
        other.shutdown()


def test_combined_quota_private_inputs_and_midnight(service):
    lab, _, api = service
    with patch('research.mine_imports.today', return_value=date(2026,12,14)) as clock:
        generate(lab,'a',share=URL)
        generate(lab,'a',text=TEXT)
        with patch.object(lab.importer,'image',return_value='image'), patch.object(
                lab.importer,'ocr',return_value=dict(text=TEXT,lines=[],needs_review=False)):
            generate(lab,'a',images=['YQ=='])
        generate(lab,'a',share=SHORT)
        generate(lab,'a',share=TEXT)
        with pytest.raises(ValueError, match='guide_daily_limit'):
            generate(lab,'a',share=URL[:-1]+'1')
        with pytest.raises(ValueError, match='guide_daily_limit'):
            generate(lab,'a',text=TEXT+'4')
        assert api.call_count == 1
        generate(lab,'b',text=TEXT)
        assert sum('submit_nodes' in tools for tools in lab.ai.client.tools) == 4
        clock.return_value += timedelta(days=1)
        generate(lab,'a',text=TEXT+'4')


def test_failed_extraction_releases_slot_and_retry_is_clean(service):
    lab, _, _ = service
    for i in range(2):
        generate(lab,'a',text=TEXT+str(i))
    s = lab.owned_new('a')
    with pytest.raises(ValueError):
        lab.dispatch(s, 'import', dict(text='private failure'))
    lab.dispatch(s, 'import', dict(share=URL))
    with lab.store.db() as db:
        assert db.execute('SELECT count(*) FROM guide_daily').fetchone()[0] == 3
        assert 'private failure' not in str(db.execute('SELECT payload FROM guide_templates').fetchall())


def test_budget_reservations_cache_and_migration(tmp_path, monkeypatch):
    monkeypatch.setenv('JUSTONEAPI_TOKEN','offline-fixture-token')
    with sqlite3.connect(tmp_path/'budget.sqlite3') as db:
        db.execute('CREATE TABLE calls(key TEXT PRIMARY KEY,operation TEXT,cost INTEGER,status TEXT,response TEXT)')
        db.execute("INSERT INTO calls VALUES('legacy','detail',480,'failed',NULL)")
    with patch('research.lab_import.today',return_value=date(2026,12,14)) as clock, patch(
            'research.lab_import.urllib.request.build_opener') as opener:
        opener.return_value.open.return_value.__enter__.return_value.read.return_value = b'{"code":0}'
        imp = Importer(tmp_path)
        assert imp.usage()['limit_fen'] == 500
        assert not imp.request('detail',NOTE)[1]
        with pytest.raises(ValueError,match='import_budget_exceeded'):
            imp.request('resolve',SHORT)
        assert imp.usage()['reserved_fen'] == 495
        clock.return_value += timedelta(days=1)
        assert imp.usage()['reserved_fen'] == 0 and imp.request('detail',NOTE)[1]
        assert not imp.request('resolve',SHORT)[1]
        clock.return_value += timedelta(days=6)
        assert not imp.request('detail',NOTE)[1]
        assert opener.return_value.open.call_count == 3


def test_blocked_short_link_does_not_spend_when_personal_limit_reached(service):
    lab, redirect, api = service
    for i in range(3):
        generate(lab, 'a', text=TEXT+str(i))
    redirect.return_value = None
    with pytest.raises(ValueError, match='guide_daily_limit'):
        generate(lab, 'a', share=SHORT)
    api.assert_not_called()


def test_shared_note_cache_survives_budget_exhaustion_but_expires(service):
    lab, _, api = service
    with patch('research.mine_imports.today',return_value=date(2026,12,14)) as clock, patch(
            'research.lab_import.today',clock):
        generate(lab,'a',share=SHORT)
        with lab.importer.db() as db:
            db.execute("INSERT INTO calls VALUES('other','detail',480,'failed',NULL,'2026-12-14')")
        generate(lab,'b',share=SHORT)
        with pytest.raises(ValueError, match='import_budget_exceeded'):
            generate(lab,'b',share=URL[:-1]+'9')
        generate(lab,'b',text=TEXT)
        assert api.call_count == 1
        clock.return_value += timedelta(days=7)
        generate(lab,'a',share=SHORT)
        assert api.call_count == 2
        assert sum('submit_nodes' in t for t in lab.ai.client.tools) == 3
