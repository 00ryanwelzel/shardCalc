#!/usr/bin/env python3

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import argparse
import json
import sys
import time


DEFAULT_RECIPE_FILE = "fusion_recipes.json"
DEFAULT_OUTPUT_FILE = "shard_prices.json"
API_TEMPLATE = "https://api.skyblock.bz/api/product/baseline/{product_id}"
USER_AGENT = "Mozilla/5.0 (compatible; shard-price-updater/1.0)"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch shard Instabuy and Instasell prices from skyblock.bz."
    )
    parser.add_argument(
        "--recipes",
        default=DEFAULT_RECIPE_FILE,
        help=f"Grouped recipe JSON file to read product ids from (default: {DEFAULT_RECIPE_FILE})",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_FILE,
        help=f"Where to write the cached price JSON (default: {DEFAULT_OUTPUT_FILE})",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=12,
        help="Number of parallel fetch workers (default: 12)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Per-request timeout in seconds (default: 15)",
    )
    return parser.parse_args()


def load_product_ids(recipe_file: Path) -> list[str]:
    data = json.loads(recipe_file.read_text(encoding="utf-8-sig"))
    product_ids: set[str] = set()

    for recipe in data.get("recipes", []):
        for shard in recipe.get("inputs", []):
            product_id = shard.get("product_id")
            if product_id:
                product_ids.add(product_id)
        for shard in recipe.get("outputs", []):
            product_id = shard.get("product_id")
            if product_id:
                product_ids.add(product_id)

    return sorted(product_ids)


def fetch_json(url: str, timeout: float) -> Any:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def fetch_shard_price(product_id: str, timeout: float) -> dict[str, Any]:
    if product_id == "NONE":
        return {
            "product_id": product_id,
            "instasell": None,
            "instabuy": None,
            "_error": None,
        }

    api_url = API_TEMPLATE.format(product_id=product_id)

    try:
        payload = fetch_json(api_url, timeout=timeout)
        data = payload.get("data", [])
        instabuy = float(data[1]) if len(data) > 1 and data[1] is not None else None
        instasell = float(data[2]) if len(data) > 2 and data[2] is not None else None

        if instabuy is None or instasell is None:
            raise ValueError(f"Unexpected API payload for {product_id}: {payload}")

        return {
            "product_id": product_id,
            "instasell": instasell,
            "instabuy": instabuy,
            "_error": None,
        }
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        return {
            "product_id": product_id,
            "instasell": None,
            "instabuy": None,
            "_error": str(exc),
        }


def update_prices(recipe_file: Path, output_file: Path, workers: int, timeout: float) -> int:
    product_ids = load_product_ids(recipe_file)
    started = time.time()
    results: dict[str, dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {
            executor.submit(fetch_shard_price, product_id, timeout): product_id
            for product_id in product_ids
        }
        for future in as_completed(futures):
            result = future.result()
            results[result["product_id"]] = result
            status = "ok" if not result["_error"] else "error"
            print(f"[{status}] {result['product_id']}", file=sys.stderr)

    ordered_results = [results[product_id] for product_id in sorted(results)]
    success_count = sum(1 for item in ordered_results if not item["_error"])
    failed_count = len(ordered_results) - success_count
    output_shards = [
        {
            "product_id": item["product_id"],
            "instasell": item["instasell"],
            "instabuy": item["instabuy"],
        }
        for item in ordered_results
    ]

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_shards": len(output_shards),
        "shards": output_shards,
    }

    output_file.write_text(json.dumps(output, indent=2), encoding="utf-8")
    return failed_count


def main() -> int:
    args = parse_args()
    recipe_file = Path(args.recipes)
    output_file = Path(args.output)

    if not recipe_file.exists():
        print(f"Recipe file not found: {recipe_file}", file=sys.stderr)
        return 1

    failed_count = update_prices(
        recipe_file=recipe_file,
        output_file=output_file,
        workers=args.workers,
        timeout=args.timeout,
    )

    print(f"Wrote {output_file}")
    if failed_count:
        print(f"{failed_count} shard price fetches failed.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
