import { getDefaultStore } from "jotai"
import { replyToMessageAtom, messageActionTargetAtom, messageDialogAtom } from "@utils/channelAtoms"
import { useSyncExternalStore } from "react"
import { createProtectedVisibility } from "./protectedVisibility.js"
import { sessionUser } from "./sessionUser"

export const protectedVisibility = createProtectedVisibility({ viewer: () => sessionUser().name })

/** Wake/sleep is not an exemption from expiry; no polling or server calls. */
if (typeof window !== "undefined") {
    window.addEventListener("focus", protectedVisibility.tick)
    window.addEventListener("pageshow", protectedVisibility.tick)
    document.addEventListener("visibilitychange", protectedVisibility.tick)
}

/** List/search/dialog renderers re-check independently of a warm store row. */
export function useProtectedSnapshot<T>(value: T): T | null {
    useSyncExternalStore(protectedVisibility.subscribe, protectedVisibility.snapshot)
    return protectedVisibility.sanitize(value)
}

const trackedChannels = new Set<string>()
export const registerProtectedChannel = (row: any) => {
    protectedVisibility.registerChannel(row)
    if (row?.trisshul_intake_visibility && row.name) trackedChannels.add(row.name)
}

// Clear only expired received snapshots held by composer/menu/dialog atoms.
// Do not touch the editor's own text, files, drafts or durable outbox records.
protectedVisibility.subscribe(() => {
    const atoms = getDefaultStore()
    for (const channelID of trackedChannels) {
        const reply = atoms.get(replyToMessageAtom(channelID))
        if (reply && !protectedVisibility.sanitize(reply)) atoms.set(replyToMessageAtom(channelID), null)
    }
    const action = atoms.get(messageActionTargetAtom)
    if (action && !protectedVisibility.sanitize(action)) atoms.set(messageActionTargetAtom, null)
    const dialog = atoms.get(messageDialogAtom)
    if (dialog && !protectedVisibility.sanitize(dialog.message)) atoms.set(messageDialogAtom, null)
})

export function useProtectedReplySnapshot<T>(value: T): T | null {
    useSyncExternalStore(protectedVisibility.subscribe, protectedVisibility.snapshot)
    return protectedVisibility.sanitizeReply(value)
}

export const reconcileProtectedChannels = (rows: any[]) => {
    rows.forEach(registerProtectedChannel)
    protectedVisibility.reconcileChannels(rows)
}
