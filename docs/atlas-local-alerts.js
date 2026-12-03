/* Foreground monitoring of verified closed perpetual bars; no push backend. */
(function(root){
"use strict";
const KEY="atlas_local_alert_events_v1",valid=n=>typeof n==="number"&&Number.isFinite(n);
function evaluate(state,rules,now=Date.now()){
 const result=[];const active=new Map();for(const r of rules)if(r.type==="alert"){const sym=r.symbol==="TON"?"GRAM":r.symbol;if(!active.has(sym)||Date.parse(active.get(sym).ts)<=Date.parse(r.ts))active.set(sym,{...r,symbol:sym});}
 for(const a of state.assets||[])for(const tf of ["1h","4h"]){
  const obs=a.timeframes?.[tf],age=now-Date.parse(obs?.closed_at||"");
  if(obs?.status!=="OK"||!valid(obs.change_pct)||!valid(age)||age< -300000||age>(tf==="1h"?7200000:18000000))continue;
  for(const r of active.values()){
   if(r.type!=="alert"||r.symbol!==a.symbol||Date.parse(r.ts)>Date.parse(obs.closed_at))continue;
   const side=valid(r.rise)&&obs.change_pct>=r.rise?"UP":valid(r.fall)&&obs.change_pct<=-r.fall?"DOWN":null;
   if(side)result.push({id:[r.id,a.source,tf,obs.closed_at,side].join("|"),symbol:a.symbol,tf,source:a.source,at:obs.closed_at,pct:obs.change_pct,side});
  }
 }
 return [...new Map(result.map(x=>[x.id,x])).values()];
}
if(typeof module==="object"&&module.exports){module.exports={evaluate};return}
const $=id=>document.getElementById(id);
let busy=false,permission="default",registration=null;
function notice(s){const el=$("localAlertStatus");if(el)el.textContent=s}
async function poll(){
 if(busy||document.hidden||!root.AtlasJournal||navigator.onLine===false)return;
 busy=true;
 try{
  const state=await root.atlasJevState(),rules=root.AtlasJournal.load();
  let old=JSON.parse(localStorage.getItem(KEY)||"[]");
  if(!Array.isArray(old))throw Error("Invalid local event history");
  const hits=evaluate(state,rules),seen=new Set(old.map(x=>x.id)),fresh=hits.filter(x=>!seen.has(x.id));
  old=[...fresh,...old].slice(0,200);localStorage.setItem(KEY,JSON.stringify(old));
  const el=$("localAlertEvents");el?.replaceChildren(...old.slice(0,10).map(x=>{const p=document.createElement("p");p.textContent=x.symbol+" · "+x.tf+" · "+x.side+" "+x.pct.toFixed(2)+"% · "+x.source+" · "+x.at;return p}));
  for(const x of fresh)if(root.Notification?.permission==="granted"){try{const opts={body:x.tf+" "+x.side+" "+x.pct.toFixed(2)+"% · "+x.source,tag:x.id};if(registration?.active)await registration.showNotification("ATLAS "+x.symbol,opts);else new Notification("ATLAS "+x.symbol,opts)}catch(_){permission="in-page only";}}
  notice("پایش صفحه باز · "+new Date().toLocaleTimeString()+" · "+fresh.length+" رویداد جدید | "+(permission==="in-page only"?"اعلان درون صفحه":root.Notification?.permission||"اعلان سیستم پشتیبانی نمی‌شود"));
 }catch(e){notice("پایش محلی ناموجود: "+e.message)}finally{busy=false}
}
function start(){if(navigator.serviceWorker&&!root.Capacitor?.isNativePlatform?.())navigator.serviceWorker.ready.then(r=>registration=r).catch(()=>{});const btn=$("enableLocalNotifications");if(btn)btn.onclick=async()=>{try{permission=root.Notification?await Notification.requestPermission():"in-page only";notice("Notification: "+permission)}catch(_){notice("اعلان سیستم پشتیبانی نمی‌شود؛ رویدادها در صفحه ثبت می‌شوند")}await poll()};$("saveAlert")?.addEventListener("click",()=>setTimeout(poll,0));document.addEventListener("visibilitychange",poll);setInterval(poll,60000);poll()}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",start,{once:true});else start();
})(typeof window==="object"?window:globalThis);
