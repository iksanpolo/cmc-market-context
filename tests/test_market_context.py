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

    def test_cache_recomputes_staleness_without_new_api_calls(self):
        cache = app.SnapshotCache(ttl=3600)
        data = fixture(age_minutes=5)
        lookup = {path: data[name] for name, path in app.PATHS.items()}
        with patch.object(app, "fetch_json", side_effect=lambda path, key=None: lookup[path]) as fetch:
            first = cache.get(now=NOW)
            later = cache.get(now=NOW + timedelta(minutes=26))
        self.assertIs(first, later)
        self.assertTrue(later["stale"])
        self.assertEqual(later["oldest_source_age_seconds"], 31 * 60)
        self.assertEqual(fetch.call_count, 3)

    def test_future_source_time_is_rejected(self):
        data = fixture(age_minutes=-120)
        with self.assertRaisesRegex(app.UpstreamError, "future"):
            app.build_snapshot(data, NOW)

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

    def test_parse_errors_also_cool_down_and_hide_raw_text(self):
        cache = app.SnapshotCache()
        data = fixture()
        data["listings"]["data"][0]["cmc_rank"] = None
        lookup = {path: data[name] for name, path in app.PATHS.items()}
        with patch.object(app, "fetch_json", side_effect=lambda path, key=None: lookup[path]) as fetch:
            for _ in range(3):
                with self.assertRaisesRegex(app.UpstreamError, "unexpected shape"):
                    cache.get()
        self.assertEqual(fetch.call_count, 3)  # one attempt, then cooldown

    def test_global_quote_wrong_shape_is_upstream_error(self):
        data = fixture()
        data["global"]["data"]["quote"] = []
        with self.assertRaisesRegex(app.UpstreamError, "global metrics"):
            app.build_snapshot(data, NOW)

    def test_non_finite_number_is_rejected(self):
        data = fixture()
        data["global"]["data"]["btc_dominance"] = float("nan")
        with self.assertRaisesRegex(app.UpstreamError, "BTC dominance"):
            app.build_snapshot(data, NOW)

    def test_naive_timestamp_is_treated_as_utc(self):
        self.assertEqual(app._parse_time("2026-12-01T08:00:00"), NOW)

    def test_key_is_stripped_and_never_echoed(self):
        seen = {}
        def fake(path, key=None):
            seen["key"] = key
            raise ValueError(f"Invalid header value {key!r}")
        with patch.dict(app.os.environ, {"CMC_API_KEY": "SECRET123\r\n"}), \
             patch.object(app, "fetch_json", side_effect=fake):
            with self.assertRaises(app.UpstreamError) as ctx:
                app.SnapshotCache().get()
        self.assertEqual(seen["key"], "SECRET123")
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_socket_errors_are_wrapped(self):
        with patch.object(app, "urlopen", side_effect=ConnectionResetError("reset")):
            with self.assertRaisesRegex(app.UpstreamError, "network error"):
                app.fetch_json("/v3/fear-and-greed/latest")


if __name__ == "__main__":
    unittest.main()
