'use strict';
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const {assess,derivativeIndex,INTERVAL,WINDOW,VERSION,THRESHOLD} = require('./atlas-liquidity.cjs');

const COSTS = {feeBps:5,slippageBps:3,spreadBps:2,riskFraction:.015,horizonBars:6};
const round = n => Number(n.toFixed(4));
const iso = t => new Date(t).toISOString();

function prepare(packet) {
  const index=derivativeIndex(packet), step=INTERVAL[packet.timeframe];
  const bars=packet.candles, times=bars.map(b=>Date.parse(b.time));
  if (times.some((t,i)=>!Number.isSafeInteger(t) || t%step || i && t<=times[i-1])) throw Error('invalid chronology');
  const signals=bars.map((_,i)=>i+1<WINDOW ? null : assess({...packet,asOf:times[i],
    candles:bars.slice(i+1-WINDOW,i+1)},index));
  return {bars,times,signals,rates:index.funding,step};
}

function simulateTrade(data,i,costs) {
  const {bars,times,signals,step,rates}=data, {horizonBars,feeBps,slippageBps,spreadBps}=costs;
  const signal=signals[i], sign=signal.direction==='LONG'?1:-1, stop=signal.details.invalidation;
  const start=times[i], entry=bars[i+1].open, slip=(slippageBps+spreadBps/2)/10000, fee=feeBps/10000;
  if ((entry-stop)*sign<=0) return null;
  const fill=entry*(1+sign*slip);
  const netAt=raw => {
    const exit=raw*(1-sign*slip);
    return sign*(exit-fill)-fee*(fill+exit);
  };
  const risk=-netAt(stop);
  const target=(2*risk+(sign+fee)*fill)/((sign-fee)*(1-sign*slip));
  if (!(risk>0 && target>0 && (target-entry)*sign>0)) return null;
  let end=i+horizonBars, rawExit=bars[end].close, reason='timeout', exitTime=times[end]-1;
  for (let j=i+1;j<=i+horizonBars;j++) {
    const b=bars[j];
    if (times[j]-times[j-1]!==step) return null;
    const gapStop=(b.open-stop)*sign<=0, gapTarget=(b.open-target)*sign>=0;
    const touchedStop=sign>0 ? b.low<=stop : b.high>=stop;
    const touchedTarget=sign>0 ? b.high>=target : b.low<=target;
    if (!(touchedStop || touchedTarget || gapStop || gapTarget)) continue;
    end=j;
    // Use the open on a gap. When intrabar order is unknown, debit the stop first.
    reason=gapStop?'gap_stop':gapTarget?'target':touchedStop?'stop':'target';
    rawExit=gapStop?b.open:gapTarget?target:touchedStop?stop:target;
    exitTime=gapStop || gapTarget ? times[j]-step : times[j]-1;
    break;
  }
  // Funding stamps sometimes carry a 1 ms reporting jitter at the scheduled boundary.
  // The position starts after that boundary. Charge each subsequent settlement at its recorded mark.
  const boundaries=rates.map(r=>({...r,effective:r.t-r.t%1000}));
  const prior=boundaries.findLast(r=>r.effective<=start);
  const after=boundaries.find(r=>r.effective>exitTime);
  if (!prior || !after) return null;
  const due=boundaries.filter(r=>r.effective>start && r.effective<=exitTime);
  const coverage=[prior,...due,after];
  if (coverage.some((r,j)=>j && r.effective-coverage[j-1].effective>8*3600000+1000)) return null;
  const funding=due.reduce((cash,r)=>cash+sign*r.rate*r.mark,0);
  const gross=sign*(rawExit-entry), execution=gross-netAt(rawExit);
  return {end,reason,risk,entry:fill,gross,execution,funding,net:gross-execution-funding};
}

