'use strict';
const {normalizeCandles, atr} = require('./quant-core.cjs');

const VERSION = 'liquidity-quant-v1';
const INTERVAL = {'1h': 3600000, '4h': 14400000};
const WINDOW = 72;
const THRESHOLD = 60;
const clamp = x => Math.max(-1, Math.min(1, x));
const finite = Number.isFinite;

function closedBars(rows, asOf) {
  if (!Array.isArray(rows)) throw Error('invalid candles');
  const closed = rows.filter(r => {
    const time = Date.parse(r?.time ?? r?.timestamp ?? r?.captured_at);
    if (!finite(time)) throw Error('invalid candle time');
    return time <= asOf;
  });
  const extras = new Map();
  for (const r of closed) {
    if (['open','high','low','close','volume'].some(k =>
      !['number','string'].includes(typeof r[k]) || String(r[k]).trim() === '')) throw Error('missing OHLCV');
    extras.set(Date.parse(r.time ?? r.timestamp ?? r.captured_at), r);
  }
  return normalizeCandles(closed).slice(-WINDOW).map(r => {
    const raw = extras.get(Date.parse(r.time));
    return {...r, quoteVolume: raw.quoteVolume, takerBuyVolume: raw.takerBuyVolume};
  });
}

// Zone bounds stay fixed. A wick can fill a gap. Only a close through its far edge inverts it.
function gapZones(bars) {
  let zones = [];
  let events = [];
  for (let i = 2; i < bars.length; i++) {
    const b = bars[i], left = bars[i-2];
    events = [];
    zones = zones.filter(z => {
      const beyond = z.direction === 'LONG' ? b.close < z.low : b.close > z.high;
      if (beyond) {
        if (z.state === 'inverse') return false;
        z.direction = z.direction === 'LONG' ? 'SHORT' : 'LONG';
        Object.assign(z, {state:'inverse', inverted_at:b.time, retested:false});
        events.push({type:'ifvg_inversion', direction:z.direction, level:z.direction === 'LONG' ? z.high : z.low});
      } else if (b.low <= z.high && b.high >= z.low) {
        if (z.state === 'inverse') {
          const rejected = z.direction === 'LONG' ? b.close > z.high : b.close < z.low;
          if (rejected && !z.retested) {
            z.retested = true;
            events.push({type:'ifvg_retest', direction:z.direction, level:z.direction === 'LONG' ? z.high : z.low});
          }
        } else if (z.state !== 'filled') {
          const filled = z.direction === 'LONG' ? b.low <= z.low : b.high >= z.high;
          z.state = filled ? 'filled' : 'touched';
        }
      }
      return true;
    });
    const direction = b.low > left.high ? 'LONG' : b.high < left.low ? 'SHORT' : null;
    if (direction) zones.push({direction, original:direction, low:direction === 'LONG' ? left.high : b.high,
      high:direction === 'LONG' ? b.low : left.low, formed_at:b.time, state:'open'});
  }
  return {zones, events};
}

function sessionVwap(bars, step) {
  const start = Math.floor((Date.parse(bars.at(-1).time) - step) / 86400000) * 86400000;
  const session = bars.filter(b => Date.parse(b.time) > start);
  if (Date.parse(session[0].time) - step !== start) return {value:null, method:'partial_session'};
  let base = 0, quote = 0;
  const actual = session.every(b => finite(b.quoteVolume) && b.quoteVolume >= 0 &&
    (b.volume === 0 ? b.quoteVolume === 0 : b.quoteVolume > 0 &&
     b.quoteVolume >= b.low*b.volume*(1-1e-6) && b.quoteVolume <= b.high*b.volume*(1+1e-6)));
  for (const b of session) {
    base += b.volume;
    quote += actual ? b.quoteVolume : (b.high+b.low+b.close)/3*b.volume;
  }
  return {value:base > 0 ? quote/base : null, method:actual ? 'turnover/base_volume' : 'HLC3_proxy',
    anchor:new Date(start).toISOString()};
}

