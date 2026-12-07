"""User-link-only JustOneAPI importer with persistent reservations and local OCR."""
import base64
from contextlib import contextmanager
import hashlib
import io
import ipaddress
import json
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


def extract_link(text):
    text=text.replace('\\:',':').replace('\\/','/')
    matches=re.findall(r'https?://[^\s<>"\u3000]+',text)
    for raw in matches:
        raw=raw.rstrip('.,，。！!；;）)~～')
        try:
            u=urlsplit(raw)
            if u.hostname in ALLOWED and not u.username and not u.password and not u.port:
                return raw
        except ValueError:pass
    raise ValueError('supported_share_link_not_found')


class Importer:
    def __init__(self,root=PRIVATE):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.lock=threading.RLock();self.engine=None
        with self.db() as c:c.execute('CREATE TABLE IF NOT EXISTS calls(key TEXT PRIMARY KEY,operation TEXT,cost INTEGER,status TEXT,response TEXT)')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.root/'budget.sqlite3',timeout=10)
        try:
            with c:yield c
        finally:c.close()
    def usage(self):
        with self.db() as c:
            rows=c.execute('SELECT operation,cost,status FROM calls').fetchall()
        return {'reserved_fen':sum(x[1] for x in rows),'limit_fen':100,'calls':[dict(operation=x[0],cost_fen=x[1],status=x[2]) for x in rows]}
    def request(self,operation,value):
        if operation not in PRICES:raise ValueError('operation_not_allowed')
        key=hashlib.sha256((operation+value).encode()).hexdigest()
        with self.lock,self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT status,response FROM calls WHERE key=?',(key,)).fetchone()
            if row:
                if row[0]=='ok':return json.loads(row[1]),True
                raise ValueError('previous_attempt_not_retried')
            spent=c.execute('SELECT coalesce(sum(cost),0) FROM calls').fetchone()[0]
            if spent+PRICES[operation]>100:raise ValueError('import_budget_exceeded')
            token=json.loads((ROOT/'data/private/research/justoneapi.json').read_text(encoding='utf-8'))['token']
            c.execute('INSERT INTO calls VALUES(?,?,?,?,?)',(key,operation,PRICES[operation],'reserved',None));c.commit()
        path,param=('/api/xiaohongshu/share-url-transfer/v1','shareUrl') if operation=='resolve' else ('/api/xiaohongshu/get-note-detail/v1','noteId')
        try:
            req=urllib.request.Request('https://api.justoneapi.com'+path+'?'+urlencode({'token':token,param:value}),headers={'Accept':'application/json','User-Agent':'TraceMate-LinkImport/1.0'})
            with urllib.request.build_opener(NoRedirect).open(req,timeout=120) as r:raw=r.read(8000001)
            if len(raw)>8000000:raise ValueError('response_too_large')
            payload=json.loads(raw)
            safe=json.dumps(payload,ensure_ascii=False).replace(token,'[REDACTED]')
            if payload.get('code')!=0:raise ValueError('provider_code_'+str(payload.get('code')))
            with self.db() as c:c.execute('UPDATE calls SET status=?,response=? WHERE key=?',('ok',safe,key))
            return json.loads(safe),False
        except Exception as exc:
            with self.db() as c:c.execute('UPDATE calls SET status=? WHERE key=?',('failed',key))
            raise ValueError('link_import_failed_'+type(exc).__name__) from None
    def load(self,share_text):
        link=extract_link(share_text);u=urlsplit(link);cached=True
        if u.hostname in ('xhslink.cn','xhslink.com'):
            payload,hit=self.request('resolve',link);cached &= hit
            def strings(x):
                if isinstance(x,str):yield x
                elif isinstance(x,dict):
                    for v in x.values():yield from strings(v)
                elif isinstance(x,list):
                    for v in x:yield from strings(v)
            urls=[x for x in strings(payload.get('data')) if re.search(r'https://(?:www\.)?xiaohongshu.com/(?:explore|discovery/item)/[a-f0-9]+',x)]
            if not urls:raise ValueError('short_link_response_unrecognized')
            link=urls[0]
        match=re.search(r'/(?:explore|discovery/item)/([a-f0-9]{16,40})',link)
        if not match:raise ValueError('note_id_unrecognized')
        payload,hit=self.request('detail',match.group(1));cached &= hit
        data=payload.get('data');notes=[n for group in data if isinstance(group,dict) for n in group.get('note_list',[])] if isinstance(data,list) else []
        note=next((n for n in notes if n.get('id')==match.group(1)),None)
        if not note:raise ValueError('detail_identity_mismatch')
        urls=[]
        for item in (note.get('images_list') or [])[:9]:
            url=item.get('url') or item.get('original')
            if isinstance(url,str):urls.append(url)
        return {'text':note.get('desc',''),'title':note.get('title',''),'source_url':'https://www.xiaohongshu.com/explore/'+match.group(1),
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
