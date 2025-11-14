def ensure_list(x):
    """Convert scalars to single-element lists."""
    if isinstance(x, list):
        return x
    return [x]
