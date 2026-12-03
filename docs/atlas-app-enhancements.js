(()=>{
"use strict";
const n=(tag,txt)=>{const el=document.createElement(tag);if(txt!==undefined)el.textContent=txt;return el};
const num=x=>typeof x==="number"&&Number.isFinite(x)?x.toLocaleString("en-US",{maximumFractionDigits:6}):"—";
async function draw(){
 const target=document.getElementById("futures");if(!target)return;
 let card=document.getElementById("atlas-pro-widgets");
 if(!card){card=n("article");card.className="card";card.id="atlas-pro-widgets";target.prepend(card)}
 try{
  const s=await window.atlasJevState(), tr=s.track_record,b=s.persian_brief;
  if(!tr||!Array.isArray(tr.entries))throw Error("track record missing in published snapshot");
  const en=document.documentElement.lang==="en";
  card.replaceChildren(n("h3",en?"Prospective paper track record":"کارنامه آینده‌نگر معاملات آزمایشی"),n("p",en?"Observed candle outcomes only; not real fills. TP1 tracked, TP2/SL close; ambiguous bars excluded. Gross R before costs.":"فقط نتایج شبیه‌سازی کندل‌های بسته؛ نه اجرای واقعی. هدف ۱ ثبت و هدف ۲ یا حد ضرر بسته می‌شود؛ موارد مبهم خارج از آمار. R ناخالص قبل از هزینه‌ها."));
  card.append(n("p",(en?"Closed / open / pending / excluded / gaps: ":"بسته / باز / انتظار / مستثنی / شکاف داده: ")+[tr.total_closed,tr.open_count,tr.pending_count,tr.excluded_count,tr.gap_count].map(num).join(" / ")),n("p",(en?"Win rate / gross R: ":"نرخ برد / مجموع R ناخالص: ")+num(tr.win_rate_pct)+"% / "+num(tr.net_r)+"R"),n("small","Since "+tr.started_at+" | "+tr.status));
  if(s.runtime?.track_authority==="LOCAL_RESEARCH_FORK")card.append(n("p",en?"Docker local paper research; independent of canonical GitHub ledger; restart recovery depends on available checkpoint.":"کارنامه آزمایشی محلی Docker؛ مستقل از کارنامه اصلی GitHub؛ بازیابی پس از ری‌استارت وابسته به نسخه پشتیبان موجود است."));
  const wrap=n("div");wrap.style.overflowX="auto";const table=n("table");table.style.cssText="width:100%;white-space:nowrap";
  const header=n("tr");for(const h of ["Symbol","Venue","Side","Entry","TP1","Status","R","Observation"])header.append(n("th",h));table.append(header);
  for(const x of (tr.entries||[]).slice(-20).reverse()){const row=n("tr");for(const v of [x.symbol,x.source,x.side,num(x.entry),x.tp1_hit?"YES":"—",x.status,num(x.result_r),x.observation_status])row.append(n("td",v));table.append(row)}
  wrap.append(table);card.append(wrap,n("h3",en?"Persian algorithmic brief":"خلاصه تحلیلی فارسی"));
  for(const t of [b?.headline,b?.crypto_text,b?.iran_text,b?.track_text].filter(Boolean)){const p=n("p",t);p.style.whiteSpace="pre-line";card.append(p)}
 }catch(e){card.replaceChildren(n("p","کارنامه معتبر JEV در دسترس نیست | Verified track record unavailable"),n("small",String(e.message||e)))}
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",draw);else draw();
document.addEventListener("visibilitychange",()=>{if(!document.hidden)draw()});
setInterval(()=>{if(!document.hidden)draw()},60000);
})();