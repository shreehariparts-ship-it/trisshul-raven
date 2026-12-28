import { expect, it, vi } from "vitest"
import path from "node:path"

const checks = vi.hoisted(() => ({ count: 0 }))
vi.mock("path", async () => {
    const actual = await import("node:path")
    return { default: actual.win32 }
})
vi.mock("fs", () => ({ default: {
    existsSync: () => {
        checks.count++
        if (checks.count > 100) throw new Error("Parent traversal did not terminate at the drive root")
        return false
    },
} }))

it("terminates proxy-config discovery on a Windows drive without a bench", async () => {
    // @ts-expect-error - the existing development proxy is a JavaScript module.
    const { default: options } = await import("../../proxyOptions.js")
    expect(options["^/(app|api|assets|files|private|printview)"].target).toBe("http://127.0.0.1:8000")
    expect(checks.count).toBeLessThan(100)
    expect(path.win32.dirname("C:\\")).toBe("C:\\")
})
