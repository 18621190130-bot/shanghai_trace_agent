"""User-link-only JustOneAPI importer with persistent reservations and local OCR."""
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import io
import ipaddress
import json
import os
import urllib.error
import re
import socket
import sqlite3
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit,urlencode
from PIL import Image
from .justone_trial import NoRedirect
from .providers import ROOT

PRIVATE=ROOT/'data/private/research/import_lab'
ALLOWED={'xhslink.cn','xhslink.com','www.xiaohongshu.com','xiaohongshu.com'}
PRICES={'resolve':15,'detail':15}
DAILY_LIMIT_FEN = 500
CACHE_DAYS = 7
SHANGHAI = timezone(timedelta(hours=8))


def today():
    return datetime.now(SHANGHAI).date()


def guide_input(a):
    share = (a.get('share') or '').strip()
    text = (a.get('text') or '').strip()
    if share and not re.search(r'https?://', share.replace('\\', ''), re.I):
        text = (share + '\n' + text).strip()
        share = ''
    if text and re.fullmatch(r'https?://\S+', text) and not share:
        share, text = text, ''
    return ('' if text else share), text



def extract_link(text):
    text=text.replace('\\:',':').replace('\\/','/')
    text=re.sub(r'\[[^\]\n]*\]\((https?://[^)]+)\)',r'\1',text)
    matches=re.findall(r'https?://[^\s<>"\u3000]+',text)
    for raw in matches:
        raw=raw.rstrip('.,，。！!；;）)~～】]')
        try:
            u=urlsplit(raw)
            if u.hostname in ALLOWED and not u.username and not u.password and not u.port:
                return raw
        except ValueError:pass
    raise ValueError('supported_share_link_not_found')


def resolve_public_share(link):
    # Read a single redirect from a fixed host. Never follow user-controlled locations.
    u=urlsplit(link)
    if u.hostname not in ('xhslink.cn','xhslink.com') or not re.fullmatch(r'/(?:o/)?[A-Za-z0-9_-]+/?',u.path):
        return None
    try:
        with urllib.request.build_opener(NoRedirect).open('https://'+u.hostname+u.path,timeout=6):
            return None
    except urllib.error.HTTPError as response:
        with response:
            if response.code not in (301,302,303,307,308):return None
            target=response.headers.get('Location','')
            if re.match(r'https://(?:www\.)?xiaohongshu\.com/(?:explore|discovery/item)/[a-f0-9]{16,40}(?:[/?#]|$)',target):
                return target
    except OSError:
        pass
    return None