function radar(rows, {asOf,intervalMs,lookback=20,riskPct=1.5,equity=1000,feeBps=10,slippageBps=5}={}) {
  const unavailable = reason => ({status:'unavailable', reason, mode:'shadow'});
  if (!finite(asOf) || !Number.isInteger(intervalMs) || intervalMs<=0 ||
      !Number.isInteger(lookback) || lookback<14 || lookback+15>WINDOW ||
      ![riskPct,equity,feeBps,slippageBps].every(finite) || riskPct<=0 || riskPct>1.5 ||
      equity<=0 || feeBps<0 || slippageBps<0) return unavailable('invalid_configuration');
  let bars;
  try { bars=closedBars(rows,asOf); } catch { return unavailable('invalid_candles'); }
  if (bars.length<lookback+15) return unavailable('insufficient_history');
  const last=bars.at(-1);
  if (asOf-Date.parse(last.time)>=intervalMs || bars.some((b,i) =>
      Date.parse(b.time)%intervalMs || (i && Date.parse(b.time)-Date.parse(bars[i-1].time)!==intervalMs)))
    return unavailable('stale_or_gapped');
  const history=bars.slice(-lookback-1,-1);
  const upper=Math.max(...history.map(b => b.high)), lower=Math.min(...history.map(b => b.low));
  const range=atr(bars.slice(0,-1)).at(-1);
  if (!(range>0)) return unavailable('zero_volatility');
  const bull=last.low<lower && last.close>lower, bear=last.high>upper && last.close<upper;
  const meanVol=history.reduce((s,b) => s+b.volume,0)/lookback;
  const relativeVolume=meanVol>0 ? last.volume/meanVol : null;
  const gaps=gapZones(bars);
  const fvg=last.low>bars.at(-3).high ? 'bullish' : last.high<bars.at(-3).low ? 'bearish' : null;
  const base={mode:'shadow',as_of:new Date(asOf).toISOString(),candle_close:last.time,upper,lower,
    atr:range,relativeVolume,fvg,vwap:sessionVwap(bars,intervalMs),zones:gaps.zones,
    gap_events:gaps.events,trap:bull && !bear ? 'bear_trap' : bear && !bull ? 'bull_trap' : null,
    liquidity_type:'OHLCV proxy',score:null,probability:null};
  if (bull && bear) return {...base,status:'INVALIDATED',reason:'ambiguous_dual_sweep'};
  const nearLow=Math.abs(last.close-lower)<=0.5*range, nearHigh=Math.abs(last.close-upper)<=0.5*range;
  const direction=bull ? 'LONG' : bear ? 'SHORT' : nearLow && !nearHigh ? 'LONG' : nearHigh && !nearLow ? 'SHORT' : null;
  if (!direction) return {...base,status:'WATCH',direction:null};
  if (!(bull || bear) || relativeVolume===null || relativeVolume<1.2)
    return {...base,status:bull || bear ? 'EARLY_WARNING' : 'WATCH',direction,
      reason:bull || bear ? 'sweep_without_volume_confirmation' : 'near_liquidity'};
  const sign=direction==='LONG' ? 1 : -1, entry=last.close;
  const stop=sign===1 ? last.low-.25*range : last.high+.25*range;
  const cost=entry*(feeBps+slippageBps)/10000*2, unitRisk=Math.abs(entry-stop)+cost;
  const target=entry+sign*(2*unitRisk+cost);
  if (stop<=0 || target<=0 || !finite(unitRisk) || unitRisk<=0) return {...base,status:'INVALIDATED',reason:'invalid_risk'};
  const quantity=Math.min(equity*riskPct/100/unitRisk,equity/entry);
  return {...base,status:'CONFIRMED',direction,entry_reference:entry,stop,target,quantity,net_rr:2,
    planned_loss:quantity*unitRisk,execution:'next executable quote; reprice and revalidate',live_orders:false};
}

function derivativeIndex(packet) {
  function series(rows, valid) {
    const byTime = new Map();
    for (const r of rows ?? []) {
      if (!Number.isSafeInteger(r?.t) || r.t<0) continue;
      const conflict=byTime.has(r.t) && JSON.stringify(byTime.get(r.t))!==JSON.stringify(r);
      // Quarantine a missing, zero or conflicting quote at its own timestamp.
      byTime.set(r.t,valid(r) && !conflict ? r : null);
    }
    return byTime;
  }
  const oi=series(packet.interest,r => finite(r.value) && r.value>0);
  const funding=[...series(packet.funding,r => finite(r.rate) && Math.abs(r.rate)<1 && ((finite(r.mark) && r.mark>0) || (packet.venue==='GATE_USDT' && r.mark===null))).values()].filter(Boolean).sort((a,b)=>a.t-b.t);
  return {oi,funding};
}

function candidate(r, last, previous) {
  if (r.status==='INVALIDATED') return null;
  if (r.trap) return {type:r.trap,direction:r.trap==='bear_trap'?'LONG':'SHORT',level:r.trap==='bear_trap'?r.lower:r.upper};
  if (last.close>r.upper) return {type:'breakout',direction:'LONG',level:r.upper};
  if (last.close<r.lower) return {type:'breakdown',direction:'SHORT',level:r.lower};
  const events=r.gap_events;
  if (events.length && events.every(e=>e.direction===events[0].direction)) return events.at(-1);
  if (r.relativeVolume>=1 && last.close>previous.close && r.upper-last.close<=.5*r.atr)
    return {type:'resistance_pressure',direction:'LONG',level:r.upper};
  if (r.relativeVolume>=1 && last.close<previous.close && last.close-r.lower<=.5*r.atr)
    return {type:'support_pressure',direction:'SHORT',level:r.lower};
  return null;
}

