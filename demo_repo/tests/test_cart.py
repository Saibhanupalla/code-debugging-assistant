import pytest
from cart import apply_discount, compute_total


def test_compute_total_basic():
    assert compute_total([10, 20, 30]) == 60


def test_compute_total_empty():
    assert compute_total([]) == 0  # should not crash


def test_compute_total_invalid():
    with pytest.raises(TypeError, match="all prices must be numeric"):
        compute_total([10, "x", 20])  # should raise clean error


def test_apply_discount_valid():
    assert apply_discount(100, 0.1) == 90


def test_apply_discount_invalid_negative():
    with pytest.raises(ValueError):
        apply_discount(100, -0.2)


def test_apply_discount_invalid_large():
    with pytest.raises(ValueError):
        apply_discount(100, 1.5)
