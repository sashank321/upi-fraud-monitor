"""False alarms and detection delay of the missing-money warning, on invented shops. No network."""
import argparse
from bisect import bisect_left, bisect_right
from math import exp
from pathlib import Path
from random import Random
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quiet_shop import quiet_shop

DAY = 86400
START = 1_790_000_000 // DAY * DAY - 5.5 * 3600  # Midnight in India
SWAP_HOUR = 11


def draw(rng, mean):
    limit, product, number = exp(-mean), rng.random(), 0
    while product > limit:
        product *= rng.random()
        number += 1
    return number


def trade(rng, per_day, days, *, weekly_off, wobble):
    """Payments from 08:00 to 21:00 with two rushes, uneven days and an optional weekly holiday."""
    times = []
    for day in range(days):
        if weekly_off is not None and day % 7 == weekly_off:
            continue
        level = per_day * rng.gammavariate(1 / wobble**2, wobble**2)
        for hour in range(8, 21):
            share = (2 if hour in (9, 10, 18, 19) else 1) / 17
            times += [START + day * DAY + (hour + rng.random()) * 3600 for _ in range(draw(rng, level * share))]
    return sorted(times)


def first_alarm(times, first, days, step=1800):
    """Hours after the swap, checking every half hour from 09:00 to 21:00."""
    for day in range(first, first + days):
        for minute in range(9 * 3600, 21 * 3600 + 1, step):
            now = START + day * DAY + minute
            if quiet_shop(times[bisect_left(times, now - 29 * DAY):bisect_right(times, now)], now):
                return (now - (START + first * DAY + SWAP_HOUR * 3600)) / 3600
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=977)
    parser.add_argument("--shops", type=int, default=30)
    parser.add_argument("--sizes", type=int, nargs="+", default=[5, 10, 20, 40, 80, 150])
    args = parser.parse_args()
    for per_day in args.sizes:
        rng = Random(args.seed * 1000 + per_day)
        false = checked = 0
        full, half = [], []
        for _ in range(args.shops):
            holiday = rng.choice((None, None, rng.randrange(7)))
            times = trade(rng, per_day, 40, weekly_off=holiday, wobble=.3)
            for day in range(30, 37):
                checked += 1
                false += first_alarm(times, day, 1) is not None
            day = next(d for d in range(30, 37) if holiday is None or d % 7 != holiday)
            swap = START + day * DAY + SWAP_HOUR * 3600
            for keep, results in ((0, full), (.5, half)):
                hours = first_alarm([t for t in times if t < swap or rng.random() < keep], day, 3)
                if hours is not None and hours >= 0:
                    results.append(hours)
        print(f"{per_day:4} a day: false alarms on {false} of {checked} days. Full swap found in {len(full)} of {args.shops} shops within 3 days, "
              f"{sum(h <= 10 for h in full)} the same day, median {median(full) if full else '-'} h. Half the payments lost: found in {len(half)}.")


if __name__ == "__main__":
    main()
