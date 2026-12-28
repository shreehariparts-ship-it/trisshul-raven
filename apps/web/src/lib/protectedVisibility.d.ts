export type VisibilityEnvelope = { version: 1; viewer: string; channel: string; source: string; mode: "staff" | "archive"; issued_at_ms?: number; expires_at_ms: number | null; remaining_ms: number | null }
export type ProtectedVisibility = {
    sanitize: <T>(message: T) => T | null
    sanitizeReply: <T>(reply: T, protectedParent?: boolean) => T | null
    reconcileChannels: (rows: any[]) => void
    registerChannel: (row: unknown) => void
    tick: () => void
    sanitizeVolatile: (value: unknown) => any
    sanitizeCached: (value: unknown) => any
    isProtected: (channel: string) => boolean
    subscribe: (listener: () => void) => () => void
    snapshot: () => number
    dispose: () => void
}
export function createProtectedVisibility(options: {viewer: () => string; wallNow?: () => number; monotonicNow?: () => number; schedule?: typeof setTimeout; cancel?: typeof clearTimeout}): ProtectedVisibility
