# buggy shopping cart code for testing


def compute_total(prices):
    """Return the sum of a sequence of prices."""
    if not prices:
        raise ValueError("prices must not be empty")

    total = 0
    for p in prices:
        total += p  # no validation
    return total


def apply_discount(total, discount):
    """Apply a percentage discount to a total."""
    return total - (total * discount)
