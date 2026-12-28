import { beforeEach, afterEach, describe, expect, it, vi } from "vitest"
import type { Message } from "@raven/types/common/Message"
const identity = vi.hoisted(() => ({name:"staff"}))
vi.mock("@lib/sessionUser",()=>({sessionUser:()=>identity}))
import { channelMessagesStore as store } from "./store"
import { notificationListStore as notifications } from "@stores/notifications/store"
import { protectedVisibility as privacy, registerProtectedChannel } from "@lib/protectedVisibilityRuntime"
import { getDefaultStore } from "jotai"
import { replyToMessageAtom, messageActionTargetAtom, messageDialogAtom } from "@utils/channelAtoms"
let seq=0
const envelope=(channel:string,source:string,remaining=1000,mode:"staff"|"archive"="staff")=>({version:1 as const,viewer:"staff",channel,source,mode,issued_at_ms:Date.now(),remaining_ms:mode==="archive"?null:remaining,expires_at_ms:mode==="archive"?null:Date.now()+remaining})
const message=(channel:string,name:string,extra:Record<string,unknown>={})=>({name,channel_id:channel,owner:"other",creation:"2026-12-28 10:00:00",modified:"2026-12-28 10:00:00",message_type:"Text",text:"private body",trisshul_visibility:envelope(channel,name),...extra}) as unknown as Message
beforeEach(()=>{vi.useFakeTimers({toFake:["Date","performance","setTimeout","clearTimeout"]});vi.setSystemTime(new Date("2026-12-28T10:00:00Z"));identity.name="staff"})
afterEach(()=>vi.useRealTimers())
describe("protected client store integration",()=>{
 it("expires a warm message and notifies its actual subscriber",()=>{
  const c=`warm-${seq++}`,m=message(c,"source");store.setInitialPage(c,{messages:[m]});const changed=vi.fn(),off=store.subscribe(c,changed)
  expect(store.getState(c).byId.has("source")).toBe(true);vi.advanceTimersByTime(1000)
  expect(store.getState(c).order).toEqual([]);expect(changed).toHaveBeenCalled();off()
 })
 it("redacts the older quote before the newer reply",()=>{
  const c=`quote-${seq++}`,m=message(c,"reply",{linked_message:"parent",replied_message_details:JSON.stringify({content:"old",trisshul_visibility:envelope(c,"parent",100)})})
  store.setInitialPage(c,{messages:[m]});vi.advanceTimersByTime(100)
  const safe=store.getState(c).byId.get("reply");expect(safe?.text).toBe("private body");expect(safe?.replied_message_details).toBeNull()
 })
 it("preserves own pending text and ordinary offline rows",()=>{
  const c=`pending-${seq++}`;registerProtectedChannel({name:c,trisshul_intake_visibility:{version:1,viewer:"staff",mode:"staff"}})
  store.setInitialPage(c,{messages:[message(c,"received")]});store.addOptimisticMessages(c,[message(c,"pending",{owner:"staff",_status:"failed",text:"unsent draft",trisshul_visibility:undefined}) as any])
  store.setInitialPage("ordinary",{messages:[message("ordinary","normal",{trisshul_visibility:undefined,text:"normal cached"})]});vi.advanceTimersByTime(1000)
  expect(store.getState(c).order).toEqual(["pending"]);expect(store.getState(c).byId.get("pending")?.text).toBe("unsent draft");expect(store.getState("ordinary").byId.get("normal")?.text).toBe("normal cached")
 })
 it("retains admin archive then redacts it for a different viewer",()=>{
  const c=`archive-${seq++}`;store.setInitialPage(c,{messages:[message(c,"history",{trisshul_visibility:envelope(c,"history",0,"archive")})]});vi.advanceTimersByTime(86400001)
  expect(store.getState(c).byId.has("history")).toBe(true);identity.name="other";privacy.tick();expect(store.getState(c).order).toEqual([])
 })
 it("expires actual notification rows using the Message id, not Mention id",()=>{
  const c=`notification-${seq++}`,m=message(c,"mention-row",{message_id:"source",trisshul_visibility:envelope(c,"source")})
  notifications.setInitialPage(c,[m as any],false);expect(notifications.getState(c).order).toEqual(["mention-row"]);vi.advanceTimersByTime(1000);expect(notifications.getState(c).order).toEqual([])
 })
 it("clears expired composer/menu/dialog source snapshots",()=>{
  const c=`atoms-${seq++}`,m=message(c,"source"),atoms=getDefaultStore();registerProtectedChannel({name:c,trisshul_intake_visibility:{version:1,viewer:"staff",mode:"staff"}});privacy.sanitize(m)
  atoms.set(replyToMessageAtom(c),m);atoms.set(messageActionTargetAtom,m);atoms.set(messageDialogAtom,{type:"read-receipts",message:m});vi.advanceTimersByTime(1000)
  expect(atoms.get(replyToMessageAtom(c))).toBeNull();expect(atoms.get(messageActionTargetAtom)).toBeNull();expect(atoms.get(messageDialogAtom)).toBeNull()
 })
})
