/** The SWR whitelist contains metadata, not the live message windows.
 * Bind restored metadata to its actual viewer; never persist protected rows.
 * This does not access editor drafts, indexedDB, uploads or the outbox.
 */
export function restoreViewerCache(raw, timestamp, viewer, now = Date.now()) {
    const stamp = Number(timestamp)
    if (!viewer || viewer === "Guest" || !timestamp || !Number.isFinite(stamp) || now < stamp || now - stamp >= 604800000) return []
    try {
        const parsed = JSON.parse(raw ?? "null")
        if (parsed?.version !== 2 || parsed.viewer !== viewer || !Array.isArray(parsed.entries)) return []
        return parsed.entries.filter(entry => Array.isArray(entry) && entry.length === 2 && typeof entry[0] === "string")
    } catch { return [] }
}
export function encodeViewerCache(entries, viewer, redact) {
    return JSON.stringify({ version: 2, viewer, entries: entries.map(([key,value]) => [key,redact(value)]).filter(([,value])=>value !== undefined) })
}

export const canPersistViewerCache = (createdFor, activeViewer) => !!createdFor && createdFor !== "Guest" && createdFor === activeViewer
