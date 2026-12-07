import pytest
from estimator import estimate, load_pricing, tiered_cost

P = load_pricing()


def test_free_tier_deducted_before_billing():
    r = estimate({"servers": [{"instance_type": "B1s", "count": 1, "hours_per_instance": 730}]}, P)
    assert r["total"] == 0  # 730h < 750 free hours


def test_free_tier_partial():
    r = estimate({"servers": [{"instance_type": "B1s", "count": 2, "hours_per_instance": 730}]}, P)
    assert r["lines"][0]["billed"] == pytest.approx(1460 - 750)
    assert r["total"] == pytest.approx(710 * 0.0104)


def test_egress_free_then_tiered():
    r = estimate({"egress_gb": 100}, P)
    assert r["total"] == 0
    r = estimate({"egress_gb": 100 + 10000 + 1000}, P)
    assert r["total"] == pytest.approx(10000 * 0.087 + 1000 * 0.083)


def test_tiered_cost_open_ended_tier():
    assert tiered_cost(200000, P["egress"]["tiers"]) > 0


def test_reserved_cheaper_when_always_on():
    r = estimate({"servers": [{"instance_type": "D2s_v5", "count": 1, "hours_per_instance": 730}]}, P)
    s = r["scenarios"]
    assert s["Reserved 3-year"] < s["Reserved 1-year"] < s["On-demand (free tier applied)"]


def test_reserved_worse_for_part_time():
    r = estimate({"servers": [{"instance_type": "D2s_v5", "count": 1, "hours_per_instance": 100}]}, P)
    assert r["scenarios"]["Reserved 1-year"] > r["total"]


def test_unknown_instance():
    with pytest.raises(ValueError):
        estimate({"servers": [{"instance_type": "nope"}]}, P)
