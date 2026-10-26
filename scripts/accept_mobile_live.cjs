// Explicit final-acceptance run against the temporary URL. No mocked APIs or GPS.
const {chromium,devices}=require('playwright');
const fs=require('node:fs');
const assert=require('node:assert/strict');
async function verifyMobileRestore(browser,url,state){
  // Provider module caches are platform-specific; do not transplant desktop SDK code.
  const mobileState=structuredClone(state);
  for(const origin of mobileState.origins)origin.localStorage=origin.localStorage.filter(item=>!item.name.startsWith('_AMap'));
  const context=await browser.newContext({...devices['Pixel 7'],storageState:mobileState});
  try{
    const page=await context.newPage();const errors=[];page.on('pageerror',()=>errors.push('pageerror'));
    await page.goto(url+'/#route');await page.waitForSelector('[data-map-ready=true]',{timeout:45000});
    await page.waitForSelector('.sdk-map .route-marker');
    const ids=await page.locator('.stop-button').evaluateAll(es=>es.map(e=>e.dataset.value));
    await page.locator('[data-action=sheet-map]').click();await page.waitForTimeout(750);
    await page.screenshot({path:'.runtime/mobile-native-restored.png'});
    await page.reload();await page.waitForSelector('[data-map-ready=true]',{timeout:45000});
    await page.waitForSelector('.sdk-map .route-marker');
    assert.deepEqual(await page.locator('.stop-button').evaluateAll(es=>es.map(e=>e.dataset.value)),ids);
    assert.deepEqual(errors,[]);
    fs.writeFileSync('.runtime/mobile-native-results.json',JSON.stringify({sdkReady:true,restored:true,reloaded:true,deviceEmulation:'Pixel 7',realPhone:false,pageErrors:0},null,2));
    console.log('PASS real SDK: native mobile device profile restores route and reloads with its own provider cache; no page errors. Emulation, not physical phone.');
  }finally{await context.close();}
}
(async()=>{
  const url=process.env.TRACEMATE_URL||JSON.parse(fs.readFileSync('.runtime/mobile-preview/preview.json','utf8')).url;
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    if(process.argv.includes('--restore-only')){await verifyMobileRestore(browser,url,JSON.parse(fs.readFileSync('.runtime/mobile-live-browser-state.json','utf8')));return;}
    const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
    const errors=[];page.on('pageerror',()=>errors.push('pageerror'));
    await page.goto(url,{waitUntil:'domcontentloaded'});
    await page.locator('[data-action=plan]').first().click();await page.waitForSelector('#setup-form');
    await page.locator('#setup-form button[type=submit]').click();await page.waitForSelector('.workspace',{timeout:90000});
    await page.waitForSelector('[data-map-ready=true]',{timeout:45000});
    await page.screenshot({path:'.runtime/mobile-live-desktop.png'});
    await page.locator('#origin-query').fill('上海交通大学徐汇校区');
    await page.locator('#origin-search button').click();await page.waitForSelector('.origin-result',{timeout:30000});
    await page.locator('.origin-result').first().click();
    await page.waitForFunction(()=>document.querySelectorAll('.transport-option').length===4&&!document.querySelector('[data-action=nav-direction]')?.disabled,{timeout:90000});
    const modes=await page.locator('.transport-option').evaluateAll(es=>es.map(e=>({mode:e.dataset.value,available:!e.disabled})));
    const selected=page.locator('.transport-option:not([disabled])').first();await selected.click();
    const before=await page.locator('.stop-button').evaluateAll(es=>es.map(e=>e.dataset.value));
    await page.locator('a[href="#explore"]').first().click();await page.waitForSelector('.gallery-page');
    await page.locator('a[href="#route"]').click();await page.waitForSelector('.workspace');
    assert.deepEqual(await page.locator('.stop-button').evaluateAll(es=>es.map(e=>e.dataset.value)),before);
    await page.setViewportSize({width:390,height:844});
    await page.locator('[data-action=sheet-map]').click();await page.waitForTimeout(1500);await page.screenshot({path:'.runtime/mobile-live-map.png'});
    await page.locator('[data-action=sheet-plan]').click();await page.screenshot({path:'.runtime/mobile-live-panel.png'});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.deepEqual(errors,[]);await page.context().storageState({path:'.runtime/mobile-live-browser-state.json'});
    const result={url,https:url.startsWith('https:'),sdkReady:true,modes,orderRetained:true,desktop:true,mobileEmulation:true,realPhone:false,pageErrors:errors.length};
    await verifyMobileRestore(browser,url,await page.context().storageState());
    fs.writeFileSync('.runtime/mobile-live-results.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
  }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exit(1);});