function assess(packet, index=derivativeIndex(packet)) {
  const {asOf,symbol,venue,timeframe}=packet, step=INTERVAL[timeframe];
  if (!['BINANCE_USDM','GATE_USDT'].includes(venue) || !/^[A-Z0-9]{2,24}USDT$/.test(symbol) || !step) throw Error('unsupported market');
  const r=radar(packet.candles,{asOf,intervalMs:step});
  const base={model_version:VERSION,venue,symbol,timeframe,candle_close:r.candle_close??null,
    status:'unavailable',direction:null,quant_score:null,alert:false,details:{reason:r.reason}};
  if (!r.candle_close) return base;
  const t=Date.parse(r.candle_close), bars=closedBars(packet.candles,asOf);
  const last=bars.at(-1), prev=bars.at(-2), event=candidate(r,last,prev);
  const before=index.oi.get(t-step), now=index.oi.get(t), fund=index.funding.findLast(x=>x.t<=t);
  const flow=venue==='GATE_USDT' ? (packet.flowClose===t ? packet.flowFraction : null) :
    (finite(last.takerBuyVolume) && last.volume>0 ? last.takerBuyVolume/last.volume : null);
  const evidence={taker_buy_fraction:flow,close:last.close,upper:r.upper,lower:r.lower,atr:r.atr,vwap:r.vwap,relative_volume:r.relativeVolume,
    fvg:r.fvg,zones:r.zones.slice(-12),trap:r.trap,event:event?.type??null,trigger_level:event?.level??null,
    open_interest:now??null,previous_open_interest:before??null,funding:fund??null,
    observed_candle:r.candle_close,volume:last.volume,quote_volume:last.quoteVolume??null,taker_buy_volume:last.takerBuyVolume??null};
  base.details=evidence;
  if (r.status==='INVALIDATED') return {...base,status:'invalidated',details:{...evidence,reason:r.reason}};
  if (!before || !now || !fund || t-fund.t>8*3600000+300000 || !(r.vwap.value>0) ||
      r.vwap.method!=='turnover/base_volume' || !(last.volume>0) || !(r.relativeVolume>0) ||
      !finite(flow) || flow<0 || flow>1)
    return {...base,details:{...evidence,reason:'incomplete_market_or_derivatives'}};
  const priceMove=clamp((last.close-prev.close)/r.atr);
  const sign=event ? (event.direction==='LONG'?1:-1) : 0;
  const oiChange=now.value/before.value-1;
  // Contract count is directionless. Increasing OI reinforces the observed price direction.
  const factors={structure:sign,vwap:clamp((last.close-r.vwap.value)/r.atr),
    momentum:clamp((last.close-bars.at(-4).close)/(2*r.atr)),
    taker_flow:clamp((2*flow-1)*Math.min(3,r.relativeVolume)*2),
    open_interest:clamp(oiChange/.01)*priceMove,funding:clamp(-fund.rate/.001)};
  const weights={structure:25,vwap:20,momentum:15,taker_flow:15,open_interest:15,funding:10};
  const score=Math.round((50+Object.keys(weights).reduce((n,k)=>n+weights[k]*factors[k],0)/2)*10)/10;
  const conviction=sign>0 ? score : sign<0 ? 100-score : 0;
  const stop=sign>0 ? Math.min(last.low,event.level)-.25*r.atr :
    sign<0 ? Math.max(last.high,event.level)+.25*r.atr : null;
  const alert=!!event && conviction>=THRESHOLD && stop>0;
  const action=sign>0 ? 'watch_upside_confirmation' : sign<0 ? 'review_downside_risk' : 'monitor';
  return {...base,status:alert?'early_warning':'watch',direction:event?.direction??null,quant_score:score,alert,
    details:{...evidence,factors,weights,oi_change:oiChange,invalidation:stop,action,
      urgency:alert && conviction>=75?'high':alert?'watch':'routine'}};
}

module.exports={radar,gapZones,sessionVwap,derivativeIndex,assess,INTERVAL,VERSION,WINDOW,THRESHOLD};
if (require.main===module) {
  const packets=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  process.stdout.write(JSON.stringify(packets.map(p=>assess(p))));
}
