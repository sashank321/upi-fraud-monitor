"""Notice when a shop's payments go quiet, which happens when a scammer's code replaces its own.

This works whichever app customers use, because it looks only at money that arrived.
"""
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from math import exp

INDIA = timezone(timedelta(hours=5, minutes=30))
HISTORY_DAYS = 29
MIN_DAYS = 10          # Below this the shop is still being learned.
MIN_EXPECTED = 6       # Fewer usual payments than this cannot be told apart from an ordinary slow spell.
MAX_CHANCE = .002      # Chance of so few payments in ordinary trading.
MAX_SHARE = .15        # And at most this share of the usual number. Tuned on simulated shops to keep false alarms rare.
WINDOW_HOURS = (3, 6, 12, 24, 48)  # Short windows find a swap the same day. Long ones protect small shops.


def india_day(when):
    return datetime.fromtimestamp(when, INDIA).strftime("%Y-%m-%d")


def at_most(count, mean):
    """Poisson chance of this many payments or fewer."""
    term = total = exp(-mean)
    for number in range(1, count + 1):
        term *= mean / number
        total += term
    return min(1., total)


def quiet_shop(credits, now):
    """Compare recent hours with the same hours on earlier days. Returns None when nothing needs saying."""
    credits = sorted(credits)
    if not credits or now - credits[0] < MIN_DAYS * 86400:
        return None
    age = int((now - credits[0]) // 86400)
    days = range(1, min(age, HISTORY_DAYS - 1) + 1)
    for hours in WINDOW_HOURS:
        width = hours * 3600

        def received(end):
            return bisect_right(credits, end) - bisect_right(credits, end - width)

        counts = {day: received(now - day * 86400) for day in days}
        same_weekday = [counts[day] for day in days if day % 7 == 0]
        open_days = sorted(count for count in counts.values() if count)
        if len(open_days) < MIN_DAYS * .6:
            continue
        # A cautious estimate: the lower quarter of open days, not the average.
        expected = open_days[len(open_days) // 4]
        # A weekly closing day, and the morning after it, are quiet on the same weekday every week.
        if len(same_weekday) >= 2:
            expected = min(expected, sorted(same_weekday)[(len(same_weekday) - 1) // 2])
        actual = received(now)
        if expected >= MIN_EXPECTED and actual <= MAX_SHARE * expected and at_most(actual, expected) <= MAX_CHANCE:
            usual = open_days[len(open_days) // 2]
            return {"hours": hours, "received": actual, "usual": usual}
    return None
