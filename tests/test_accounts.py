import json
import os
import tempfile
import threading
from contextlib import closing
import unittest
from pathlib import Path
from unittest.mock import patch
from src.account_store import AccountError
from src.web_app import WebApplication
from src.route_entry import RouteEntryService
from src.poi_repository import POIRepository
from src.services.walking_route_service import WalkingRouteService
from src.trip_store import StaleStateConflict


class Mailbox:
    available=True
    def __init__(self):self.messages=[]
    def send(self,email,code):self.messages.append((email,code))


class AccountsTests(unittest.TestCase):
    def setUp(self):
        p=patch.dict(os.environ,AMAP_WEB_SERVICE_KEY='',DEEPSEEK_API_KEY='');p.start();self.addCleanup(p.stop)
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.path=Path(self.folder.name)/'accounts.sqlite3';self.mail=Mailbox();self.apps=[]
        self.app=self.new_app();self.token,self.session=self.app.session()
        self.addCleanup(lambda:[a.database.conn.close() for a in self.apps])
    def new_app(self):
        r=POIRepository();a=WebApplication(repository=r,entry=RouteEntryService(r,walking_service=WalkingRouteService()),db_path=self.path,mailer=self.mail)
        self.apps.append(a);return a
    def generate(self,session=None,walk='city-keeps-stories'):
        s=session or self.session
        return self.app.request(s,lambda:self.app.generate(s,{'curated_walk_id':walk}))['trip']
    def login(self,s,email='guest@example.com'):
        self.app.account_action(s,'request-code',{'email':email})
        return self.app.account_action(s,'verify',{'email':email,'code':self.mail.messages[-1][1]})
    def test_guest_restart_restores_and_keeps_all_generated_history(self):
        first=self.generate();second=self.generate(walk='pages-and-spires')
        fresh=self.new_app();token,s=fresh.session(self.token)
        self.assertEqual(token,self.token);b=fresh.bootstrap(s)
        self.assertIsNone(b['account']['user']);self.assertEqual(b['trip']['trip_id'],second['trip_id'])
        self.assertEqual({h['id'] for h in b['account']['history']},{first['trip_id'],second['trip_id']})
    def test_progress_persists_and_stale_edits_are_rejected(self):
        trip=self.generate();s=self.session
        active=self.app.request(s,lambda:self.app.action(s,{'action':'start','revision':trip['state_revision']}))['trip']
        done=self.app.request(s,lambda:self.app.action(s,{'action':'complete','poi_id':active['active_route']['ordered_pois'][0]['poi_id'],'revision':active['state_revision']}))['trip']
        fresh=self.new_app();_,other=fresh.session(self.token)
        self.assertEqual(fresh.bootstrap(other)['trip']['visited_poi_ids'],done['visited_poi_ids'])
        with self.assertRaises(ValueError):self.app.request(s,lambda:self.app.action(s,{'action':'complete','poi_id':'p21','revision':active['state_revision']}))
    def test_otp_register_rotates_cookie_and_imports_guest_data(self):
        trip=self.generate();self.app.account_action(self.session,'favorite',{'kind':'poi','target':'p13','saved':True})
        self.app.account_action(self.session,'profile',{'nickname':'Shanghai Guest','avatar':'default','signature':'Every street has a story'})
        result=self.login(self.session)
        self.assertNotEqual(result['_cookie'],self.token);self.assertEqual(result['trip']['trip_id'],trip['trip_id'])
        self.assertEqual(result['account']['user']['email'],'guest@example.com');self.assertEqual(len(result['account']['favorites']),1)
        self.assertEqual(result['account']['user']['nickname'],'Shanghai Guest');self.assertEqual(result['account']['user']['avatar'],'default');self.assertEqual(result['account']['user']['signature'],'Every street has a story')
        _,old=self.app.session(self.token);self.assertIsNone(self.app.bootstrap(old)['trip'])
    def test_two_devices_share_routes_and_owner_isolation(self):
        trip=self.generate();r=self.login(self.session);_,one=self.app.session(r['_cookie'])
        self.app.accounts.clock=lambda:__import__('time').time()+61
        _,device=self.app.session();r2=self.login(device);_,two=self.app.session(r2['_cookie'])
        self.assertEqual(self.app.bootstrap(two)['trip']['trip_id'],trip['trip_id'])
        self.app.account_action(two,'favorite',{'kind':'trip','target':trip['trip_id'],'saved':True})
        self.assertEqual(len(self.app.bootstrap(one)['account']['favorites']),1)
        _,stranger=self.app.session()
        for action,body in [('restore',{'trip_id':trip['trip_id']}),('favorite',{'kind':'trip','target':trip['trip_id'],'saved':True})]:
            with self.assertRaises(AccountError):self.app.account_action(stranger,action,body)
    def test_logout_isolates_private_data_and_login_restores_profile(self):
        trip=self.generate();r=self.login(self.session);_,s=self.app.session(r['_cookie'])
        self.app.account_action(s,'profile',{'nickname':'Shanghai Explorer','avatar':'default'})
        r=self.app.account_action(s,'logout',{});self.assertIsNone(r['account']['user']);self.assertEqual(r['account']['history'],[])
        self.app.accounts.clock=lambda:__import__('time').time()+61
        _,guest=self.app.session(r['_cookie']);again=self.login(guest)
        self.assertEqual(again['account']['user']['nickname'],'Shanghai Explorer');self.assertEqual(again['trip']['trip_id'],trip['trip_id'])
    def test_wrong_attempts_commit_and_lock_code_after_five(self):
        self.app.account_action(self.session,'request-code',{'email':'guest@example.com'});code=self.mail.messages[-1][1]
        wrong='000000' if code!='000000' else '111111'
        for _ in range(5):
            with self.assertRaises(AccountError):self.app.account_action(self.session,'verify',{'email':'guest@example.com','code':wrong})
        with self.assertRaises(AccountError):self.app.account_action(self.session,'verify',{'email':'guest@example.com','code':code})
        self.assertEqual(self.app.database.conn.execute('SELECT attempts FROM codes').fetchone()[0],5)
    def test_expiry_rate_limit_and_session_bound_code(self):
        self.app.account_action(self.session,'request-code',{'email':'guest@example.com'});code=self.mail.messages[-1][1]
        with self.assertRaisesRegex(AccountError,'rate_limited'):self.app.account_action(self.session,'request-code',{'email':'guest@example.com'})
        _,other=self.app.session()
        with self.assertRaises(AccountError):self.app.account_action(other,'verify',{'email':'guest@example.com','code':code})
        self.app.accounts.clock=lambda:__import__('time').time()+601
        with self.assertRaises(AccountError):self.app.account_action(self.session,'verify',{'email':'guest@example.com','code':code})
    def test_no_plaintext_code_or_session_token_in_database(self):
        self.app.account_action(self.session,'request-code',{'email':'guest@example.com'});code=self.mail.messages[-1][1]
        dump='\n'.join(self.app.database.conn.iterdump())
        self.assertNotIn(self.token,dump);self.assertNotIn("'"+code+"'",dump)
        self.assertNotIn(code,json.dumps(self.app.bootstrap(self.session)))
    def test_favorites_are_idempotent_and_removable_for_guests(self):
        trip=self.generate()
        for kind,target in [('poi','p13'),('curated','city-keeps-stories'),('trip',trip['trip_id'])]:
            for _ in range(2):self.app.account_action(self.session,'favorite',dict(kind=kind,target=target,saved=True))
        self.assertEqual(len(self.app.bootstrap(self.session)['account']['favorites']),3)
        account=self.app.bootstrap(self.session)['account']
        self.assertEqual(account['stats'],dict(walks=1,saved_routes=2,saved_places=1))
        self.assertEqual(account['favorite_trips'][0]['id'],trip['trip_id'])
        self.app.account_action(self.session,'favorite',dict(kind='poi',target='p13',saved=False))
        self.assertEqual(len(self.app.bootstrap(self.session)['account']['favorites']),2)
        self.assertEqual(self.app.bootstrap(self.session)['account']['stats']['saved_places'],0)
    def test_failed_generation_transaction_preserves_current_history(self):
        old=self.generate()
        with patch.object(self.app.accounts,'attach',side_effect=RuntimeError('fixture failure')):
            with self.assertRaises(RuntimeError):self.generate(walk='pages-and-spires')
        self.app.accounts.sync(self.session)
        self.assertEqual(self.app.bootstrap(self.session)['trip']['trip_id'],old['trip_id'])
        self.assertEqual(len(self.app.bootstrap(self.session)['account']['history']),1)
    def test_restore_does_not_erase_previous_route(self):
        first=self.generate();second=self.generate(walk='pages-and-spires')
        self.app.account_action(self.session,'restore',{'trip_id':first['trip_id']})
        b=self.app.bootstrap(self.session);self.assertEqual(b['trip']['trip_id'],first['trip_id']);self.assertEqual(len(b['account']['history']),2)
    def test_unconfigured_mail_does_not_block_guest_walk(self):
        self.mail.available=False
        with self.assertRaisesRegex(AccountError,'mail_unavailable'):self.app.account_action(self.session,'request-code',{'email':'guest@example.com'})
        self.assertEqual(self.generate()['status'],'PLANNED')
    def test_sqlite_revision_guard_matches_existing_store(self):
        trip=self.generate();a=self.app.store.get(trip['trip_id']);b=self.app.store.get(trip['trip_id'])
        a.start_trip();self.app.store.save(a);b.start_trip()
        with self.assertRaises(StaleStateConflict):self.app.store.save(b)
    def test_malformed_profile_and_header_injection_rejected(self):
        with self.assertRaises(AccountError):self.app.account_action(self.session,'profile',{'nickname':'x','avatar':'<svg>'})
        with self.assertRaises(AccountError):self.app.account_action(self.session,'profile',{'nickname':'x','signature':'x'*121})
        with self.assertRaises(AccountError):self.app.account_action(self.session,'request-code',{'email':'x@example.com\r\nBcc:spy@example.com'})

    def test_profile_signature_survives_restart_and_bad_upload_is_atomic(self):
        self.app.account_action(self.session,'profile',dict(nickname='Guest',avatar='default',signature='  Along the river  '))
        for avatar in ('https://example.com/avatar.jpg','data:image/svg+xml;base64,PHN2Zz4=', 'data:image/jpeg;base64,not-an-image'):
            with self.assertRaises(AccountError):self.app.account_action(self.session,'profile',dict(nickname='Changed',avatar=avatar,signature='discard'))
        fresh=self.new_app();_,session=fresh.session(self.token);profile=fresh.bootstrap(session)['account']['guest_profile']
        self.assertEqual(profile['signature'],'Along the river');self.assertEqual(profile['nickname'],'Guest');self.assertEqual(profile['avatar'],'default')

    def test_existing_profile_schema_migrates_without_losing_identity(self):
        import sqlite3
        from src.account_store import Database
        path=Path(self.folder.name)/'legacy.sqlite3'
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("CREATE TABLE people(id TEXT PRIMARY KEY,email TEXT UNIQUE,nickname TEXT NOT NULL,avatar TEXT NOT NULL DEFAULT 'walk',current_trip TEXT,created REAL NOT NULL)")
            connection.execute("INSERT INTO people VALUES('old','old@example.com','Existing','book','saved-trip',0)");connection.commit()
        database=Database(path)
        try:
            row=database.conn.execute('SELECT * FROM people').fetchone()
            self.assertEqual((row['nickname'],row['avatar'],row['signature'],row['current_trip']),('Existing','default','','saved-trip'))
        finally:database.conn.close()

    def test_slow_smtp_does_not_hold_database_lock(self):
        entered=threading.Event();release=threading.Event();completed=threading.Event();errors=[]
        def send(email,code):
            entered.set();release.wait(5)
        self.mail.send=send
        def mail_request():
            try:self.app.account_action(self.session,'request-code',{'email':'guest@example.com'})
            except Exception as exc:errors.append(exc)
        def visitor():
            try:
                _,guest=self.app.session();self.generate(guest);completed.set()
            except Exception as exc:errors.append(exc)
        sender=threading.Thread(target=mail_request);sender.start()
        try:
            self.assertTrue(entered.wait(2))
            worker=threading.Thread(target=visitor);worker.start()
            self.assertTrue(completed.wait(3),'SMTP blocked another guest from saving a route')
        finally:
            release.set();sender.join(6)
            if 'worker' in locals():worker.join(6)
        self.assertEqual(errors,[])

    def test_failed_email_invalidates_code_without_leaking_provider_error(self):
        with patch.object(self.mail,'send',side_effect=RuntimeError('private credential')):
            with self.assertRaisesRegex(AccountError,'^mail_unavailable$'):
                self.app.account_action(self.session,'request-code',{'email':'guest@example.com'})
        self.assertEqual(self.app.database.conn.execute('SELECT COUNT(*) FROM codes').fetchone()[0],0)
        self.assertEqual(self.generate()['status'],'PLANNED')

    def test_http_rejects_stale_route_from_another_device(self):
        from http.client import HTTPConnection
        from src.asgi_server import ASGIServer as ThreadingHTTPServer
        from web_server import handler_for
        first=self.generate();logged=self.login(self.session);token=logged['_cookie']
        _,one=self.app.session(token)
        self.app.accounts.clock=lambda:__import__('time').time()+61
        _,guest=self.app.session();other_login=self.login(guest);_,two=self.app.session(other_login['_cookie'])
        second=self.generate(two,walk='pages-and-spires')
        self.assertEqual(first['state_revision'],second['state_revision'])
        server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(self.app))
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        def post(body):
            with closing(HTTPConnection('127.0.0.1',server.server_port)) as connection:
                connection.request('POST','/api/trip/action',json.dumps(body),{'Content-Type':'application/json','Cookie':'tm_session='+token})
                response=connection.getresponse();return response.status,json.loads(response.read())
        try:
            body={'action':'start','revision':first['state_revision']}
            for extra in ({},{'expected_current_trip_id':first['trip_id']}):
                status,result=post({**body,**extra});self.assertEqual(status,409);self.assertEqual(result['error'],'stale_state_conflict')
            self.assertEqual(self.app.store.get(second['trip_id']).status,'PLANNED')
            status,result=post({**body,'expected_current_trip_id':second['trip_id']})
            self.assertEqual(status,200);self.assertEqual(result['trip']['trip_id'],second['trip_id'])
            with closing(HTTPConnection('127.0.0.1',server.server_port)) as connection:
                connection.request('GET','/data/private/tracemate.sqlite3');response=connection.getresponse();response.read();self.assertEqual(response.status,404)
        finally:server.shutdown();server.server_close();worker.join()

if __name__=='__main__':unittest.main()
