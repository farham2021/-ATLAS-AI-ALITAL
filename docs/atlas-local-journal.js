/* Local-only personal journal; no network calls. */
(function(root){
"use strict";
const KEY="atlas_personal_journal_v1",SCHEMA="ATLAS_LOCAL_JOURNAL_V1",MAX=2000;
const finite=n=>typeof n==="number"&&Number.isFinite(n),positive=n=>finite(n)&&n>0;
const text=(v,max=2000)=>typeof v==="string"&&v.length<=max;
const date=v=>text(v,40)&&Number.isFinite(Date.parse(v));
function record(x){
 if(!x||typeof x!=="object"||!text(x.id,100)||!x.id||!date(x.ts)||!text(x.note||""))throw Error("Invalid record");
 const r={id:x.id,ts:x.ts,type:x.type,note:x.note||""};
 if(x.type==="note"){if(!r.note.trim())throw Error("Empty note");return r}
 if(!/^[A-Z0-9._-]{1,24}$/.test(x.symbol||""))throw Error("Invalid symbol");r.symbol=x.symbol;
 if(x.type==="paper"){
  const fields=["entry","sl","tp1","equity_usdt","risk_pct","leverage","qty","planned_risk","mmr_pct","fee_pct"];
  for(const k of fields){if(!finite(x[k]))throw Error("Invalid paper field: "+k);r[k]=x[k]}
  if(![x.entry,x.sl,x.tp1,x.equity_usdt,x.qty,x.planned_risk].every(positive)||x.risk_pct<.1||x.risk_pct>1.5||![1,2,3].includes(x.leverage)||x.mmr_pct<0||x.mmr_pct>10||x.fee_pct<0||x.fee_pct>1)throw Error("Invalid paper risk");
  if(x.tp2!==null&&!positive(x.tp2))throw Error("Invalid TP2");
  const long=x.side==="LONG",short=x.side==="SHORT",dist=Math.abs(x.entry-x.sl);
  if(!(long?x.sl<x.entry&&x.entry<x.tp1&&(x.tp2===null||x.tp2>x.tp1):short&&x.sl>x.entry&&x.entry>x.tp1&&(x.tp2===null||x.tp2<x.tp1)))throw Error("Invalid direction");
  const rr=Math.abs((x.tp2??x.tp1)-x.entry)/dist,fee=x.fee_pct/100,k=x.mmr_pct/100+fee,notional=x.qty*x.entry,liq=x.entry*(long?1-1/x.leverage:1+1/x.leverage)/(long?1-k:1+k);
  if(![rr,notional,liq].every(finite)||rr<2||Math.abs(x.planned_risk-x.equity_usdt*x.risk_pct/100)>1e-7*Math.max(1,x.planned_risk)||Math.abs(x.qty*dist-x.planned_risk)>1e-7*Math.max(1,x.planned_risk)||notional/x.leverage+notional*fee>x.equity_usdt+1e-8||x.planned_risk+x.qty*(x.entry+x.sl)*fee>x.equity_usdt*.015+1e-8||(long?x.sl-liq:liq-x.sl)<x.entry*.005)throw Error("Paper safety gate");
  Object.assign(r,{side:x.side,tp2:x.tp2,status:x.status,source:text(x.source,120)?x.source:"LOCAL_PAPER"});
  if(x.status==="CLOSED"){
   if(!positive(x.exit)||!finite(x.cost)||x.cost<0||!date(x.closed_at)||Date.parse(x.closed_at)<Date.parse(x.ts))throw Error("Invalid close");
   const pnl=x.qty*(x.exit-x.entry)*(long?1:-1)-x.cost;
   if(!finite(pnl)||!finite(pnl/x.planned_risk))throw Error("Invalid PnL");
   Object.assign(r,{exit:x.exit,cost:x.cost,closed_at:x.closed_at,pnl,realized_r:pnl/x.planned_risk});
  }else if(x.status!=="OPEN")throw Error("Invalid status");
 }else if(x.type==="spot"){
  if(!["BUY","SELL"].includes(x.side)||!positive(x.qty)||!positive(x.price))throw Error("Invalid spot record");
  Object.assign(r,{side:x.side,qty:x.qty,price:x.price});
 }else if(x.type==="basis"){
  if(!positive(x.price)||x.date!==null&&!date(x.date))throw Error("Invalid basis");Object.assign(r,{price:x.price,date:x.date});
 }else if(x.type==="alert"){
  const ok=v=>v===null||finite(v)&&v>0&&v<=100;
  if(!ok(x.rise)||!ok(x.fall)||x.rise===null&&x.fall===null)throw Error("Invalid threshold");Object.assign(r,{rise:x.rise,fall:x.fall});
 }else throw Error("Unknown record type");
 return r;
}
function validate(list){if(!Array.isArray(list)||list.length>MAX)throw Error("Invalid journal size");const rows=list.map(record);if(new Set(rows.map(r=>r.id)).size!==rows.length)throw Error("Duplicate IDs");const held=new Map();for(const x of rows.filter(r=>r.type==="spot").sort((a,b)=>a.ts.localeCompare(b.ts))){const q=(held.get(x.symbol)||0)+(x.side==="BUY"?x.qty:-x.qty);if(!finite(q)||q< -1e-9)throw Error("Negative local balance");held.set(x.symbol,q)}return rows}
function create(storage){
 const load=()=>{const raw=storage.getItem(KEY);return raw===null?[]:validate(JSON.parse(raw))};
 function write(list){const rows=validate(list),raw=JSON.stringify(rows);if(raw.length>1500000)throw Error("Journal limit reached; export existing records");storage.setItem(KEY,raw);return rows}
 function add(x){const list=load();const id=root.crypto?.randomUUID?.()||String(Date.now())+"-"+Math.random().toString(36).slice(2);return write([...list,{...x,id,ts:new Date().toISOString()}])}
 function close(id,exit,cost){const list=load(),i=list.findIndex(x=>x.id===id&&x.type==="paper"&&x.status==="OPEN");if(i<0)throw Error("Open paper record not found");list[i]={...list[i],exit,cost,status:"CLOSED",closed_at:new Date().toISOString()};return write(list)}
 function exportJSON(){return JSON.stringify({schema:SCHEMA,exported_at:new Date().toISOString(),records:load()},null,2)}
 function importJSON(raw){if(typeof raw!=="string"||raw.length>3000000)throw Error("Backup too large");const obj=JSON.parse(raw);if(obj.schema!==SCHEMA)throw Error("Wrong backup schema");const incoming=validate(obj.records),old=load(),map=new Map(old.map(r=>[r.id,r]));for(const r of incoming){if(map.has(r.id)&&JSON.stringify(map.get(r.id))!==JSON.stringify(r))throw Error("Conflicting record ID; import cancelled");map.set(r.id,r)}return write([...map.values()])}
 function stats(){const rows=load().filter(r=>r.type==="paper"&&r.status==="CLOSED").sort((a,b)=>a.closed_at.localeCompare(b.closed_at));let streak=0,maxLoss=0,sum=0,wins=0;for(const x of rows){sum+=x.realized_r;if(x.pnl>0){wins++;streak=0}else if(x.pnl<0){maxLoss=Math.max(maxLoss,++streak)}else streak=0}return {closed:rows.length,wins,winRate:rows.length?wins/rows.length:null,meanR:rows.length?sum/rows.length:null,maxLossStreak:maxLoss}}
 return {load,add,close,exportJSON,importJSON,stats};
}
if(typeof module==="object"&&module.exports)module.exports={create,record,KEY};else root.AtlasJournal=create({getItem:k=>root.localStorage.getItem(k),setItem:(k,v)=>root.localStorage.setItem(k,v)});
})(typeof window==="object"?window:globalThis);
