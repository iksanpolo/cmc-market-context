# Market Context

A compact, source-first dashboard for a crypto market snapshot. It uses live CoinMarketCap data to show top-ten breadth, total market cap change, BTC dominance, Fear & Greed, and the top ten ranked assets. It gives no price forecast or trade recommendation.

## Run

Python 3.10+; no third-party packages.

```bash
python market_context.py
# open http://127.0.0.1:8787
```

With a personal CoinMarketCap API key, set `CMC_API_KEY` in the process environment before starting. The key stays server-side and is never sent to the browser. Without a key, the app uses CoinMarketCap's documented Keyless Public API so development and review still work.

## API integration

Each refresh requests these CoinMarketCap endpoints and caches the combined snapshot for five minutes:

| Endpoint | Use |
| --- | --- |
| `/v3/cryptocurrency/listings/latest?start=1&limit=10&convert=USD` | Top ten assets, prices, 24h changes, volume, market cap |
| `/v1/global-metrics/quotes/latest?convert=USD` | Total market cap, its 24h change, BTC dominance |
| `/v3/fear-and-greed/latest` | CMC Fear & Greed index |

The server calls `https://pro-api.coinmarketcap.com` with `X-CMC_PRO_API_KEY` when the key is present; Keyless mode prefixes each path with `/public-api` and sends no key header. The interface labels the mode and links all three actual source URLs. It marks the snapshot stale if *any* source timestamp is over 30 minutes old. Failed upstream calls return a visible error rather than previously cached values pretending to be fresh.

The browser uses `/api/snapshot`, a small JSON object with only fields used on screen. It never receives the API key. The app binds to localhost by default; it is a local demo, not a hosted public service.

## Why this is useful

A single headline can hide mixed market conditions. Market Context shows what happened across the top ten, alongside a broad market measure and a separate sentiment measure. All calculations are simple and inspectable: breadth is the count of top-ten assets whose reported 24h price change is greater than zero. The cards are descriptive, not causal analysis.

## Checks and limitations

`python -m unittest discover -s tests -v` covers the two quote JSON shapes, breadth calculation, stale data, malformed quotes, and cache behavior. The tests use fixtures; they do not prove the live service is always available. Live API calls should be checked separately when recording the demo.

The three endpoints can update at different times. The displayed values are a combined snapshot, not an atomic market tick. CoinMarketCap API rate limits and plan access may change; the app shows an error when an upstream call fails and waits 30 seconds before retrying. No financial advice is provided.

## API feedback

The Keyless Public API made it possible to prototype with real market data without creating an account. One integration detail that needed explicit handling: the listings endpoint has returned a `quote` array in Keyless mode, while keyed examples often show a currency-keyed object. The app accepts both and validates that a USD quote exists before displaying a number.

## Hackathon

Built for [Build with CMC: API Hackathon (Plushie)](https://dorahacks.io/hackathon/coinmarketcap-api-202611/detail), Data and Visualisation track. Final submission evidence (a real keyed call, demo video, and required X post) will be added only after they exist.
