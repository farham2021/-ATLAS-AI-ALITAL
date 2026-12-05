const assert=require('node:assert/strict');
const fs=require('node:fs');
const {createHash}=require('node:crypto');
function fixture(){
 const now=new Date().toISOString();
 const metal=(symbol,instrument,price)=>({symbol,instrument,source:'OKX perpetual',proxy:true,latest_price:price,unit:'USDT/troy oz (perpetual; NOT spot)',latest_at:now,sample_count:250,coverage_hours:996,changes:[{hours:4,status:'observed',change_pct:1,direction:'up'}],stale:false,status:'OK',ema200:price*.98,atr14:10,bias:'BULLISH',decision:'WAIT'});
 const state={schema:'ATLAS_JEV_V3',ts_utc:now,status:'PARTIAL',tokens_used:0,supabase_reads:0,errors:{},top50:{checked_at:now,items:Array.from({length:50},(_,i)=>({rank:i+1,symbol:i===0?'BTC':'T'+i,name:'Fixture '+i,price_usd:100+i,price_at:now,price_change_24h:0}))},assets:[{symbol:'BTC',price:100,ema200:99,rsi:48,d1_trend:'BULLISH',h4_trend:'BULLISH',h1_trend:'NEUTRAL',mtf_aligned:true,fr_pct:.04,oi_usd:1000000,crowding:'CROWDED_LONG',timeframes:{'1d':{closed_at:now},'1h':{closed_at:now}},side:'LONG',entry:100,sl:90,tp1:115,tp2:125,rr:2.5,source:'OKX_SWAP',candle_closed_at:now},{symbol:'ETH',price:50,ema200:55,rsi:50,side:'WAIT',entry:null,sl:null,tp1:null,tp2:null,source:'BYBIT_LINEAR',candle_closed_at:now}],spot_fallback:[{symbol:'CAKE',price_usd:2,price_at:now,source:'CoinGecko',market:'SPOT_ONLY',side:'WAIT'}],derivatives:{status:'OK',fetched_at:now,symbols:{BTC:{status:'OK',open_interest_usd:1000000,oi_at:now,funding_rate_pct:.01,funding_at:now}}},radar:{risk_radar:[{symbol:'BTC',market:'CRYPTO_PERP',alert_level:'high',risk_score:50,regime:'EXTREME_RSI',rsi:75,atr_pct:2,captured_at:now}],coverage:{crypto:1},method:'fixture'},reports:Object.fromEntries(['HOURLY','DEEP4H','DAILY16','NIGHTLY23'].map(c=>[c,{status:'SNAPSHOT_VIEW',generated_at:now,summary:'Fixture research report',rows:[{symbol:'BTC',direction:'WAIT',decision_state:'RESEARCH_ONLY',price:100,rsi:50,ema200:99}]}])),iran:{status:'OK',source:'BRSAPI',retrieved_at:now,items:[{symbol:'فولاد',name:'فولاد مبارکه',price:2500,price_toman:250,pct:2,captured_at:now,source:'BRSAPI'},{symbol:'طلا',name:'صندوق طلا',price:5000,price_toman:500,pct:1,captured_at:now,source:'BRSAPI'}],funds:[{symbol:'طلا',name:'صندوق طلا',price:5000,price_toman:500,nav:null}],fx:[{symbol:'USD_IRR',price:1000000,price_toman:100000,captured_at:now}]},metals:{XAUUSD:metal('XAUUSD','XAU-USDT-SWAP',2400),XAGUSD:metal('XAGUSD','XAG-USDT-SWAP',30)},us:{groups:{indices:['TVC:SPX'],mega_cap:['NASDAQ:AAPL'],etfs:['AMEX:SPY'],futures:['CME_MINI:ES1!']},symbols:['NASDAQ:AAPL','TVC:SPX'],mode:'external_chart',quotes_status:'PARTIAL',quotes:[{symbol:'TVC:SPX',price:5000,unit:'index points',source:'Fixture',captured_at:now,status:'OK'}]},news:{items:[{title:'Bitcoin fixture headline',link:'https://example.com/fixture',source:'Fixture',published:now}],sources_ok:['Fixture'],degraded:false},macro:{status:'EMPTY',fetched_at_utc:now,events:[]},liquidity:{status:'EMPTY',items:[]},oos_baseline:{status:'SCENARIO_ONLY_NOT_ACCEPTED',reason:'offline test fixture only',trades:12,win_rate:.5,net_r:2,max_dd_r:3,funding_empirical:false}};
 state.observations={status:'OBSERVED',candidates:[state.assets[0]],watch:[{symbol:'ETH',side:'WATCH',rsi:50,d1_trend:'UNKNOWN',h4_trend:'BEARISH',source:'BYBIT_LINEAR',candle_closed_at:now}],alerts:[{symbol:'BTCUSDT',type:'LIQUIDITY_early_warning',direction:'SHORT',source:'GATE_USDT',timeframe:'4h',timestamp:now,delivery:'UNVERIFIED'}]};
 const payload=JSON.stringify(state);
 return JSON.stringify({schema:state.schema,payload,sha256:createHash('sha256').update(payload).digest('hex')});
}
if(process.argv[2]==='--fixture'){fs.writeFileSync(process.argv[3],fixture());console.log('Synthetic test-only JEV generated');}
else (async()=>{
 const {chromium,devices}=require('playwright');
 const url=process.env.ATLAS_TEST_URL||'http://127.0.0.1:8765/desk/';
 const origin=new URL(url).origin;
 const browser=await chromium.launch({headless:true,args:['--disable-dev-shm-usage']});
 try{
 for(const [name,opts] of [['Desktop Chrome',{viewport:{width:1365,height:900}}],['iPhone 13',devices['iPhone 13']]]){
  const context=await browser.newContext({...opts,serviceWorkers:'block'}),page=await context.newPage(),supabase=[],errors=[],snapshots=[];
  page.on('request',req=>{const u=new URL(req.url());if(u.hostname.endsWith('.supabase.co'))supabase.push(u.href);if(u.pathname.endsWith('/atlas_state.jev.json'))snapshots.push(u.href)});
  page.on('pageerror',e=>errors.push(e.message));
  // Block external network so a regression cannot issue real DB traffic.
  await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
  const tracked=new URL(url);tracked.searchParams.set('utm_source','test');tracked.searchParams.set('UTM_campaign','test');tracked.searchParams.set('keep','1');
  const response=await page.goto(tracked.href,{waitUntil:'domcontentloaded'});
  const cleaned=new URL(page.url());assert.equal(cleaned.searchParams.get('keep'),'1');assert(![...cleaned.searchParams.keys()].some(k=>/^utm_/i.test(k)),'tracking params remain');
  assert(response.ok());
  await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  // A valid but expired envelope must fail closed with the real timestamp.
  const env=JSON.parse(fixture()),old=JSON.parse(env.payload);old.ts_utc=new Date(Date.now()-7*3600000).toISOString();
  env.payload=JSON.stringify(old);env.sha256=createHash('sha256').update(env.payload).digest('hex');
  let expired=true;
  await page.route('**/atlas_state.jev.json',r=>r.fulfill({status:200,contentType:'application/json',body:expired?JSON.stringify(env):fixture()}));
  await page.reload({waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('JEV stale'));
  assert((await page.locator('#notice').innerText()).includes(old.ts_utc));
  assert.equal(await page.locator('#jev-mtf-matrix tr[data-symbol]').count(),0);
  expired=false;
  await Promise.all([page.waitForNavigation({waitUntil:'domcontentloaded'}),page.locator('#refresh').click()]);
  await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  assert(!((await page.locator('#notice').innerText()).includes('JEV stale')));
  await page.unroute('**/atlas_state.jev.json');

  // Exercise missing canonical path using the identical desk copy, not a network fallback.
  await page.route('**/atlas_state.jev.json',r=>new URL(r.request().url()).pathname==='/atlas_state.jev.json'?r.fulfill({status:404,body:'missing canonical fixture'}):r.continue());
  await page.reload({waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  assert(snapshots.some(x=>x.endsWith('/desk/atlas_state.jev.json')),'Desk copy fallback not exercised');
  async function tab(id,group){
   const b=page.locator('#atlas-primary-nav button[data-group="'+group+'"]');
   await b.click();if(id!==({markets:'charts',ai:'radar',macro:'news',home:'futures'})[group])await page.locator('#nav button[data-tab="'+id+'"]').click();
   await page.locator('#'+id).waitFor({state:'visible'});
  }
  // Test actual menu visibility and unique coverage, rather than source-code substrings.
  const groups={home:['futures','auto-lab','home','opportunities','portfolio'],markets:['charts','crypto','metals','iran','us'],macro:['news'],ai:['radar','operations','reports','alerts']};
  assert.equal(await page.locator('#atlas-primary-nav button').count(),4);
  await page.locator('#futures').waitFor({state:'visible'});
  assert.equal(await page.locator('footer').count(),1);
  assert.match(await page.locator('footer').innerText(),/Paper Only/);
  assert.equal(await page.locator('footer a[href="mailto:bunnytrader1980@gmail.com"]').count(),1);
  assert.match(await page.locator('footer').innerText(),/bunnytrader1980@gmail\.com/);
  assert.equal(await page.locator('footer a[href*="YourChannelID"], footer a[href*="YourSupportID"]').count(),0);
  for(const [group,ids] of Object.entries(groups)){
   await page.locator('#atlas-primary-nav button[data-group="'+group+'"]').click();
   assert.equal(await page.locator('#atlas-primary-nav button[data-group="'+group+'"]').getAttribute('aria-selected'),'true');
   assert.equal(await page.locator('#nav').isVisible(),ids.length>1);
   const visible=await page.locator('#nav button').evaluateAll(bs=>bs.filter(b=>!b.hidden).map(b=>b.dataset.tab));
   assert.deepEqual([...visible].sort(),[...ids].sort());
   for(const id of ids){assert.equal(await page.locator('#'+id).count(),1);}
   await page.locator('#'+ids[0]).waitFor({state:'visible'});
   for(const id of Object.values(groups).flat().filter(id=>id!==ids[0]))assert(!(await page.locator('#'+id).isVisible()),'inactive panel visible: '+id);
  }
  // Independent paper lab: verify a coherent state/journal pair in the real UI.
  const labNow=Math.floor(Date.now()/1000),labJournal=JSON.stringify({id:1,type:'ARM',at:labNow})+'\n';
  const labState={schema:1,mode:'PAPER',status:'ACTIVE',start:labNow-60,end:labNow-60+336*3600,cursor:labNow-60,observed:labNow,cash:4000,equity:4000,peak:4000,worst_dd:0,open_risk:0,positions:{},pending:{},curve:[],validation:{ok:true},limits:{capital:4000,trade:.015,book:.045,drawdown:.1,hours:336,symbols:Array.from({length:24},(_,i)=>'TEST'+i)},journal_count:1,journal_sha256:createHash('sha256').update(labJournal).digest('hex')};
  const labUnsigned=JSON.stringify(labState);labState.sha256=createHash('sha256').update(labUnsigned).digest('hex');
  await page.route('https://raw.githubusercontent.com/farham2021/ATLAS-Trading-Lab/main/data/**',r=>r.fulfill({status:200,headers:{'access-control-allow-origin':'*'},contentType:'text/plain',body:new URL(r.request().url()).pathname.endsWith('state.json')?JSON.stringify(labState):labJournal}));
  await tab('auto-lab','home');
  await page.waitForFunction(()=>document.querySelector('#auto-lab-body').textContent.includes('SHA-256 verified'));
  assert.match(await page.locator('#auto-lab-body').innerText(),/4,000/);
  await page.unroute('https://raw.githubusercontent.com/farham2021/ATLAS-Trading-Lab/main/data/**');
  await tab('futures','home');
  assert.equal(await page.locator('#laboratory').count(),1);assert(!(await page.locator('#laboratory').isVisible()));assert.equal(await page.locator('#atlas-spot-lab').count(),1);assert.equal(await page.locator('#nav button[data-tab="laboratory"]').count(),0);
  if(name==='iPhone 13'){const nav=await page.locator('#atlas-primary-nav').evaluate(x=>({position:getComputedStyle(x).position,top:x.getBoundingClientRect().top,bottom:x.getBoundingClientRect().bottom,height:innerHeight}));assert.equal(nav.position,'fixed');assert(nav.bottom<=nav.height+2&&nav.top>nav.height/2,'mobile navigation not at bottom');}
  await page.waitForFunction(()=>document.querySelector('#paperChart').dataset.chartSymbol==='OKX:BTCUSDT.P');
  assert.equal(await page.locator('#paperChartTf').inputValue(),'240');
  assert.equal(await page.locator('#paperChartSymbol').inputValue(),'BTC');
  assert.equal(await page.locator('#paperChart a[href*="tradingview.com/chart/"]').count(),1);
  await page.waitForFunction(()=>document.querySelector('#jev-mtf-matrix').textContent.includes('CROWDED_LONG'));
  await page.waitForFunction(()=>document.querySelector('#jev-mtf-matrix').textContent.includes('CROWDED_LONG'));
  assert.match(await page.locator('#jev-mtf-matrix tr[data-symbol="BTC"]').innerText(),/ALIGNED.*0\.04.*1,000,000.*CROWDED_LONG/s);
  assert.match(await page.locator('#jev-mtf-matrix').innerText(),/CoinGecko · Spot only.*CAKE.*WAIT/s);
  await page.locator('#jev-mtf-matrix tr[data-symbol="BTC"]').click();
  await page.waitForFunction(()=>document.querySelector('#paperChart').dataset.chartSymbol==='OKX:BTCUSDT.P'&&document.querySelector('#fEntry').value==='100');
  assert.match(await page.locator('#fResult').innerText(),/MODEL CHECK PASS/);
  assert.match(await page.locator('#fResult').innerText(),/Required margin/);
  await page.locator('#fLeverage').selectOption('3');await page.locator('#fSl').fill('60');await page.locator('#fTp1').fill('180');await page.locator('#fTp2').fill('190');
  assert.match(await page.locator('#fResult').innerText(),/LIQUIDATION BEFORE SL/);assert(await page.locator('#fPaper').isDisabled());assert.match(await page.locator('#fSetupStatus').innerText(),/MANUAL EDIT/);
  const math=await page.evaluate(()=>{const base={entry:100,sl:90,tp1:120,tp2:125,equity_usdt:1000,risk_pct:1,leverage:3,side:'LONG'};return {long:modelPaperRisk(base,.5,.05),short:modelPaperRisk({...base,side:'SHORT',sl:110,tp1:80,tp2:75},.5,.05),bad:modelPaperRisk({...base,side:'SHORT'},.5,.05),wait:modelPaperRisk({...base,side:''},.5,.05),margin:modelPaperRisk({...base,sl:99.99,leverage:1},.5,.05),invalid:modelPaperRisk({...base,leverage:4},.5,.05)}});
  assert(Math.abs(math.long.qty-1)<1e-8&&Math.abs(math.long.liq-100*(1-1/3)/.9945)<1e-8);assert(Math.abs(math.short.liq-100*(1+1/3)/1.0055)<1e-8);assert(!math.bad.valid&&!math.wait.valid&&!math.margin.canSave&&!math.invalid.valid);
  await tab('crypto','markets');
  await page.locator('#coin').selectOption('BTC');await page.locator('#tf').selectOption('4h');await page.locator('#analyze').click();assert.match(await page.locator('#analysis').innerText(),/BULLISH.*OKX_SWAP/);await page.locator('#tf').selectOption('24h');await page.locator('#analyze').click();assert.match(await page.locator('#analysis').innerText(),/BULLISH.*OKX_SWAP/);
  assert.match(await page.locator('#cryptolist').innerText(),/BTC/);
  await tab('iran','markets');
  await page.waitForFunction(()=>document.querySelectorAll('#iranSymbol option').length===2);
  assert.match(await page.locator('#iranlist').innerText(),/فولاد/);
  await page.locator('#iranSymbol').selectOption('فولاد');await page.locator('#iranAnalyze').click();
  assert.match(await page.locator('#iranAnalysis').innerText(),/250/);
  await page.locator('#iran-search').fill('طلا');assert.equal(await page.locator('#iranlist .row').count(),1);
  assert.match(await page.locator('#iran-fx-list').innerText(),/100,000/);
  assert.match(await page.locator('#iran-fund-list').innerText(),/طلا/);
  await tab('metals','markets');
  await page.locator('#metalSymbol').selectOption('XAUUSD');
  await page.locator('#metalTf').selectOption('4h');
  await page.locator('#metalAnalyze').click();
  await page.waitForFunction(()=>{const t=document.querySelector('#metalAnalysis').textContent;return t.includes('XAUUSD')&&t.includes('OKX perpetual')&&/2,400|2400/.test(t)});
  await page.locator('#metalSymbol').selectOption('XAGUSD');
  await page.waitForFunction(()=>{const t=document.querySelector('#metalAnalysis').textContent;return t.includes('XAGUSD')&&t.includes('OKX perpetual')});
  await tab('us','markets');
  await page.waitForFunction(()=>document.querySelector('#usSymbol').options.length>0);
  await page.waitForFunction(()=>document.querySelector('#us-jev-quotes').textContent.includes('TVC:SPX'));
  await page.locator('#usChartBtn').click();
  await tab('news','macro');
  await page.locator('#newsSymbol').selectOption('');
  await page.locator('#newsLoad').click();
  await page.waitForFunction(()=>document.querySelector('#newsRows').textContent.includes('Bitcoin fixture headline'));
  await tab('charts','markets');await page.locator('#chartShow').click();
  await tab('radar','ai');await page.waitForFunction(()=>document.querySelector('#radarRows').textContent.includes('BTC'));assert.match(await page.locator('#desk-jev-oos').innerText(),/SCENARIO_ONLY_NOT_ACCEPTED/);assert.match(await page.locator('#auditStats').innerText(),/Trades: 12/);
  await tab('operations','ai');await page.locator('#opsRefresh').click();
  await page.waitForFunction(()=>document.querySelector('#opsService').textContent.includes('JEV snapshot'));
  assert.equal(await page.locator('#opsCount').innerText(),'1');assert.match(await page.locator('#opsAlerts').innerText(),/BTCUSDT.*GATE_USDT/s);
  await tab('alerts','ai');assert.match(await page.locator('#allalerts').innerText(),/BTCUSDT.*GATE_USDT/s);
  await tab('opportunities','home');assert.match(await page.locator('#signals').innerText(),/ETH.*WATCH/s);
  await tab('reports','ai');await page.locator('#reportLoad').click();await page.waitForFunction(()=>document.querySelector('#reportDetails').textContent.includes('Fixture research report'));assert(!((await page.locator('#reportDetails').innerText()).includes('HTTP 503')));
  await tab('futures','home');
  await page.waitForFunction(()=>document.querySelectorAll('#fSymbol option').length===2);
  await page.locator('#fSymbol').selectOption('BTC');assert.equal(await page.locator('#fEntry').inputValue(),'100');assert.equal(await page.locator('#fSl').inputValue(),'90');assert.equal(await page.locator('#fTp2').inputValue(),'125');assert.match(await page.locator('#fSetupStatus').innerText(),/RESEARCH_ONLY/);
  await page.locator('#fPaper').click();
  assert.match(await page.locator('#fResult').innerText(),/Paper saved locally/);
  assert.match(await page.locator('#paperOrders').innerText(),/BTC.*OPEN/s);
  await page.locator('#paperOrders input').nth(0).fill('120');await page.locator('#paperOrders input').nth(1).fill('1');await page.locator('#paperOrders button').click();
  assert.match(await page.locator('#paperOrders').innerText(),/CLOSED.*Net simulated PnL/s);
  await tab('portfolio','home');await page.locator('#journalNote').fill('offline journal fixture');await page.locator('#journalAddNote').click();
  const backup=await page.evaluate(()=>window.AtlasJournal.exportJSON());assert.equal(JSON.parse(backup).records.length,2);
  await page.locator('#journalImport').setInputFiles({name:'backup.json',mimeType:'application/json',buffer:Buffer.from(backup)});
  await page.waitForFunction(()=>document.querySelector('#journalStatus').textContent.includes('Backup merged'));
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),2);
  await page.locator('#journalImport').setInputFiles({name:'bad.json',mimeType:'application/json',buffer:Buffer.from('{"schema":"bad"}')});
  await page.waitForFunction(()=>document.querySelector('#journalStatus').textContent.includes('Import rejected'));
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),2);
  await tab('futures','home');await page.waitForFunction(()=>document.querySelectorAll('#fSymbol option').length===2);
  await page.locator('#fSymbol').selectOption('ETH');assert.equal(await page.locator('#fEntry').inputValue(),'');assert.equal(await page.locator('#fSide').inputValue(),'');assert.match(await page.locator('#fSetupStatus').innerText(),/WAIT/);assert(await page.locator('#fPaper').isDisabled());assert.equal(await page.locator('#paperChart').getAttribute('data-chart-symbol'),'BYBIT:ETHUSDT.P');
  await page.locator('#language').selectOption('en');
  const locale=await page.evaluate(()=>({en:document.documentElement.lang,utc:fmt('2026-11-13T16:26:08Z'),fa:(()=>{const old=currentLang;currentLang='fa';const v=fmt('2026-11-13T16:26:08Z');currentLang=old;return v})()}));
  assert.equal(locale.en,'en');assert.match(locale.utc,/2026.*UTC/);assert.match(locale.fa,/تهران/);
  assert.equal(supabase.length,0,name+' unexpected Supabase calls: '+supabase.join(', '));
  assert(snapshots.length>0,'JEV snapshot never fetched');
  assert.equal(errors.length,0,name+' page errors: '+errors.join('; '));
  assert(!((await page.locator('body').innerText()).includes('HTTP 402')));assert(!((await page.locator('#notice').innerText()).includes('production reports')));
  // The mobile emulation viewport is the relevant responsive-layout evidence.
  // Full-document capture of the wide market table can exceed Chromium's compositor bounds.
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:'atlas-desk-'+name.replaceAll(' ','-')+'.png',fullPage:false,animations:'disabled',caret:'hide'});
  // Verify the published compatibility alias with canonical state still returning 404.
  const alias=new URL('../docs/',url).href;
  const aliasTracked=new URL(alias);aliasTracked.searchParams.set('utm_medium','test');aliasTracked.searchParams.set('keep','1');
  const aliasResponse=await page.goto(aliasTracked.href,{waitUntil:'domcontentloaded'});
  assert.equal(new URL(page.url()).searchParams.get('keep'),'1');assert(!new URL(page.url()).searchParams.has('utm_medium'));
  assert(aliasResponse.ok(),name+' docs page unavailable');
  assert.equal(await page.evaluate(()=>window.AtlasJournal.load().length),2);
  await page.waitForFunction(()=>document.querySelectorAll('#cryptolist .row').length===50);
  assert(snapshots.some(x=>x.endsWith('/docs/atlas_state.jev.json')),name+' docs copy fallback not exercised');
  await tab('metals','markets');await page.locator('#metalSymbol').selectOption('XAUUSD');await page.locator('#metalAnalyze').click();
  await page.waitForFunction(()=>document.querySelector('#metalAnalysis').textContent.includes('OKX perpetual'));
  await tab('reports','ai');await page.locator('#reportLoad').click();
  await page.waitForFunction(()=>document.querySelector('#reportDetails').textContent.includes('Fixture research report'));
  assert.equal(supabase.length,0,name+' alias unexpected Supabase calls');
  assert.equal(errors.length,0,name+' alias page errors: '+errors.join('; '));
  console.log(name+': /docs/ compatibility route PASS with canonical snapshot deliberately missing');
  console.log(name+': PASS (50 asset rows, actual fixture XAU/XAG values, US catalog, news, OOS status, 0 Supabase requests)');
  await context.close();
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
