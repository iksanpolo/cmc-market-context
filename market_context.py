"""A small, source-first market snapshot using the CoinMarketCap API."""

from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "https://pro-api.coinmarketcap.com"
PATHS = {
    "listings": "/v3/cryptocurrency/listings/latest?start=1&limit=10&convert=USD",
    "global": "/v1/global-metrics/quotes/latest?convert=USD",
    "sentiment": "/v3/fear-and-greed/latest",
}
ROOT = Path(__file__).parent
MAX_AGE_SECONDS = 30 * 60


class UpstreamError(Exception):
    pass


def _parse_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise UpstreamError("API timestamp is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise UpstreamError("API timestamp is invalid") from exc
    # CMC documents UTC timestamps; never let a naive value pick up the host time zone.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise UpstreamError(f"API field {label} is missing or invalid")
    return float(value)


def _source_age(now: datetime, oldest: datetime) -> int:
    seconds = int((now - oldest).total_seconds())
    if seconds < -60:
        raise UpstreamError("CoinMarketCap source timestamp is in the future")
    return max(0, seconds)


def fetch_json(path: str, key: str | None = None) -> dict:
    root = BASE if key else BASE + "/public-api"
    headers = {"Accept": "application/json", "User-Agent": "CMC-Market-Context/1.0"}
    if key:
        headers["X-CMC_PRO_API_KEY"] = key
    request = Request(root + path, headers=headers)
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.load(response)
    except (OSError, ValueError) as exc:  # HTTPError/URLError/timeouts are OSError; bad JSON/headers are ValueError
        code = getattr(exc, "code", None)
        if code == 429:
            raise UpstreamError("CoinMarketCap rate limit reached; try again shortly") from exc
        raise UpstreamError(f"CoinMarketCap request failed (HTTP {code or 'network error'})") from exc
    if not isinstance(payload, dict):
        raise UpstreamError("CoinMarketCap response is not a JSON object")
    status = payload.get("status") or {}
    if not isinstance(status, dict):
        raise UpstreamError("CoinMarketCap response status is invalid")
    if str(status.get("error_code", 0)) != "0":
        raise UpstreamError(f"CoinMarketCap returned error code {status.get('error_code')}")
    if "data" not in payload:
        raise UpstreamError("CoinMarketCap response has no data")
    return payload


def _usd_quote(asset: dict) -> dict:
    quote = asset.get("quote")
    if isinstance(quote, list):
        match = [item for item in quote if item.get("symbol") == "USD"]
        if len(match) == 1:
            return match[0]
    elif isinstance(quote, dict) and isinstance(quote.get("USD"), dict):
        return quote["USD"]
    raise UpstreamError("USD quote is missing from listings")


def build_snapshot(responses: dict, now: datetime | None = None, mode: str = "keyless") -> dict:
    """Validate and reduce three CMC responses to claims the UI can substantiate."""
    now = now or datetime.now(timezone.utc)
    listings = responses["listings"]["data"]
    global_data = responses["global"]["data"]
    sentiment = responses["sentiment"]["data"]
    if not isinstance(listings, list) or not listings:
        raise UpstreamError("CoinMarketCap listings are empty")
    assets = []
    timestamps = []
    for item in listings:
        quote = _usd_quote(item)
        stamp = _parse_time(quote.get("last_updated") or item.get("last_updated"))
        timestamps.append(stamp)
        assets.append({
            "name": str(item["name"]),
            "symbol": str(item["symbol"]),
            "rank": int(item["cmc_rank"]),
            "price_usd": _number(quote.get("price"), "price"),
            "change_24h_pct": _number(quote.get("percent_change_24h"), "24h price change"),
            "volume_24h_usd": _number(quote.get("volume_24h"), "24h volume"),
            "market_cap_usd": _number(quote.get("market_cap"), "market cap"),
            "updated_at": stamp.isoformat(),
        })
    assets.sort(key=lambda a: a["rank"])
    global_quote = global_data.get("quote") if isinstance(global_data, dict) else None
    global_quote = global_quote.get("USD") if isinstance(global_quote, dict) else None
    if not isinstance(global_quote, dict):
        raise UpstreamError("USD quote is missing from global metrics")
    timestamps.extend([_parse_time(global_data.get("last_updated")), _parse_time(sentiment.get("update_time"))])
    oldest = min(timestamps)
    age = _source_age(now, oldest)
    winners = sum(a["change_24h_pct"] > 0 for a in assets)
    return {
        "generated_at": now.isoformat(),
        "oldest_source_at": oldest.isoformat(),
        "oldest_source_age_seconds": age,
        "stale": age > MAX_AGE_SECONDS,
        "mode": mode,
        "summary": {
            "top10_positive_24h": winners,
            "top10_count": len(assets),
            "total_market_cap_usd": _number(global_quote.get("total_market_cap"), "total market cap"),
            "total_market_cap_change_24h_pct": _number(global_quote.get("total_market_cap_yesterday_percentage_change"), "market cap change"),
            "btc_dominance_pct": _number(global_data.get("btc_dominance"), "BTC dominance"),
            "fear_greed": int(_number(sentiment.get("value"), "fear and greed")),
            "fear_greed_label": str(sentiment.get("value_classification", "")),
        },
        "assets": assets,
        "sources": [
            {"name": name, "path": path.split("?")[0], "url": BASE + ("" if mode == "keyed" else "/public-api") + path}
            for name, path in PATHS.items()
        ],
        "note": "Descriptive snapshot only. The app does not predict prices or recommend trades.",
    }


class SnapshotCache:
    def __init__(self, ttl: int = 300):
        self.ttl = ttl
        self.lock = threading.Lock()
        self.cached = None
        self.expires = 0.0
        self.last_error = None
        self.retry_after = 0.0

    def get(self, now: datetime | None = None) -> dict:
        with self.lock:
            now = now or datetime.now(timezone.utc)
            if self.cached is not None and time.monotonic() < self.expires:
                # Keep freshness truthful while the data itself remains cached.
                age = _source_age(now, _parse_time(self.cached["oldest_source_at"]))
                self.cached["oldest_source_age_seconds"] = age
                self.cached["stale"] = age > MAX_AGE_SECONDS
                return self.cached
            if self.last_error is not None and time.monotonic() < self.retry_after:
                raise UpstreamError(self.last_error)
            key = (os.getenv("CMC_API_KEY") or "").strip() or None
            try:
                responses = {name: fetch_json(path, key) for name, path in PATHS.items()}
                snapshot = build_snapshot(responses, now=now, mode="keyed" if key else "keyless")
            except Exception as exc:
                # Shape surprises (KeyError/TypeError/AttributeError...) get the same cooldown
                # as upstream errors, and their raw text never reaches the client.
                if not isinstance(exc, UpstreamError):
                    exc = UpstreamError("CoinMarketCap response had an unexpected shape")
                self.last_error = str(exc)
                self.retry_after = time.monotonic() + 30
                raise exc from None
            self.cached = snapshot
            self.expires = time.monotonic() + self.ttl
            self.last_error = None
            return snapshot


CACHE = SnapshotCache()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/snapshot":
            try:
                body = json.dumps(CACHE.get(), ensure_ascii=False).encode()
                status = 200
            except UpstreamError as exc:
                body = json.dumps({"error": str(exc)}).encode()
                status = 502
            except Exception:
                body = json.dumps({"error": "Internal error while building snapshot"}).encode()
                status = 502
            self._send(status, "application/json; charset=utf-8", body)
        elif path in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", (ROOT / "web" / "index.html").read_bytes())
        else:
            self._send(404, "text/plain; charset=utf-8", b"Not found")

    def _send(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main():
    port = int(os.getenv("PORT", "8787"))
    print(f"CMC Market Context on http://127.0.0.1:{port} ({'keyed' if os.getenv('CMC_API_KEY') else 'keyless'} mode)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
