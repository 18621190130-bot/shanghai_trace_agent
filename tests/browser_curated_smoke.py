"""Home, editorial details and shared preview at desktop and mobile sizes."""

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
  for(const width of [1440,390,320]){
   const ctx=await browser.newContext({viewport:{width,height:900},isMobile:width<761,hasTouch:width<761});
   const page=await ctx.newPage(),errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   const base=process.env.CURATED_URL;
   await page.goto(base);
   await page.waitForSelector('#shanghai-now .story-card');
   assert.equal(await page.locator('#shanghai-now .story-card').count(),5);
   assert.equal(await page.locator('#curated .story-card').count(),6);
   assert.equal(await page.locator('.site-footer').count(),1);
   assert.equal(await page.locator('.site-header .nav-curated').count(),0);
   if(width===1440&&process.env.VERIFY_WALK_PHOTOS==='1'){
    const images=page.locator('#shanghai-now .story-card-frame img');
    assert.equal(await images.count(),16);
    await images.evaluateAll(items=>Promise.all(items.map(image=>{image.loading='eager';return image.decode();})));
   }
   const arrow=page.locator('.story-scroll-cue');
   assert.ok(await arrow.isVisible());
   await arrow.click();
   await page.waitForFunction(()=>document.querySelector('#shanghai-now').getBoundingClientRect().top<250);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   assert.ok(await page.locator('.story-card-copy > p').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16));
   if(width===1440){
    const card=page.locator('#shanghai-now .story-card').first();
    const radio=card.locator('[data-story-slide][aria-pressed="true"]');
    await page.mouse.move(3,3);
    const start=await radio.getAttribute('data-story-slide');
    await page.waitForFunction(start=>document.querySelector('#shanghai-now .story-card [aria-pressed="true"]').dataset.storySlide!==start,start);
    await card.hover();
    const hover=await radio.getAttribute('data-story-slide');
    await page.waitForTimeout(5200);
    assert.equal(await radio.getAttribute('data-story-slide'),hover);
   }
   if(width!==320)await page.screenshot({path:'.runtime/phase34-home-'+width+'.png'});
   await page.locator('#shanghai-now [data-rail-step="1"]').click();
   await page.waitForFunction(()=>document.querySelector('#shanghai-now [data-story-rail]').scrollLeft>20);
   await page.locator('#shanghai-now a[href="#walk/now/guilin-park-autumn-colour-2026"]').last().click();
   await page.waitForSelector('.story-event-facts');
   assert.equal(await page.locator('.story-timeline li').count(),4);
   assert.equal(await page.locator('.site-footer').count(),0);
   assert.ok(await page.locator('.story-section>p').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16));
   const translate=page.locator('[data-action="language"]');
   await translate.click();
   assert.match(await page.locator('.story-title h1').innerText(),/桂林公园/);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   if(width!==320)await page.screenshot({path:'.runtime/phase34-detail-'+width+'.png'});
   await translate.click();
   await page.locator('[data-action="now-start"]').click();
   await page.waitForSelector('.route-preview-page .published-walk-note');
   assert.equal(await page.locator('.site-footer').count(),0);
   await page.locator('[data-mine=start]').click();
   await page.waitForSelector('.smart-start');
   assert.equal(new URL(page.url()).hash,'#route');
   await page.goto(base+'/#curated');
   await page.waitForSelector('#curated .story-card');
   await page.locator('#curated .story-card h3 a').first().click();
   await page.waitForSelector('.story-title');
   assert.equal(await page.locator('.story-timeline li').count(),4);
   assert.equal(await page.locator('.story-preview-map img').count(),1);
   await page.locator('[data-action="curated-start"]').click();
   await page.waitForSelector('.route-preview-page');
   await page.locator('[data-mine=start]').click();
   await page.waitForSelector('.smart-start');
   assert.deepEqual(errors,[]);
   await ctx.close();
  }
  console.log('PASS homepage launch, desktop/mobile slides and type, walk details, Route Preview, Smart Start, curated route story.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
"""


if __name__ == "__main__":
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        app = WebApplication(db_path=Path(folder) / "browser.sqlite3")
        app.shanghai_now.clock = lambda: datetime(2026, 12, 12, 13, tzinfo=SHANGHAI)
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
