"""Real web/engine setup flows with a bounded mock language provider, no live APIs."""
import os
import subprocess
import sys
import threading
import tempfile
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='')
from tests.test_setup_refining import candidate
from src.poi_repository import POIRepository
from src.route_entry import RouteEntryService
from src.web_app import WebApplication
from src.services.walking_route_service import WalkingRouteService
from src.llm_client import LLMClientError
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
from research.mine_service import MineLab
from research.lab_service import Store
from research.lab_import import Importer
from tests.test_mine_verification import World

def parse(**args):
    if 'invalid extraction' in args['user_text']:return {}
    if 'provider failure' in args['user_text']:raise LLMClientError('fixture unavailable')
    return candidate(available_minutes=120 if 'two hours' in args['user_text'] else None)

folder=tempfile.TemporaryDirectory()
repo=POIRepository();client=Mock();client.structured_parse.side_effect=parse
app=WebApplication(repository=repo,db_path=Path(folder.name)/'setup.sqlite3',
    entry=RouteEntryService(repo,client,walking_service=WalkingRouteService()))
lab=MineLab(Store(Path(folder.name)/'preview.sqlite3'),World(),importer=Importer(Path(folder.name)/'imports'),background_prefetch=False)
asgi=handler_for(app);asgi.state.mine=lab
server=ThreadingHTTPServer(('127.0.0.1',8828),asgi)
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r"""
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch({channel:'msedge',headless:true});try{
 for(const width of [1440,440,320]){
  const context=await b.newContext({viewport:{width,height:960},hasTouch:width<760});
  const p=await context.newPage();const errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.route('https://**/*',r=>r.abort());
  let submitted; p.on('request',r=>{if(r.url().endsWith('/api/generate'))submitted=r.postDataJSON();});
  const continuePreview=async mode=>{await p.waitForSelector('.route-preview-page #mine-map');assert.equal(new URL(p.url()).hash,'#preview');
   assert.match(await p.locator('.preview-source [aria-current=true]').innerText(),mode);assert.equal(await p.locator('#mine-adjust').isVisible(),false);
   assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await p.locator('[data-mine=start]').click();await p.waitForSelector('.smart-start');};
  await p.goto('http://127.0.0.1:8828/#plan');await p.waitForSelector('#setup-form');
  assert.equal(await p.locator('.interest-chips .selected').count(),0);
  assert.equal(await p.locator('[data-action=time][data-value="180"]').getAttribute('aria-pressed'),'true');
  await p.locator('#setup-form [type=submit]').click();await p.waitForSelector('.setup-field-error');
  await p.locator('[data-input=text]').fill('A quiet architectural walk for two hours.');
  await p.locator('#setup-form [type=submit]').click();await continuePreview('Plan for me');
  const walkSections=()=>p.locator('.walk-workspace > #route-itinerary > *').evaluateAll(els=>els.map(x=>x.className));
  const sharedSections=await walkSections();
  assert.ok(sharedSections.includes('route-heading')&&sharedSections.includes('itinerary-list'));
  assert.deepEqual(submitted.intent.interest_tags,[]);assert.deepEqual(submitted.explicit_fields,[]);
  assert.equal((await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()))).trip.current_intent.available_minutes,120);
  await p.locator('[data-action=plan]').first().click();await p.waitForSelector('#setup-form');
  await p.locator('[data-action=time][data-value="240"]').click();
  await p.locator('#setup-form [type=submit]').click();await p.waitForSelector('#clarify-form');
  await p.locator('input[name=available_minutes]').first().check();await p.locator('#clarify-form [type=submit]').click();await continuePreview('Plan for me');
  await p.locator('[data-action=plan]').first().click();await p.locator('[data-action=mode][data-value=places_in_mind]').click();
  await p.locator('#setup-form [type=submit]').click();await p.waitForSelector('.setup-field-error');
  const data=await p.evaluate(()=>fetch('/api/bootstrap').then(r=>r.json()));
  const first=data.pois.find(x=>x.id==='p28'),other=data.pois.find(x=>x.id==='p13');
  await p.locator('[data-input=query]').fill(first.name_zh);
  assert.ok(await p.locator('[data-action=setup-poi][data-value=p28]').count());
  await p.locator('[data-action=setup-poi][data-value=p28]').click();await p.waitForSelector('.poi-detail');
  assert.match(await p.locator('.poi-detail').innerText(),new RegExp(first.name_en));
  await p.locator('button[data-action=close-detail]').click();assert.equal(await p.locator('.selected-places .chip').count(),0);
  await p.locator('[data-action=place][data-value=p28]').click();assert.equal(await p.locator('.selected-places .chip').count(),1);
  await p.locator('[data-input=query]').fill(other.name_en.toUpperCase());
  await p.locator('[data-action=place][data-value=p13]').click();await p.waitForSelector('#action-dialog');
  assert.match(await p.locator('#action-dialog').innerText(),new RegExp(first.name_en));
  await p.locator('#action-dialog [data-action=close-modal]').click();assert.equal(await p.locator('.selected-places .chip').count(),1);
  await p.locator('[data-action=place][data-value=p13]').click();await p.locator('[data-action=switch-area-confirm]').click();
  assert.equal(await p.locator('.selected-places [data-value=p28]').count(),0);assert.equal(await p.locator('.selected-places [data-value=p13]').count(),1);
  await p.locator('[data-input=query]').fill('no such place 9876');assert.match(await p.locator('#place-picker').innerText(),/No matches/);
  await p.locator('[data-input=query]').fill('');await p.locator('.setup-discover summary').click();
  await p.locator('[data-action=choose-zone][data-value=west_bund]').click();
  assert.ok(await p.locator('#place-picker [data-action=setup-poi][data-value=p28]').count());
  // Browsing a different zone cannot silently change selected requirements.
  assert.equal(await p.locator('.selected-places [data-value=p13]').count(),1);
  await p.locator('#setup-form [type=submit]').click();await continuePreview('Places in mind');
  assert.deepEqual(await walkSections(),sharedSections);
  assert.deepEqual(submitted.intent.must_go_poi_ids,['p13']);assert.equal(submitted.intent.preferred_zone,other.zone_id);
  await p.locator('[data-action=plan]').first().click();await p.locator('[data-action=mode][data-value=plan_for_me]').click();
  assert.equal(await p.locator('[data-input=text]').inputValue(),'A quiet architectural walk for two hours.');
  await p.locator('[data-input=text]').fill('provider failure');await p.locator('#setup-form [type=submit]').click();
  await p.waitForSelector('.error-banner');assert.match(await p.locator('.error-banner').innerText(),/language service/i);
  assert.equal(await p.locator('[data-input=text]').inputValue(),'provider failure');
  await p.locator('[data-input=text]').fill('invalid extraction');await p.locator('#setup-form [type=submit]').click();await p.waitForSelector('.error-banner');assert.match(await p.locator('.error-banner').innerText(),/interpret this request reliably/);assert.equal(await p.locator('[data-input=text]').inputValue(),'invalid extraction');
  await p.locator('[data-input=text]').fill('A quiet architectural afternoon walk.');
  for(const mode of ['plan_for_me','places_in_mind']){
   await p.locator(`[data-action=mode][data-value=${mode}]`).click();
   for(const lang of ['en','zh']){
    if(lang==='zh')await p.locator('[data-action=language]').click();
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    await p.screenshot({path:`.runtime/setup-${mode}-${width}-${lang}.png`,fullPage:true});
   }
   await p.locator('[data-action=language]').click();
  }
  assert.deepEqual(errors,[]);await context.close();
 }
 console.log('PASS setup PC/mobile: both real engine flows, conflict continuation, global search/detail/add/remove, area confirmation, independent defaults/input preservation, provider error, EN/ZH, 1440/440/320. Physical phone acceptance pending.');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
"""
env=os.environ.copy();env['NODE_PATH']=r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules'
try:
    result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=180)
    if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join();lab.shutdown();app.database.conn.close();folder.cleanup()
