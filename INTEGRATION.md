# Amazon.es read-only MCP V2 (experimental)
A Python Streamable HTTP integration alongside the original MIT-licensed TypeScript project. Preserves upstream history and attribution. Based on the user-authorized Cookie-Editor JSON approach of rigwild/justinritchie; structured variant dimensions and cart attributes inspired by [Frostn1/tote](https://github.com/Frostn1/tote), and TTL caching inspired by [JanNafta/amazon-mcp](https://github.com/JanNafta/amazon-mcp). New implementation uses HTTP and BeautifulSoup; optional sandboxed public-page rendering, never anti-bot circumvention.

## Features
Public search with page, Prime badge, minimum rating and price filters, explicit result limits; five-minute bounded in-memory cache for successful public lookups; serialized upstream requests with a two-second minimum gap; explicit cooldowns for HTTP 403/429/503 and interactive validation. Exact ASIN checking before attributing offers, embedded variant combination maps, separate subscription prices, explicit delivery evidence, seller and fulfillment fields, and uncertain fields represented as null. Authenticated cart and visible order cards are not cached or written to disk.

## Security
Only read tools are registered. User-exported cookies must be mounted read-only and kept outside Git. No credentials, account names, addresses or payment information in logs. The server requires a private token at least 32 characters long. Configure tunnel credentials only in Dokploy's Environment section. Do not copy upstream live-scraping export behavior.

## Validation
`docker build --target runtime -t amazon-mcp-test integration`
`docker run --rm --network none --entrypoint python amazon-mcp-test -m unittest -v test_v2`

43 offline tests pass, including safe browser dispatch, conditional delivery costs and private-session isolation. A live search returned 48 items; a subsequent request was blocked/unavailable. No claim is made that Amazon restrictions are resolved, that the full variation catalog is available, or that delivery prices/Prime benefits are personalized. Authenticated live tests remain pending until the user supplies a valid session in the external volume. Optional rendering is implemented only for a successful HTTP response explicitly requesting JavaScript when the expected layout is missing. It is not invoked after an access restriction. A sandboxed Chromium smoke test failed on the current Oracle Docker environment; the runtime target deliberately excludes Chromium and rendering remains disabled. No sandbox disabling or expanded container privileges are used.

## Dokploy
Use `compose.dokploy.yaml` and the existing external credentials volume. The compose requires a separately configured MCP token and tunnel ID/key. The default Compose uses the lightweight runtime target; existing credentials are mounted read-only and never recreated.

## Authenticated requests
Explicit `personalized=true` on details or shipping uses the authorized account session, without caching or automatic retry as a workaround for restrictions. Account pages require a recognized sign-in indicator; a guest cart is never reported as the user's cart. Delivery options retain conditions; Prime eligibility does not imply free shipping or membership.

## Optional renderer
Build `docker build --target browser -t amazon-mcp-browser integration` for environments where Chromium's sandbox is supported. Enable `AMAZON_BROWSER_RENDER=1` only after a sandbox smoke test succeeds. Browser rendering is public-only, GET-only, blocks service workers, downloads and non-allowlisted requests, and is never used for CAPTCHA or HTTP 403/429/503. The default Dokploy configuration does not enable it.

## V2.1: catalogue evidence and bounded pagination

Review counts are extracted only from explicit review labels or dedicated review elements. Currency strings, generic underline classes, abbreviated counts and conflicting values are rejected. Product review counts are scoped to the product review block. Search results distinguish card price from a verified exact-ASIN offer. Delivery, availability, merchant and import fields remain null without direct evidence. Import charges are not double-counted when already included; a displayed total is not a checkout quote. Search can traverse up to three pages, deduplicate ASINs, detect repeated pages and retain partial results on failure. `complete`, `reason`, `pages_fetched`, `next_page` and `upstream_error` expose coverage; `truncated` means the output limit hid additional items from the fetched pages. The upstream Retry-After header (seconds or HTTP date) is respected. Missing credentials produce a specific diagnostic without exposing session values. 43 offline regression tests pass. Live stage search returned 48 results with explicit review-count evidence; live personalized delivery/cart and reliable detail pages still require validation. Chromium remains disabled by default; no access restrictions are bypassed.

## Session diagnostics (HTTP 406)
The account export must include a nonempty, unexpired `at-*` cookie applicable to the exact HTTPS cart URL; a guest `session-token` alone is not evidence of login. HTTP 406 is reported as `upstream_not_acceptable` and pauses requests for 300 seconds by default (or the upstream Retry-After). Authentication remains unknown rather than being reported as failed. No alternative automated access is attempted after a rejection. The browser renderer remains disabled in the default deployment. A local file passing validation does not prove that the upstream recognizes the session.


## Manual browser cart snapshots
The default cart source is `browser_snapshot`; see [browser-bridge](browser-bridge/README.md). It reads a user-initiated, sanitized snapshot, never makes an Amazon request, and returns source, age, coverage, and staleness. `login_status` reports browser evidence, not HTTP authentication. Other account HTTP queries are disabled in this mode. `AMAZON_CART_SOURCE=http` explicitly enables the existing HTTP path where permitted. No automatic fallback after an access restriction.


## Live browser cart
Production target live-browser uses Playwright 1.52.0 Chromium and the upstream seccomp profile (Microsoft Playwright, Apache-2.0, v1.52.0). The default cart source is browser, not a manual snapshot. Cookie export is read-only and loaded into a temporary profile in tmpfs for each serialized query; it is not an authenticated profile persistent across calls. No account data is cached. Reader independently adapted from Mike Harty and Raghav Dua's MIT projects. Read-only navigation, static resource allowlist and explicit stopping on rejection/challenge; no alternate retry. Bounded automatic scroll; selected and unselected unit counts and selected subtotal are reported separately. An unselected item count cannot prove full-cart coverage; return partial. The production container requires SYS_CHROOT in addition to the upstream seccomp profile, not SYS_ADMIN, no privileged mode or disabled Chromium sandbox. Orders and personalized product queries remain disabled in browser mode until separately implemented and verified. Existing snapshot mode remains explicit opt-in only. Public catalogue remains HTTP.
