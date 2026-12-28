/** Private message media must be authorized by the server on every load.
 * This intentionally removes offline reuse of received private photos.
 * It never edits server evidence, IndexedDB, drafts or queued uploads.
 */
export function isPrivateMediaRequest(request, origin) {
    const url = new URL(request.url)
    return url.origin === origin && url.pathname.startsWith("/private/files/")
}

export async function fetchPrivateMedia(request, fetcher = fetch) {
    // no-store avoids the browser HTTP cache as well as Workbox Cache Storage.
    // Do not fall back to previously cached bytes when offline or unauthorized.
    return fetcher(new Request(request, { cache: "no-store" }))
}

export async function purgeLegacyPrivateMediaCache(storage, origin) {
    // Cache Storage contains derived responses only. Never touch the message
    // database, offline outbox, queued attachment bytes, or original ERP files.
    for (const name of await storage.keys()) {
        if (name === "raven-media") {
            await storage.delete(name)
            continue
        }
        const cache = await storage.open(name)
        for (const request of await cache.keys()) {
            if (isPrivateMediaRequest(request, origin)) await cache.delete(request)
        }
    }
}
