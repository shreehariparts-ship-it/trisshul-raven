import { beforeEach, describe, expect, it, vi } from "vitest"
import dayjs from "dayjs"
import utc from "dayjs/plugin/utc"
import timezone from "dayjs/plugin/timezone"
import { enqueueSend, retryOutboxRecord } from "./messageSender"

dayjs.extend(utc)
dayjs.extend(timezone)

const mocks = vi.hoisted(() => ({
    put: vi.fn(), post: vi.fn(), fail: vi.fn(), toast: vi.fn(), optimistic: vi.fn(),
}))
vi.mock("./outbox", () => ({
    putOutbox: mocks.put, removeOutbox: vi.fn(), setOutboxStatus: vi.fn(),
    isSettling: () => false, getOutbox: vi.fn(),
}))
vi.mock("./store", () => ({ channelMessagesStore: {
    addOptimisticMessages: mocks.optimistic, failOptimisticSend: mocks.fail,
    resolveOptimisticSend: vi.fn(), getOptimisticMessages: () => [],
    getState: () => ({ byId: new Map() }),
} }))
vi.mock("@stores/unread/store", () => ({ channelUnreadStore: { markRead: vi.fn(), releaseRead: vi.fn() } }))
vi.mock("@lib/date", () => ({ SYSTEM_TIMEZONE: "UTC" }))
vi.mock("@lib/translate", () => ({ default: (text: string) => text }))
vi.mock("@components/ui/error-banner", () => ({ errorResponseToast: mocks.toast }))
vi.mock("@utils/attachmentPreview", () => ({ getAttachmentKind: () => "file" }))
vi.mock("@lib/voiceNote", () => ({ parseVoiceJson: (v: unknown) => v }))
vi.mock("@lib/location", () => ({ parseLocationJson: (v: unknown) => v, senderMapsProvider: () => "google" }))
vi.mock("@lib/contact", () => ({ parseContactJson: (v: unknown) => v }))

const params = { channelID: "TEST-channel", batchId: "TEST-batch", owner: "test@example.invalid", content: "TEST ONLY", files: [] }
beforeEach(() => {
    vi.clearAllMocks()
    mocks.put.mockResolvedValue("TEST-batch")
    mocks.post.mockResolvedValue({ message: [] })
})
describe("durable send acceptance", () => {
    it("waits for durable storage before sending to the server", async () => {
        let saved!: () => void
        mocks.put.mockReturnValue(new Promise<void>((resolve) => { saved = resolve }))
        const pending = enqueueSend({ post: mocks.post }, params)
        expect(mocks.optimistic).toHaveBeenCalledTimes(1)
        expect(mocks.post).not.toHaveBeenCalled()
        saved()
        await pending
        expect(mocks.post).toHaveBeenCalledTimes(1)
    })
    it("keeps a failed placeholder and a persistent warning when device storage fails", async () => {
        mocks.put.mockRejectedValue(new Error("TEST quota exceeded"))
        await enqueueSend({ post: mocks.post }, params)
        expect(mocks.post).not.toHaveBeenCalled()
        expect(mocks.fail).toHaveBeenCalledWith("TEST-channel", "TEST-batch")
        expect(mocks.toast).toHaveBeenCalledWith("Message was not saved on this device", undefined,
            expect.objectContaining({ duration: Infinity, id: "outbox-storage-failed" }))
    })
    it("does not let reconnect race a send whose durable write is still pending", async () => {
        let saved!: () => void
        mocks.put.mockReturnValue(new Promise<void>((resolve) => { saved = resolve }))
        const pending = enqueueSend({ post: mocks.post }, params)
        await retryOutboxRecord({ post: mocks.post }, {
            client_id: "TEST-batch", channel_id: "TEST-channel", owner: params.owner,
            content: params.content, files: [], creation: "2026-12-28 00:00:00", status: "sending", queued_at: 0,
        })
        expect(mocks.post).not.toHaveBeenCalled()
        saved()
        await pending
        expect(mocks.post).toHaveBeenCalledTimes(1)
    })
})
