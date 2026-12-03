/* Generated build identifier and exact public shell allowlist. No market data or user records are cached. */
"use strict";
const VERSION="__ATLAS_BUILD_ID__";
const PREFIX="atlas-app-shell-"+encodeURIComponent(self.registration.scope)+"-";
const CACHE=PREFIX+VERSION;
const SHELL="__ATLAS_SHELL_PLACEHOLDER__";
const urls=new Set(Array.isArray(SHELL)?SHELL.map(x=>new URL(x,self.registration.scope).href):[]);
const scope=new URL(self.registration.scope);
const shellEntry=new URL("./index.html",scope).href;
self.addEventListener("install",event=>{event.waitUntil((async()=>{
 if(!urls.size)throw Error("Shell not built");
 const cache=await caches.open(CACHE);
 await cache.addAll([...urls].map(url=>new Request(url,{cache:"reload",credentials:"omit"})));
 await self.skipWaiting();
})())});
self.addEventListener("activate",event=>event.waitUntil((async()=>{
 for(const key of await caches.keys())if(key.startsWith(PREFIX)&&key!==CACHE)await caches.delete(key);
 await self.clients.claim();
})()));
self.addEventListener("fetch",event=>{
 const req=event.request,u=new URL(req.url);
 if(req.method!=="GET"||u.origin!==scope.origin||req.headers.has("authorization")||req.headers.has("x-telegram-init-data"))return;
 // No API, snapshot, ticker, journal, external chart, or arbitrary request enters CacheStorage.
 if(/(?:atlas_state\.jev\.json|coinglass_snapshot\.json|\/api\/)/i.test(u.pathname))return;
 const path=u.origin+u.pathname;
 const navigation=req.mode==="navigate"&&(path===scope.href||path===shellEntry);
 const allowed=urls.has(u.href);
 if(!navigation&&!allowed)return;
 event.respondWith((async()=>{
   try{return await fetch(req)}catch(err){
     const cache=await caches.open(CACHE);
     const cached=await cache.match(navigation?shellEntry:u.href);
     if(cached)return cached;
     return new Response("ATLAS offline shell unavailable",{status:503,headers:{"Content-Type":"text/plain; charset=utf-8"}});
   }
 })());
});
self.addEventListener("notificationclick",event=>{event.notification.close();event.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then(list=>{const client=list.find(c=>c.url.startsWith(self.registration.scope));return client?client.focus():self.clients.openWindow(self.registration.scope)}))});
