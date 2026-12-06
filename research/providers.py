"""Bounded provider adapters for the local experiment (no production state)."""
import json
import os
from pathlib import Path
import subprocess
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
        if platform not in PLATFORMS or action not in ('search', 'read'):
            raise ValueError('invalid_browser_action')
        if action == 'read' and not valid_source(args.get('url'), platform):
            raise ValueError('invalid_source_url')
        try:
            result = subprocess.run(['node', str(ROOT/'research/browser.cjs')],
                input=json.dumps(dict(platform=platform, action=action, **args)),
                capture_output=True, encoding='utf-8', timeout=40, cwd=ROOT/'research')
            return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {'status': 'browser_error', 'items': [], 'reason': 'browser_unavailable_or_timeout'}


class LocalMCP:
    """Optional local Streamable HTTP MCP; explicit read-only tool allowlist.

    XHS uses xpzouying's names. Douyin tool names match search_videos/get_video_detail.
    URLs are supplied by the operator via environment, never by the LLM.
    """
    ALLOWED = {'xiaohongshu': ('search_feeds', 'get_feed_detail'),
               'douyin': ('search_videos', 'get_video_detail')}

    def __init__(self, platform, endpoint):
        u = urlsplit(endpoint)
        if u.scheme != 'http' or u.hostname not in ('127.0.0.1', 'localhost') or u.username or u.password:
            raise ValueError('MCP must be a local HTTP endpoint')
        self.platform, self.endpoint, self.session = platform, endpoint, None
        self.rpc('initialize', {'protocolVersion':'2024-11-05','capabilities':{},
                 'clientInfo':{'name':'tracemate-research','version':'0.1'}})
        self.rpc('notifications/initialized', {}, notification=True)

    def rpc(self, method, params, notification=False):
        body={'jsonrpc':'2.0','method':method,'params':params}
        if not notification:body['id']=1
        headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if self.session:headers['Mcp-Session-Id']=self.session
        req=urllib.request.Request(self.endpoint,data=json.dumps(body).encode(),headers=headers)
        with urllib.request.urlopen(req,timeout=35) as response:
            self.session=response.headers.get('Mcp-Session-Id') or self.session
            raw=response.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError('MCP response too large')
        if notification:return {}
        text=raw.decode('utf-8')
        payloads=[json.loads(line[5:].strip()) for line in text.splitlines() if line.startswith('data:')]
        payload=next((p for p in payloads if p.get('id')==1),None) if payloads else json.loads(text)
        if not payload or payload.get('error'):raise ValueError('MCP protocol error')
        return payload['result']

    def call_tool(self, name, arguments):
        if name not in self.ALLOWED[self.platform]:raise ValueError('MCP tool forbidden')
        result=self.rpc('tools/call',{'name':name,'arguments':arguments})
        if result.get('isError'):raise ValueError('MCP tool error')
        return result.get('structuredContent') or {'text':'\n'.join(c.get('text','') for c in result.get('content',[]) if c.get('type')=='text')}


class SourceRouter:
    def __init__(self):self.browser=BrowserSource()

    def call(self, platform, action, **args):
        endpoint=os.environ.get('TRACEMATE_RESEARCH_'+platform.upper()+'_MCP')
        if not endpoint:return self.browser.call(platform,action,**args)
        # MCP payloads vary between repositories. Normalize only recognized records;
        # unknown shapes cannot silently become route evidence.
        try:
            client=LocalMCP(platform,endpoint)
            if action=='search':
                name=client.ALLOWED[platform][0]
                raw=client.call_tool(name,{'keyword':args['query']})
            else:
                if not valid_source(args['url'],platform):raise ValueError('invalid_url')
                u=urlsplit(args['url']);identifier=u.path.rstrip('/').split('/')[-1]
                params=({'feed_id':identifier,'xsec_token':parse_qs(u.query).get('xsec_token',[''])[0], 'load_all_comments':False}
                        if platform=='xiaohongshu' else {'aweme_id':identifier})
                raw=client.call_tool(client.ALLOWED[platform][1],params)
            if 'text' in raw:
                try:raw=json.loads(raw['text'])
                except (ValueError, TypeError):return {'status':'mcp_unrecognized_payload','items':[]}
            return normalize_mcp(raw,platform,action,args.get('url'))
        except Exception as exc:
            return {'status':'mcp_error','items':[],'reason':'check_local_server_and_login','error_type':type(exc).__name__}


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
    def complete(self, messages, tools):
        key=os.environ.get('DEEPSEEK_API_KEY','')
        if not key:raise RuntimeError('missing_deepseek_key')
        body={'model':os.environ.get('DEEPSEEK_MODEL','deepseek-flash'), 'messages':messages,
              'tools':tools,'tool_choice':'auto','temperature':0,'max_tokens':3500,
              'thinking':{'type':'disabled'},'stream':False}
        request=urllib.request.Request('https://api.deepseek.com/chat/completions',
            data=json.dumps(body,ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request,timeout=45) as response:raw=response.read(2_000_001)
            if len(raw)>2_000_000:raise ValueError()
            result=json.loads(raw);choice=result['choices'][0]
            if choice.get('finish_reason') not in ('stop','tool_calls'):raise ValueError()
            return choice['message'],result.get('usage',{})
        except Exception as exc:
            raise RuntimeError('llm_request_failed_'+type(exc).__name__) from None
