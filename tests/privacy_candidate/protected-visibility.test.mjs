import test from "node:test"
import assert from "node:assert/strict"
import { createProtectedVisibility } from "../../apps/web/src/lib/protectedVisibility.js"
function harness() {
 let wall=1000, mono=0, user="staff", scheduled
 const policy=createProtectedVisibility({viewer:()=>user,wallNow:()=>wall,monotonicNow:()=>mono,schedule:fn=>{scheduled=fn;return 1},cancel:()=>{}})
 const envelope=(extra={})=>({version:1,viewer:"staff",channel:"private",source:"a",mode:"staff",remaining_ms:1000,expires_at_ms:2000,...extra})
 const message=(extra={})=>({name:"a",channel_id:"private",owner:"other",text:"sensitive",trisshul_visibility:envelope(),...extra})
 return {policy,envelope,message,set:(w,m,u=user)=>{wall=w;mono=m;user=u},fire:()=>scheduled?.()}
}
test("exact TTL removes protected text and files without changing ordinary messages",()=>{
 const h=harness(), ordinary={name:"x",channel_id:"normal",text:"ordinary"}, row=h.message({file:"/private/files/a"})
 assert.equal(h.policy.sanitize(row),row);h.set(2000,1000)
 assert.equal(h.policy.sanitize(row),null);assert.equal(h.policy.sanitize(ordinary),ordinary)
})
test("clock rollback and replay cannot extend a received lease",()=>{
 const h=harness(), row=h.message();h.policy.sanitize(row);h.set(500,1001)
 assert.equal(h.policy.sanitize(row),null)
 assert.equal(h.policy.sanitize({...row,trisshul_visibility:h.envelope({remaining_ms:86400000,expires_at_ms:999999999})}),null)
})
test("wall clock expiry covers suspended monotonic timers",()=>{
 const h=harness(), row=h.message();h.policy.sanitize(row);h.set(2001,0);assert.equal(h.policy.sanitize(row),null)
})
test("viewer mismatch hides old staff and admin archive snapshots",()=>{
 const h=harness(), archive=h.message({trisshul_visibility:h.envelope({mode:"archive",remaining_ms:null,expires_at_ms:null})})
 assert.equal(h.policy.sanitize(archive),archive);h.set(1000,0,"other");assert.equal(h.policy.sanitize(archive),null)
})
test("authorized archive is retained after 24h while staff expires",()=>{
 const h=harness(), archive=h.message({trisshul_visibility:h.envelope({mode:"archive",remaining_ms:null,expires_at_ms:null})})
 h.set(90000000,90000000);assert.equal(h.policy.sanitize(archive),archive)
})
test("expired nested quote is redacted before the newer reply expires",()=>{
 const h=harness();const quote=JSON.stringify({content:"old quote",trisshul_visibility:h.envelope({source:"parent",remaining_ms:100,expires_at_ms:1100})})
 const row=h.message({replied_message_details:quote,linked_message:"parent"});assert.equal(h.policy.sanitize(row),row);h.set(1100,100)
 const safe=h.policy.sanitize(row);assert.equal(safe.text,"sensitive");assert.equal(safe.replied_message_details,null);assert.equal(safe.linked_message,null)
})
test("unannotated protected snapshot fails closed but own queued content survives",()=>{
 const h=harness();h.policy.registerChannel({name:"private",trisshul_intake_visibility:{version:1,viewer:"staff",mode:"staff"}})
 assert.equal(h.policy.sanitize({name:"a",channel_id:"private",text:"unannotated"}),null)
 const pending={name:"local",channel_id:"private",owner:"staff",_status:"failed",text:"unsent",replied_message_details:'{"content":"stale quote"}'}
 const safe=h.policy.sanitize(pending);assert.equal(safe.text,"unsent");assert.equal(safe.replied_message_details,null);assert.equal(pending.replied_message_details,'{"content":"stale quote"}')
})
test("persistent cache drops only protected rows and keeps normal offline data",()=>{
 const h=harness(), value={channels:[{name:"normal",last_message_details:"hello"},{name:"private",trisshul_intake_visibility:{version:1}}],other:{name:"ordinary"}}
 assert.deepEqual(h.policy.sanitizeCached(value),{channels:[{name:"normal",last_message_details:"hello"}],other:{name:"ordinary"}})
 assert.equal(value.channels.length,2)
})
test("timer notifies active renderers at expiry without a server poll",()=>{
 const h=harness();let count=0;h.policy.subscribe(()=>count++);h.policy.sanitize(h.message());h.set(2000,1000);h.fire();assert.equal(count,1)
})
test("malformed, future-sized and different-source envelopes fail closed",()=>{
 const h=harness()
 for (const change of [{remaining_ms:NaN},{remaining_ms:86400001},{version:2},{source:"other"},{channel:"different"}])assert.equal(h.policy.sanitize(h.message({trisshul_visibility:h.envelope(change)})),null)
})

