/* ATLAS public JEV transport; verified same-origin snapshot, no LLM or DB. */
(()=>{
"use strict";
const src=document.currentScript?.src;
const stateUrl=new URL("../atlas_state.jev.json",src||location.href);
const candidates=[...new Set([stateUrl.href,new URL("./atlas_state.jev.json",location.href).href,new URL("../atlas_state.jev.json",location.href).href])].filter(x=>new URL(x).origin===location.origin);
// Replaced only in the packaged Android build; public web origin checks remain intact.
const NATIVE_STATE_URL=null;
let pending=null, checked=0;
function fresh(t,ms){const age=Date.now()-Date.parse(t);return Number.isFinite(age)&&age>=-300000&&age<=ms}
async function state(){
 if(navigator.onLine===false){pending=null;throw Error("Offline — market snapshot not refreshed");}
 if(pending&&Date.now()-checked<60000)return pending;
 checked=Date.now();
 pending=(async()=>{
   let env,r;
   if(NATIVE_STATE_URL&&window.Capacitor?.isNativePlatform?.()){
     const http=window.Capacitor.Plugins?.CapacitorHttp;
     if(!http)throw Error("Native public transport unavailable");
     const res=await http.get({url:NATIVE_STATE_URL,headers:{"Cache-Control":"no-cache","Accept":"application/json"},connectTimeout:10000,readTimeout:10000,responseType:"json"});
     if(res.status!==200)throw Error("JEV HTTP "+res.status);
     env=typeof res.data==="string"?JSON.parse(res.data):res.data;
   }else{
   // Only a missing path permits fallback; corrupt or stale bytes must fail closed.
   for(const url of candidates){
     r=await fetch(url,{cache:"no-cache",signal:AbortSignal.timeout(10000)});
     if(r.ok)break;
     if(r.status!==404)throw Error("JEV HTTP "+r.status);
   }
   if(!r?.ok)throw Error("JEV snapshot missing at all same-origin paths");
   env=await r.json();
   }
   if(!env||env.schema!=="ATLAS_JEV_V3"||typeof env.payload!=="string"||env.payload.length>1000000||!crypto.subtle)throw Error("JEV envelope");
   const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(env.payload));
   const hash=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,"0")).join("");
   if(hash!==env.sha256)throw Error("JEV hash");
   const data=JSON.parse(env.payload);
   if(data.schema!=="ATLAS_JEV_V3")throw Error("JEV schema");
   if(!fresh(data.ts_utc,5*3600000))throw Error("JEV stale — snapshot UTC: "+String(data.ts_utc||"unknown"));
   return data;
 })();
 const request=pending;
 try{return await request}catch(e){if(pending===request)pending=null;throw e}
}
window.atlasJevState=state;
window.atlasResetJev=()=>{pending=null;checked=0;};
// Explicit same-origin public-data adapter for Market Desk; never forwards an unknown path.
window.atlasDeskPublic=async(path)=>{
 const url=new URL(path,"https://atlas.invalid"), key=url.pathname;
 const reply=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{"Content-Type":"application/json"}});
 const missing=(reason)=>reply({status:"UNAVAILABLE",error:reason},503);
 try{
  const s=await state();
  const spot=[...(s.top50?.items||[]),...(s.top50?.reserve_items||[])].map(x=>({symbol:x.symbol,price:x.price_usd,captured_at:x.price_at,source:x.price_source||"CoinGecko",rank:x.rank,reserve:x.reserve===true}));
  const metals=Object.values(s.metals||{}).filter(x=>["OK","STALE"].includes(x.status)).map(x=>({symbol:x.symbol,price:x.latest_price,unit:x.unit,captured_at:x.latest_at,source:x.source}));
  const cycles=Object.entries(s.reports||{}).map(([cycle,v])=>({cycle,completed_at:null,generated_at:v.generated_at,status:v.status}));
  const obs=s.observations||{}, observations=(obs.alerts||[]).filter(x=>fresh(x.timestamp,x.timeframe==="1h"||x.timeframe==="funding"?7200000:18000000));
  const ir=s.iran||{}, iran=Array.isArray(ir.items)?ir.items:[], fx=Array.isArray(ir.fx)?ir.fx:[];
  const unavailable=[...(!iran.length?["Iran stocks"]:[]),...(!fx.length?["Iran FX"]:[]),...((s.top50?.items?.length||0)<50?["crypto ranking"]:[])];
  if(key==="/api/crypto-top50-levels")return s.top50?reply(s.top50):missing("Top50 unavailable");
  if(key==="/api/quant-symbols"){const symbols=(s.assets||[]).map(a=>({symbol:a.symbol,has4h:true,has1d:false}));return reply({symbols,count:symbols.length});}
  if(key==="/api/quant-v4")return reply({status:"INSUFFICIENT_DATA",reason:"Full 4H/1D Quant v4 history not included in JEV",available_4h:null,available_1d:null});
  if(key==="/api/market-heatmap"){const tf=url.searchParams.get("timeframe");const items=(s.top50?.items||[]).map(a=>({symbol:a.symbol,status:tf==="24h"&&Number.isFinite(a.price_change_24h)?"OK":"UNAVAILABLE",change_pct:tf==="24h"?a.price_change_24h:null,updated_at:a.price_at,source:"CoinGecko"}));return reply({items,count:items.length,source:"JEV / CoinGecko",as_of:s.ts_utc});}
  if(key==="/api/live-terminal"){
   const market=(rows)=>({items:rows,count:rows.length,status:rows.length?"SNAPSHOT":"UNAVAILABLE",updated_at:rows[0]?.captured_at||null});
   const us=(s.us?.quotes||[]).filter(x=>x.status==="OK"||x.status==="STALE");
   return reply({markets:{crypto:market(spot),iran:market(iran),metals:market(metals),us:market(us)},alerts:[],signals:[],checked_at:s.ts_utc,source:"JEV; production alerts/signals unavailable"});
  }
  if(key==="/api/opportunity-lab")return reply({checked_at:s.ts_utc,crypto:{items:[]},iran_stocks:{items:iran.map(x=>({...x,at:x.captured_at}))},fixed_income:{items:[]},relative_value:{items:[]},status:"RESEARCH_ONLY"});
  if(key==="/api/overview"){
   const mtf=(s.assets||[]).filter(a=>Number.isFinite(a.price)&&Number.isFinite(a.ema200)&&fresh(a.candle_closed_at,5*3600000)).map(a=>({symbol:a.symbol,h4:a.price>a.ema200?"BULLISH":a.price<a.ema200?"BEARISH":"NEUTRAL",h1:a.h1_trend==="UNKNOWN"?null:a.h1_trend,d1:a.d1_trend==="UNKNOWN"?null:a.d1_trend,timestamp:a.candle_closed_at,timeframes:a.timeframes||{},source:a.source,market:"PERPETUAL_4H",rsi:a.rsi,ema200:a.ema200,mtf_aligned:a.mtf_aligned??null,fr_pct:a.fr_pct??null,oi_usd:a.oi_usd??null,oi_usdt:a.oi_usdt??null,crowding:a.crowding||"UNKNOWN"}));
   const deep=(s.reports?.DEEP4H?.rows||[]).map(a=>({...a,asset_group:"PERPETUAL_4H_RESEARCH",confidence:null,decision_state:"RESEARCH_ONLY"}));
   return reply({status:unavailable.length?"DEGRADED":"OK",unavailable_sources:unavailable,checked_at:s.ts_utc,cycles,alerts:[],research_alerts:observations,perp_count:(s.assets||[]).length,spot_count:spot.length,top50_count:s.top50?.items?.length||0,observations:obs,snapshot_status:s.status,crypto:spot,iran,iran_status:ir.status,iran_source:ir.source,iran_bourse_coverage:ir.bourse_coverage,iran_fx:fx,iran_funds:ir.funds||[],metals:[...metals,...fx],mtf,deep,opportunities:[]});
  }
  if(key==="/api/iran-funds")return (ir.funds||[]).length?reply({status:ir.status,items:ir.funds||[],latest_at:ir.retrieved_at,source:ir.source}):missing("Iran funds unavailable");
  if(key==="/api/iran-market")return iran.length||fx.length?reply(ir):missing("Iran market unavailable");
  if(key==="/api/status")return reply({status:"DEGRADED",snapshot_status:s.status,checked_at:s.ts_utc,cycles,alerts:[],research_alerts:observations,production_status:"UNVERIFIED",telegram_report:s.telegram_report||{status:"UNVERIFIED"},source:"JEV public snapshot; production status unavailable"});
  if(key==="/api/metals-analysis")return reply(await window.atlasJevMetal(url.searchParams.get("symbol")||"XAUUSD"));
  if(key==="/api/us-markets")return s.us?reply(s.us):missing("US catalog unavailable");
  if(key==="/api/crypto-news"){
   if(!s.news||s.news.degraded)return missing("news unavailable");
   const symbol=(url.searchParams.get("symbol")||"").toUpperCase();
   const aliases={BTC:["bitcoin","btc"],ETH:["ethereum","ether","eth"],SOL:["solana","sol"],XRP:["ripple","xrp"],BNB:["binance","bnb"],DOGE:["dogecoin","doge"],ADA:["cardano","ada"],TRX:["tron","trx"],LINK:["chainlink","link"]};
   const terms=aliases[symbol]||[symbol.toLowerCase()];
   const items=(s.news.items||[]).filter(x=>typeof x.title==="string"&&typeof x.link==="string"&&x.link.startsWith("https://")&&(!symbol||terms.some(t=>x.title.toLowerCase().split(/[^a-z0-9]+/).includes(t))));
   return reply({...s.news,items});
  }
  if(key==="/api/futures")return reply({mode:"paper_only",signals:(s.assets||[]).filter(x=>["LONG","SHORT"].includes(x.side)).map(x=>({...x,updated_at:x.candle_closed_at,lifecycle_state:"RESEARCH_ONLY",confidence:null})),warning:"JEV research only; no confirmed production signals"});
  if(key==="/api/reports"){const v=s.reports?.[url.searchParams.get("cycle")];return reply(v?{...v,cycle:url.searchParams.get("cycle"),source:"JEV research snapshot",run:{completed_at:null,status:v.status},rows:v.rows||[]}: {status:"NO_DATA",rows:[],summary:"No JEV report generated"});}
  if(key==="/api/intelligence")return reply({radar:s.radar?.risk_radar||[],coverage:s.radar?.coverage||{},method:s.radar?.method,performance:{evaluated:null,hit_rate:null},signals:[],oos:s.oos_baseline});
  if(key==="/api/quant-risk")return missing("risk history not included in JEV");
  if(key==="/api/iran-relative-value")return ir.intrinsic_matrix?reply({...ir.intrinsic_matrix,fx}):missing("Iran valuation matrix unavailable");
  return missing("public route not included in JEV");
 }catch(e){return missing(String(e.message||e))}
};

