# Market Context

A compact, source-first dashboard for a crypto market snapshot. It uses live CoinMarketCap data to show top-ten breadth, total market cap change, BTC dominance, Fear & Greed, and the top ten ranked assets. It gives no price forecast or trade recommendation.

## Run

Python 3.10+; no third-party packages.

```bash
python market_context.py
# open http://127.0.0.1:8787
```

With a personal CoinMarketCap API key, set `CMC_API_KEY` in the process environment before starting. The key stays server-side and is never sent to the browser. The recorded demo and response sample used the participant's own keyed account. Without a key, the app uses CoinMarketCap's documented Keyless Public API for development and review, subject to its rate limits.

## API integration

Each refresh requests these CoinMarketCap endpoints and caches the combined snapshot for five minutes:

| Endpoint | Use |
| --- | --- |
| `/v3/cryptocurrency/listings/latest?start=1&limit=10&convert=USD` | Top ten assets, prices, 24h changes, volume, market cap |
| `/v1/global-metrics/quotes/latest?convert=USD` | Total market cap, its 24h change, BTC dominance |
| `/v3/fear-and-greed/latest` | CMC Fear & Greed index |

The server calls `https://pro-api.coinmarketcap.com` with `X-CMC_PRO_API_KEY` when the key is present; Keyless mode prefixes each path with `/public-api` and sends no key header. The interface labels the mode and links all three actual source URLs. It marks the snapshot stale if *any* source timestamp is over 30 minutes old. Failed upstream calls return a visible error rather than previously cached values pretending to be fresh.

The browser uses `/api/snapshot`, a small JSON object with only fields used on screen. It never receives the API key. The app binds to localhost by default; it is a local demo, not a hosted public service.

### Real API call and response

`fetch_json()` in [`market_context.py`](market_context.py) sends the actual requests. [`demo/response-sample.json`](demo/response-sample.json) contains selected response fields captured from all three keyed endpoints on **2026-12-01 08:14 UTC**. Each returned `error_code` zero; the sample is historical market data, not a live feed. The file contains no API key or request headers. To generate a fresh sample locally, set your own `CMC_API_KEY` and run `python demo/capture_evidence.py`.

## Why this is useful

A single headline can hide mixed market conditions: total market cap may rise even when few top-ten assets do. Market Context puts those measures together, alongside BTC dominance and sentiment. All calculations are simple and inspectable: breadth is the count of top-ten assets whose reported 24h price change is greater than zero. The cards are descriptive, not causal analysis.

## Checks and limitations

`python -m unittest discover -s tests -v` runs 15 tests covering quote JSON shapes, breadth calculation, stale and future timestamps, malformed data, keyed status parsing, key-safe errors, and cache behavior. The tests use fixtures; they do not prove the live service is always available. A separate keyed run produced the response sample above and the dashboard recording.

The three endpoints can update at different times. The displayed values are a combined snapshot, not an atomic market tick. CoinMarketCap API rate limits and plan access may change; the app shows an error when an upstream call fails and waits 30 seconds before retrying. No financial advice is provided.

## API feedback

The Keyless Public API made it possible to prototype with real market data without creating an account, but calls from a shared server IP quickly hit HTTP 429 during testing. The keyed path was more reliable for the demo. One integration detail that needed explicit handling: the v3 listings endpoint returned a `quote` array in both our keyed and keyless runs, while some examples use a currency-keyed object. The app accepts both and validates that a USD quote exists before displaying a number. The three endpoints update on different schedules, so the UI shows the oldest source time.

## Hackathon

Built for [Build with CMC: API Hackathon (Plushie)](https://dorahacks.io/hackathon/coinmarketcap-api-202611/detail), Data and Visualisation track. The keyed API response sample is linked above. The [59-second demo video](demo/market-context-demo.mp4) combines a real keyed dashboard recording with labeled explanatory graphics. It shows one snapshot, not a series of refreshes. The required X post will be linked after it exists.
