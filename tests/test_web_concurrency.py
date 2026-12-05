"""Deterministic races: slow provider work cannot lock out visitors or overwrite trips."""
import concurrent.futures
import copy
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from src.web_app import WebApplication
from src.account_store import AccountError
from src.trip_store import StaleStateConflict
from tests.test_accounts import Mailbox


class WebConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='')
        self.env.start();self.addCleanup(self.env.stop)
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.app=WebApplication(db_path=Path(self.folder.name)/'test.sqlite3',mailer=Mailbox())
        self.addCleanup(self.app.database.conn.close)
        _,self.session=self.app.session()
        self.pool=concurrent.futures.ThreadPoolExecutor(3);self.addCleanup(self.pool.shutdown)

    def generate(self,session=None,walk='city-keeps-stories'):
        session=session or self.session
        return self.app.request_route(session,'generate',{'curated_walk_id':walk},expected_trip_id=session['trip_id'])['trip']

    def slow_generate(self):
        entered=threading.Event();release=threading.Event()
        original=WebApplication.generate
        def delayed(worker,session,body):
            entered.set()
            if not release.wait(10):raise RuntimeError('test release timed out')
            return original(worker,session,body)
        return entered,release,patch.object(WebApplication,'generate',delayed)

    def test_other_visitor_can_save_during_slow_generation(self):
        _,other=self.app.session()
        entered,release,patcher=self.slow_generate()
        with patcher:
            task=self.pool.submit(self.generate)
            try:
                self.assertTrue(entered.wait(3))
                action=self.pool.submit(self.app.account_action,other,'profile',{'nickname':'Other visitor'})
                action.result(timeout=2)
                check=self.pool.submit(lambda:self.app.request(other,lambda:self.app.bootstrap(other)))
                self.assertIsNone(check.result(timeout=2)['trip'])
                self.assertFalse(self.app.database.conn.in_transaction)
            finally:release.set()
            self.assertIsNotNone(task.result(timeout=5)['trip_id'])

    def test_switch_during_generation_discards_old_result(self):
        first=self.generate();second=self.generate(walk='pages-and-spires')
        entered,release,patcher=self.slow_generate()
        with patcher:
            task=self.pool.submit(self.generate)
            try:
                self.assertTrue(entered.wait(3))
                self.app.account_action(self.session,'restore',{'trip_id':first['trip_id']})
            finally:release.set()
            with self.assertRaises(StaleStateConflict):task.result(timeout=5)
        self.assertEqual(self.app.current_trip(self.session)['trip_id'],first['trip_id'])
        self.assertEqual(self.app.database.conn.execute('SELECT count(*) FROM trips').fetchone()[0],2)

    def test_logout_during_generation_cannot_save(self):
        entered,release,patcher=self.slow_generate()
        with patcher:
            task=self.pool.submit(self.generate)
            try:
                self.assertTrue(entered.wait(3))
                self.app.account_action(self.session,'logout',{})
            finally:release.set()
            with self.assertRaises(AccountError):task.result(timeout=5)
        self.assertEqual(self.app.database.conn.execute('SELECT count(*) FROM trips').fetchone()[0],0)

    def test_other_device_switches_away_and_back_still_conflicts(self):
        first=self.generate();second=self.generate(walk='pages-and-spires')
        with self.app.database.transaction() as c:
            token=self.app.accounts._new_session(c,self.session['owner'])
        _,other=self.app.session(token)
        entered,release,patcher=self.slow_generate()
        with patcher:
            task=self.pool.submit(self.generate)
            try:
                self.assertTrue(entered.wait(3))
                self.app.account_action(other,'restore',{'trip_id':first['trip_id']})
                self.app.account_action(other,'restore',{'trip_id':second['trip_id']})
            finally:release.set()
            with self.assertRaises(StaleStateConflict):task.result(timeout=5)
        self.assertEqual(self.app.database.conn.execute('SELECT count(*) FROM trips').fetchone()[0],2)

    def test_two_devices_same_revision_only_one_commit(self):
        trip=self.generate()
        with self.app.database.transaction() as c:
            token=self.app.accounts._new_session(c,self.session['owner'])
        _,other=self.app.session(token)
        barrier=threading.Barrier(2);original=WebApplication.action
        def delayed(worker,session,body):
            barrier.wait(timeout=5)
            return original(worker,session,body)
        body={'action':'start','revision':trip['state_revision']}
        with patch.object(WebApplication,'action',delayed):
            tasks=[self.pool.submit(self.app.request_route,s,'action',body,expected_trip_id=trip['trip_id']) for s in [self.session,other]]
            results=[]
            for task in tasks:
                try:results.append(task.result(timeout=6))
                except StaleStateConflict:results.append('conflict')
        self.assertEqual(results.count('conflict'),1)
        self.assertEqual(self.app.store.get(trip['trip_id']).state_revision,trip['state_revision']+1)

    def test_failed_commit_leaves_database_and_session_unchanged(self):
        first=self.generate()
        stored=self.app.store.get(first['trip_id']).to_dict()
        before=copy.deepcopy({k:v for k,v in self.session.items() if k!='lock'})
        with patch.object(self.app.accounts,'persist',side_effect=RuntimeError('disk failure')):
            with self.assertRaises(RuntimeError):self.generate(walk='pages-and-spires')
        self.assertEqual(self.app.database.conn.execute('SELECT count(*) FROM trips').fetchone()[0],1)
        self.assertEqual({k:v for k,v in self.session.items() if k!='lock'},before)
        self.assertEqual(self.app.store.get(first['trip_id']).to_dict(),stored)


if __name__=='__main__':unittest.main()
