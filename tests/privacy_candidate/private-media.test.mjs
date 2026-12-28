import assert from "node:assert/strict"
import test from "node:test"
import { isPrivateMediaRequest, fetchPrivateMedia, purgeLegacyPrivateMediaCache } from "../../apps/web/src/lib/privateMediaPolicy.js"
const origin = "https://erp.example"
test("private requests cover images, downloads and query strings, not public/external", () => {
    for (const path of ["/private/files/a.jpg", "/private/files/a.pdf?x=1"]) assert.equal(isPrivateMediaRequest(new Request(origin+path), origin), true)
    for (const url of [origin+"/files/avatar.jpg", "https://external.example/private/files/x"]) assert.equal(isPrivateMediaRequest(new Request(url), origin), false)
})
test("private fetch bypasses HTTP/cache storage and retains same-origin credentials", async () => {
    let seen
    const response = new Response("fresh authorized bytes")
    assert.equal(await fetchPrivateMedia(new Request(origin+"/private/files/x", {credentials:"include"}), async request => {seen=request;return response}),response)
    assert.equal(seen.cache,"no-store");assert.equal(seen.credentials,"include")
})
test("offline rejection has no stale private fallback", async () => {
    await assert.rejects(fetchPrivateMedia(new Request(origin+"/private/files/x"), async () => {throw new TypeError("offline")}), /offline/)
})
test("server denial is returned, never a cached successful file", async () => {
    assert.equal((await fetchPrivateMedia(new Request(origin+"/private/files/x"), async () => new Response("denied",{status:403}))).status,403)
})
test("activation purges derived private responses while preserving avatar/shell/outbox stores", async () => {
    const removed=[]
    const storage={keys:async()=>["raven-media","raven-avatars","raven-app-shell"],delete:async name=>removed.push(name),open:async name=>({keys:async()=>[new Request(origin+"/files/avatar.jpg"),new Request(origin+"/private/files/photo.jpg")],delete:async request=>removed.push(name+":"+request.url)})}
    await purgeLegacyPrivateMediaCache(storage,origin)
    assert.deepEqual(removed,["raven-media","raven-avatars:"+origin+"/private/files/photo.jpg","raven-app-shell:"+origin+"/private/files/photo.jpg"])
    assert.ok(removed.every(x=>!x.includes("outbox")&&!x.includes("avatar.jpg")))
})

// Execute the worker with API fakes to verify route wiring and activation order.
import { readFile } from "node:fs/promises"
import vm from "node:vm"
async function loadWorker(storage) {
    const routes=[], listeners={}, events=storage.events ?? []
    const source=(await readFile(new URL("../../apps/web/src/sw.js",import.meta.url),"utf8")).replace(/^import .*$/gm, "")
    const self={__WB_MANIFEST:[],location:{origin},navigator:{userAgent:"Chrome"},clients:{claim:async()=>events.push("claim")},addEventListener:(name,fn)=>listeners[name]=fn,skipWaiting:()=>{}}
    const context={self,caches:storage,URL,Request,Response,navigator:{},fetch:async()=>new Response("network"),precacheAndRoute:()=>{},createHandlerBoundToURL:()=>()=>{},NavigationRoute:class{constructor(...args){this.args=args}},registerRoute:(...args)=>routes.push(args),CacheFirst:class{constructor(options){this.options=options}},ExpirationPlugin:class{},isPrivateMediaRequest,fetchPrivateMedia,purgeLegacyPrivateMediaCache}
    vm.runInNewContext(source,context)
    return {routes,listeners,events}
}
test("worker wires all private file requests to direct network, avatar stays cached", async () => {
    const {routes}=await loadWorker({})
    const [match,handle]=routes[2]
    assert.equal(match({request:new Request(origin+"/private/files/report.pdf")}),true)
    assert.equal(match({request:new Request(origin+"/files/avatar.jpg")}),false)
    assert.equal(typeof handle,"function")
    assert.equal(routes[1][1].options.cacheName,"raven-avatars")
})
test("worker activation waits for private-cache cleanup before claiming clients", async () => {
    const sequence=[]
    const storage={events:sequence,keys:async()=>["raven-media"],delete:async()=>{sequence.push("purge")}}
    const {listeners,events}=await loadWorker(storage)
    let pending
    listeners.activate({waitUntil:value=>{pending=value}})
    await pending
    assert.deepEqual(sequence,["purge","claim"]);assert.equal(events,sequence)
})
