/* Notification presentation only. No fetch interception, push backend or data storage. */
self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("notificationclick",event=>{event.notification.close();event.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then(list=>{const client=list.find(c=>c.url.startsWith(self.registration.scope));return client?client.focus():self.clients.openWindow(self.registration.scope)}))});
