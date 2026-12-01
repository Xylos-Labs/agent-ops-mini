"""Cost tests: price table math and summary totals."""

from agent_ops import cost as cost_mod


def _record(model, in_tok, out_tok, cost, session="default"):
    return {"kind": "cost", "model": model, "session": session,
            "input_tokens": in_tok, "output_tokens": out_tok, "cost": cost}


def test_compute_cost_known_model():
    cost, price_in, price_out, known = cost_mod.compute_cost(
        "gpt-4o-mini", 1_000_000, 1_000_000)
    assert known is True
    assert (price_in, price_out) == (0.15, 0.60)
    assert cost == 0.75


def test_compute_cost_partial_millions():
    cost, _, _, known = cost_mod.compute_cost("gpt-4o", 1200, 300)
    assert known is True
    assert cost == round((1200 * 2.50 + 300 * 10.00) / 1_000_000, 6)


def test_compute_cost_unknown_model_is_zero_and_flagged():
    cost, price_in, price_out, known = cost_mod.compute_cost(
        "mystery-model-9", 5000, 5000)
    assert known is False
    assert cost == 0.0
    assert price_in is None and price_out is None


def test_compute_cost_unknown_model_with_overrides():
    cost, _price_in, _price_out, known = cost_mod.compute_cost(
        "mystery-model-9", 1_000_000, 1_000_000,
        price_in=1.0, price_out=2.0)
    assert known is True
    assert cost == 3.0


def test_summarise_totals_and_by_model():
    records = [
        _record("gpt-4o-mini", 1000, 200, 0.00027),
        _record("gpt-4o-mini", 2000, 100, 0.0013),
        _record("gpt-4o", 500, 500, 0.00625, session="work"),
    ]
    out = cost_mod.summarise(records)
    assert out["calls"] == 3
    assert out["input_tokens"] == 3500
    assert out["output_tokens"] == 800
    assert out["total_cost"] == round(0.00027 + 0.0013 + 0.00625, 6)
    assert out["by_model"]["gpt-4o-mini"]["calls"] == 2
    assert out["by_model"]["gpt-4o"]["calls"] == 1


def test_summarise_filters_by_model_and_session():
    records = [
        _record("gpt-4o-mini", 1000, 200, 0.00027),
        _record("gpt-4o", 500, 500, 0.00625, session="work"),
    ]
    assert cost_mod.summarise(records, model="gpt-4o")["calls"] == 1
    assert cost_mod.summarise(records, session="work")["calls"] == 1
    assert cost_mod.summarise(records, session="nope")["calls"] == 0


def test_summarise_empty_store():
    out = cost_mod.summarise([])
    assert out == {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                   "total_cost": 0.0, "by_model": {}}


def test_summarise_top_ranks_models_by_cost_and_preserves_totals():
    records = [
        _record("cheap", 100, 100, 0.01),
        _record("expensive", 100, 100, 5.0),
        _record("middle", 100, 100, 1.0),
        _record("expensive", 100, 100, 1.5),
    ]
    out = cost_mod.summarise(records, top=2)
    assert list(out["by_model"]) == ["expensive", "middle"]
    assert out["by_model"]["expensive"]["cost"] == 6.5
    assert out["calls"] == 4
    assert out["input_tokens"] == 400
    assert out["output_tokens"] == 400
    assert out["total_cost"] == 7.51