function evaluate(data,from,to,threshold=THRESHOLD,costs=COSTS) {
  const {bars,times,signals,step}=data;
  let equity=1,peak=1,drawdown=0,trades=0,wins=0,gross=0,execution=0,funding=0;
  let warnings=0,favorable=0,lead=0,ambiguous=0,nextAvailable=-1,abstentions=0;
  let opportunities=0,scored=0;
  for (let i=0;i+costs.horizonBars<bars.length;i++) {
    const end=i+costs.horizonBars;
    if (times[i]<from || times[end]>=to) continue; // purge labels crossing the boundary
    opportunities++;
    const s=signals[i];
    if (s?.quant_score!=null) scored++;
    if (!s?.alert || (s.direction==='LONG'?s.quant_score:100-s.quant_score)<threshold) continue;
    if (times[end]-times[i]!==costs.horizonBars*step) continue;
    warnings++;
    const sign=s.direction==='LONG'?1:-1, ref=bars[i].close, distance=s.details.atr;
    for (let j=i+1;j<=end;j++) {
      const up=bars[j].high>=ref+distance, down=bars[j].low<=ref-distance;
      if (!(up || down)) continue;
      if (up && down) ambiguous++;
      else if (sign===1?up:down) { favorable++; lead+=(j-i)*step/3600000; }
      break;
    }
    if (i<nextAvailable) continue;
    const t=simulateTrade(data,i,costs);
    if (!t) { abstentions++; continue; }
    const qty=Math.min(equity*costs.riskFraction/t.risk,equity/t.entry);
    equity+=qty*t.net; peak=Math.max(peak,equity); drawdown=Math.max(drawdown,1-equity/peak);
    trades++; wins+=Number(t.net>0);
    gross+=qty*t.gross;execution+=qty*t.execution;funding+=qty*t.funding;
    nextAvailable=t.end;
  }
  return {from:iso(from),until_exclusive:iso(to),threshold,candidate_bars:opportunities,scored_bars:scored,
    warnings,one_atr_first:favorable,same_bar_ambiguous:ambiguous,
    one_atr_first_pct:warnings?round(favorable/warnings*100):null,
    mean_lead_hours:favorable?round(lead/favorable):null,trades,unpriced_or_invalid_entries:abstentions,wins,
    net_win_pct:trades?round(wins/trades*100):null,gross_pct:round(gross*100),
    fees_spread_slippage_pct:round(execution*100),funding_paid_pct:round(funding*100),
    net_pct:round((equity-1)*100),closed_trade_drawdown_pct:round(drawdown*100)};
}

function run(packet, cuts) {
  const data=prepare(packet);
  if (!Array.isArray(cuts) || cuts.length<4 || cuts.some((v,i)=>!Number.isFinite(v)||i && v<=cuts[i-1]) ||
      cuts[0]<data.times[0]-data.step || cuts.at(-1)>data.times.at(-1)) throw Error('invalid UTC fold boundaries');
  const folds=[];
  for (let k=1;k<cuts.length-1;k++) {
    // The primary rule is identical to deployment. A separate train-only challenger cannot change it.
    const train=[60,65,70].map(th=>evaluate(data,cuts[0],cuts[k],th));
    const eligible=train.filter(t=>t.trades>=5).sort((a,b)=>b.net_pct-a.net_pct || a.threshold-b.threshold);
    const selected=eligible[0]?.threshold??THRESHOLD;
    folds.push({role:k===cuts.length-2?'locked_holdout':'walk_forward',
      training:train.map(({threshold,net_pct,trades,from,until_exclusive})=>({threshold,net_pct,trades,from,until_exclusive})),
      selected_on_training:selected,deployed_rule:evaluate(data,cuts[k],cuts[k+1],THRESHOLD),
      train_selected_rule:evaluate(data,cuts[k],cuts[k+1],selected)});
  }
  return {symbol:packet.symbol,venue:packet.venue,timeframe:packet.timeframe,
    input_counts:{candles:data.bars.length,interest:packet.interest.length,funding:packet.funding.length},folds};
}

module.exports={prepare,simulateTrade,evaluate,run,COSTS};
if (require.main===module) {
  const [dates,...files]=process.argv.slice(2);
  if (!dates || !files.length) throw Error('Usage: node atlas-liquidity-walkforward.cjs UTC-dates-comma-separated dataset.json ...');
  const cuts=dates.split(',').map(s=>Date.parse(s+'T00:00:00Z'));
  const results=files.map(path=>{
    const raw=fs.readFileSync(path);
    return {...run(JSON.parse(raw),cuts),input_sha256:createHash('sha256').update(raw).digest('hex')};
  });
  console.log(JSON.stringify({model_version:VERSION,source:'Binance USD-M public archives (SHA-256 verified klines and metrics); settled rates and marks from /fapi/v1/fundingRate',
    assumptions:{...COSTS,fee_basis:'per side',spread_basis:'round trip quoted width',exposure_cap:'1x each instrument independently',
    entry:'next bar open',exit:'adverse first on intrabar ambiguity; actual gap stop; six-bar horizon',
    warning_metric:'first touch of one ATR in the indicated direction before the opposite barrier within six bars',
    funding:'actual signed settlements using venue mark; incomplete schedules abstain',
    selection:'Fixed deployed threshold 60; separate challenger selects among 60/65/70 using expanding training only. No cross-boundary trades.'},results},null,2));
}
