# Native Raven project intake privacy — isolated candidate, NOT DEPLOYED

Baseline: `b92ffc9503c2221f0dfac47a21a2ad8c4bca8837`.

This adds a bounded server policy candidate to the current Raven source. It is deliberately impossible to activate through a settings toggle: `INTEGRATION_ACCEPTED = False` and the site flag must BOTH pass. No migration, live schema, ERP grants, channel creation, Telegram change or paid AI call was made. Do not flip the code gate before the open acceptance items below are resolved. Existing untagged Raven channels continue using native checks.

## Implemented policy

- New optional native channel fields: project-intake flag (default 0), exact Project and Delivery/Purchase/Expense category. Native message has a hidden original server timestamp.
- A current System Manager/TRISSHUL Company Admin must configure a new, empty, private non-DM channel. Existing protected history cannot be silently rebound, made public or deleted. Routine member last-visit writes are unaffected; assignment/policy changes require a current manager.
- Ordinary employees need explicit manager-maintained `Project.users` participation AND existing private Raven membership. They do **not** need an ERP Project/Accounts read role. Project.company must exist; conflicting explicit Company scopes deny access. Company-wide ERP access alone is not project involvement.
- Manager archive access still requires native Project read scope, company compatibility and private channel membership. The manager role alone is not an archive bypass.
- Staff visibility is `0 <= server_now - original_server_time < 24 hours`. Future/malformed timestamps fail closed. Editing, moving a message or resending a supplied timestamp cannot extend its original window. Evidence is retained; send a linked correction instead of altering it.
- Original native permission checks remain: additional predicates are ANDed into message access and list conditions. This module never grants File access or replaces base Raven membership with its own authorization.
- Private File guard denies protected message/thumbnail URLs for expired or foreign viewers, even when the File owner is the viewer or a URL is reused. File privacy/URL and evidence deletion are protected. Actual Frappe file-download hook ordering remains an acceptance requirement.
- Protected message controller skips native site/channel summary, AI, push-topic and other broad fanout; candidate messages fan out only to individually authorized users after commit. This intentionally leaves tagged intake functionality incomplete until reviewed.

## Route coverage and deliberate gaps

| Surface | Candidate handling | Acceptance still needed |
|---|---|---|
| Direct Message document read and standard list | Base permission AND fresh policy/window; original owner-list clause retained | Live installed Frappe controller/hook tests |
| Raw stream, older/newer, first-unread anchors, boundary batches, agent stream | Authoritative row filter; anchors must be readable and same channel; names-only rows supported | Live paging/performance and expiry refresh UX |
| Batch, pinned, saved, recent files, document timeline | Authoritative row filter; nested expired reply snapshots scrubbed | Full real query fixtures, pagination density |
| SQLite full-text and suggestions | Tagged channels excluded; index remains retained | Scoped expiry-aware index/projection design |
| Legacy global search | Conservatively unavailable while tagged channels exist | Per-type scoped filtering without blocking ordinary global search |
| Channel file/link search | Raw message result filter | File/thumbnail direct response tests |
| Unread counts | Tagged counts suppressed/unsupported | Correct expiry-aware counters and notifications |
| Threads, forwarding, file-gallery operation | Explicitly unavailable for tagged channels | Full nested history and copy/evidence policy |
| Realtime message payloads | Per-user authorization; no tagged room/topic payload | Tagged before-save mentions suppressed, reactions/reminder creation disabled and notification rows filtered; websocket subscriptions and all remaining indirect events still need installed integration tests |
| File owner, reused URL and public/URL mutation | Additional deny guard, private-only attachment validation and native response no-store/deny boundary | Live Frappe owner shortcut, every alternate API download route, later hook ordering, proxy/X-Accel and thumbnails |
| Mobile/web caches | **Source no-store candidate added; gate remains FALSE** | Private SW cache removed and derived cache purge tested locally; deployed SW migration, browser HTTP cache, user-scoped state/TTL and mobile/device acceptance still required |
| Other projections | **Unaccepted** | Link previews, export/download/archive/recap/polls/reactions/AI integrations and side channels; document every route before enablement |

Visibility expiry is not deletion or revocation of previously downloaded files, screenshots, forwarded external copies or browser backups. Server filtering cannot erase those copies. No such guarantee is made.

## Verification performed

