import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import market_context as app


NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def fixture(quote_style="list", age_minutes=5):
    updated = (NOW - timedelta(minutes=age_minutes)).isoformat()
    quote = {
        "symbol": "USD", "price": 100.0, "percent_change_24h": 2.0,
        "volume_24h": 500.0, "market_cap": 1000.0, "last_updated": updated,
    }
    return {
        "listings": {"status": {"error_code": 0}, "data": [
            {"name": "Alpha", "symbol": "AAA", "cmc_rank": 1,
             "quote": [quote] if quote_style == "list" else {"USD": quote}},
            {"name": "Beta", "symbol": "BBB", "cmc_rank": 2,
             "quote": [{**quote, "percent_change_24h": -1.0}]},
        ]},
        "global": {"status": {"error_code": 0}, "data": {
            "last_updated": updated, "btc_dominance": 55.0,
            "quote": {"USD": {"total_market_cap": 2000.0,
                              "total_market_cap_yesterday_percentage_change": 1.5}},
        }},
        "sentiment": {"status": {"error_code": 0}, "data": {
            "value": 42, "value_classification": "Neutral", "update_time": updated,
        }},
    }


class SnapshotTests(unittest.TestCase):
    def test_live_snapshot_counts_only_positive_changes(self):
        snapshot = app.build_snapshot(fixture(), NOW)
        self.assertEqual(snapshot["summary"]["top10_positive_24h"], 1)
        self.assertEqual(snapshot["summary"]["top10_count"], 2)
        self.assertFalse(snapshot["stale"])
        self.assertEqual(snapshot["assets"][0]["symbol"], "AAA")
        self.assertEqual(len(snapshot["sources"]), 3)

    def test_keyed_quote_shape_and_source_urls(self):
        snapshot = app.build_snapshot(fixture(quote_style="dict"), NOW, mode="keyed")
        self.assertEqual(snapshot["assets"][0]["price_usd"], 100.0)
        self.assertNotIn("/public-api/", snapshot["sources"][0]["url"])

    def test_stale_source_is_flagged(self):
        snapshot = app.build_snapshot(fixture(age_minutes=31), NOW)
        self.assertTrue(snapshot["stale"])
        self.assertEqual(snapshot["oldest_source_age_seconds"], 31 * 60)

    def test_missing_quote_is_rejected(self):
        data = fixture()
        data["listings"]["data"][0]["quote"] = []
        with self.assertRaisesRegex(app.UpstreamError, "USD quote"):
            app.build_snapshot(data, NOW)

    def test_api_accepts_string_zero_status(self):
        payload = {"status": {"error_code": "0"}, "data": {"value": 42}}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, *args): return __import__("json").dumps(payload).encode()
        with patch.object(app, "urlopen", return_value=Response()):
            self.assertEqual(app.fetch_json("/v3/fear-and-greed/latest", "dummy"), payload)

    def test_cache_avoids_extra_upstream_calls(self):
        cache = app.SnapshotCache(ttl=60)
        data = fixture()
        responses = iter(data.values())
        with patch.object(app, "fetch_json", side_effect=lambda *args: next(responses)) as fetch:
            first = cache.get()
            second = cache.get()
        self.assertIs(first, second)
        self.assertEqual(fetch.call_count, 3)

    def test_failed_request_cools_down_before_retry(self):
        cache = app.SnapshotCache()
        with patch.object(app, "fetch_json", side_effect=app.UpstreamError("rate limit")) as fetch:
            with self.assertRaisesRegex(app.UpstreamError, "rate limit"):
                cache.get()
            with self.assertRaisesRegex(app.UpstreamError, "rate limit"):
                cache.get()
        self.assertEqual(fetch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