window.atlasJevMetal=async(symbol)=>{
 const data=await state(), row=data.metals?.[symbol];
 if(!row||!["OK","STALE"].includes(row.status)||row.symbol!==symbol||row.proxy!==true||!Number.isFinite(row.latest_price)||row.latest_price<=0)throw Error("JEV metal observations unavailable");
 const age=Date.now()-Date.parse(row.latest_at);
 if(!Number.isFinite(age)||age<0)throw Error("Invalid metal observation timestamp");
 return {...row,stale:row.stale||age>4*3600000};
};
// Explicit opt-in only: public spot ranking. Never intercept private or account calls.
window.atlasJevTop50=async()=>{
 const data=await state();
 if(!data.top50||!Array.isArray(data.top50.items)||data.top50.items.length<1||data.top50.items.length>50)throw Error("JEV top50 unavailable");
 return data.top50;
};
function render(data){
 const panel=document.getElementById("atlas-jev-perp");if(!panel)return;
 const title=document.createElement("h2");title.textContent="JEV · Venue-specific Perpetual 4H — Research / Paper";
 const note=document.createElement("p");note.className="muted";note.textContent="Closed candles only | "+data.ts_utc+" | "+data.status+" | "+data.assets.length+" / 21 | Historical research: "+(data.oos_baseline?.status||"AWAITING_EVIDENCE")+"; not an executable signal.";
 const table=document.createElement("table"),head=document.createElement("thead"),tr=document.createElement("tr");
 for(const v of ["Symbol","Price","Side","1D","4H","1H","Alignment","Funding %","OI USD","Crowding","Entry","SL","TP1","TP2","RR (TP2)",...(document.getElementById("jev-status")?["Chart / Calc"]:[])]){const th=document.createElement("th");th.textContent=v;tr.append(th)}head.append(tr);table.append(head);
 const body=document.createElement("tbody");
 for(const a of data.assets){
   const row=document.createElement("tr");
   const valid=fresh(a.candle_closed_at,5*3600000)&&["LONG","SHORT"].includes(a.side)&&[a.entry,a.sl,a.tp1,a.tp2,a.rr].every(v=>Number.isFinite(v)&&v>0)&&a.rr>=2;
   for(const v of [a.symbol,a.price,valid?a.side:"WAIT",a.d1_trend||"UNKNOWN",a.h4_trend||"UNKNOWN",a.h1_trend||"UNKNOWN",a.mtf_aligned===true?"ALIGNED":a.mtf_aligned===false?"AGAINST":"—",a.fr_pct,a.oi_usd,a.crowding||"UNKNOWN",...(valid?[a.entry,a.sl,a.tp1,a.tp2,a.rr]:[null,null,null,null,null])]){
     const td=document.createElement("td");td.textContent=v==null?"—":typeof v==="number"?String(Number(v.toPrecision(8))):String(v);row.append(td)
   }
   if(document.getElementById("jev-status")){
     const td=document.createElement("td"),btn=document.createElement("button");btn.type="button";btn.textContent="Chart / Calc";
     btn.onclick=()=>{const stillValid=valid&&fresh(a.candle_closed_at,5*3600000);window.atlasJevSelect((({OKX_SWAP:"OKX",BYBIT_LINEAR:"BYBIT",GATE_USDT:"GATEIO",BINANCE_FAPI:"BINANCE"})[a.source]||"OKX")+":"+a.symbol+"USDT.P",stillValid?a.side:"WAIT",a.entry,a.sl,a.tp2)};
     td.append(btn);row.append(td)
   }
   body.append(row);
 }
 table.append(body);const wrap=document.createElement("div");wrap.style.overflowX="auto";wrap.append(table);
 panel.replaceChildren(title,note,wrap);
}
document.addEventListener("DOMContentLoaded",()=>{const p=document.getElementById("atlas-jev-perp");if(p)state().then(render).catch(()=>{p.textContent="JEV: verified snapshot unavailable / داده معتبر در دسترس نیست";})});
})();

