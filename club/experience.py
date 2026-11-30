def month_index(value):
    return value.year * 12 + value.month


def total_months(periods):
    """Count inclusive calendar months once across overlapping jobs."""
    total = last = 0
    for start, end in sorted(periods):
        total += max(0, end - max(start, last + 1) + 1)
        last = max(last, end)
    return total
