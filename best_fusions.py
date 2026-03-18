#!/usr/bin/env python3

from __future__ import annotations
from pathlib import Path

import json

RECIPES_FILE = Path("fusion_recipes.json")
PRICES_FILE = Path("shard_prices.json")
TOP_N = 5


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)

def build_price_map(price_data: dict) -> dict[str, dict]:
    return {
        shard["product_id"]: shard
        for shard in price_data.get("shards", [])
        if shard.get("product_id")
    }


def add_top_result(results: list[dict], candidate: dict, key: str, limit: int = TOP_N) -> None:
    results.append(candidate)
    results.sort(key=lambda item: item[key], reverse=True)
    del results[limit:]


def format_shards(shards: list[dict]) -> str:
    return ", ".join(f"{shard['product_id']} x{shard['quantity']}" for shard in shards)


def main() -> None:
    recipes_data = load_json(RECIPES_FILE)
    prices_data = load_json(PRICES_FILE)
    price_map = build_price_map(prices_data)

    orders: list[dict] = []
    instant: list[dict] = []

    for fusion in recipes_data.get("recipes", []):
        inputs = fusion.get("inputs", [])
        outputs = fusion.get("outputs", [])

        if len(inputs) != 2:
            continue

        input_a = inputs[0]
        input_b = inputs[1]
        input_ids = [input_a.get("product_id"), input_b.get("product_id")]

        if any(product_id in (None, "NONE") for product_id in input_ids):
            continue

        price_a = price_map.get(input_a["product_id"])
        price_b = price_map.get(input_b["product_id"])
        if not price_a or not price_b:
            continue

        if price_a.get("instabuy") is None or price_a.get("instasell") is None:
            continue
        if price_b.get("instabuy") is None or price_b.get("instasell") is None:
            continue

        if price_a["instabuy"] == 0 or price_a["instasell"] == 0:
            continue
        if price_b["instabuy"] == 0 or price_b["instasell"] == 0:
            continue

        input_instant_cost = (
            price_a["instabuy"] * input_a["quantity"] +
            price_b["instabuy"] * input_b["quantity"]
        )
        input_order_cost = (
            price_a["instasell"] * input_a["quantity"] +
            price_b["instasell"] * input_b["quantity"]
        )

        for output in outputs:
            output_id = output.get("product_id")
            if output_id in (None, "NONE"):
                continue

            output_price = price_map.get(output_id)
            if not output_price:
                continue
            if output_price.get("instabuy") is None or output_price.get("instasell") is None:
                continue

            output_quantity = output["quantity"]
            output_instant_value = output_price["instasell"] * output_quantity
            output_order_value = output_price["instabuy"] * output_quantity

            instant_profit = output_instant_value - input_instant_cost
            order_profit = output_order_value - input_order_cost

            common_payload = {
                "inputs": inputs,
                "output": output,
                "input_instant_cost": input_instant_cost,
                "input_order_cost": input_order_cost,
                "output_instant_value": output_instant_value,
                "output_order_value": output_order_value,
            }

            add_top_result(
                orders,
                {
                    **common_payload,
                    "profit": order_profit,
                    "mode": "order",
                },
                key="profit",
            )
            add_top_result(
                instant,
                {
                    **common_payload,
                    "profit": instant_profit,
                    "mode": "instant",
                },
                key="profit",
            )

    print("orders")
    for index, result in enumerate(orders, start=1):
        print(
            f"{index}. profit={result['profit']:.1f} | "
            f"inputs: {format_shards(result['inputs'])} | "
            f"output: {result['output']['product_id']} x{result['output']['quantity']}"
        )

    print()
    print("instant")
    for index, result in enumerate(instant, start=1):
        print(
            f"{index}. profit={result['profit']:.1f} | "
            f"inputs: {format_shards(result['inputs'])} | "
            f"output: {result['output']['product_id']} x{result['output']['quantity']}"
        )


if __name__ == "__main__":
    main()
