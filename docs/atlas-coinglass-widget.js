/* Verified same-origin JEV derivatives; market-wide CoinGlass remains separately labelled. */
(()=>{"use strict";
const el=id=>document.getElementById(id);
const fmt=(v,d=2)=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("en-US",{maximumFractionDigits:d}):"—";
function line(tag,t){const n=document.createElement(tag);n.textContent=t;return n}
async function refresh(){const status=el("atlas-coinglass-status"),rows=el("atlas-coinglass-rows");if(!status||!rows)return;
 try{const state=await window.atlasJevState(),d=state.derivatives,en=document.documentElement.lang==="en";rows.replaceChildren();
 if(!d||d.status==="UNAVAILABLE"){status.textContent=en?"Venue derivatives unavailable":"داده مشتقات در دسترس نیست";return}
 const age=Date.now()-Date.parse(d.fetched_at);if(!Number.isFinite(age)||age< -300000||age>5*3600000)throw Error("stale derivatives");
 status.textContent="JEV · venue-specific · "+d.status+" | "+d.fetched_at;
 for(const [symbol,x] of Object.entries(d.symbols||{})){const card=line("article","");card.className="row";card.style.display="block";card.append(line("strong",symbol+" · "+(x.source||d.source||"UNKNOWN")+" · "+x.status));if(x.open_interest_usd!=null)card.append(line("div","OI (venue only): "+fmt(x.open_interest_usd,0)+" USD | "+x.oi_at));if(x.funding_rate_pct!=null)card.append(line("div","Funding: "+fmt(x.funding_rate_pct,6)+"% | "+(x.funding_interval_hours==null?"interval unknown":x.funding_interval_hours+"h")+" | "+(x.crowding||"UNKNOWN")+" | observed "+(x.funding_observed_at||"—")));if(x.status==="UNAVAILABLE")card.append(line("small",en?"No verified observation":"مشاهده معتبر موجود نیست"));rows.append(card)}
 }catch(e){status.textContent="JEV derivatives unavailable";rows.replaceChildren()}
}
document.addEventListener("DOMContentLoaded",()=>{refresh();el("refresh")?.addEventListener("click",refresh);el("language")?.addEventListener("change",refresh);setInterval(()=>{if(!document.hidden)refresh()},60000)});
})();