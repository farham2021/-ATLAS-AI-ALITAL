const { chromium, devices } = require('playwright');
(async () => {
 const browser=await chromium.launch({headless:true}); const failures=[];
 for(const device of ['Desktop Chrome','iPhone 13']){
  const context=await browser.newContext(device==='Desktop Chrome'?{viewport:{width:1365,height:900}}:{...devices['iPhone 13']});
  const page=await context.newPage(); const errors=[],db=[];const origin=new URL(process.env.ATLAS_TEST_URL||'http://127.0.0.1:8765/').origin;
  page.on('request',req=>{if(new URL(req.url()).hostname.endsWith('.supabase.co'))db.push(req.url())});
  await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  page.on('pageerror',e=>errors.push(e.stack||e.message));
  const tracked=new URL(process.env.ATLAS_TEST_URL||'http://127.0.0.1:8765/');tracked.searchParams.set('utm_source','test');tracked.searchParams.set('keep','1');tracked.hash='proof';
  const response=await page.goto(tracked.href,{waitUntil:'domcontentloaded',timeout:45000});
  await page.waitForURL('**/desk/**');
  await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  if(new URL(page.url()).hash!=='#proof')failures.push(device+' redirect hash lost');
  const cleaned=new URL(page.url());if(cleaned.searchParams.has('utm_source')||cleaned.searchParams.get('keep')!=='1')failures.push(device+' URL cleanup failed');
  if(!response?.ok())failures.push(device+' root HTTP '+response?.status());
  const legacy=new URL('../atlas-dashboard.html',page.url());await page.goto(legacy.href,{waitUntil:'domcontentloaded'});
  for(const id of ['atlas-main-menu','web3-markets','iran-panel','opportunity-lab','crypto-top50-panel','metals-panel','us-panel','news-panel','chart-panel']){
   if(await page.locator('#'+id).count()!==1)failures.push(device+' root missing #'+id);
  }
  await page.waitForTimeout(1200);
  failures.push(...errors.map(e=>device+' JS '+e));
  if(db.length)failures.push(device+' public root Supabase requests: '+db.join(', '));
  await page.screenshot({path:'atlas-root-'+device.replaceAll(' ','-')+'.png',fullPage:true});
  await context.close();
 }
 await browser.close();
 if(failures.length){console.error(failures.join('\n'));process.exit(1)}
 console.log('Root dashboard desktop and mobile structure/runtime smoke passed');
})().catch(e=>{console.error(e);process.exit(1)});
