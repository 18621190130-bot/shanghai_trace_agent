"""Desktop/mobile viewport checks with synthetic maps; not physical-device acceptance."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.lab_domain import task,evidence,add_mention
from research.lab_service import Lab,Store
from research.lab_server import create_research_app
from research.lab_import import Importer
from src.asgi_server import ASGIServer
from tests.test_lab_pipeline import Maps,row
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=r'''
const {chromium}=require('./research/node_modules/playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.goto(process.env.LAB_TEST_URL);await page.locator('[data-action="load"]').first().click();
const nodes=await page.locator('.node').evaluateAll(xs=>xs.map(x=>x.id));
for(const id of nodes){await page.locator('#entry-'+id).check();await page.locator(`[data-action="select"][data-node="${id}"]`).click();await page.waitForFunction(id=>document.querySelector('#'+id+' .badge.verified')!==null,id);}
await page.locator('#validateOriginal').click();await page.locator('[data-action="confirm"]').waitFor();assert.equal(await page.locator('#current').textContent(),'尚无确认路线。待核验地点不会成为导航节点。');
await page.waitForFunction(()=>document.querySelector('#job').textContent.includes('done'));const proposalText=await page.locator('#proposals').textContent();assert.equal(await page.locator('[data-action="confirm"]').isEnabled(),true,proposalText);await page.locator('[data-action="confirm"]').click();await page.waitForFunction(()=>document.querySelector('#current .route-list')!==null);await page.reload();await page.waitForFunction(()=>document.querySelector('#current .route-list')!==null);
for(const width of [1440,440,320]){await page.setViewportSize({width,height:900});for(const tab of ['import','route','discover','experiment']){await page.locator(`[data-tab="${tab}"]`).click();assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`${tab} overflow ${width}`);}await page.locator('[data-tab="route"]').click();await page.screenshot({path:`.runtime/research/lab-${width}.png`,fullPage:true});}
await page.locator('[data-tab="discover"]').click();await page.locator('#simulate').click();await page.waitForFunction(()=>document.querySelector('#position').textContent.includes('模拟定位'));
await page.locator('#discoverButton').click();await page.waitForFunction(()=>document.querySelector('#discoveryStatus').textContent==='choose_interests');assert.equal(await page.locator('.recommendation').count(),0);
assert.deepEqual(errors,[]);await browser.close();console.log('lab browser passed: confirmation, restore, simulation, empty candidates; 1440/440/320 four panels; synthetic fixtures');
})().catch(e=>{console.error(e);process.exit(1)});
'''
if __name__=='__main__':
    (ROOT/'.runtime/research').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        lab=Lab(Store(Path(tmp)/'tasks.db'),Maps(),importer=Importer(Path(tmp)/'imports'))
        s=task()
        for i,name in enumerate(['测试地点甲','测试地点乙']):
            e=evidence(s,name,'test_fixture');n=add_mention(s,name,'point',e,name);r=row();r.update(name=name,poi_id='P'+str(i));r['location']['lng']+=i*.002;n['candidates']=[r]
            s['original'].append({'node_id':n['node_id'],'extra_stay_minutes':20})
        s['original_sealed']=True;lab.store.create(s)
        server=ASGIServer(('127.0.0.1',0),create_research_app(lab));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            result=subprocess.run(['node','-e',SCRIPT],cwd=ROOT,env={**os.environ,'LAB_TEST_URL':f'http://127.0.0.1:{server.server_port}'},timeout=100)
            if result.returncode:raise SystemExit(result.returncode)
        finally:server.shutdown();server.server_close();thread.join(5);lab.executor.shutdown()
