"""Real SQLite + HTTP + browser; injected mail fixture, never sends real email."""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(AMAP_WEB_SERVICE_KEY='',AMAP_API_KEY='',DEEPSEEK_API_KEY='',AMAP_JS_API_KEY='',AMAP_JS_SECURITY_CODE='')
from src.web_app import WebApplication
from tests.test_accounts import Mailbox
from src.asgi_server import ASGIServer as ThreadingHTTPServer
from web_server import handler_for
folder=tempfile.TemporaryDirectory();mail=Mailbox()
app=WebApplication(db_path=Path(folder.name)/'test.sqlite3',mailer=mail)
app.accounts.clock=lambda:time.time()+len(mail.messages)*61
server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
code=r'''
const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});try{
const base=process.env.ACCOUNT_TEST_URL;
for(const width of [1440,440,320]){
 let context=await browser.newContext({viewport:{width,height:980}}),p=await context.newPage();const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const snap=async page=>(await(await page.request.get(base+'/api/bootstrap')).json());
 await p.goto(base);await p.waitForSelector('.landing');assert.equal(await p.locator('dialog[open]').count(),0);assert.equal(await p.locator('.site-header [href="#route"]').isVisible(),width<761);if(width<761){assert.equal(await p.locator('.site-header nav a:visible').count(),4);await p.locator('.site-header [href="#route"]').click();await p.waitForSelector('.empty-walk');}
 if(width<761){await p.locator('.site-header [href="#explore"]').click();await p.locator('.explore-switch [href="#curated"]').click();}else await p.locator('.site-header [href="#curated"]').click();await p.waitForSelector('.curated-walk');
 await p.locator('[data-action=account-favorite][data-value="curated:city-keeps-stories"]').click();
 await p.locator('[data-action=gallery-poi][data-value=p13]').first().click();await p.waitForSelector('.poi-detail');
 await p.locator('.poi-detail [data-action=account-favorite]').click();await p.locator('.poi-detail [data-action=close-detail]').click();
 await p.locator('[data-action=curated-start]').first().click();await p.waitForSelector('.smart-start');
 let trip=(await snap(p)).trip;assert.ok(trip);
 await p.locator('.route-actions [data-action=account-favorite]').click();
 const storage=await context.storageState();assert.ok(storage.cookies[0].httpOnly);assert.ok(storage.cookies[0].expires>Date.now()/1000+86400);
 await context.close();context=await browser.newContext({viewport:{width,height:980},storageState:storage});p=await context.newPage();p.on('pageerror',e=>errors.push(e.message));
 await p.goto(base);await p.waitForSelector('.workspace');assert.equal((await snap(p)).trip.trip_id,trip.trip_id);
 await p.locator('.site-header [href="#me"]').click();await p.waitForSelector('.account-walk');
 assert.equal(await p.locator('.account-signin[open]').count(),0);assert.equal((await snap(p)).account.favorites.length,3);
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await p.locator('.account-signin summary').click();await p.locator('#email-form input').fill(`person${width}@example.com`);await p.locator('#email-form button').click();await p.waitForFunction(()=>document.querySelector('[role=status].account-message')?.textContent.includes('Code sent'));
 await Promise.all([p.waitForResponse(r=>r.url().endsWith('/api/bootstrap')),p.evaluate(()=>window.dispatchEvent(new Event('focus')))]);await p.waitForTimeout(100);assert.equal(await p.locator('.account-signin[open]').count(),1);assert.equal(await p.locator('#email-form input').inputValue(),`person${width}@example.com`);
 await p.locator('#code-form input').fill('246810');await p.locator('#code-form button').click();await p.waitForSelector('.account-signin',{state:'detached'});assert.equal(await p.locator('#profile-form').isVisible(),false);await p.locator('.account-editor summary').click();
 assert.equal((await snap(p)).account.history.length,1);await p.locator('#profile-form [name=nickname]').fill('Shanghai Friend');await p.locator('#account-signature').fill('Every street has a story · 每一条街都有故事');
 const png=await p.evaluate(()=>{const c=document.createElement('canvas');c.width=192;c.height=192;const x=c.getContext('2d'),d=x.createImageData(192,192);let seed=17;for(let i=0;i<d.data.length;i+=4){for(let j=0;j<3;j++){seed=(seed*1664525+1013904223)>>>0;d.data[i+j]=seed>>>24;}d.data[i+3]=255;}x.putImageData(d,0,0);return c.toDataURL('image/png').split(',')[1];});
 await p.locator('#account-avatar-upload').setInputFiles({name:'avatar.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});await p.waitForSelector('.account-avatar-preview img');
 await p.locator('#profile-form button[type=submit]').click();await p.waitForFunction(()=>document.querySelector('.account-profile h2')?.textContent.startsWith('Shanghai Friend'));
 assert.equal(await p.locator('.account-editor[open]').count(),0);assert.ok((await p.locator('.account-profile p').textContent()).includes('每一条街'));assert.equal(await p.locator('.account-profile .account-avatar img').count(),1);const savedAvatar=(await snap(p)).account.user.avatar;assert.ok(savedAvatar.startsWith('data:image/jpeg;base64,'));assert.ok(savedAvatar.length>32768);
 const generated=await p.request.post(base+'/api/generate',{data:{curated_walk_id:'pages-and-spires',expected_current_trip_id:trip.trip_id}});assert.ok(generated.ok());trip=(await generated.json()).trip;
 await Promise.all([p.waitForResponse(r=>r.url().endsWith('/api/bootstrap')),p.evaluate(()=>window.dispatchEvent(new Event('focus')))]);await p.waitForTimeout(150);
 assert.deepEqual(await p.locator('.account-stats dd').allTextContents(),['02','02','01']);assert.equal(await p.locator('.account-history .account-walk').count(),1);
 await p.locator('#account-tab-places').click();assert.equal(await p.locator('.account-place').count(),1);await p.locator('.account-place [data-action=gallery-poi]').click();await p.waitForSelector('.poi-detail');await p.locator('.poi-detail [data-action=close-detail]').click();await p.locator('#account-tab-routes').click();assert.equal(await p.locator('#account-saved-content .account-list-row').count(),2);
 if(width<761){const box=await p.locator('.site-header nav').boundingBox();assert.ok(Math.abs(box.y+box.height-980)<2);}
 await p.screenshot({path:`.runtime/account-${width}-en.png`,fullPage:true});await p.locator('[data-action=language]').click();assert.ok((await p.locator('.account-message').textContent()).includes('资料已更新'));assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await p.screenshot({path:`.runtime/account-${width}-zh.png`});await p.locator('[data-action=language]').click();
 const other=await browser.newContext({viewport:{width,height:980}}),q=await other.newPage();await q.goto(base+'/#me');await q.waitForSelector('.account-signin');await q.locator('.account-signin summary').click();await q.locator('#email-form input').fill(`person${width}@example.com`);await q.locator('#email-form button').click();await q.waitForFunction(()=>document.querySelector('.account-message')?.textContent.includes('Code sent'));await q.locator('#code-form input').fill('246810');await q.locator('#code-form button').click();await q.waitForSelector('.account-signin',{state:'detached'});
 assert.equal((await snap(q)).trip.trip_id,trip.trip_id);assert.equal((await snap(q)).account.favorites.length,3);assert.equal((await snap(q)).account.user.nickname,'Shanghai Friend');assert.equal((await snap(q)).account.user.avatar,savedAvatar);assert.equal((await snap(q)).account.user.signature,'Every street has a story · 每一条街都有故事');assert.equal(await q.locator('.account-profile .account-avatar img').count(),1);
 await q.locator('[data-action=account-restore]').first().click();await q.waitForSelector('.workspace');
 await p.locator('.account-editor summary').click();await p.locator('[data-action=account-logout]').click();await p.waitForSelector('.account-signin');assert.equal((await snap(p)).account.history.length,0);assert.equal((await snap(p)).trip,null);assert.equal((await snap(q)).account.history.length,2);
 await q.locator('.site-header [href="#me"]').click();await q.locator('.account-editor summary').click();await q.locator('[data-action=account-avatar-reset]').click();await q.locator('#profile-form button[type=submit]').click();await q.waitForSelector('.account-editor[open]',{state:'detached'});assert.equal((await snap(q)).account.user.avatar,'default');assert.equal(await q.locator('.account-profile .account-avatar img').count(),0);
 assert.deepEqual(errors,[]);await other.close();await context.close();
}
console.log('PASS SQLite account UI: optional guest access, auto-save, browser reopening, email register/login, profile, three favorite kinds, cross-device restore, logout isolation, EN/ZH 1440/440/320. SMTP delivery is mocked.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
'''
env=dict(os.environ,ACCOUNT_TEST_URL=f'http://127.0.0.1:{server.server_port}')
env.setdefault('NODE_PATH',r'C:\Users\huawei\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules')
try:
    with patch('src.account_store.secrets.randbelow',return_value=246810):
        result=subprocess.run(['node','-'],input=code,text=True,encoding="utf-8",env=env,timeout=240)
        if result.returncode:raise SystemExit(result.returncode)
finally:server.shutdown();server.server_close();thread.join();app.database.conn.close();folder.cleanup()