`tests/privacy_candidate/test_intake_privacy.py`: 30 local fake-framework behavioral tests passed; 7 Node private-media and service-worker wiring/activation tests passed. Cases include Messenger-only staff access, denied company-wide inference, missing channel membership, company mismatch, exact 24h/future/malformed boundaries, scoped manager history, base-permission preservation, ID-only stream rows and nested replies, File-owner/reused-URL denial, file privacy/URL removal denial, per-user realtime recipients, manager-only assignment, immutable timestamps/channel, server timestamp sealing and evidence retention. Private-media tests verify no stale fallback, no-store credentials, returned server denials, derived-cache-only cleanup and activation ordering. Native response tests verify prepared-body/proxy-header removal and denial on authorization errors. Actual installed behavior remains a blocker.

Python AST parsing passed for the changed integration files. These tests are local policy/source tests, **not** live Frappe permission tests, a penetration test, build acceptance or device acceptance. No production channels were activated. The code gate makes unresolved routes a non-deployable feature rather than an unsafe promise.

## Future setup after acceptance

Use native ERP role rules for business documents separately from Messenger participation. A manager creates a new private channel per exact project/category and explicitly assigns `Project.users` plus Raven channel members, with independently verified identities. Keep administrative history retained. Test staff A/project A, staff B/project B, an uninvolved staff member, manager in scope and manager out of scope across every read/file/search/cache/fanout route, at 23:59:59, exactly 24h and after logout/offline reconnect. Do not grant broad ERP business permissions to solve chat access.

## Follow-up integration boundary

The follow-up changes affect **all received private media in Raven**, not only tagged channels: persistent service-worker private media caching is removed, legacy derived private media response caches are purged on worker activation, and native `/private/files/` responses get no-store. Public avatars keep their cache. ERP originals, indexedDB outbox/drafts and queued upload bytes are never touched. The trade-off is that previously received private images/files need a network connection to reopen. This is a candidate behavior change, not a deployed upgrade.

Upstream Frappe v16.25.0 source shows `find_file_by_url` calls `File.is_downloadable`, and core File permission has an owner shortcut; the candidate File permission hook alone is therefore not sufficient proof. A candidate `after_request` function now inspects prepared `/private/files/` responses, mutates denied responses to empty403 and removes X-Accel/X-Sendfile/range/cache-validation headers. It retains the existing native CORS hook. Unlike throwing from `after_request`, which upstream logs/suppresses, denial changes the actual response. This is an additional boundary, not a replacement for native authentication or permission. Exact installed framework/proxy order, HEAD/range/304 behavior, thumbnail routes, alternate API downloads and later hook effects must be tested before activation.

Upstream reference sources (exact v16.25.0 tag, matching parent installed-version evidence; proxy/other-app behavior still needs staging acceptance): [application lifecycle](https://raw.githubusercontent.com/frappe/frappe/v16.25.0/frappe/app.py), [private-file response](https://raw.githubusercontent.com/frappe/frappe/v16.25.0/frappe/utils/response.py), [File permission](https://raw.githubusercontent.com/frappe/frappe/v16.25.0/frappe/core/doctype/file/file.py), [URL lookup](https://raw.githubusercontent.com/frappe/frappe/v16.25.0/frappe/core/doctype/file/utils.py).

An attainable deployment route is an isolated staging site on the **same actual Frappe/app revisions**, installing this native Raven branch and migrating its optional fields while the gate remains false; assert ordinary behavior first. Then complete all alternate download/projection/realtime guards and user-scoped client expiry before proposing gate review. Review native File subclass integration (`override_doctype_class`, preserving `super()` and other installed apps) if core download paths bypass app-level permission hooks; do not monkeypatch framework functions. The actual active browser/native state can retain previously received text/reply snapshots, including SWR localStorage `app-cache` in `App.tsx` and per-channel in-memory stores; this source candidate does not claim a complete client TTL or revocation implementation. Outbox snapshots require separate treatment that retains unsent user work.

## Viewer-aware client follow-up

See `CLIENT-TTL-CANDIDATE.md` for the implemented server-envelope, warm message/notification store, reply/menu/dialog, common batch/result renderer and viewer-bound SWR cache candidate. This supersedes the earlier source-only observation that all client expiry was unimplemented. Protected records/previews are excluded from persistent SWR metadata; ordinary offline text/metadata and all unsent draft/outbox records are preserved. Actual installed browser/native/staging acceptance remains open; the code gate remains false.
