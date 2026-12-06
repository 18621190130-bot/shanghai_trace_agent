"""Real HTTP/browser test with clearly synthetic source/model/map fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.agent import Runner,Store
from research.server import create_research_app
from src.asgi_server import ASGIServer
from tests.test_research import SuccessSources,SuccessModel,Maps

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=r'''
const {chromium}=require('./research/node_modules/playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});
const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.goto(process.env.RESEARCH_TEST_URL);
await page.locator('#start').click();await page.waitForFunction(()=>document.querySelector('#status').textContent==='研究完成',{},{timeout:20000});
assert.equal(await page.locator('#routes article').count(),3);assert.equal(await page.locator('#foods article').count(),1);assert.equal(await page.locator('#sources article').count(),4);
const id=await page.evaluate(()=>localStorage.getItem('tracemate-research-run'));assert.ok(id);
await page.reload();await page.waitForFunction(()=>document.querySelector('#routes article')!==null);
assert.equal(await page.evaluate(()=>localStorage.getItem('tracemate-research-run')),id);
for(const width of [1440,440,320]){await page.setViewportSize({width,height:900});
assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false,`overflow ${width}`);
await page.screenshot({path:`.runtime/research/ui-${width}.png`,fullPage:true});}
const link=page.locator('#sources a').first();assert.equal(await link.getAttribute('target'),'_blank');
assert.equal(errors.length,0,errors.join('\n'));await browser.close();console.log('research browser smoke passed: 1440/440/320, 3 routes, 1 food, 4 sources, restore');
})().catch(e=>{console.error(e);process.exit(1)});
'''

if __name__=='__main__':
    (ROOT/'.runtime/research').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/'research.sqlite3');runner=Runner(store,SuccessModel(),SuccessSources(),Maps())
        server=ASGIServer(('127.0.0.1',0),create_research_app(store,runner))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            result=subprocess.run(['node','-e',SCRIPT],cwd=ROOT,env={**os.environ,'RESEARCH_TEST_URL':f'http://127.0.0.1:{server.server_port}'},encoding='utf-8',timeout=65)
            if result.returncode:raise SystemExit(result.returncode)
        finally:server.shutdown();server.server_close();thread.join(5)
