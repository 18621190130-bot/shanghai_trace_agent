"""Offline checks for first visit, saved language and Chinese editorial layouts."""
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(AMAP_WEB_SERVICE_KEY="", AMAP_API_KEY="", DEEPSEEK_API_KEY="", AMAP_JS_API_KEY="", AMAP_JS_SECURITY_CODE="")

from research.shanghai_now.events import SHANGHAI
from src.asgi_server import ASGIServer
from src.fastapi_app import create_app
from src.web_app import WebApplication


CODE = r"""
const {chromium}=require('./research/node_modules/playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PREVIEW_BROWSER||'chrome',headless:true});
 try{

  const base=process.env.CURATED_URL,errors=[];
  const content=require('./frontend/content.json');
  for(const width of [390,320,375,430,440,1440]){
   const height=width===320?568:width===1440?950:800;
   const p=await browser.newPage({viewport:{width,height},isMobile:width<761,hasTouch:width<761,reducedMotion:'reduce'});
   p.setDefaultTimeout(7000);
   p.on('pageerror',e=>{errors.push(e.message);console.error(e.message)});
   await p.route('https://**/*',r=>r.abort());
   await p.clock.setFixedTime(new Date('2026-12-12T09:00:00Z'));
   const check=async name=>{
    await p.waitForTimeout(100);
    if(width===390||width===1440)await p.screenshot({path:'.runtime/zh/'+width+'-'+name+'.png'});
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,width+' '+name);
   };
   await p.goto(base);
   await p.waitForSelector('#shanghai-now .story-card');
   assert.equal(await p.locator('html').getAttribute('lang'),'en');
   assert.match(await p.title(),/Shanghai/);
   await check('home-en');
   await p.goto(base+'/#plan');
   await p.waitForSelector('.mode-featured');
   await check('plan-en');
   await p.goto(base+'/#home');
   await p.locator('[data-action=language]').click();
   await p.waitForSelector('html[lang="zh-CN"] .story-card');
   await p.waitForFunction(()=>[...document.querySelectorAll('.journal-photo img,.orbit-card img')].slice(0,2).every(img=>img.naturalWidth&&img.fetchPriority==='high'));
   assert.equal(await p.evaluate(()=>performance.getEntriesByType('resource').some(r=>r.name.includes('/assets/hero/')&&r.name.endsWith('.jpg'))),false);
   assert.match(await p.title(),/上海/);
   await check('home');
   const nav=p.locator('.site-header nav a:visible span:visible');
   assert.deepEqual(await nav.allTextContents(),['探索','规划','路线','我的']);
   const headline=p.locator('.hero h1:visible,.journal-heading h1:visible');
   assert.equal(await headline.textContent(),'上海，不止一种走法');
   assert.equal(await p.locator('.journal-kicker,.hero-copy .eyebrow').count(),0);
   await p.goto(base+'/#explore');
   await p.waitForSelector('.gallery-heading h1');
   assert.equal(await p.locator('.gallery-heading').innerText(),'节点图鉴');
   await check('explore');
   await p.goto(base+'/#home');
   await p.waitForSelector('#shanghai-now .story-card');
   if(width<761)assert.ok(await p.evaluate(()=>document.querySelector('.journal-cover .story-down').getBoundingClientRect().bottom<=document.querySelector('.site-header nav').getBoundingClientRect().top+1));
   const cards=p.locator('.story-card');
   assert.equal(await cards.count(),11);
   await p.locator('#shanghai-now').evaluate(el=>el.scrollIntoView());
   await check('stories');
   const links=await p.locator('.story-card-link').evaluateAll(els=>els.map(el=>[el.href,el.closest('article').querySelector('h3').textContent.trim()]));
   for(const [url,title] of (width===390||width===1440?links:[links[0],links[5]])){
    await p.goto(url);
    await p.waitForFunction(title=>document.querySelector('.story-title h1')?.textContent.trim()===title,title);
    assert.match(title,/[\u4e00-\u9fff]/);
    assert.ok(await p.locator('.story-overview p').count()>=2);
    const id=url.split('/').at(-1);
    assert.equal(title,content.home_walks[id].title.zh);
    const stops=await p.locator('.story-stop-copy p').allTextContents();
    assert.deepEqual(stops.sort(),Object.values(content.walk_details[id].stops).map(stop=>stop.zh).sort(),id);
    await check(id);
    if(id==='city-keeps-stories'){
     await p.locator('.story-overview').evaluate(el=>el.scrollIntoView());
     await check('story');
    }
   }
   await p.goto(base+'/#plan');
   await p.waitForSelector('.mode-featured');
   assert.equal(await p.locator('.setup-heading').innerText(),'规划你的漫游路线');
   assert.match(await p.locator('.mode-option[data-value=make_it_mine]').innerText(),/跟着攻略走/);
   for(const mode of ['plan_for_me','places_in_mind','make_it_mine']){
    await p.locator('.mode-option[data-value='+mode+']').click();
    await check(mode);
   }
   await p.goto(base+'/#walk/now/bund-christmas-2026');
   await p.locator('[data-action=now-start]').first().click();
   await p.waitForSelector('.route-preview-page');
   await check('preview');
   await p.goto(base+'/#me');
   await p.waitForSelector('.account-page');
   await check('me');
   await p.locator('[data-action=language]').click();
   await p.reload();
   await p.waitForSelector('html[lang=en] .account-page');
   await p.locator('[data-action=language]').click();
   await p.reload();
   await p.waitForSelector('html[lang="zh-CN"] .account-page');
   await p.close();
   console.log('PASS',width);
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
"""


if __name__ == "__main__":
    (ROOT / ".runtime" / "zh").mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        app = WebApplication(db_path=Path(folder) / "browser.sqlite3")
        app.shanghai_now.clock = lambda: datetime(2026, 12, 12, 17, tzinfo=SHANGHAI)
        with ASGIServer(("127.0.0.1", 0), create_app(app)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                env = dict(os.environ, CURATED_URL=f"http://127.0.0.1:{server.server_port}")
                subprocess.run(["node", "-"], input=CODE, text=True, encoding="utf-8",
                               cwd=ROOT, env=env, check=True, timeout=130)
            finally:
                server.shutdown()
                thread.join()
                app.database.conn.close()