class Importer:
    def __init__(self,root=PRIVATE, *, budget_path=None):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.lock=threading.RLock();self.engine=None
        self.budget_path = Path(budget_path) if budget_path else self.root/'budget.sqlite3'
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS calls(key TEXT PRIMARY KEY,operation TEXT,cost INTEGER,status TEXT,response TEXT,day TEXT)')
            if 'day' not in {r[1] for r in c.execute('PRAGMA table_info(calls)')}:
                # Legacy rows had no timestamps. Charge conservatively on migration day only.
                c.execute('ALTER TABLE calls ADD COLUMN day TEXT')
                c.execute('UPDATE calls SET day=?', (today().isoformat(),))
            c.execute('CREATE TABLE IF NOT EXISTS share_aliases(key TEXT PRIMARY KEY,note TEXT,day TEXT)')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.budget_path,timeout=10)
        try:
            with c:yield c
        finally:c.close()
    def usage(self):
        with self.db() as c:
            rows=c.execute('SELECT operation,cost,status FROM calls WHERE day=?',(today().isoformat(),)).fetchall()
        return {'reserved_fen':sum(x[1] for x in rows),'limit_fen':DAILY_LIMIT_FEN,'calls':[dict(operation=x[0],cost_fen=x[1],status=x[2]) for x in rows]}
    def request(self,operation,value):
        if operation not in PRICES:raise ValueError('operation_not_allowed')
        key=hashlib.sha256((operation+value).encode()).hexdigest()
        with self.lock,self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            day = today()
            cutoff = (day - timedelta(days=CACHE_DAYS)).isoformat()
            c.execute("DELETE FROM calls WHERE day<=? OR (day<? AND status!='ok')", (cutoff,day.isoformat()))
            row=c.execute('SELECT status,response FROM calls WHERE key=?',(key,)).fetchone()
            if row:
                if row[0]=='ok':return json.loads(row[1]),True
                if row[0]=='retryable':raise ValueError('guide_provider_retry')
                raise ValueError('previous_attempt_not_retried')
            spent=c.execute('SELECT coalesce(sum(cost),0) FROM calls WHERE day=?',(day.isoformat(),)).fetchone()[0]
            if spent+PRICES[operation]>DAILY_LIMIT_FEN:raise ValueError('import_budget_exceeded')
            token=os.getenv('JUSTONEAPI_TOKEN','').strip()
            if not token:
                config=ROOT/'data/private/research/justoneapi.json'
                if not config.is_file():raise ValueError('guide_link_unconfigured')
                token=json.loads(config.read_text(encoding='utf-8'))['token']
            c.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)',(key,operation,PRICES[operation],'reserved',None,day.isoformat()));c.commit()
        path,param=('/api/xiaohongshu/share-url-transfer/v1','shareUrl') if operation=='resolve' else ('/api/xiaohongshu/get-note-detail/v1','noteId')
        try:
            req=urllib.request.Request('https://api.justoneapi.com'+path+'?'+urlencode({'token':token,param:value}),headers={'Accept':'application/json','User-Agent':'TraceMate-LinkImport/1.0'})
            with urllib.request.build_opener(NoRedirect).open(req,timeout=120) as r:raw=r.read(8000001)
            if len(raw)>8000000:raise ValueError('response_too_large')
            payload=json.loads(raw)
            safe=json.dumps(payload,ensure_ascii=False).replace(token,'[REDACTED]')
            if str(payload.get('code'))=='301':raise ValueError('guide_provider_retry')
            if payload.get('code')!=0:raise ValueError('provider_code_'+str(payload.get('code')))
            with self.db() as c:c.execute('UPDATE calls SET status=?,response=? WHERE key=? AND day=?',('ok',safe,key,day.isoformat()))
            return json.loads(safe),False
        except Exception as exc:
            retryable=str(exc)=='guide_provider_retry'
            with self.db() as c:c.execute('UPDATE calls SET status=? WHERE key=? AND day=?',('retryable' if retryable else 'failed',key,day.isoformat()))
            if retryable:raise
            raise ValueError('link_import_failed_'+type(exc).__name__) from None
    def resolve(self, share_text, *, allow_paid=True):
        link = extract_link(share_text)
        u = urlsplit(link)
        if u.hostname not in ('xhslink.cn', 'xhslink.com'):
            return self.note_id(link), True
        alias = hashlib.sha256((u.hostname + u.path.rstrip('/')).encode()).hexdigest()
        with self.db() as c:
            c.execute('DELETE FROM share_aliases WHERE day<=?', ((today()-timedelta(days=CACHE_DAYS)).isoformat(),))
            row = c.execute('SELECT note FROM share_aliases WHERE key=?', (alias,)).fetchone()
        if row:
            return row[0], True
        direct = resolve_public_share(link)
        cached = True
        if direct:
            link = direct
        else:
            if not allow_paid:
                raise ValueError('guide_daily_limit')
            payload,cached=self.request('resolve',link)
            def strings(x):
                if isinstance(x,str):yield x
                elif isinstance(x,dict):
                    for v in x.values():yield from strings(v)
                elif isinstance(x,list):
                    for v in x:yield from strings(v)
            urls=[x for x in strings(payload.get('data')) if re.search(r'https://(?:www\.)?xiaohongshu.com/(?:explore|discovery/item)/[a-f0-9]+',x)]
            if not urls:raise ValueError('short_link_response_unrecognized')
            link=urls[0]
        note_id = self.note_id(link)
        with self.db() as c:
            c.execute('INSERT OR REPLACE INTO share_aliases VALUES(?,?,?)', (alias,note_id,today().isoformat()))
        return note_id, cached

    @staticmethod
    def note_id(link):
        u = urlsplit(link)
        match = re.fullmatch(r'/(?:explore|discovery/item)/([a-fA-F0-9]{16,40})/?',u.path)
        if not match or u.hostname not in ('www.xiaohongshu.com','xiaohongshu.com'):
            raise ValueError('note_id_unrecognized')
        return match.group(1).lower()

    def load(self,share_text):
        note_id,cached = self.resolve(share_text)
        try:
            payload,hit=self.request('detail',note_id)
        except ValueError as exc:
            # Retry only an explicit transient provider failure, once per note.
            if str(exc)!='guide_provider_retry':raise
            payload,hit=self.request('detail','https://www.xiaohongshu.com/explore/'+note_id)
        cached &= hit
        data=payload.get('data');notes=[n for group in data if isinstance(group,dict) for n in group.get('note_list',[])] if isinstance(data,list) else []
        note=next((n for n in notes if n.get('id')==note_id),None)
        if not note:raise ValueError('detail_identity_mismatch')
        urls=[]
        for item in (note.get('images_list') or [])[:9]:
            url=item.get('url') or item.get('original')
            if isinstance(url,str):urls.append(url)
        return {'text':note.get('desc',''),'title':note.get('title',''),'source_url':'https://www.xiaohongshu.com/explore/'+note_id,
                'published_at':note.get('time'),'images':urls,'cached':cached,'usage':self.usage()}
    def media(self,url):
        u=urlsplit(url)
        if u.scheme not in ('https','http') or u.username or u.password or u.port:raise ValueError('media_url_forbidden')
        if not any(u.hostname and (u.hostname==h or u.hostname.endswith('.'+h)) for h in ('xhscdn.com','xhsimg.com','rednotecdn.com')):raise ValueError('media_host_forbidden')
        for info in socket.getaddrinfo(u.hostname,443):
            if not ipaddress.ip_address(info[4][0]).is_global:raise ValueError('private_media_host')
        # CDN links are upgraded to HTTPS, never followed to another host.
        req=urllib.request.Request('https://'+u.netloc+u.path+('?' +u.query if u.query else ''),headers={'User-Agent':'TraceMate-LinkImport/1.0'})
        with urllib.request.build_opener(NoRedirect).open(req,timeout=20) as r:data=r.read(10000001)
        return self.image(data)
    def image(self,data):
        if len(data)>10000000:raise ValueError('image_too_large')
        Image.MAX_IMAGE_PIXELS=20000000
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ('PNG','JPEG','WEBP'):raise ValueError('image_format_not_allowed')
            if image.width*image.height>20000000:raise ValueError('image_pixels_exceeded')
            image.load();image=image.convert('RGB');image.thumbnail((2400,2400))
            out=io.BytesIO();image.save(out,'PNG');data=out.getvalue()
        key=hashlib.sha256(data).hexdigest();p=self.root/(key+'.png');p.write_bytes(data)
        return key
    def ocr(self,key):
        if not re.fullmatch('[a-f0-9]{64}',key):raise ValueError('invalid_image_id')
        cache=self.root/(key+'.ocr.json')
        if cache.is_file():return json.loads(cache.read_text(encoding='utf-8'))
        with self.lock:
            if self.engine is None:
                # Optional workspace-local dependency directory; no production environment changes.
                import sys
                local=ROOT/'.runtime/research/ocrdeps'
                if local.is_dir() and str(local) not in sys.path:sys.path.insert(0,str(local))
                from rapidocr import RapidOCR
                self.engine=RapidOCR()
            r=self.engine(str(self.root/(key+'.png')))
        rows=[{'text':str(t),'confidence':float(score),'box':box.tolist()} for t,score,box in zip(r.txts if r.txts is not None else [],r.scores if r.scores is not None else [],r.boxes if r.boxes is not None else [])]
        result={'image_id':key,'lines':rows,'text':'\n'.join(x['text'] for x in rows),'needs_review':any(x['confidence']<.85 for x in rows)}
        cache.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');return result
