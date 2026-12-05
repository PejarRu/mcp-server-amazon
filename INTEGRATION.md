# Amazon.es read-only MCP V2 (experimental)
A Python Streamable HTTP integration alongside the original MIT-licensed TypeScript project. Preserves upstream history and attribution. Based on the user-authorized Cookie-Editor JSON approach of rigwild/justinritchie; structured variant dimensions and cart attributes inspired by [Frostn1/tote](https://github.com/Frostn1/tote), and TTL caching inspired by [JanNafta/amazon-mcp](https://github.com/JanNafta/amazon-mcp). New implementation uses HTTP and BeautifulSoup; no browser automation or anti-bot circumvention.

## Features
Public search with page, Prime badge, minimum rating and price filters, explicit result limits; five-minute bounded in-memory cache for successful public lookups; serialized upstream requests with a two-second minimum gap; explicit cooldowns for HTTP 403/429/503 and interactive validation. Exact ASIN checking before attributing offers, embedded variant combination maps, separate subscription prices, explicit delivery evidence, seller and fulfillment fields, and uncertain fields represented as null. Authenticated cart and visible order cards are not cached or written to disk.

## Security
Only read tools are registered. User-exported cookies must be mounted read-only and kept outside Git. No credentials, account names, addresses or payment information in logs. The server requires a private token at least 32 characters long. Configure tunnel credentials only in Dokploy's Environment section. Do not copy upstream live-scraping export behavior.

## Validation
`docker build -t amazon-mcp-test integration`
`docker run --rm --network none --entrypoint python amazon-mcp-test -m unittest -v test_v2`

18 offline tests pass. A live search returned 48 items; a subsequent request was blocked/unavailable. No claim is made that Amazon restrictions are resolved, that the full variation catalog is available, or that delivery prices/Prime benefits are personalized. Authenticated live tests and browser fallback remain pending. If a challenge or restriction occurs, stop and surface it; no fallback to bypass restrictions.

## Dokploy
Use `compose.dokploy.yaml` and the existing external credentials volume. The compose requires a separately configured MCP token and tunnel ID/key. This branch is a review candidate, not an automatically deployed release.
