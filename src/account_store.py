"""SQLite persistence for identities, sessions, trips and favorites. No plaintext OTPs."""
import hashlib
import base64
import binascii
import hmac
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from .trip_store import InMemoryTripStore, StaleStateConflict
from .trip_state import TripState


class AccountError(ValueError):
    pass


class Database:
    def __init__(self, path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        self.path=path
        self.lock=threading.RLock();self.depth=0
        self.conn=sqlite3.connect(path,check_same_thread=False,isolation_level=None,timeout=15)
        self.conn.row_factory=sqlite3.Row
        self.conn.executescript('''PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY,email TEXT UNIQUE,nickname TEXT NOT NULL,
          avatar TEXT NOT NULL DEFAULT 'default',signature TEXT NOT NULL DEFAULT '',current_trip TEXT,created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES people(id),expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS trips(id TEXT PRIMARY KEY,owner TEXT REFERENCES people(id),payload TEXT NOT NULL,
          revision INTEGER NOT NULL,curated_id TEXT,extras TEXT NOT NULL DEFAULT '{}',updated REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS trips_owner ON trips(owner,updated DESC);
        CREATE TABLE IF NOT EXISTS favorites(owner TEXT NOT NULL REFERENCES people(id),kind TEXT NOT NULL,target TEXT NOT NULL,
          created REAL NOT NULL,PRIMARY KEY(owner,kind,target));
        CREATE TABLE IF NOT EXISTS walk_records(id TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES people(id),
          kind TEXT NOT NULL,payload TEXT NOT NULL,archived REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS walk_records_owner ON walk_records(owner,archived DESC);
        CREATE TABLE IF NOT EXISTS codes(email TEXT NOT NULL,session_hash TEXT NOT NULL,salt TEXT NOT NULL,digest TEXT NOT NULL,
          expires REAL NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(email,session_hash));
        CREATE TABLE IF NOT EXISTS sends(email TEXT NOT NULL,session_hash TEXT NOT NULL,ip TEXT NOT NULL,created REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS sends_time ON sends(created);
        ''')
        if 'mine_task' not in {r['name'] for r in self.conn.execute('PRAGMA table_info(people)')}:
            self.conn.execute('ALTER TABLE people ADD COLUMN mine_task TEXT')
        if 'signature' not in {r['name'] for r in self.conn.execute('PRAGMA table_info(people)')}:
            self.conn.execute("ALTER TABLE people ADD COLUMN signature TEXT NOT NULL DEFAULT ''")
        if 'settlement_id' not in {r['name'] for r in self.conn.execute('PRAGMA table_info(people)')}:
            self.conn.execute('ALTER TABLE people ADD COLUMN settlement_id TEXT')
        self.conn.execute("UPDATE people SET avatar='default' WHERE avatar IN ('walk','leaf','river','book','art','sun','coffee','city')")
        self.conn.execute('PRAGMA user_version=3')

    @contextmanager
    def transaction(self):
        with self.lock:
            outer=self.depth==0
            if outer:self.conn.execute('BEGIN IMMEDIATE')
            self.depth+=1
            try:
                yield self.conn
                if outer:self.conn.execute('COMMIT')
            except BaseException:
                if outer:self.conn.execute('ROLLBACK')
                raise
            finally:self.depth-=1


class SQLiteTripStore:
    def __init__(self,db):self.db=db
    def create(self,trip):
        raw=TripState.from_dict(trip.to_dict()).to_dict()
        with self.db.transaction() as c:
            c.execute('INSERT INTO trips(id,payload,revision,updated) VALUES(?,?,?,?)',
                      (trip.trip_id,json.dumps(raw,ensure_ascii=False),trip.state_revision,time.time()))
    def get(self,trip_id):
        with self.db.lock:
            row=self.db.conn.execute('SELECT payload FROM trips WHERE id=?',(trip_id,)).fetchone()
            if row is None:raise KeyError('no_trip')
            trip=TripState.from_dict(json.loads(row['payload']));trip._loaded_revision=trip.state_revision
            return trip
    def save(self,trip):return self.save_if_revision(trip,getattr(trip,'_loaded_revision',trip.state_revision))
    def save_if_revision(self,trip,expected_revision):
        with self.db.transaction() as c:
            # Retain the shared append-only history and immutable-snapshot checks.
            validator=InMemoryTripStore();validator.create(self.get(trip.trip_id))
            validator.save_if_revision(trip,expected_revision)
            count=c.execute('UPDATE trips SET payload=?,revision=?,updated=? WHERE id=? AND revision=?',
                (json.dumps(trip.to_dict(),ensure_ascii=False),trip.state_revision,time.time(),trip.trip_id,expected_revision)).rowcount
            if count!=1:raise StaleStateConflict('stale_state_conflict')
    def delete(self,trip_id):
        with self.db.transaction() as c:c.execute('DELETE FROM trips WHERE id=?',(trip_id,))


class SMTPMailer:
    @property
    def available(self):return bool(os.environ.get('TRACEMATE_SMTP_HOST') and os.environ.get('TRACEMATE_SMTP_FROM'))
    def send(self,email,code):
        if not self.available:raise AccountError('mail_unavailable')
        message=EmailMessage();message['Subject']='TraceMate 登录验证码 / Sign-in code'
        message['From']=os.environ['TRACEMATE_SMTP_FROM'];message['To']=email
        message.set_content(f'TraceMate 验证码 / Your sign-in code: {code}\n\n10 分钟内有效，仅可使用一次。\nValid for 10 minutes, one use only.\n如非本人操作，请忽略此邮件。If you did not request this, ignore this email.')
        try:
            host=os.environ['TRACEMATE_SMTP_HOST'];port=int(os.environ.get('TRACEMATE_SMTP_PORT','465'))
            tls=ssl.create_default_context()
            factory=smtplib.SMTP_SSL if port==465 else smtplib.SMTP
            options={'context':tls} if port==465 else {}
            with factory(host,port,timeout=15,**options) as smtp:
                if port!=465:smtp.starttls(context=tls)
                if os.environ.get('TRACEMATE_SMTP_USER'):
                    smtp.login(os.environ['TRACEMATE_SMTP_USER'],os.environ.get('TRACEMATE_SMTP_PASSWORD',''))
                smtp.send_message(message)
        except Exception:raise AccountError('mail_unavailable') from None


class Accounts:
    @staticmethod
    def valid_avatar(value):
        if value=='default':return True
        if not isinstance(value,str) or not value.startswith('data:image/jpeg;base64,') or len(value)>131100:return False
        try:raw=base64.b64decode(value.split(',',1)[1],validate=True)
        except (ValueError,binascii.Error):return False
        if len(raw)>98304 or not raw.startswith(b'\xff\xd8') or not raw.endswith(b'\xff\xd9'):return False
        # Only bounded raster JPEGs; reject external URLs, SVG and oversized dimensions.
        offset=2
        while offset+4<=len(raw):
            if raw[offset]!=255:return False
            marker=raw[offset+1];offset+=2
            if marker==255:offset-=1;continue
            size=int.from_bytes(raw[offset:offset+2],'big')
            if size<2 or offset+size>len(raw):return False
            if marker in (192,193,194):
                if size<8 or raw[offset+2]!=8:return False
                height=int.from_bytes(raw[offset+3:offset+5],'big');width=int.from_bytes(raw[offset+5:offset+7],'big')
                return 0<width<=512 and 0<height<=512
            if marker==218:return False
            offset+=size
        return False
    def __init__(self,db,mailer=None,clock=time.time):
        self.db=db;self.mailer=mailer or SMTPMailer();self.clock=clock
        self.shanghai_now=None
    @staticmethod
    def token_hash(token):return hashlib.sha256(token.encode()).hexdigest()
    @staticmethod
    def email(value):
        if not isinstance(value,str) or len(value)>254 or not re.fullmatch(r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',value.strip()):
            raise AccountError('invalid_email')
        return value.strip().lower()
    @staticmethod
    def digest(code,salt):return hashlib.pbkdf2_hmac('sha256',code.encode(),bytes.fromhex(salt),120000).hex()
    def _new_session(self,c,owner):
        token=secrets.token_urlsafe(32)
        c.execute('INSERT INTO sessions VALUES(?,?,?)',(self.token_hash(token),owner,self.clock()+90*86400))
        return token
    def session(self,token=None):
        with self.db.transaction() as c:
            key=self.token_hash(token) if isinstance(token,str) else ''
            row=c.execute('SELECT owner FROM sessions WHERE token_hash=? AND expires>?',(key,self.clock())).fetchone()
            if row:
                owner=row['owner'];c.execute('UPDATE sessions SET expires=? WHERE token_hash=?',(self.clock()+90*86400,key))
            else:
                owner=secrets.token_hex(16)
                c.execute("INSERT INTO people(id,nickname,avatar,created) VALUES(?,?,'default',?)",(owner,'City Walker',self.clock()))
                token=self._new_session(c,owner)
            return token,owner
    def sync(self,session):
        c=self.db.conn;owner=session['owner']
        if not c.execute('SELECT 1 FROM sessions WHERE token_hash=? AND owner=? AND expires>?',
                         (session['token_hash'],owner,self.clock())).fetchone():raise AccountError('session_expired')
        row=c.execute('SELECT current_trip,mine_task,settlement_id FROM people WHERE id=?',(owner,)).fetchone()
        session['trip_id']=row['current_trip'];session['mine_task']=row['mine_task']
        session['settlement_id']=row['settlement_id']
        session['curated_walk_id']=None;session['change_history']=[]
        if session['trip_id']:
            trip=c.execute('SELECT curated_id,extras FROM trips WHERE id=? AND owner=?',(session['trip_id'],owner)).fetchone()
            if trip is None:raise AccountError('not_found')
            session['curated_walk_id']=trip['curated_id'];session.update(json.loads(trip['extras']))
    def persist(self,session):
        if session.get('trip_id'):
            self.db.conn.execute('UPDATE trips SET extras=? WHERE id=? AND owner=?',
                (json.dumps({'change_history':session.get('change_history',[])},ensure_ascii=False),session['trip_id'],session['owner']))
    def attach(self,session,trip_id,curated_id):
        c=self.db.conn;c.execute('UPDATE trips SET owner=?,curated_id=? WHERE id=?',(session['owner'],curated_id,trip_id))
        c.execute('UPDATE people SET current_trip=?,mine_task=NULL,settlement_id=NULL WHERE id=?',(trip_id,session['owner']))
        session.update(trip_id=trip_id,mine_task=None,settlement_id=None)

    def walk_record(self,session,record_id):
        row=self.db.conn.execute('SELECT payload FROM walk_records WHERE id=? AND owner=?',
                                 (record_id,session['owner'])).fetchone()
        return json.loads(row['payload']) if row else None

    def selected_record(self,session):
        return self.walk_record(session,session['settlement_id']) if session.get('settlement_id') else None

    def select_record(self,session,record_id):
        record=self.walk_record(session,record_id)
        if not record:raise AccountError('not_found')
        self.db.conn.execute('UPDATE people SET settlement_id=? WHERE id=?',(record_id,session['owner']))
        session['settlement_id']=record_id
        return record

    def resume_current(self,session):
        self.db.conn.execute('UPDATE people SET settlement_id=NULL WHERE id=?',(session['owner'],))
        session['settlement_id']=None

    def archive_walk(self,session,record,*,clear_trip=None,clear_mine=None,select=True):
        """Persist a final record and release only the matching active pointer.

        Runs in the same account transaction as Classic completion. Retrying
        cannot duplicate or rewrite a historical record.
        """
        c=self.db.conn;owner=session['owner'];rid=record['id']
        c.execute('INSERT OR IGNORE INTO walk_records VALUES(?,?,?,?,?)',
                  (rid,owner,record['kind'],json.dumps(record,ensure_ascii=False),self.clock()))
        saved=self.walk_record(session,rid)
        if not saved:raise AccountError('not_found')
        if clear_trip:
            c.execute('UPDATE people SET current_trip=NULL WHERE id=? AND current_trip=?',(owner,clear_trip))
            if session.get('trip_id')==clear_trip:session['trip_id']=None
        if clear_mine:
            c.execute('UPDATE people SET mine_task=NULL WHERE id=? AND mine_task=?',(owner,clear_mine))
            if session.get('mine_task')==clear_mine:session['mine_task']=None
        if select:self.select_record(session,rid)
        return saved

    def reconcile_terminal_trip(self,session):
        """Migrate an old terminal Classic pointer without losing its history."""
        if not session.get('trip_id'):return
        from .walk_records import TERMINAL,trip_record
        with self.db.transaction():
            trip=self.db.conn.execute('SELECT payload,curated_id FROM trips WHERE id=? AND owner=?',
                                     (session['trip_id'],session['owner'])).fetchone()
            if not trip:return
            data=json.loads(trip['payload'])
            if data['status'] not in TERMINAL:return
            if trip['curated_id']:data['curated_walk_id']=trip['curated_id']
            self.archive_walk(session,trip_record(data),clear_trip=data['trip_id'],select=not session.get('settlement_id'))

    def extra_walk_history(self,session):
        from .walk_records import summary
        return [summary(json.loads(r['payload'])) for r in self.db.conn.execute(
            "SELECT payload FROM walk_records WHERE owner=? AND kind!='classic' ORDER BY archived DESC LIMIT 200",
            (session['owner'],))]
    def request_code(self,session,body,ip):
        email=self.email(body.get('email'));key=session['token_hash'];now=self.clock()
        if not self.mailer.available:raise AccountError('mail_unavailable')
        with self.db.transaction() as c:
            self.sync(session)
            c.execute('DELETE FROM sends WHERE created<?',(now-86400,))
            c.execute('DELETE FROM codes WHERE expires<?',(now,))
            recent=c.execute('SELECT COUNT(*) n,MAX(created) latest FROM sends WHERE email=? AND created>?',(email,now-3600)).fetchone()
            total=c.execute('SELECT COUNT(*) FROM sends WHERE (session_hash=? OR ip=?) AND created>?',(key,ip,now-3600)).fetchone()[0]
            if recent['n']>=5 or (recent['latest'] and now-recent['latest']<60) or total>=10:raise AccountError('code_rate_limited')
            code=f'{secrets.randbelow(1000000):06d}';salt=secrets.token_hex(16)
            c.execute('INSERT OR REPLACE INTO codes VALUES(?,?,?,?,?,0)',(email,key,salt,self.digest(code,salt),now+600))
            c.execute('INSERT INTO sends VALUES(?,?,?,?)',(email,key,ip,now))
        # Reserve the rate limit first, then release SQLite while SMTP is waiting.
        # A slow mail server must not block another visitor's route persistence.
        try:self.mailer.send(email,code)
        except Exception:
            with self.db.transaction() as c:
                c.execute('DELETE FROM codes WHERE email=? AND session_hash=? AND salt=?',(email,key,salt))
            raise AccountError('mail_unavailable') from None
        return {'sent':True,'retry_after':60}
    def verify(self,session,body):
        email=self.email(body.get('email'));code=body.get('code','');key=session['token_hash'];now=self.clock()
        if not isinstance(code,str) or not re.fullmatch(r'\d{6}',code):raise AccountError('invalid_code')
        # Failed attempt counters commit even when verification returns an error.
        with self.db.transaction() as c:
            self.sync(session)
            row=c.execute('SELECT * FROM codes WHERE email=? AND session_hash=?',(email,key)).fetchone()
            valid=bool(row and row['expires']>now and row['attempts']<5)
            if valid:
                c.execute('UPDATE codes SET attempts=attempts+1 WHERE email=? AND session_hash=?',(email,key))
                valid=hmac.compare_digest(row['digest'],self.digest(code,row['salt']))
            if valid:
                c.execute('DELETE FROM codes WHERE email=? AND session_hash=?',(email,key))
                user=c.execute('SELECT id FROM people WHERE email=?',(email,)).fetchone()
                owner=user['id'] if user else secrets.token_hex(16)
                if not user:c.execute("INSERT INTO people(id,email,nickname,avatar,created) VALUES(?,?,?,'default',?)",(owner,email,'City Walker',now))
                guest=c.execute('SELECT * FROM people WHERE id=?',(session['owner'],)).fetchone()
                if guest['email'] is None:
                    if not user:c.execute('UPDATE people SET nickname=?,avatar=?,signature=? WHERE id=?',(guest['nickname'],guest['avatar'],guest['signature'],owner))
                    c.execute('UPDATE trips SET owner=? WHERE owner=?',(owner,session['owner']))
                    c.execute('UPDATE walk_records SET owner=? WHERE owner=?',(owner,session['owner']))
                    c.execute('INSERT OR IGNORE INTO favorites SELECT ?,kind,target,created FROM favorites WHERE owner=?',(owner,session['owner']))
                    c.execute('DELETE FROM favorites WHERE owner=?',(session['owner'],))
                    if guest['current_trip']:c.execute('UPDATE people SET current_trip=?,mine_task=NULL,settlement_id=NULL WHERE id=?',(guest['current_trip'],owner))
                    elif guest['settlement_id']:c.execute('UPDATE people SET settlement_id=? WHERE id=?',(guest['settlement_id'],owner))
                    # Retire every session belonging to the transferred guest identity.
                    c.execute('DELETE FROM sessions WHERE owner=?',(session['owner'],))
                    c.execute('UPDATE people SET current_trip=NULL,settlement_id=NULL WHERE id=?',(session['owner'],))
                else:c.execute('DELETE FROM sessions WHERE token_hash=?',(key,))
                token=self._new_session(c,owner)
        if not valid:raise AccountError('invalid_code')
        return token
    def logout(self,session):
        with self.db.transaction() as c:c.execute('DELETE FROM sessions WHERE token_hash=?',(session['token_hash'],))
        return self.session()[0]
    def profile(self,session,body):
        previous=self.db.conn.execute('SELECT avatar,signature FROM people WHERE id=?',(session['owner'],)).fetchone()
        name=body.get('nickname');avatar=body.get('avatar',previous['avatar']);signature=body.get('signature',previous['signature'])
        if not isinstance(name,str) or not 1<=len(name.strip())<=40 or any(ord(x)<32 for x in name):raise AccountError('invalid_profile')
        if not self.valid_avatar(avatar):raise AccountError('invalid_avatar')
        if not isinstance(signature,str) or len(signature)>120 or any(ord(x)<32 for x in signature):raise AccountError('invalid_signature')
        self.db.conn.execute('UPDATE people SET nickname=?,avatar=?,signature=? WHERE id=?',(name.strip(),avatar,signature.strip(),session['owner']))
    def view(self,session):
        c=self.db.conn;owner=session['owner'];user=dict(c.execute('SELECT email,nickname,avatar,signature FROM people WHERE id=?',(owner,)).fetchone())
        def summary(row):
            p=json.loads(row['payload']);result=dict(id=row['id'],status=p['status'],updated_at=p['updated_at'],
                created_at=p['created_at'],stops=[s['poi_id'] for s in p['active_route']['ordered_pois']],
                visited=len(p['visited_poi_ids']),curated_id=row['curated_id'])
            if record:=self.walk_record(session,'trip:'+row['id']):
                stops=record['route_snapshot']['stops']
                result.update(record_id=record['id'],stops=[s.get('classic_id') or s['id'] for s in stops],
                    route_names=[{'zh':s['name_zh'],'en':s['name_en']} for s in stops],
                    visited=record['visited_count'],elapsed_seconds=record['elapsed_seconds'])
            return result
        history=[summary(row) for row in c.execute('SELECT id,payload,curated_id FROM trips WHERE owner=? ORDER BY updated DESC LIMIT 200',(owner,))]
        favorite_trips=[summary(row) for row in c.execute("SELECT t.id,t.payload,t.curated_id FROM trips t JOIN favorites f ON f.owner=t.owner AND f.target=t.id AND f.kind='trip' WHERE t.owner=? ORDER BY f.created DESC",(owner,))]
        favorites=[dict(r) for r in c.execute('SELECT kind,target FROM favorites WHERE owner=? ORDER BY created DESC',(owner,))]
        favorite_now=self.shanghai_now.saved_cards(f['target'] for f in favorites if f['kind']=='shanghai_now') if self.shanghai_now else []
        stats=dict(walks=c.execute('SELECT COUNT(*) FROM trips WHERE owner=?',(owner,)).fetchone()[0],
                   saved_routes=sum(f['kind']!='poi' for f in favorites),saved_places=sum(f['kind']=='poi' for f in favorites))
        return dict(user=user if user['email'] else None,guest_profile=user,history=history,favorites=favorites,
                    stats=stats,favorite_trips=favorite_trips,favorite_now=favorite_now,
                    mail_available=self.mailer.available,current_trip_id=session.get('trip_id'),
                    current_mine_task=session.get('mine_task'),history_limit=200)
    def favorite(self,session,body,app):
        kind=body.get('kind');target=body.get('target');saved=body.get('saved')
        if not isinstance(target,str) or type(saved) is not bool:raise AccountError('invalid_input')
        if kind=='poi':valid=any(p['id']==target for p in app.catalogue)
        elif kind=='curated':valid=target in app.curated.plans
        elif kind=='shanghai_now':valid=bool(app.shanghai_now and app.shanghai_now.rows(target))
        elif kind=='trip':valid=bool(self.db.conn.execute('SELECT 1 FROM trips WHERE id=? AND owner=?',(target,session['owner'])).fetchone())
        else:valid=False
        if not valid:raise AccountError('not_found')
        self.set_favorite(session,kind,target,saved)

    def set_favorite(self,session,kind,target,saved):
        if saved:self.db.conn.execute('INSERT OR IGNORE INTO favorites VALUES(?,?,?,?)',(session['owner'],kind,target,self.clock()))
        else:self.db.conn.execute('DELETE FROM favorites WHERE owner=? AND kind=? AND target=?',(session['owner'],kind,target))
    def restore(self,session,body):
        trip_id=body.get('trip_id')
        trip=self.db.conn.execute('SELECT payload,curated_id FROM trips WHERE id=? AND owner=?',(trip_id,session['owner'])).fetchone() if isinstance(trip_id,str) else None
        if not trip:raise AccountError('not_found')
        from .walk_records import TERMINAL,trip_record
        data=json.loads(trip['payload'])
        if data['status'] in TERMINAL:
            if trip['curated_id']:data['curated_walk_id']=trip['curated_id']
            self.archive_walk(session,trip_record(data),clear_trip=trip_id)
        else:self.db.conn.execute('UPDATE people SET current_trip=?,mine_task=NULL,settlement_id=NULL WHERE id=?',(trip_id,session['owner']))
        session['pending']=None;session['setup_questions']=[];self.sync(session)
