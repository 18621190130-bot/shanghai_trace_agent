"""Replay acquired JustOneAPI details through existing tools; no paid requests."""
import json
from .justone_trial import normalized_detail

class CachedSources:
    def __init__(self, folders):
        self.records={}
        for folder in folders:
            for platform,filename in [('xiaohongshu','xhs_detail.json'),('douyin','douyin_detail.json')]:
                path=folder/filename
                if not path.is_file():continue
                result=normalized_detail(platform,json.loads(path.read_text(encoding='utf-8')))
                for e in result.evidence:
                    self.records[e.source_url]={'platform':platform,'url':e.source_url,'title':'[缓存材料] '+e.text.splitlines()[0][:90],
                        'content':e.text,'coverage':e.extraction,'transport':'justoneapi_cached','published_at':None}
    def call(self,platform,action,**args):
        if action=='search':
            items=[{'url':r['url'],'title':r['title']} for r in self.records.values() if r['platform']==platform]
            return {'status':'ok' if items else 'no_readable_results','items':items,'reason':'cached_evidence_replay_not_new_search'}
        if action=='read':
            record=self.records.get(args.get('url'))
            if record and record['platform']==platform:return {'status':'ok',**record}
            return {'status':'no_readable_content'}
        return {'status':'disabled','items':[]}
