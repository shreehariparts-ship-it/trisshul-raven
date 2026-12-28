import { db, type OutboxMessage } from "@db"

/**
 * Saves/loads the outbox in the browser database (Dexie/IndexedDB). The outbox is the
 * list of sends the server hasn't confirmed yet — kept on disk so they survive a page
 * refresh and can be re-sent. The on-screen message list is what's actually shown;
 * this is the saved copy. A send must reach this copy before it can be posted;
 * callers surface storage failures instead of claiming it is safely queued.
 */

/**
 * The ids of sends we're in the middle of deleting from the outbox. Deleting runs in
 * the background, so there's a brief gap between a send being confirmed and its record
 * actually leaving storage. During that gap the live outbox query could still see the
 * old record and try to put the message back on screen (or retry it). This list lets
 * those steps skip a record that's on its way out.
 */
const settling = new Set<string>()

/** True while a record is being deleted — don't put it back on screen or retry it. */
export const isSettling = (clientID: string) => settling.has(clientID)

/** Save (or overwrite) one outbox record. Called when a message is first sent. */
export const putOutbox = (record: OutboxMessage) =>
    db.outbox.put(record)

/** Remove a record once the server confirms its send (or the user discards it). */
export const removeOutbox = (clientID: string) => {
    settling.add(clientID)
    return db.outbox
        .delete(clientID)
        .catch((error) => console.error("outbox delete failed", error))
        .finally(() => settling.delete(clientID))
}

/** Change a record's status ("sending" / "failed" / "rejected") as its send plays out. */
export const setOutboxStatus = (clientID: string, status: OutboxMessage["status"]) =>
    db.outbox.update(clientID, { status }).catch((error) => console.error("outbox update failed", error))

/** Read one saved record (e.g. to recover send options for a manual retry). */
export const getOutbox = (clientID: string): Promise<OutboxMessage | undefined> =>
    db.outbox.get(clientID).catch((error) => {
        console.error("outbox read failed", error)
        return undefined
    })

/** Old sends require manual review, but must not be silently deleted. */
const OUTBOX_TTL_MS = 7 * 24 * 60 * 60 * 1000

/**
 * Retain old unconfirmed sends for manual Retry. The existing failed-message
 * controls render them; auto-retry must leave them alone until the user decides.
 */
export const holdExpiredOutbox = () =>
    db.outbox
        .where("queued_at")
        .below(Date.now() - OUTBOX_TTL_MS)
        .and((record) => record.status === "sending" || record.status === "failed")
        .modify({ status: "review" })

/** Every saved send, oldest first — used to restore them on app start and retry in order. */
export const getAllOutbox = (): Promise<OutboxMessage[]> =>
    db.outbox.orderBy("queued_at").toArray()
