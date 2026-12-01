"""Print a small, key-free sample from three real CMC API responses.

Run with CMC_API_KEY in the environment. Never put the key in command output.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market_context import PATHS, fetch_json


def main():
    key = os.environ.get("CMC_API_KEY")
    if not key:
        raise SystemExit("Set CMC_API_KEY before capturing evidence")

    responses = {name: fetch_json(path, key) for name, path in PATHS.items()}
    asset = responses["listings"]["data"][0]
    quote = asset["quote"]
    if isinstance(quote, list):
        quote = next(item for item in quote if item["symbol"] == "USD")
    else:
        quote = quote["USD"]
    global_data = responses["global"]["data"]
    sentiment = responses["sentiment"]["data"]
    sample = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": "Selected fields from three real keyed CMC API responses; values are a historical snapshot.",
        "responses": {
            "listings": {
                "endpoint": PATHS["listings"],
                "status": {"error_code": responses["listings"]["status"].get("error_code"), "timestamp": responses["listings"]["status"].get("timestamp")},
                "first_asset": {"name": asset["name"], "symbol": asset["symbol"], "cmc_rank": asset["cmc_rank"], "price_usd": quote["price"], "last_updated": quote["last_updated"]},
            },
            "global": {
                "endpoint": PATHS["global"],
                "status": {"error_code": responses["global"]["status"].get("error_code"), "timestamp": responses["global"]["status"].get("timestamp")},
                "btc_dominance": global_data["btc_dominance"],
                "total_market_cap_usd": global_data["quote"]["USD"]["total_market_cap"],
                "last_updated": global_data["last_updated"],
            },
            "sentiment": {
                "endpoint": PATHS["sentiment"],
                "status": {"error_code": responses["sentiment"]["status"].get("error_code"), "timestamp": responses["sentiment"]["status"].get("timestamp")},
                "value": sentiment["value"],
                "value_classification": sentiment["value_classification"],
                "update_time": sentiment["update_time"],
            },
        },
    }
    print(json.dumps(sample, indent=2))


if __name__ == "__main__":
    main()
