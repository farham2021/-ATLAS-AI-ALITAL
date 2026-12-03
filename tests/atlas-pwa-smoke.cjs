const {chromium,devices}=require('playwright'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({headless:true,args:['--disable-dev-shm-usage']});
 const context=await browser.newContext({...devices['iPhone 13'],serviceWorkers:'allow'});
 const page=await context.newPage(),base='http://127.0.0.1:8765',errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await context.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 try{
  await page.goto(base+'/desk/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>navigator.serviceWorker.controller?.scriptURL.endsWith('/desk/sw.js'),{},{timeout:30000});
  const evidence=await page.evaluate(async()=>{const m=await (await fetch('./manifest.webmanifest')).json();const keys=await caches.keys();const owned=keys.filter(k=>k.startsWith('atlas-app-shell-'));const entries=(await Promise.all(owned.map(async k=>(await (await caches.open(k)).keys()).map(r=>r.url)))).flat();return {m,owned,entries}});
  assert.equal(evidence.m.display,'standalone');assert(evidence.m.icons.some(x=>x.sizes==='192x192'));assert(evidence.m.icons.some(x=>x.sizes==='512x512'&&x.purpose==='maskable'));
  assert.equal(evidence.owned.length,1);assert(evidence.entries.some(x=>x.endsWith('/desk/icon-180.png')));assert(evidence.entries.some(x=>x.includes('/assets/atlas-ui.js?v=')));assert(!evidence.entries.some(x=>/\.jev\.json|coinglass_snapshot\.json|\/api\//.test(x)));
  await page.locator('#atlas-primary-nav button[data-group="home"]').click();await page.locator('#nav button[data-tab="portfolio"]').click();
  await page.locator('#journalNote').fill('PWA preserved journal');await page.locator('#journalAddNote').click();
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),1);
  await context.setOffline(true);
  await page.reload({waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelector('#atlas-app-state')?.dataset.offline==='true');
  await page.locator('#nav button[data-tab="portfolio"]').click();
  assert.match(await page.locator('#journalNotes').innerText(),/PWA preserved journal/);
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),1);
  await page.locator('#journalNote').fill('offline note');await page.locator('#journalAddNote').click();
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),2);
  assert.equal(await page.evaluate(async()=>{try{await window.atlasJevState();return false}catch{return true}}),true);
  assert.equal(await page.locator('#jev-mtf-matrix tr[data-symbol]').count(),0);
  await context.setOffline(false);
  await page.reload({waitUntil:'domcontentloaded'});await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),2);
  assert.equal(errors.length,0,errors.join('; '));
  console.log('PWA manifest + controlled worker + offline shell + local journal persistence + fail-closed market + online recovery PASS');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
