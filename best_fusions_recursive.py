#!/usr/bin/env python3

from __future__ import annotations
from pathlib import Path

import json
import math


RECIPES_FILE = Path("fusion_recipes.json")
PRICES_FILE = Path("shard_prices.json")
TOP_N = 5
EPSILON = 1e-9


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def build_price_map(price_data: dict) -> dict[str, dict]:
    return {
        shard["product_id"]: shard
        for shard in price_data.get("shards", [])
        if shard.get("product_id")
    }


def flatten_recipes(recipe_data: dict) -> list[dict]:
    flat: list[dict] = []
    for fusion in recipe_data.get("recipes", []):
        inputs = fusion.get("inputs", [])
        if len(inputs) != 2:
            continue

        input_a, input_b = inputs
        input_a_id = input_a.get("product_id")
        input_b_id = input_b.get("product_id")

        if input_a_id in (None, "NONE") or input_b_id in (None, "NONE"):
            continue

        for output in fusion.get("outputs", []):
            output_id = output.get("product_id")
            if output_id in (None, "NONE"):
                continue

            flat.append(
                {
                    "inputs": [
                        {
                            "product_id": input_a_id,
                            "quantity": input_a["quantity"],
                        },
                        {
                            "product_id": input_b_id,
                            "quantity": input_b["quantity"],
                        },
                    ],
                    "output": {
                        "product_id": output_id,
                        "quantity": output["quantity"],
                    },
                }
            )
    return flat


def build_direct_costs(price_map: dict[str, dict], mode: str) -> dict[str, float]:
    price_field = "instasell" if mode == "order" else "instabuy"
    direct_costs: dict[str, float] = {}
    for product_id, price_info in price_map.items():
        price = price_info.get(price_field)
        direct_costs[product_id] = float(price) if price is not None else math.inf
    return direct_costs


def build_sell_values(price_map: dict[str, dict], mode: str) -> dict[str, float]:
    price_field = "instabuy" if mode == "order" else "instasell"
    sell_values: dict[str, float] = {}
    for product_id, price_info in price_map.items():
        price = price_info.get(price_field)
        sell_values[product_id] = float(price) if price is not None else math.inf
    return sell_values


def compute_best_input_costs(
    product_ids: set[str],
    recipes: list[dict],
    direct_costs: dict[str, float],
) -> tuple[dict[str, float], dict[str, dict | None]]:
    best_cost = {product_id: direct_costs.get(product_id, math.inf) for product_id in product_ids}
    choice: dict[str, dict | None] = {}

    for product_id in product_ids:
        direct_cost = best_cost[product_id]
        choice[product_id] = (
            {"type": "buy", "unit_cost": direct_cost} if math.isfinite(direct_cost) else None
        )

    max_iterations = max(1, len(product_ids) * 3)
    for _ in range(max_iterations):
        updated = False
        for recipe in recipes:
            output_id = recipe["output"]["product_id"]
            output_quantity = recipe["output"]["quantity"]
            total_input_cost = 0.0

            for input_shard in recipe["inputs"]:
                input_id = input_shard["product_id"]
                unit_cost = best_cost.get(input_id, math.inf)
                if not math.isfinite(unit_cost):
                    total_input_cost = math.inf
                    break
                total_input_cost += unit_cost * input_shard["quantity"]

            if not math.isfinite(total_input_cost) or output_quantity <= 0:
                continue

            fused_unit_cost = total_input_cost / output_quantity
            if fused_unit_cost + EPSILON < best_cost.get(output_id, math.inf):
                best_cost[output_id] = fused_unit_cost
                choice[output_id] = {
                    "type": "fuse",
                    "unit_cost": fused_unit_cost,
                    "recipe": recipe,
                }
                updated = True

        if not updated:
            break

    return best_cost, choice


def add_top_result(results: list[dict], candidate: dict, limit: int = TOP_N) -> None:
    results.append(candidate)
    results.sort(key=lambda item: item["profit"], reverse=True)
    del results[limit:]


def format_shards(shards: list[dict]) -> str:
    return ", ".join(f"{shard['product_id']} x{shard['quantity']}" for shard in shards)


