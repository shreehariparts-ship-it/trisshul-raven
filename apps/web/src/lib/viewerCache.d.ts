export function restoreViewerCache(raw: string | null, timestamp: string | null, viewer: string, now?: number): [string, any][]
export function encodeViewerCache(entries: [string, any][], viewer: string, redact: (value: any) => any): string

export function canPersistViewerCache(createdFor: string, activeViewer: string): boolean
