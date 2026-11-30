'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),{radar}=require('../research/atlas-liquidity.cjs');
const intervalMs=3600000,base=Date.UTC(2026,0,1);
const rows=Array.from({length:40},(_,i)=>({time:new Date(base+i*intervalMs).toISOString(),open:100,high:102,low:98,close:100,volume:100}));
const opts={asOf:base+39*intervalMs,intervalMs};
test('closed candle bullish sweep and cost aware risk',()=>{const c=rows.map(x=>({...x}));Object.assign(c[39],{low:96,close:101,volume:200});const r=radar(c,opts);a.equal(r.status,'CONFIRMED');a.equal(r.direction,'LONG');a.ok(r.planned_loss<=15);a.equal(r.live_orders,false);a.equal(r.net_rr,2)});
test('future candle cannot change result',()=>{const future={...rows[39],time:new Date(base+40*intervalMs).toISOString(),low:90};a.deepEqual(radar([...rows,future],opts),radar(rows,opts))});
test('stale and missing data fail closed',()=>{a.equal(radar(rows,{...opts,asOf:opts.asOf+intervalMs}).status,'unavailable');a.equal(radar(rows.filter((_,i)=>i!==38),opts).status,'unavailable');a.equal(radar([],opts).status,'unavailable')});
test('dual sweep invalidated',()=>{const c=rows.map(x=>({...x}));Object.assign(c[39],{low:96,high:104});a.equal(radar(c,opts).status,'INVALIDATED')});
test('unconfirmed sweep is warning not trade',()=>{const c=rows.map(x=>({...x}));c[39].low=96;const r=radar(c,opts);a.equal(r.status,'EARLY_WARNING');a.equal(r.quantity,undefined)});

const {sessionVwap,gapZones,assess}=require('../research/atlas-liquidity.cjs');
test('UTC VWAP uses actual turnover and isolates the next session',()=>{
 const bar=(h,v,q)=>({time:new Date(base+h*intervalMs).toISOString(),high:110,low:90,close:100,volume:v,quoteVolume:q});
 a.equal(sessionVwap([bar(1,2,200),bar(2,1,106)],intervalMs).value,102);
 a.equal(sessionVwap([bar(24,2,200),bar(25,1,106)],intervalMs).value,106);
});
test('a close beyond a bullish gap inverts it and the subsequent retest is bearish',()=>{
 const bars=[[11,9,10],[14,10,12],[16,13,14],[12,9,10],[12,9,10]].map(([high,low,close],i)=>({high,low,close,time:String(i)}));
 a.ok(gapZones(bars.slice(0,4)).events.some(e=>e.type==='ifvg_inversion' && e.direction==='SHORT'));
 a.ok(gapZones(bars).events.some(e=>e.type==='ifvg_retest' && e.direction==='SHORT'));
});
test('future OI cannot replace missing OI on the signal bar',()=>{
 const p={symbol:'BTCUSDT',venue:'BINANCE_USDM',timeframe:'1h',asOf:opts.asOf,
 candles:rows.map(r=>({...r,quoteVolume:10000,takerBuyVolume:55})),
 interest:[{t:opts.asOf-intervalMs,value:10},{t:opts.asOf,value:11}],
 funding:[{t:opts.asOf-intervalMs,rate:0,mark:100}]};
 a.ok(Number.isFinite(assess(p).quant_score));
 p.interest[1].t+=intervalMs;
 a.equal(assess(p).quant_score,null);
 a.equal(assess(p).alert,false);
});
