import { beforeEach, describe, expect, it, vi } from "vitest"
import { useOutboxAutoRetry } from "./useOutboxAutoRetry"

const mocks = vi.hoisted(() => ({
    hold: vi.fn(), read: vi.fn(), retry: vi.fn(), visits: vi.fn(), toast: vi.fn(),
    effect: undefined as undefined | (() => unknown),
}))
vi.mock("react", () => ({
    useContext: () => ({ call: {}, socket: undefined }),
    useEffect: (effect: () => unknown) => { mocks.effect = effect },
}))
vi.mock("frappe-react-sdk", () => ({ FrappeContext: {} }))
vi.mock("./outbox", () => ({ holdExpiredOutbox: mocks.hold, getAllOutbox: mocks.read }))
vi.mock("./messageSender", () => ({ retryOutboxRecord: mocks.retry }))
vi.mock("@stores/unread/visitOutbox", () => ({ flushVisitOutbox: mocks.visits }))
vi.mock("@components/ui/error-banner", () => ({ errorResponseToast: mocks.toast }))
vi.mock("@lib/translate", () => ({ default: (text: string) => text }))

beforeEach(() => {
    vi.clearAllMocks()
    vi.stubGlobal("navigator", { onLine: true })
    vi.stubGlobal("window", { frappe: { boot: {} }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
    mocks.retry.mockResolvedValue(undefined)
    mocks.visits.mockResolvedValue(undefined)
})
describe("automatic retry preservation", () => {
    it("does not auto-send held or permission-rejected messages", async () => {
        mocks.hold.mockResolvedValue(1)
        const fresh = { client_id: "fresh", status: "sending" }
        mocks.read.mockResolvedValue([{ client_id: "old", status: "review" }, { client_id: "denied", status: "rejected" }, fresh])
        useOutboxAutoRetry()
        mocks.effect!()
        await vi.waitFor(() => expect(mocks.visits).toHaveBeenCalledTimes(1))
        expect(mocks.retry).toHaveBeenCalledTimes(1)
        expect(mocks.retry).toHaveBeenCalledWith({}, fresh)
        expect(mocks.toast).toHaveBeenCalledWith("Older unsent messages need review", undefined,
            expect.objectContaining({ duration: Infinity }))
    })
    it("shows a persistent warning and does not send if saved records cannot be read", async () => {
        mocks.hold.mockResolvedValue(0)
        mocks.read.mockRejectedValue(new Error("TEST database unavailable"))
        useOutboxAutoRetry()
        mocks.effect!()
        await vi.waitFor(() => expect(mocks.toast).toHaveBeenCalledWith("Saved messages could not be read", undefined,
            expect.objectContaining({ duration: Infinity })))
        expect(mocks.retry).not.toHaveBeenCalled()
        expect(mocks.visits).not.toHaveBeenCalled()
    })
})
