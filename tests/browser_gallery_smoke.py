"""Targeted bilingual neighbourhood filtering/layout check; no live providers."""
import os
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='', AMAP_API_KEY='', DEEPSEEK_API_KEY='',
                  AMAP_JS_API_KEY='', AMAP_JS_SECURITY_CODE='')
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
from src.web_app import WebApplication

server = ThreadingHTTPServer(('127.0.0.1', 8827), handler_for(WebApplication()))
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
code = r"""
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const content=require('./frontend/content.json');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
  const page=await browser.newPage();const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('https://**/*',r=>r.abort());
  for(const width of [1440,440,320]){
   await page.setViewportSize({width,height:960});
   await page.goto(`http://127.0.0.1:8827/?width=${width}#explore`);
   await page.waitForSelector('.gallery-place');
   assert.equal(await page.locator('.zone-introduction').count(),0);
   assert.equal(await page.locator('.zone-introductions').count(),0);
   const total=await page.locator('.gallery-place').count();
   for(const lang of ['en','zh']){
    if(lang==='zh')await page.locator('[data-action=language]').click();
    for(const [id,zone] of Object.entries(content.zones)){
     await page.locator(`[data-action=gallery-zone][data-value="${id}"]`).click();
     assert.equal(await page.locator('.zone-introduction').count(),1);
     assert.equal(await page.locator('.zone-introduction p').innerText(),zone.introduction[lang]);
     assert.ok(await page.locator('.gallery-place').count()>0);
     assert.ok(await page.locator('.gallery-place').count()<total);
     assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
     assert.ok(await page.evaluate(()=>document.querySelector('.zone-introduction').getBoundingClientRect().bottom<=document.querySelector('.place-grid').getBoundingClientRect().top));
    }
    await page.locator('[data-action=gallery-zone][data-value=""]').click();
    assert.equal(await page.locator('.zone-introduction').count(),0);
    assert.equal(await page.locator('.gallery-place').count(),total);
   }
   await page.locator('[data-action=language]').click();
   await page.locator('[data-action=gallery-zone][data-value="wukang_fuxing_xujiahui"]').click();
   await page.locator('[data-action=language]').click();
   assert.equal(await page.locator('.zone-introduction p').innerText(),content.zones.wukang_fuxing_xujiahui.introduction.zh);
   await page.locator('[data-action=language]').click();
   await page.screenshot({path:`.runtime/gallery-introduction-${width}.png`,fullPage:false});
  }
  assert.deepEqual(errors,[]);
  console.log('PASS gallery: all/4 zones, EN/ZH, language preserves selection, filtered places, 1440/440/320 widths without overflow or overlap. Browser emulation, not physical phone acceptance.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
"""
env = os.environ.copy()
env['NODE_PATH'] = r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules'
try:
    result = subprocess.run(['node', '-'], input=code, text=True, env=env, timeout=60)
    if result.returncode:
        raise SystemExit(result.returncode)
finally:
    server.shutdown()
    server.server_close()
    thread.join()
