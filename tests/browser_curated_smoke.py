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
   await page.addInitScript(()=>{if(!localStorage.getItem('tracemate-language'))localStorage.setItem('tracemate-language','en');});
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
   assert.equal(await arrow.textContent(),'FIND YOUR NEXT WALK↓');
   assert.equal(await page.locator('.hero-description,.journal-bottom > p').count(),0);
   const photoField=page.locator(width===1440?'.hero-orbit':'.journal-gallery');
   const fieldBox=await photoField.boundingBox(),arrowBox=await arrow.boundingBox();
   assert.ok(fieldBox.y+fieldBox.height<=arrowBox.y+1);
   if(width!==320)await page.screenshot({path:'.runtime/home-editorial-hero-'+width+'.png'});
   await arrow.click();
   await page.waitForFunction(()=>document.querySelector('#shanghai-now').getBoundingClientRect().top<180);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   assert.ok(await page.locator('.story-card-intro').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16));
   assert.equal(await page.locator('[data-story-id="bund-christmas-2026"] [data-home-badge]').innerText(),'Happening now');
   assert.equal(await page.locator('[data-story-id="guilin-park-autumn-colour-2026"] [data-home-badge]').innerText(),'In season');
   const seasonal=page.locator('#shanghai-now [data-theme="seasonal"]');
   assert.deepEqual(await seasonal.locator('.story-metrics li').allTextContents(),['1.5 km','About 20 min walking']);
   assert.match(await seasonal.locator('[data-appearance="foliage"]').innerText(),/Ginkgo.*Chinese pistache.*Japanese maple/);
   assert.match(await seasonal.locator('.story-viewing-window').textContent(),/Suggested viewing window\s+Dec 11\s*[–-]\s*15/);
   assert.equal(await seasonal.locator('progress').count(),0);
   const progress=page.locator('#shanghai-now .story-event-progress');
   assert.equal(await progress.count(),4);
   assert.equal(await page.locator('[data-story-id="bund-christmas-2026"] progress').getAttribute('value'),'53');
   assert.equal(await page.locator('[data-story-id="west-bund-computer-worlds-2026"] .story-card-opening').innerText(),'Open now');
   const actionOffsets=await page.locator('#shanghai-now .story-card-actions').evaluateAll(nodes=>nodes.map(node=>node.offsetTop));
   assert.ok(Math.max(...actionOffsets)-Math.min(...actionOffsets)<=1);
   assert.equal(await page.locator('#shanghai-now [data-rail-progress]').isVisible(),true);
   if(width===1440){
    await page.mouse.move(3,3);
    const indexes=section=>page.locator(section+' .story-card [data-story-slide][aria-pressed="true"]').evaluateAll(rows=>rows.slice(0,3).map(row=>row.dataset.storySlide));
    const advance=(section,initial,which=[0,1,2])=>page.waitForFunction(({section,initial,which})=>{
     const values=[...document.querySelectorAll(section+' .story-card [data-story-slide][aria-pressed="true"]')];
     return which.every(index=>values[index].dataset.storySlide!==initial[index]);
    },{section,initial,which},{timeout:7200});
    await page.waitForFunction(()=>document.querySelectorAll('#shanghai-now .story-card[data-photo-playing="true"]').length===3);
    await advance('#shanghai-now',await indexes('#shanghai-now'));
    const cards=page.locator('#shanghai-now .story-card');
    await cards.first().hover();
    const frozen=await indexes('#shanghai-now');
    await advance('#shanghai-now',frozen,[1,2]);
    assert.equal((await indexes('#shanghai-now'))[0],frozen[0]);
    await cards.nth(1).locator('[data-story-slide="2"]').click();
    await page.mouse.move(3,3);
    assert.equal(await cards.nth(1).getAttribute('data-photo-playing'),'false');
    assert.equal(await cards.first().getAttribute('data-photo-playing'),'true');
    assert.equal((await indexes('#shanghai-now'))[1],'2');
    const favorite=cards.first().locator('.favorite-button');
    await favorite.click();
    await page.waitForFunction(()=>document.querySelector('#shanghai-now .favorite-button')?.getAttribute('aria-pressed')==='true');
    assert.equal(new URL(page.url()).hash,'#shanghai-now');
    await page.mouse.move(3,3);
    await page.locator('#curated [data-story-rail]').evaluate(rail=>
     rail.scrollIntoView({block:'start',behavior:'instant'}));
    await page.waitForFunction(()=>document.querySelectorAll('#curated .story-card[data-photo-playing="true"]').length===3);
    await page.waitForFunction(()=>!document.querySelector('#shanghai-now .story-card[data-photo-playing="true"]'));
    await advance('#curated',await indexes('#curated'));
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.waitForFunction(()=>!document.querySelector('#curated .story-card[data-photo-playing="true"]'));
    await page.emulateMedia({reducedMotion:'no-preference'});
    await page.locator('#curated').screenshot({path:'.runtime/home-editorial-curated.png'});
    await page.locator('#shanghai-now').evaluate(section=>section.scrollIntoView({block:'start',behavior:'instant'}));
    await page.waitForFunction(()=>document.querySelectorAll('#shanghai-now .story-card[data-photo-playing="true"]').length>=2);
    const box=await page.locator('#shanghai-now .story-card-frame').nth(1).boundingBox();
    await page.mouse.move(box.x+box.width/2,box.y+90);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width/2-255,box.y+90,{steps:8});
    await page.mouse.up();
    await page.waitForFunction(()=>document.querySelector('#shanghai-now [data-story-rail]').scrollLeft>20);
    assert.equal(new URL(page.url()).hash,'#shanghai-now');
   }
   const nowRail=page.locator('#shanghai-now [data-story-rail]');
   await nowRail.evaluate(rail=>rail.scrollLeft=0);
   if(width!==320)await page.screenshot({path:'.runtime/home-editorial-now-'+width+'.png'});
   await page.locator('#shanghai-now [data-rail-step="1"]').click();
   await page.waitForFunction(()=>document.querySelector('#shanghai-now [data-story-rail]').scrollLeft>20);
   const seasonalLink=page.locator('#shanghai-now a[href="#walk/now/guilin-park-autumn-colour-2026"]').last();
   const homePosition=()=>page.evaluate(()=>({y:scrollY,x:document.querySelector('#shanghai-now [data-story-rail]').scrollLeft}));
   await seasonalLink.evaluate(el=>el.addEventListener('click',()=>{
    window.walkOrigin={y:scrollY,x:el.closest('[data-story-rail]').scrollLeft};
   },{once:true}));
   await seasonalLink.click();
   await page.waitForSelector('.story-event-facts');
   const before=await page.evaluate(()=>window.walkOrigin);
   assert.equal(await page.locator('.story-timeline li').count(),4);
   assert.equal(await page.locator('.story-timeline .story-stop-photo').count(),3);
   assert.equal(await page.locator('.story-timeline li:not(:has(img)) .story-stop-copy').evaluate(el=>getComputedStyle(el).gridColumn),'2 / -1');
   assert.equal(await page.locator('.story-timeline [data-anchor] .story-stop-number').innerText(),'3');
   assert.deepEqual(await page.locator('.story-detail-stats dt').allTextContents(),['Distance','Estimated experience','Stops']);
   assert.match(await page.locator('.story-detail-stats').innerText(),/Estimated experience\s+\d+–\d+ min/);
   assert.equal(await page.locator('[data-detail-status]').innerText(),'In season');
   assert.equal(await page.locator('.story-core h2').innerText(),'Autumn Colour at Guilin Park');
   assert.equal(await page.locator('.story-overview h2').innerText(),'Route Overview');
   assert.equal(await page.locator('.story-overview > p').count(),2);
   assert.equal(await page.locator('.site-footer').count(),0);
   assert.ok(await page.locator('.story-overview>p').first().evaluate(el=>parseFloat(getComputedStyle(el).fontSize)>=16));
   const total=await page.locator('[data-gallery-thumb]').count();
   await page.locator('.story-gallery-frame [data-gallery-step="1"]').click();
   assert.equal(await page.locator('.story-gallery-frame [data-gallery-count]').innerText(),'2/'+total);
   assert.equal(await page.locator('[data-gallery-thumb="1"]').getAttribute('aria-pressed'),'true');
   await page.locator('[data-gallery-open]').click();
   await page.waitForSelector('.story-lightbox[open]');
   await page.keyboard.press('ArrowRight');
   assert.equal(await page.locator('.story-lightbox [data-gallery-count]').innerText(),'3/'+total);
   await page.keyboard.press('Escape');
   assert.equal(await page.locator('.story-lightbox[open]').count(),0);
   const translate=page.locator('[data-action="language"]');
   await translate.click();
   assert.match(await page.locator('.story-title h1').innerText(),/桂林公园/);
   assert.equal(await page.locator('.story-gallery-frame [data-gallery-count]').innerText(),'3/'+total);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await translate.click();
   const backToWalks=page.getByRole('link',{name:'Back to walks',exact:true});
   const backStyle=await backToWalks.evaluate(el=>{
    const style=getComputedStyle(el),primary=getComputedStyle(document.querySelector('.story-start'));
    return {filled:style.backgroundColor,minHeight:style.minHeight,radius:style.borderRadius,
     primaryHeight:primary.minHeight,primaryRadius:primary.borderRadius};
   });
   assert.equal(backStyle.filled,'rgb(255, 255, 255)');
   assert.equal(backStyle.minHeight,backStyle.primaryHeight);
   assert.equal(backStyle.radius,backStyle.primaryRadius);
   await backToWalks.click();
   await seasonalLink.waitFor();
   const restored=await homePosition();
   assert.ok(Math.abs(restored.y-before.y)<=5&&Math.abs(restored.x-before.x)<=5,JSON.stringify({before,restored}));
   await seasonalLink.click();
   const startNow=page.locator('[data-action="now-start"]');
   await startNow.first().waitFor();
   assert.equal(await startNow.count(),2);
   await startNow.first().click();
   const timing=page.locator('[data-preview-time-note]');
   await timing.waitFor();
   if(width===390){
    await page.waitForTimeout(350);
    await page.screenshot({path:'.runtime/mobile-preview-route.png'});
    const timeline=page.locator('[data-preview-timeline]');
    await timeline.evaluate(el=>el.scrollLeft=el.scrollWidth);
    await page.locator('[data-preview-scroll="-1"]').waitFor();
    assert.ok(await page.locator('[data-preview-scroll="1"]').isHidden());
    await page.locator('#mine-adjust').scrollIntoViewIfNeeded();
    await page.screenshot({path:'.runtime/mobile-personalize.png'});
   }
   assert.match(await timing.innerText(),/today’s viewing window.*13:30 on Dec 13/);
   assert.equal(await page.locator('.route-preview-page .published-walk-note').count(),0);
   assert.equal(await page.locator('.site-footer').count(),0);
   await page.locator('[data-mine=start]').click();
   await page.waitForSelector('.smart-start');
   assert.equal(new URL(page.url()).hash,'#route');
   if(width<761){
    await page.waitForTimeout(350);
    if(width===390)await page.screenshot({path:'.runtime/mobile-smart.png'});
    await page.locator('[data-mine=panel-list]').click();
    await page.locator('.itinerary-list').waitFor();
    if(width===390)await page.screenshot({path:'.runtime/mobile-stops.png'});
    await page.locator('[data-mine=panel-close]').click();
    await page.goto(base+'/#me');await page.locator('.account-task').waitFor();
    assert.ok(await page.locator('.account-task .account-current-copy').evaluate(el=>el.clientWidth>innerWidth*.48));
    if(width===390)await page.screenshot({path:'.runtime/mobile-my.png'});
    await page.locator('[data-action=account-open-current]').click();
    await page.waitForSelector('.smart-start');
    assert.equal(await page.locator('.mate-welcome').count(),0);
   }
   assert.equal(await page.locator('.itinerary-stop').count(),4);
   assert.equal(await page.locator('.itinerary-stop .stop-thumbnail img').count(),3);
   assert.equal(await page.locator('.itinerary-stop').nth(1).locator('.stop-thumbnail').count(),0);
   await page.goto(base+(width===1440?'/#home':'/#curated'));
   await page.waitForSelector('#curated .story-card');
   const cover=page.locator('#curated .story-card-frame').first();
   await cover.scrollIntoViewIfNeeded();
   const coverBox=await cover.boundingBox();
   const beforeCurated=await page.evaluate(()=>scrollY);
   await page.mouse.click(coverBox.x+coverBox.width/2,coverBox.y+coverBox.height/2);
   await page.waitForSelector('.story-title');
   if(width===1440){
    await page.goBack();
    await cover.waitFor();
    assert.ok(Math.abs(await page.evaluate(()=>scrollY)-beforeCurated)<=5);
    const restoredCover=await cover.boundingBox();
    await page.mouse.click(restoredCover.x+restoredCover.width/2,restoredCover.y+restoredCover.height/2);
    await page.waitForSelector('.story-title');
   }
   assert.equal(await page.locator('.story-timeline li').count(),4);
   assert.equal(await page.locator('.story-preview-map img,.story-credits').count(),0);
   assert.match(await page.locator('.story-title h1').evaluate(el=>getComputedStyle(el).fontFamily),/Georgia/);
   assert.equal(await page.getByRole('link',{name:'Back to walks',exact:true}).count(),1);
   const startCurated=page.locator('[data-action="curated-start"]');
   assert.equal(await startCurated.count(),2);
   await startCurated.last().click();
   await page.waitForSelector('.route-preview-page');
   await page.locator('[data-mine=start]').click();
   await page.waitForSelector('.smart-start');
   if(width===1440){
    await page.goto(base+'/#walk/now/west-bund-computer-worlds-2026');
    await page.waitForSelector('.story-event-facts');
    assert.equal(await page.locator('[data-detail-status]').innerText(),'Happening now');
    assert.equal(await page.locator('[data-detail-opening]').innerText(),'Open now');
    assert.match(await page.locator('[data-detail-departure]').innerText(),/Dec 13/);
    assert.match(await page.locator('.story-event-facts').innerText(),/West Bund Museum · 2600 Longteng Avenue/);
    assert.match(await page.locator('.story-detail-stats').innerText(),/Estimated experience\s+\S+ hr/);
    const thumbnails=page.locator('[data-gallery-thumb]');
    assert.ok(await thumbnails.count()>5);
    await thumbnails.last().click();
    assert.equal(await thumbnails.last().getAttribute('aria-pressed'),'true');
    await page.goto(base+'/#walk/now/bund-christmas-2026');
    await page.waitForSelector('.story-sources');
    assert.equal(await page.locator('.story-timeline img').count(),6);
    const firstStop=page.locator('.story-timeline li').first();
    await firstStop.locator('img').evaluate(el=>el.dispatchEvent(new Event('error')));
    assert.equal(await firstStop.locator('.story-stop-photo').isVisible(),false);
    assert.equal(await firstStop.locator('.story-stop-copy').evaluate(el=>getComputedStyle(el).gridColumn),'2 / -1');
    assert.equal(await page.locator('.story-credits').count(),0);
    assert.equal(await page.locator('.story-gallery-open img').evaluate(img=>getComputedStyle(img).objectFit),'cover');
    assert.equal(await page.locator('.story-sources [title*="Thank you for your feedback"]').count(),0);
    assert.equal(await page.getByRole('link',{name:/Shanghai Tourism/}).count(),1);
    await page.locator('[data-action="now-start"]').first().click();
    await page.waitForSelector('.route-preview-page [data-mine=start]');
    assert.equal(await page.locator('.route-preview-page .published-walk-note').count(),0);
    assert.equal(await timing.textContent(),'');
    assert.equal(await timing.boundingBox(),null);
    page.once('dialog',dialog=>dialog.accept());
    await page.locator('[data-mine=start]').click();
    await page.waitForSelector('.smart-start');
    const photos=page.locator('.itinerary-stop .stop-thumbnail img');
    assert.equal(await photos.count(),6);
    assert.match(await photos.first().getAttribute('src'),/autonavi.com/);
    assert.match(await photos.nth(2).getAttribute('src'),/shobserver.cn/);
    await photos.first().evaluate(img=>img.dispatchEvent(new Event('error')));
    assert.equal(await page.locator('.itinerary-stop').first().locator('.stop-thumbnail').isVisible(),false);
   }
   assert.deepEqual(errors,[]);
   await ctx.close();
  }
  console.log('PASS home rails, detail gallery and return position, shared live status and both Route Preview entry points at desktop and mobile sizes.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
"""


if __name__ == "__main__":
    (ROOT / ".runtime").mkdir(exist_ok=True)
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
