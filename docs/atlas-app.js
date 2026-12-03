/* PWA installation and connectivity; no credentials or market caching. */
(()=>{"use strict";
const $=id=>document.getElementById(id),native=()=>window.Capacitor?.isNativePlatform?.()===true;
const standalone=()=>native()||matchMedia("(display-mode: standalone)").matches||navigator.standalone===true;
let promptEvent=null,swReady=false;
const en=()=>document.documentElement.lang==="en";
function render(){
 const offline=navigator.onLine===false,el=$("atlas-app-state");if(!el)return;
 el.dataset.offline=String(offline);
 el.textContent=offline?(en()?"Offline — local journal available; market values not refreshed.":"آفلاین — دفتر محلی در دسترس است؛ داده بازار به‌روز نمی‌شود."):
 (native()?(en()?"Android app · public JEV online; separate local storage.":"اپ اندروید · JEV عمومی آنلاین؛ حافظه محلی مستقل."):(swReady?(en()?"App shell ready offline · market data requires internet.":"پوسته اپ آماده آفلاین · داده بازار نیازمند اینترنت است."):(en()?"Online · market data remains time-checked.":"آنلاین · تازگی داده‌های بازار کنترل می‌شود.")));
 if($("atlas-install"))$("atlas-install").hidden=!promptEvent||standalone();
 if($("atlas-install-help"))$("atlas-install-help").hidden=standalone();
}
window.addEventListener("beforeinstallprompt",event=>{event.preventDefault();promptEvent=event;render()});
window.addEventListener("appinstalled",()=>{promptEvent=null;render()});
window.addEventListener("offline",()=>{window.atlasResetJev?.();render();const p=$("labPaper");if(p)p.disabled=true});
window.addEventListener("online",()=>{window.atlasResetJev?.();render()});
function init(){
 $("atlas-install")?.addEventListener("click",async()=>{if(!promptEvent)return;const p=promptEvent;promptEvent=null;try{await p.prompt();await p.userChoice}catch(_){}render()});
 $("atlas-install-help")?.addEventListener("click",()=>{const el=$("atlas-install-instructions");el.hidden=!el.hidden;el.textContent=en()?"iPhone: Safari → Share → Add to Home Screen → Open as Web App. Android: Chrome → Install app or Add to Home screen. Export your journal before switching storage contexts.":"آیفون: Safari ← Share ← Add to Home Screen ← Open as Web App. اندروید: Chrome ← Install app یا Add to Home screen. پیش از تغییر محیط اجرا از دفتر محلی خروجی JSON بگیرید."});
 new MutationObserver(render).observe(document.documentElement,{attributes:true,attributeFilter:["lang"]});
 render();
 if(!native()&&"serviceWorker" in navigator&&window.isSecureContext){
  navigator.serviceWorker.register("./sw.js",{scope:"./",updateViaCache:"none"}).then(()=>navigator.serviceWorker.ready).then(r=>{swReady=!!r.active;render()}).catch(()=>{swReady=false;render()});
 }
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init,{once:true});else init();
})();
