"""Cost tracking: per-1M-token price table and summary math.

Prices are a snapshot of public list prices (USD per 1M tokens) and are
approximate; pass --price-in / --price-out to override them for one call.
An unknown model costs 0.00 and is flagged ``price_unknown``.
"""

# USD per 1M tokens: (input price, output price).
PRICES = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-haiku": (0.80, 4.00),
    "gemini-2.5-flash": (0.30, 2.50),
}


def price_for(model: str):
    """Return (price_in, price_out) for a model, or None if unknown."""
    return PRICES.get((model or "").strip())


def compute_cost(model, input_tokens, output_tokens, price_in=None, price_out=None):
    """Return (cost, price_in, price_out, known).

    ``known`` is False when the model is not in the price table and no
    override prices were given; the cost is then 0.00.
    """
    table = price_for(model)
    if price_in is None and table is not None:
        price_in = table[0]
    if price_out is None and table is not None:
        price_out = table[1]
    known = price_in is not None and price_out is not None
    if not known:
        return 0.0, None, None, False
    cost = (input_tokens * price_in + output_tokens * price_out) / 1_000_000
    return round(cost, 6), price_in, price_out, True


def filter_costs(records, days=None, model=None, session=None) -> list:
    """Select cost records using the same filters for list and summary."""
    from . import store as store_mod

    costs = [r for r in records if r.get("kind") == "cost"]
    costs = store_mod.recent(costs, days)
    if model:
        costs = [r for r in costs if r.get("model") == model]
    if session:
        costs = [r for r in costs if r.get("session") == session]
    return costs


def summarise(records, days=None, model=None, session=None, top=None) -> dict:
    """Totals over cost records, with a per-model breakdown."""
    costs = filter_costs(records, days=days, model=model, session=session)
    by_model = {}
    for r in costs:
        entry = by_model.setdefault(r.get("model", ""), {
            "calls": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0,
        })
        entry["calls"] += 1
        entry["input_tokens"] += int(r.get("input_tokens", 0))
        entry["output_tokens"] += int(r.get("output_tokens", 0))
        entry["cost"] = round(entry["cost"] + float(r.get("cost", 0.0)), 6)
    if top is not None:
        ranked = sorted(by_model.items(), key=lambda item: item[1]["cost"], reverse=True)
        by_model = dict(ranked[:top])
    return {
        "calls": len(costs),
        "input_tokens": sum(int(r.get("input_tokens", 0)) for r in costs),
        "output_tokens": sum(int(r.get("output_tokens", 0)) for r in costs),
        "total_cost": round(sum(float(r.get("cost", 0.0)) for r in costs), 6),
        "by_model": by_model,
    }
