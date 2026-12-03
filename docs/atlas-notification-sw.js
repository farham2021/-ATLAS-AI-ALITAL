/* Migration bridge for earlier notification-only registrations.
 * New pages register sw.js at the same scope. Do not retain a competing worker.
 */
self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("notificationclick",event=>{event.notification.close();event.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then(list=>{const client=list.find(c=>c.url.startsWith(self.registration.scope));return client?client.focus():self.clients.openWindow(self.registration.scope)}))});