def format_choice(
    product_id: str,
    choices: dict[str, dict | None],
    depth: int = 0,
    seen: set[str] | None = None,
) -> str:
    indent = "  " * depth
    if seen is None:
        seen = set()
    if product_id in seen:
        return f"{indent}- {product_id}: cycle"

    choice = choices.get(product_id)
    if not choice:
        return f"{indent}- {product_id}: unavailable"

    if choice["type"] == "buy":
        return f"{indent}- {product_id}: buy @ {choice['unit_cost']:.1f}"

    recipe = choice["recipe"]
    next_seen = set(seen)
    next_seen.add(product_id)
    lines = [f"{indent}- {product_id}: fuse @ {choice['unit_cost']:.1f}"]
    for input_shard in recipe["inputs"]:
        lines.append(format_choice(input_shard["product_id"], choices, depth + 1, next_seen))
    return "\n".join(lines)


def evaluate_mode(
    mode: str,
    recipes: list[dict],
    price_map: dict[str, dict],
    product_ids: set[str],
) -> tuple[list[dict], dict[str, float], dict[str, dict | None]]:
    direct_costs = build_direct_costs(price_map, mode)
    sell_values = build_sell_values(price_map, mode)
    best_input_costs, choices = compute_best_input_costs(product_ids, recipes, direct_costs)
    top_results: list[dict] = []

    for recipe in recipes:
        output_id = recipe["output"]["product_id"]
        output_quantity = recipe["output"]["quantity"]
        sell_price = sell_values.get(output_id, math.inf)
        if not math.isfinite(sell_price):
            continue

        total_input_cost = 0.0
        effective_inputs: list[dict] = []
        valid = True

        for input_shard in recipe["inputs"]:
            input_id = input_shard["product_id"]
            quantity = input_shard["quantity"]
            unit_cost = best_input_costs.get(input_id, math.inf)
            if not math.isfinite(unit_cost):
                valid = False
                break

            effective_inputs.append(
                {
                    "product_id": input_id,
                    "quantity": quantity,
                    "unit_cost": unit_cost,
                    "total_cost": unit_cost * quantity,
                }
            )
            total_input_cost += unit_cost * quantity

        if not valid:
            continue

        total_output_value = sell_price * output_quantity
        profit = total_output_value - total_input_cost

        add_top_result(
            top_results,
            {
                "mode": mode,
                "inputs": recipe["inputs"],
                "effective_inputs": effective_inputs,
                "output": recipe["output"],
                "output_unit_value": sell_price,
                "total_output_value": total_output_value,
                "total_input_cost": total_input_cost,
                "profit": profit,
            },
        )

    return top_results, best_input_costs, choices


def print_results(
    label: str,
    results: list[dict],
    choices: dict[str, dict | None],
) -> None:
    print(label)
    for index, result in enumerate(results, start=1):
        print(
            f"{index}. profit={result['profit']:.1f} | "
            f"input_cost={result['total_input_cost']:.1f} | "
            f"output_value={result['total_output_value']:.1f}"
        )
        print(f"   inputs: {format_shards(result['inputs'])}")
        print(
            f"   output: {result['output']['product_id']} "
            f"x{result['output']['quantity']}"
        )
        for effective_input in result["effective_inputs"]:
            print(
                f"   effective input: {effective_input['product_id']} "
                f"x{effective_input['quantity']} @ {effective_input['unit_cost']:.1f} "
                f"(total {effective_input['total_cost']:.1f})"
            )
            print(format_choice(effective_input["product_id"], choices, depth=2))
    print()


def main() -> None:
    recipes_data = load_json(RECIPES_FILE)
    prices_data = load_json(PRICES_FILE)
    price_map = build_price_map(prices_data)
    recipes = flatten_recipes(recipes_data)

    product_ids = set(price_map)
    for recipe in recipes:
        product_ids.add(recipe["output"]["product_id"])
        for input_shard in recipe["inputs"]:
            product_ids.add(input_shard["product_id"])

    orders, _, order_choices = evaluate_mode("order", recipes, price_map, product_ids)
    instant, _, instant_choices = evaluate_mode("instant", recipes, price_map, product_ids)

    print_results("orders", orders, order_choices)
    print_results("instant", instant, instant_choices)


if __name__ == "__main__":
    main()
