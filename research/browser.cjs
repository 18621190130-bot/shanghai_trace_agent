/* Read-only browser bridge. No stealth patches, private APIs or captcha solving. */
const {chromium} = require('playwright');
const path = require('node:path');
const fs = require('node:fs');
const platforms = {
  xiaohongshu: {host:'www.xiaohongshu.com',home:'https://www.xiaohongshu.com/explore',search:q=>'https://www.xiaohongshu.com/search_result?keyword='+encodeURIComponent(q)+'&source=web_explore_feed',
    links:'a[href*="/explore/"],a[href*="/search_result/"]',content:'#detail-desc, .note-content .desc, .note-scroller .desc',title:'#detail-title, .note-content .title',date:'.note-content .date, .bottom-container .date'},
  douyin: {host:'www.douyin.com',home:'https://www.douyin.com/',search:q=>'https://www.douyin.com/search/'+encodeURIComponent(q),
    links:'a[href*="/video/"],a[href*="/note/"]',content:'[data-e2e="video-desc"], [data-e2e="video-detail"] [data-e2e="video-desc"]',title:'h1',date:'[data-e2e="video-create-time"]'}
};
function validUrl(value, platform) {
  try {const u=new URL(value); return u.protocol==='https:' && u.hostname===platforms[platform].host && !u.username && !u.password && !u.port;} catch {return false;}
}
async function main(input) {
  const cfg=platforms[input.platform]; if(!cfg) throw Error('invalid_platform');
  if(!['search','read','login'].includes(input.action)) throw Error('invalid_action');
  if(input.action==='read' && !validUrl(input.url,input.platform)) throw Error('invalid_url');
  const folder=path.join(__dirname,'..','data','private','research','browser',input.platform);
  fs.mkdirSync(folder,{recursive:true});
  const context=await chromium.launchPersistentContext(folder,{channel:process.env.TRACEMATE_RESEARCH_BROWSER || 'msedge',headless:input.action!=='login' && process.env.TRACEMATE_RESEARCH_HEADLESS==='1', viewport:{width:1280,height:900}});
  const stateFile=path.join(folder,'session-state.json');
  if(fs.existsSync(stateFile)){
    const state=JSON.parse(fs.readFileSync(stateFile,'utf8'));
    await context.addCookies(state.cookies||[]);
    await context.addInitScript(origins=>{const origin=origins.find(x=>x.origin===location.origin);if(origin)for(const x of origin.localStorage||[])localStorage.setItem(x.name,x.value);},state.origins||[]);
  }
  const saveState=async()=>{try{const state=await context.storageState();fs.writeFileSync(stateFile,JSON.stringify(state));}catch{}};
  try {
    const page=context.pages()[0] || await context.newPage();
    // Douyin's landing page can be branded 精选; open ordinary search for
    // manual verification so a successful home login is not mistaken for search access.
    const url=input.action==='login'?(input.platform==='douyin'?cfg.search('武康路 citywalk'):cfg.home):input.action==='search'?cfg.search(input.query):input.url;
    await page.goto(url,{waitUntil:'domcontentloaded',timeout:25000});
    if(input.action==='login') {
      console.error('请手动登录或验证，成功后等待2秒再关闭浏览器；会保存会话供后续研究使用。');
      // Chrome may discard session cookies on exit. Save explicit browser state
      // while it is still open, not after the user has closed the last window.
      const timer=setInterval(saveState,1000);
      await new Promise(resolve=>context.on('close',resolve));clearInterval(timer);
      return {status:'login_window_closed'};
    }
    await page.waitForTimeout(4000);
    if(!validUrl(page.url(),input.platform)) return {status:'blocked',reason:'unexpected_redirect',items:[]};
    const body=(await page.locator('body').innerText()).slice(0,35000);
    const verification=/安全验证|完成验证|请完成验证|访问频繁|访问受限|网络环境存在风险|安全限制|验证码中间页/.test(body+' '+await page.title());
    if(verification) return {status:'blocked',reason:'verification_required',items:[],page_title:await page.title(),page_url:page.url()};
    const login=/登录后查看|登录后搜索|登录后即可|登录探索更多|扫码登录|验证码登录/.test(body);
    if(input.action==='search') {
      const links=await page.locator(cfg.links).evaluateAll(nodes=>nodes.map(n=>({url:n.href,title:(n.closest('.note-item')?.querySelector('.title')?.innerText||n.innerText||n.querySelector('img')?.alt||'').trim().slice(0,240)})));
      const unique=new Map();for(const x of links){
        if(!validUrl(x.url,input.platform))continue;
        const u=new URL(x.url);if(!/\/(explore|search_result|video|note)\/[a-zA-Z0-9]+/.test(u.pathname))continue;
        const id=u.pathname.split('/').filter(Boolean).at(-1);
        if(!unique.has(id)||u.searchParams.has('xsec_token'))unique.set(id,x);
      }
      const items=[...unique.values()].slice(0,10);
      return {status:items.length?'ok':login?'login_required':'no_readable_results',items, page_title:await page.title(), login_prompt:login};
    }
    const text=await page.locator(cfg.content).allTextContents();
    const content=[...new Set(text.map(x=>x.trim()).filter(Boolean))].join('\n').slice(0,10000);
    const title=(await page.locator(cfg.title).allTextContents()).join(' ').slice(0,200);
    const published=(await page.locator(cfg.date).allTextContents()).join(' ').slice(0,100);
    return {status:content?'ok':login?'login_required':'no_readable_content',url:page.url(),title,content,published_at:published||null,
      coverage:input.platform==='douyin'?'description_only_no_video_transcription':'visible_text_only_no_image_ocr'};
  } finally {await saveState();await context.close().catch(()=>{});}
}
let raw='';process.stdin.setEncoding('utf8');process.stdin.on('data',x=>raw+=x);
process.stdin.on('end',async()=>{try{console.log(JSON.stringify(await main(JSON.parse(raw))));}catch(e){console.log(JSON.stringify({status:'browser_error',reason:e.name || 'Error',hint:'检查 Node/Playwright、Edge 安装及登录窗口是否已关闭。'}));process.exitCode=1;}});
