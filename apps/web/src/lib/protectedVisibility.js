/** Client redaction only. Native ERP/Raven permissions always authorize reads.
 * Leases are viewer-bound, never persisted, and cannot be extended by replaying
 * the same source snapshot. Draft/outbox records are never read or written here.
 */
export function createProtectedVisibility({ viewer, wallNow = () => Date.now(), monotonicNow = () => performance.now(), schedule = (fn, delay) => setTimeout(fn, delay), cancel = id => clearTimeout(id) }) {
    const channels = new Map(), leases = new Map(), listeners = new Set()
    let activeViewer = viewer(), timer, revision = 0
    const key = e => `${e.viewer}\u0000${e.channel}\u0000${e.source}`
    const valid = e => e?.version === 1 && e.viewer === viewer() && typeof e.channel === "string" && typeof e.source === "string" && ["staff", "archive"].includes(e.mode)
    const currentLease = e => {
        if (!valid(e)) return null
        if (e.mode === "archive") return { wall: Infinity, mono: Infinity }
        const duration = Number(e.remaining_ms), absolute = Number(e.expires_at_ms)
        if (!Number.isFinite(duration) || duration < 0 || duration > 86400000 || !Number.isFinite(absolute)) return null
        const proposed = { wall: Math.min(wallNow() + duration, absolute), mono: monotonicNow() + duration }
        const previous = leases.get(key(e))
        if (previous) {
            previous.wall = Math.min(previous.wall, proposed.wall)
            previous.mono = Math.min(previous.mono, proposed.mono)
            return previous
        }
        leases.set(key(e), proposed)
        reschedule()
        return proposed
    }
    const allowed = e => {
        const lease = currentLease(e)
        return !!lease && wallNow() < lease.wall && monotonicNow() < lease.mono
    }
    function reschedule() {
        if (timer !== undefined) cancel(timer)
        timer = undefined
        let delay = Infinity
        for (const lease of leases.values()) {
            const remaining = Math.min(lease.wall - wallNow(), lease.mono - monotonicNow())
            if (remaining > 0) delay = Math.min(delay, remaining)
        }
        if (Number.isFinite(delay)) timer = schedule(tick, Math.max(1, Math.min(delay, 2147483647)))
    }
    function tick() {
        if (activeViewer !== viewer()) {
            // Keep expired-source tombstones until the viewer changes; replaying
            // a stale response cannot mint a fresh 24-hour client lease.
            activeViewer = viewer(); leases.clear(); channels.clear()
        }
        revision++
        for (const listener of listeners) listener()
        reschedule()
    }
    function registerChannel(row) {
        const info = row?.trisshul_intake_visibility
        if (info?.version === 1 && typeof row.name === "string") channels.set(row.name, info)
    }
    function reconcileChannels(rows) {
        const current = new Set(rows.map(row => row.name))
        for (const channel of channels.keys()) {
            if (!current.has(channel)) channels.set(channel, {revoked:true})
        }
        rows.forEach(registerChannel)
        tick()
    }
    function sanitizeReply(value, protectedParent) {
        if (!value) return value
        let reply
        try { reply = typeof value === "string" ? JSON.parse(value) : value } catch { return null }
        const envelope = reply?.trisshul_visibility
        if ((envelope || protectedParent) && !allowed(envelope)) return null
        return value
    }
    function sanitize(message) {
        if (!message || typeof message !== "object") return message
        const envelope = message.trisshul_visibility
        const policy = channels.get(message.channel_id)
        const protectedRow = !!envelope || !!policy
        if (policy && (policy.revoked || policy.viewer !== viewer() || (envelope && policy.mode !== envelope.mode))) return null
        const pendingOwn = ["sending", "failed"].includes(message._status) && message.owner === viewer()
        if (protectedRow && !pendingOwn && (!allowed(envelope) || envelope.channel !== message.channel_id || envelope.source !== (message.message_id ?? message.name))) return null
        const reply = sanitizeReply(message.replied_message_details, protectedRow)
        return reply === message.replied_message_details ? message : { ...message, replied_message_details: reply, linked_message: reply ? message.linked_message : null }
    }
    function sanitizeCached(value, seen = new WeakSet()) {
        if (!value || typeof value !== "object") return value
        if (seen.has(value)) return undefined
        seen.add(value)
        // Protected material and channel previews never enter persistent SWR
        // storage, even for an admin. Admin archive is fetched normally online.
        if (value.trisshul_visibility || value.trisshul_intake_visibility) return undefined
        if (Array.isArray(value)) {
            const result = value.map(item => sanitizeCached(item, seen)).filter(item => item !== undefined)
            seen.delete(value)
            return result
        }
        const result = {}
        for (const [k, item] of Object.entries(value)) {
            const safe = sanitizeCached(item, seen)
            if (safe !== undefined) result[k] = safe
        }
        seen.delete(value)
        return result
    }
    function sanitizeVolatile(value, seen = new WeakSet()) {
        if (!value || typeof value !== "object") return value
        if (value.trisshul_visibility) return sanitize(value) ?? undefined
        if (value.trisshul_intake_visibility) {
            registerChannel(value)
            return value.trisshul_intake_visibility.viewer === viewer() ? value : undefined
        }
        if (seen.has(value)) return undefined
        seen.add(value)
        if (Array.isArray(value)) {
            const next = value.map(item => sanitizeVolatile(item, seen)).filter(item => item !== undefined)
            seen.delete(value)
            return next.length === value.length && next.every((item,index)=>item === value[index]) ? value : next
        }
        if (Object.getPrototypeOf(value) !== Object.prototype) { seen.delete(value); return value }
        let changed = false
        const next = {}
        for (const [k,item] of Object.entries(value)) {
            const safe = sanitizeVolatile(item,seen)
            if (safe !== item) changed = true
            if (safe !== undefined) next[k] = safe
        }
        seen.delete(value)
        return changed ? next : value
    }
    return {
        sanitize, sanitizeReply, registerChannel, reconcileChannels, tick, sanitizeCached, sanitizeVolatile,
        isProtected: channel => channels.has(channel),
        subscribe: listener => { listeners.add(listener); return () => listeners.delete(listener) },
        snapshot: () => revision,
        dispose: () => { if (timer !== undefined) cancel(timer); listeners.clear(); leases.clear(); channels.clear() },
    }
}
