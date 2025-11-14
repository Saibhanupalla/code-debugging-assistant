# buggy shopping cart code for testing

def compute_total(prices):
    """
    Returns the sum of prices.
    BUG: If prices is empty, crashes instead of returning 0.
    BUG: If prices contains non-numeric values, fails badly.
    """
    total = 0
    for p in prices:
        total += p  # no validation
    return total


def apply_discount(total, discount):
    """
    Apply percentage discount.
    discount is expected between 0 and 1.
    BUG: negative discount or >1 causes wrong results.
    """
    return total - (total * discount)
