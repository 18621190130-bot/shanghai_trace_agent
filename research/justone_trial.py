"""Explicit four-request probe. No browser, retries, redirects or media downloads."""
import json
import time
import urllib.request
import urllib.error
from urllib.parse import urlencode
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PRICES={'xhs_search':20,'xhs_detail':15,'douyin_search':10,'douyin_detail':10}
PATHS={'xhs_search':'/api/xiaohongshu/search-note/v6','xhs_detail':'/api/xiaohongshu/get-note-detail/v1','douyin_search':'/api/douyin/search-video/v4','douyin_detail':'/api/douyin/get-video-detail/v2'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class Trial:
    def __init__(self,root=None):
        self.root=root or ROOT/'data/private/research/justone_trial_20261207'
        self.root.mkdir(parents=True,exist_ok=True)
    def call(self,operation,params):
        if operation not in PATHS:raise ValueError('operation_not_allowed')
        expected='keyword' if operation.endswith('search') else ('noteId' if operation=='xhs_detail' else 'videoId')
        if set(params)!={expected} or not isinstance(params[expected],str) or not params[expected]:raise ValueError('invalid_parameters')
        token=json.loads((ROOT/'data/private/research/justoneapi.json').read_text(encoding='utf-8'))['token']
        # Exclusive reservation survives restart; a failed call cannot silently retry.
        marker=self.root/(operation+'.reserved')
        with marker.open('x',encoding='utf-8') as f:f.write(str(PRICES[operation]))
        start=time.monotonic();out={'operation':operation,'max_cost_fen':PRICES[operation]}
        try:
            req=urllib.request.Request('https://api.justoneapi.com'+PATHS[operation]+'?'+urlencode({'token':token,**params}),headers={'Accept':'application/json','User-Agent':'TraceMate-Research/1.0'})
            with urllib.request.build_opener(NoRedirect).open(req,timeout=120) as r:
                out['http_status']=r.status;raw=r.read(8000001)
            if len(raw)>8000000:raise ValueError('response_too_large')
            payload=json.loads(raw)
            # Remove any echoed credential before saving; never print raw responses.
            payload=json.loads(json.dumps(payload,ensure_ascii=False).replace(token,'[REDACTED]'))
            out['code']=payload.get('code');out['status']='ok' if payload.get('code')==0 else 'api_error'
            (self.root/(operation+'.json')).write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        except Exception as exc:
            out['status']='request_failed';out['error_type']=type(exc).__name__
            if isinstance(exc,urllib.error.HTTPError):out['http_status']=exc.code
        out['seconds']=round(time.monotonic()-start,2)
        (self.root/(operation+'.summary.json')).write_text(json.dumps(out),encoding='utf-8')
        return out


def normalized_detail(platform, payload):
    """Preserve supplied text, never promote captions to transcripts or verified facts."""
    from .data_provider import Evidence, ProviderResult
    if payload.get('code') != 0:
        return ProviderResult('api_error')
    data=payload.get('data')
    if platform=='xiaohongshu':
        notes=[n for group in data if isinstance(group,dict) for n in group.get('note_list',[])] if isinstance(data,list) else []
        n=notes[0] if notes else {}
        identifier=n.get('id','');images=n.get('images_list') or []
        media=tuple({'kind':'image','url':x.get('url') or x.get('original','')} for x in images if isinstance(x,dict))
        url='https://www.xiaohongshu.com/explore/'+identifier
    elif platform=='douyin':
        n=data.get('aweme_detail',{}) if isinstance(data,dict) else {}
        identifier=n.get('aweme_id','')
        media=({'kind':'video_metadata_only','duration_ms':n.get('duration')},) if n.get('video') else ()
        url='https://www.douyin.com/video/'+identifier
    else:raise ValueError('unknown_platform')
    content=n.get('desc','')
    if not identifier or not isinstance(content,str) or not content.strip():return ProviderResult('no_readable_content')
    return ProviderResult('ok',[Evidence(platform+':'+identifier,'justoneapi',content,url,
        'note_body' if platform=='xiaohongshu' else 'video_description_not_transcript',
        'user_confirmed_project_use_20261207',media)])
