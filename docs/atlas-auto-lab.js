/* Independent public paper experiment. Read-only; no account or order endpoints. */
(()=>{
"use strict";
const BASE="https://raw.githubusercontent.com/farham2021/ATLAS-Trading-Lab/main/data/";
const DASH="https://alijafarital-atlas-trading-lab.static.hf.space/index.html";
const host=document.getElementById("auto-lab"), card=document.getElementById("atlas-auto-lab");
if(!host||!card)return;
const status=document.getElementById("auto-lab-status"),body=document.getElementById("auto-lab-body");
const en=()=>document.documentElement.lang==="en",t=(fa,eng)=>en()?eng:fa;
const el=(tag,txt,cls)=>{let n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;if(cls)n.className=cls;return n};
const money=x=>Number.isFinite(x)?new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:2}).format(x):"—";
const dec=x=>Number.isFinite(x)?x.toLocaleString("en-US",{maximumFractionDigits:8}):"—";
const when=x=>Number.isFinite(x)&&x>0?new Intl.DateTimeFormat(en()?"en-GB":"fa-IR-u-ca-gregory",{timeZone:en()?"UTC":"Asia/Tehran",dateStyle:"medium",timeStyle:"medium"}).format(new Date(x*1000))+(en()?" UTC":" تهران"):"—";
const sha=async raw=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(raw))),x=>x.toString(16).padStart(2,"0")).join("");
let snapshot=null, pending=null,lastAttempt=0,error=null;
async function read(name){
  const url=BASE+name+"?v="+Math.floor(Date.now()/30000);
  const native=window.Capacitor?.isNativePlatform?.()&&window.Capacitor.Plugins?.CapacitorHttp;
  let raw;
  if(native){
    const r=await native.get({url,headers:{"Cache-Control":"no-cache","Accept":"text/plain"},responseType:"text",connectTimeout:10000,readTimeout:10000});
    if(r.status!==200||typeof r.data!=="string")throw Error("HTTP "+r.status+" / text");
    raw=r.data;
  }else{
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),12000);
    try{const r=await fetch(url,{cache:"no-store",credentials:"omit",signal:controller.signal});if(!r.ok)throw Error("HTTP "+r.status);raw=await r.text()}finally{clearTimeout(timer)}
  }
  if(raw.length>4_000_000)throw Error("public journal size limit");
  return raw;
}
async function verified(raw,journal){
  // Python writes sorted compact ASCII JSON and a trailing LF; retain exact numeric bytes.
  const text=raw.trim(),s=JSON.parse(text),matches=[...text.matchAll(/"sha256":"([a-f0-9]{64})"/g)];
  if(matches.length!==1||matches[0][1]!==s.sha256)throw Error("state SHA field");
  const token=matches[0][0],idx=matches[0].index;
  const unsigned=text[idx+token.length]===","?text.slice(0,idx)+text.slice(idx+token.length+1):text[idx-1]===","?text.slice(0,idx-1)+text.slice(idx+token.length):"";
  if(!unsigned||await sha(unsigned)!==s.sha256||await sha(journal)!==s.journal_sha256)throw Error("state/journal SHA mismatch");
  const events=journal.split("\n").filter(Boolean).map(x=>JSON.parse(x));
  if(events.length!==s.journal_count||events.some((x,i)=>x.id!==i+1))throw Error("journal sequence");
  const l=s.limits||{};
  if(s.schema!==1||s.mode!=="PAPER"||!["READY","ACTIVE","HALTED","COMPLETED"].includes(s.status)||l.capital!==4000||l.trade!==.015||l.book!==.045||l.drawdown!==.1||l.hours!==336||!Array.isArray(l.symbols)||new Set(l.symbols).size!==24||l.symbols.length!==24)throw Error("lab identity");
  if(![s.cash,s.equity,s.peak,s.worst_dd,s.open_risk].every(Number.isFinite)||!s.positions||!s.pending||!Array.isArray(s.curve))throw Error("state schema");
  if(s.status!=="READY"&&(!Number.isInteger(s.start)||s.end-s.start!==336*3600||!s.validation?.ok))throw Error("experiment clock");
  if(s.observed&&(!Number.isFinite(s.observed)||s.observed*1000>Date.now()+300000))throw Error("invalid observation time");
  return {s,events};
}
const controls=el("div",undefined,"controls"),refresh=el("button"),link=el("a");
refresh.type="button";link.href=DASH;link.target="_blank";link.rel="noopener noreferrer";link.style.color="#77d8ff";controls.append(refresh,link);status.after(controls);
function table(headers,rows,empty){
  const wrap=el("div");wrap.style.overflowX="auto";const table=el("table");table.style.cssText="width:100%;border-collapse:collapse;white-space:nowrap";
  const head=el("tr");headers.forEach(h=>head.append(el("th",h)));table.append(head);
  for(const vals of rows){const row=el("tr");for(const v of vals){const cell=el("td",v);cell.style.padding="8px";row.append(cell)}table.append(row)}
  wrap.append(rows.length?table:el("p",empty,"muted"));return wrap;
}
function chart(points){
  const p=points.filter(v=>Array.isArray(v)&&v.length===2&&v.every(Number.isFinite));
  if(p.length<2)return el("p",t("هنوز نقاط کافی برای منحنی سرمایه ثبت نشده است.","Not enough recorded equity points yet."),"muted");
  const step=Math.max(1,Math.ceil(p.length/350)),data=p.filter((_,i)=>i%step===0||i===p.length-1);
  const xmin=p[0][0],xmax=p.at(-1)[0],ymin=Math.min(...p.map(v=>v[1])),ymax=Math.max(...p.map(v=>v[1])),span=Math.max(1,ymax-ymin);
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");svg.setAttribute("viewBox","0 0 640 180");svg.setAttribute("role","img");svg.setAttribute("aria-label",t("منحنی سرمایه ثبت‌شده","Recorded equity curve"));svg.style.cssText="width:100%;max-height:240px;background:#0d1a2c;border-radius:10px";
  const line=document.createElementNS(ns,"polyline");line.setAttribute("points",data.map(v=>[12+616*(v[0]-xmin)/Math.max(1,xmax-xmin),164-148*(v[1]-ymin)/span].join(",")).join(" "));line.setAttribute("fill","none");line.setAttribute("stroke","#65d7ab");line.setAttribute("stroke-width","2");svg.append(line);const wrap=el("div");wrap.append(svg,el("small",money(ymin)+" — "+money(ymax)+" | "+when(xmin)+" — "+when(xmax)));return wrap;
}
function render(){
  refresh.textContent=t("بروزرسانی آزمایشگاه","Refresh laboratory");link.textContent=t("داشبورد مستقل ↗","Independent dashboard ↗");
  if(!snapshot){status.textContent=error?t("داده معتبر آزمایشگاه در دسترس نیست: ","Verified lab data unavailable: ")+error:t("در انتظار دفتر معتبر…","Waiting for verified journal…");body.replaceChildren();return}
  const {s,events}=snapshot,now=Date.now()/1000,age=s.observed?now-s.observed:Infinity,late=age>2700&&s.status==="ACTIVE";
  const label={READY:t("آماده، هنوز شروع نشده","Ready, not started"),ACTIVE:t("فعال در دفتر ثبت‌شده","Active in recorded ledger"),HALTED:t("متوقف شده","Halted"),COMPLETED:t("پایان یافته","Completed")}[s.status];
  status.textContent=label+" | "+t("آخرین مشاهده: ","Last observation: ")+when(s.observed)+(late?" | "+t("هشدار: تأخیر در ثبت چرخه","WARNING: delayed cycle"):"")+(error?" | "+t("بروزرسانی ناموفق؛ آخرین دفتر معتبر نمایش داده می‌شود","Refresh failed; showing last verified ledger"):"");
  status.className=late||error?"warn":"";
  const closed=events.filter(x=>x.type==="EXIT"&&Number.isFinite(x.pnl)),wins=closed.filter(x=>x.pnl>0).length;
  const pnl=s.equity-4000,realized=closed.reduce((v,x)=>v+x.pnl,0),remaining=s.status==="ACTIVE"?Math.max(0,s.end-now):null;
  const countdown=remaining===null?"—":Math.floor(remaining/3600)+"h "+Math.floor(remaining%3600/60)+"m "+Math.floor(remaining%60)+"s";
  const grid=el("div",undefined,"grid");
  for(const [label,value] of [
    [t("سرمایه اولیه","Initial capital"),money(4000)],[t("ارزش حساب","Equity"),money(s.equity)],
    [t("سود/زیان کل","Total P&L"),money(pnl)+" ("+dec(pnl/40)+"%)"],[t("سود/زیان بسته‌شده","Closed-trade P&L"),money(realized)],
    [t("بیشترین افت سرمایه","Max drawdown"),dec(s.worst_dd*100)+"%"],[t("ریسک باز","Open risk"),money(s.open_risk)],
    [t("پوزیشن باز","Open positions"),String(Object.keys(s.positions).length)],[t("معامله بسته","Closed trades"),String(closed.length)],
    [t("نرخ برد","Win rate"),closed.length?dec(wins/closed.length*100)+"%":"—"],[t("زمان باقی‌مانده اسمی","Scheduled time remaining"),countdown]
  ]){const c=el("div",undefined,"card");c.append(el("small",label),el("div",value,"metric"));grid.append(c)}
  const clock=el("p",t("شروع: ","Start: ")+when(s.start)+" | "+t("پایان برنامه‌ریزی‌شده: ","Scheduled end: ")+when(s.end)+" | "+t("آخرین نشانگر پردازش: ","Processing cursor: ")+when(s.cursor),"muted");
  const limit=el("p",t("فقط معاملات مجازی · ۲۴ دارایی · ریسک هر معامله ۱٫۵٪ · سقف ریسک ۴٫۵٪ · توقف افت سرمایه ۱۰٪. شمارش معکوس زمانی، تضمین اجرای پیوسته نیست.","Paper only · 24 assets · 1.5% trade risk · 4.5% book risk · 10% drawdown stop. Clock time does not guarantee uninterrupted execution."),"muted");
  const positions=Object.entries(s.positions).map(([sym,p])=>[sym,p.side===1?"LONG":p.side===-1?"SHORT":"—",dec(p.entry),dec(p.qty),dec(p.stop),dec(p.target),when(p.at)]);
  const trades=closed.slice(-50).reverse().map(x=>[when(x.at),String(x.symbol||"—"),x.side===1?"LONG":x.side===-1?"SHORT":"—",dec(x.price),money(x.pnl),String(x.reason||"—")]);
  body.replaceChildren(limit,clock,grid,el("h3",t("منحنی سرمایه","Equity curve")),chart(s.curve),el("h3",t("پوزیشن‌های باز","Open positions")),table(["Symbol","Side","Entry","Qty","SL","TP","Time"],positions,t("پوزیشن بازی ثبت نشده است.","No open positions recorded.")),el("h3",t("معاملات بسته‌شده (۵۰ مورد آخر)","Closed trades (last 50)")),table(["Time","Symbol","Side","Exit","P&L","Reason"],trades,t("هنوز معامله بسته‌شده‌ای ثبت نشده است.","No closed trade recorded.")),el("small","SHA-256 verified · "+s.journal_count+" journal events · GitHub public laboratory ledger"));
}
async function load(force=false){
  if(pending)return pending;
  if(!force&&Date.now()-lastAttempt<60000)return;
  lastAttempt=Date.now();error=null;
  pending=(async()=>{try{let v;for(let i=0;i<2;i++){try{v=await verified(...await Promise.all([read("state.json"),read("journal.jsonl")]));break}catch(e){if(i===1)throw e}}if(snapshot&&v.s.journal_count<snapshot.s.journal_count)throw Error("ledger rollback");snapshot=v}catch(e){error=String(e.message||e)}finally{pending=null;render()}})();
  return pending;
}
refresh.onclick=()=>load(true);
new MutationObserver(()=>{if(!host.hidden){render();load()}}).observe(host,{attributes:true,attributeFilter:["hidden"]});
new MutationObserver(()=>{if(!host.hidden)render()}).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&!host.hidden)load()});
setInterval(()=>{if(!document.hidden&&!host.hidden)render()},1000);
setInterval(()=>{if(!document.hidden&&!host.hidden)load()},60000);
if(!host.hidden){render();load()}
})();