;
/* ATLAS asset bridge v2 — UI only, no orders or invented trade levels. */
(()=>{'use strict';
const $=id=>document.getElementById(id);
const finite=x=>x!==null&&x!==undefined&&x!==''&&Number.isFinite(Number(x))&&Number(x)>0;
const symbolOf=x=>String(x.symbol||'').trim().toUpperCase();
const allowed=s=>/^[A-Z0-9]{2,18}$/.test(s);
const show=(id)=>{const node=$(id);if(!node)return;location.hash=id;node.scrollIntoView({behavior:'smooth',block:'start'});};
window.addEventListener('atlas:selectAsset',event=>{
 const x=event.detail||{},symbol=symbolOf(x);if(!allowed(symbol))return;
 const chart=$('chart-symbol');
 if(chart){if(![...chart.options].some(o=>o.value===symbol))chart.add(new Option(symbol,symbol));chart.value=symbol;$('chart-open')?.click();}
 const quant=$('symbol');if(quant&&[...quant.options].some(o=>o.value===symbol))quant.value=symbol;
 const discipline=$('discipline-symbol');if(discipline)discipline.value=symbol;
 const direction=String(x.direction||x.side||'').toUpperCase();
 const decision=String(x.decision||'').toUpperCase();
 const validDecision=['BUY','ACCUMULATE','HOLD','REDUCE','SELL','LONG','SHORT'].includes(decision);
 const valid=validDecision&&['LONG','SHORT'].includes(direction)&&finite(x.entry)&&finite(x.sl)&&finite(x.tp1)&&
 (direction==='LONG'?Number(x.sl)<Number(x.entry)&&Number(x.tp1)>Number(x.entry):Number(x.sl)>Number(x.entry)&&Number(x.tp1)<Number(x.entry))&&
 x.stale!==true&&x.status!=='STALE';
 const notice=$('atlas-bridge-status');
 if(valid){
  $('entry').value=x.entry;$('sl').value=x.sl;$('tp').value=x.tp1;$('side').value=direction;
  $('size-btn')?.click();if(notice)notice.textContent=symbol+' · ستاپ دریافت شد؛ حجم صرفاً محاسباتی است و سفارش ارسال نشده است.';
  show('position-panel');
 }else{
  for(const id of ['entry','sl','tp'])if($(id))$(id).value='';
  if($('size-result'))$('size-result').textContent='برای '+symbol+' ستاپ معتبر و کامل وجود ندارد؛ محاسبه حجم انجام نشد.';
  if(notice)notice.textContent=symbol+' · فقط نمودار؛ Entry و SL معتبر موجود نیست.';
  show('chart-panel');
 }
});
document.addEventListener('DOMContentLoaded',()=>{
 const host=$('position-panel');if(host&&!$('atlas-bridge-status')){const p=document.createElement('p');p.id='atlas-bridge-status';p.className='muted';p.setAttribute('aria-live','polite');p.textContent='یک نماد را از جدول انتخاب کنید.';host.insertBefore(p,host.firstElementChild?.nextSibling||null);}
});
})();
;
(() => {
  "use strict";

  const panel = document.getElementById("news-panel");
  if (!panel) return;

  const heading = panel.querySelector("h2");
  if (!heading) return;

  let container = document.getElementById("atlas-macro-event-risk");
  if (!container) {
    container = document.createElement("section");
    container.id = "atlas-macro-event-risk";
    container.setAttribute("aria-live", "polite");
    container.style.cssText =
      "display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px;margin:12px 0 16px";
    heading.insertAdjacentElement("afterend", container);
  }

  const langSelect = document.getElementById("atlas-lang");
  const scriptUrl = document.currentScript && document.currentScript.src;
  const dataUrl = scriptUrl
    ? new URL("../macro_events.json", scriptUrl).toString()
    : "./macro_events.json";

  const text = (fa, en) => (langSelect && langSelect.value === "en" ? en : fa);
  let lastPayload = null;

  function message(fa, en, color = "#a9bdd5") {
    container.replaceChildren();
    const box = document.createElement("div");
    box.style.cssText =
      "grid-column:1/-1;padding:11px 13px;border-radius:10px;background:#101c33;border:1px solid #344867;font-size:12px";
    box.style.color = color;
    box.textContent = text(fa, en);
    container.appendChild(box);
  }

  function pct(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(2).replace(/0+$/, "").replace(/\.$/, "") : "—";
  }

  function render(payload) {
    lastPayload = payload;
    const fetchedMs = Date.parse(payload && payload.fetched_at_utc);
    const ageMs = Date.now() - fetchedMs;
    if (!Number.isFinite(fetchedMs) || ageMs < -5 * 60 * 1000 || ageMs > 3 * 60 * 60 * 1000) {
      message("دادهٔ بازار پیش‌بینی تازه نیست؛ احتمال‌ها نمایش داده نمی‌شوند.",
              "Prediction-market data is stale; probabilities are hidden.", "#fbbf24");
      return;
    }

    if (!payload || !Array.isArray(payload.events) || payload.events.length === 0 ||
        !["OK", "PARTIAL"].includes(payload.status)) {
      message("دادهٔ معتبر بازارهای پیش‌بینی در این نوبت در دسترس نیست.",
              "Verified prediction-market data is unavailable for this update.");
      return;
    }

    container.replaceChildren();
    const header = document.createElement("div");
    header.style.cssText =
      "grid-column:1/-1;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;color:#a9bdd5;font-size:12px";
    const note = document.createElement("span");
    note.textContent = text(
      "ریسک رویداد و احتمال ضمنی بازار (میانهٔ قیمت خرید/فروش YES) · منبع: Kalshi",
      "Event risk and market-implied probability (YES bid/ask midpoint) · Source: Kalshi"
    );
    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.textContent = text("تازه‌سازی", "Refresh");
    refresh.style.cssText = "padding:5px 9px;font-size:11px";
    refresh.addEventListener("click", load);
    header.append(note, refresh);
    container.appendChild(header);

    for (const event of payload.events) {
      if (!event || typeof event.title !== "string" ||
          !Number.isFinite(Number(event.implied_probability_pct))) continue;

      const card = document.createElement("article");
      const highRisk = event.risk_flag === "HIGH_EVENT_RISK";
      card.style.cssText =
        "padding:11px 12px;border-radius:10px;background:#0f1b31;border:1px solid " +
        (highRisk ? "rgba(245,158,11,.55)" : "rgba(148,163,184,.23)");

      const series = document.createElement("div");
      series.style.cssText = "font-size:11px;color:#38bdf8;font-weight:700;margin-bottom:5px";
      series.textContent = String(event.series_label || event.series || "");

      const title = document.createElement("div");
      title.style.cssText = "font-size:12px;color:#e2e8f0;line-height:1.5;margin-bottom:8px";
      title.textContent = event.title;

      const probability = document.createElement("div");
      probability.style.cssText = "display:flex;justify-content:space-between;gap:8px;align-items:center";
      const probabilityLabel = document.createElement("span");
      probabilityLabel.style.cssText = "font-size:11px;color:#a9bdd5";
      probabilityLabel.textContent = text("احتمال ضمنی YES:", "YES market-implied:");
      const probabilityValue = document.createElement("strong");
      probabilityValue.style.cssText = "font-size:15px;color:#22c55e";
      probabilityValue.textContent = pct(event.implied_probability_pct) + "%";
      probability.append(probabilityLabel, probabilityValue);

      const quotes = document.createElement("div");
      quotes.style.cssText = "font-size:11px;color:#a9bdd5;margin-top:5px";
      const bid = Number(event.yes_bid_dollars) * 100;
      const ask = Number(event.yes_ask_dollars) * 100;
      quotes.textContent = text("بازهٔ قیمت YES: ", "YES quote: ") +
        (Number.isFinite(bid) && Number.isFinite(ask)
          ? bid.toFixed(0) + "¢ – " + ask.toFixed(0) + "¢"
          : "—");

      const details = document.createElement("div");
      details.style.cssText = "display:flex;justify-content:space-between;gap:8px;margin-top:8px;font-size:10px;color:#94a3b8";
      const close = document.createElement("span");
      close.textContent = text("بسته‌شدن تا ", "Closes in ") +
        Number(event.hours_to_close).toFixed(1) + text(" ساعت", "h");
      const risk = document.createElement("span");
      risk.style.color = highRisk ? "#fbbf24" : "#94a3b8";
      risk.textContent = highRisk
        ? text("ریسک رویداد بالا", "HIGH EVENT RISK")
        : text("عادی", "NORMAL");
      details.append(close, risk);

      card.append(series, title, probability, quotes, details);
      container.appendChild(card);
    }
  }

  async function load() {
    try {
      const payload = (await window.atlasJevState()).macro;
      render(payload);
    } catch (_) {
      message("دریافت دادهٔ رویدادهای کلان ناموفق است؛ عددی نمایش داده نمی‌شود.",
              "Macro-event data could not be loaded; no probability is shown.", "#fca5a5");
    }
  }

  if (langSelect) {
    langSelect.addEventListener("change", () => {
      if (lastPayload) render(lastPayload);
      else load();
    });
  }

  load();
  window.setInterval(load, 30 * 60 * 1000);
})();
;
/* Independent JEV market view: only same-origin hashed JSON. */
(()=>{
"use strict";
function cell(row,v){const td=document.createElement("td");td.textContent=v==null?"—":String(v);row.append(td);return td}
function fmt(v){return typeof v==="number"&&Number.isFinite(v)?String(Number(v.toPrecision(8))):"—"}
function select(symbol,side,entry,stop,target){
 const p=document.getElementById("jev-chart");if(p){p.href="https://www.tradingview.com/chart/?symbol="+encodeURIComponent(symbol);p.textContent="TradingView: "+symbol}
 if(side==="LONG"||side==="SHORT"){document.getElementById("jev-entry").value=entry;document.getElementById("jev-sl").value=stop;document.getElementById("jev-tp").value=target;document.getElementById("jev-side").value=side}
 else{for(const id of ["jev-entry","jev-sl","jev-tp"])document.getElementById(id).value="";document.getElementById("jev-side").value="WAIT"}
 document.getElementById("jev-size").textContent="—";
}
window.atlasJevSelect=select;
async function load(){
 const status=document.getElementById("jev-status");if(!status)return;
 const body=document.getElementById("jev-spot-rows");body.replaceChildren();
 try{
  const s=await window.atlasJevState();
  status.textContent=s.status+" | "+s.ts_utc+" | "+Object.keys(s.errors||{}).length+" unavailable sources | 0 LLM tokens / 0 Supabase reads in this view";
  const items=s.top50?.items||[];
  if(items.length!==50){document.getElementById("jev-spot-status").textContent="CoinGecko ranking unavailable / داده رتبه‌بندی موجود نیست";}
  else document.getElementById("jev-spot-status").textContent="CoinGecko snapshot · "+s.top50.checked_at+" · Spot price, no entry/SL signals";
  for(const a of items){
   const tr=document.createElement("tr");cell(tr,a.rank);cell(tr,a.symbol);cell(tr,a.name);cell(tr,fmt(a.price_usd));cell(tr,a.price_change_24h==null?"—":fmt(a.price_change_24h)+"%");
   const td=cell(tr,"");const btn=document.createElement("button");btn.type="button";btn.textContent="Chart";btn.onclick=()=>select("BINANCE:"+a.symbol+"USDT","WAIT");td.append(btn);body.append(tr)
  }
  document.getElementById("jev-oos").textContent=s.oos_baseline.status+": "+s.oos_baseline.reason+(s.oos_baseline.trades!=null?" | trades "+s.oos_baseline.trades+" | net R "+(s.oos_baseline.net_r??"—"):"");
 }catch(e){status.textContent="JEV unavailable / خروجی معتبر در دسترس نیست";document.getElementById("jev-spot-status").textContent="—"}
}
document.addEventListener("DOMContentLoaded",()=>{
 if(!document.getElementById("jev-status"))return;
 load();
 const form=document.getElementById("jev-calc");
 form.addEventListener("submit",e=>{
  e.preventDefault();
  const v=id=>Number(document.getElementById(id).value);
  const equity=v("jev-equity"),risk=v("jev-risk"),entry=v("jev-entry"),sl=v("jev-sl"),tp=v("jev-tp"),side=document.getElementById("jev-side").value;
  const out=document.getElementById("jev-size");
  if(![equity,risk,entry,sl,tp].every(x=>Number.isFinite(x)&&x>0)||risk>1.5||!(side==="LONG"?sl<entry&&entry<tp:side==="SHORT"?tp<entry&&entry<sl:false)){out.textContent="Invalid or missing plan / ورود نامعتبر";return}
  const rr=Math.abs(tp-entry)/Math.abs(entry-sl);if(rr<2){out.textContent="RR < 2";return}
  const units=Math.min(equity*risk/100/Math.abs(entry-sl),equity*3/entry);out.textContent="Paper quantity: "+fmt(units)+" | Notional: "+fmt(units*entry)+" USD | RR: "+fmt(rr)+" | Fees and slippage excluded";
 });
});
})();
