"""Bounded provider adapters for the local experiment (no production state)."""
import json
import os
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = {'xiaohongshu': 'www.xiaohongshu.com', 'douyin': 'www.douyin.com'}


def valid_source(url, platform):
    try:
        u = urlsplit(url)
        return (platform in PLATFORMS and u.scheme == 'https' and u.hostname == PLATFORMS[platform]
                and not u.username and not u.password and not u.port
                and any(u.path.startswith(p) for p in ('/explore/', '/search_result/', '/video/', '/note/')))
    except (TypeError, ValueError):
        return False


class BrowserSource:
    def call(self, platform, action, **args):
        return {"status":"disabled", "items":[], "reason":"personal_account_automation_retired"}



class LocalMCP:
    """Retired social MCP adapter. No network requests are permitted."""
    ALLOWED = {'xiaohongshu': ('search_feeds', 'get_feed_detail'),
               'douyin': ('search_videos', 'get_video_detail')}

    def __init__(self, platform, endpoint):
        raise ValueError("social_mcp_disabled_pending_authorization")

    def rpc(self, method, params, notification=False):
        raise ValueError("social_mcp_disabled_pending_authorization")

    def call_tool(self, name, arguments):
        if name not in self.ALLOWED[self.platform]:raise ValueError('MCP tool forbidden')
        result=self.rpc('tools/call',{'name':name,'arguments':arguments})
        if result.get('isError'):raise ValueError('MCP tool error')
        return result.get('structuredContent') or {'text':'\n'.join(c.get('text','') for c in result.get('content',[]) if c.get('type')=='text')}


class SourceRouter:
    """Compatibility bridge; provider choice never comes from the model or env."""
    def __init__(self):
        from .data_provider import DisabledProvider
        self.provider = DisabledProvider()

    def call(self, platform, action, **args):
        result = (self.provider.search(args.get('query', ''), 'route')
                  if action == 'search' else self.provider.fetch(args.get('url', '')))
        return {'status': result.status, 'items': [], 'reason': result.reason}



def normalize_mcp(raw,platform,action,url=None):
    data=raw.get('data',raw)
    if not isinstance(data,dict):return {'status':'mcp_unrecognized_payload','items':[]}
    if action=='search':
        rows=data.get('feeds',data.get('aweme_list',[]));items=[]
        for row in rows[:10]:
            identifier=row.get('id') or row.get('aweme_id')
            if not identifier:continue
            if platform=='xiaohongshu':
                from urllib.parse import urlencode
                link=f'https://www.xiaohongshu.com/explore/{identifier}?'+urlencode({'xsec_token':row.get('xsecToken',row.get('xsec_token','')),'xsec_source':'pc_search'})
                title=(row.get('noteCard') or row.get('note_card') or {}).get('displayTitle','')
            else:link=f'https://www.douyin.com/video/{identifier}';title=row.get('desc','')
            if valid_source(link,platform):items.append({'url':link,'title':title[:200]})
        return {'status':'ok' if items else 'no_readable_results','items':items,'transport':'mcp'}
    note=data.get('note',data.get('aweme_detail',{}))
    content=note.get('desc','')
    return {'status':'ok' if content else 'no_readable_content','url':url,
            'title':note.get('title','')[:200],'content':str(content)[:10000],
            'published_at':note.get('time',note.get('create_time')), 'coverage':'mcp_text_only_no_media', 'transport':'mcp'}


class ToolCallingClient:
    @staticmethod
    def request(body):
        key=os.environ.get('DEEPSEEK_API_KEY','')
        if not key:raise RuntimeError('missing_deepseek_key')
        return urllib.request.Request('https://api.deepseek.com/chat/completions',
            data=json.dumps({'model':os.environ.get('DEEPSEEK_MODEL','deepseek-flash'),
                             'thinking':{'type':'disabled'},**body},ensure_ascii=False).encode(),
            headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})

    def complete(self, messages, tools):
        body={'messages':messages,
              'tools':tools,'tool_choice':'auto','temperature':0,'max_tokens':3500,
              'stream':False}
        try:
            with urllib.request.urlopen(self.request(body),timeout=30) as response:raw=response.read(2_000_001)
            if len(raw)>2_000_000:raise ValueError()
            result=json.loads(raw);choice=result['choices'][0]
            if choice.get('finish_reason') not in ('stop','tool_calls'):raise ValueError()
            return choice['message'],result.get('usage',{})
        except Exception as exc:
            raise RuntimeError('llm_request_failed_'+type(exc).__name__) from None

    def stream_reply(self,messages,emit):
        body={'messages':messages,'temperature':0.2,'max_tokens':800,'stream':True,
              'stream_options':{'include_usage':True}}
        chunks=[]
        usage={}
        try:
            with urllib.request.urlopen(self.request(body),timeout=20) as response:
                for line in response:
                    if not line.startswith(b'data:'):continue
                    payload=line[5:].strip()
                    if payload==b'[DONE]':return ''.join(chunks),usage
                    entry=json.loads(payload)
                    if entry.get('usage'):usage=entry['usage']
                    for choice in entry.get('choices',[]):
                        if chunk:=choice.get('delta',{}).get('content'):
                            chunks.append(chunk)
                            emit(chunk)
            raise ValueError('stream_ended_early')
        except Exception as exc:
            raise RuntimeError('llm_stream_failed_'+type(exc).__name__) from None