import { restoreViewerCache, encodeViewerCache } from "../../apps/web/src/lib/viewerCache.js"
test("persistent SWR metadata is viewer-bound; legacy ownerless cache is not trusted",()=>{
 const entries=[["channel_list",{channels:[{name:"normal"}]}]]
 const raw=encodeViewerCache(entries,"staff",x=>x)
 assert.deepEqual(restoreViewerCache(raw,"1000","staff",1001),entries)
 for(const viewer of ["other","Guest",""])assert.deepEqual(restoreViewerCache(raw,"1000",viewer,1001),[])
 assert.deepEqual(restoreViewerCache(JSON.stringify(entries),"1000","staff",1001),[])
 assert.deepEqual(restoreViewerCache(raw,"2000","staff",1001),[])
 assert.deepEqual(restoreViewerCache(raw,"1000","staff",604801000),[])
})
test("SWR memory redacts expired notification rows without erasing ordinary metadata",()=>{
 const h=harness(), row=h.message({name:"mention-id",message_id:"a"}), normal={name:"ordinary",text:"retain"}
 const cache={data:{rows:[row,normal]},isValidating:false};assert.equal(h.policy.sanitizeVolatile(cache),cache)
 h.set(2000,1000);const safe=h.policy.sanitizeVolatile(cache)
 assert.deepEqual(safe,{data:{rows:[normal]},isValidating:false});assert.equal(cache.data.rows.length,2)
})

test("authoritative channel removal or admin downgrade redacts retained archive",()=>{
 const h=harness(), archive=h.message({trisshul_visibility:h.envelope({mode:"archive",remaining_ms:null,expires_at_ms:null})})
 h.policy.reconcileChannels([{name:"private",trisshul_intake_visibility:{version:1,viewer:"staff",mode:"archive"}}]);assert.equal(h.policy.sanitize(archive),archive)
 h.policy.reconcileChannels([{name:"private",trisshul_intake_visibility:{version:1,viewer:"staff",mode:"staff"}}]);assert.equal(h.policy.sanitize(archive),null)
 h.policy.reconcileChannels([]);assert.equal(h.policy.sanitize(h.message()),null)
})

test("repeated references to one expired row are all removed from volatile cache",()=>{
 const h=harness(),row=h.message();h.policy.sanitize(row);h.set(2000,1000)
 assert.deepEqual(h.policy.sanitizeVolatile({first:[row],second:[row]}),{first:[],second:[]})
})

test("aliased nested cache containers do not retain a second expired snapshot",()=>{
 const h=harness(),row=h.message(),shared=[row];h.policy.sanitize(row);h.set(2000,1000)
 assert.deepEqual(h.policy.sanitizeVolatile({first:shared,second:shared}),{first:[],second:[]})
 const normal={text:"ordinary"};assert.deepEqual(h.policy.sanitizeCached([normal,normal]),[normal,normal])
})

import { canPersistViewerCache } from "../../apps/web/src/lib/viewerCache.js"
test("a surviving provider cannot relabel the previous viewer's cache on account switch",()=>{
 assert.equal(canPersistViewerCache("staff","staff"),true)
 for(const active of ["other","Guest",""])assert.equal(canPersistViewerCache("staff",active),false)
 assert.equal(canPersistViewerCache("Guest","Guest"),false)
})
