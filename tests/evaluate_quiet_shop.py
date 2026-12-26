"""False alarms and detection delay of the missing-money warning, on invented shops. No network."""
import argparse
from bisect import bisect_left, bisect_right
from math import exp
from random import Random
from statistics import median

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quiet_shop import quiet_shop

DAY = 86400
START = 1_790_000_000 // DAY * DAY - 5.5 * 3600  # Midnight in India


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


def alarms(times, day, step=1800):
    for minute in range(9 * 3600, 21 * 3600, step):
        now = START + day * DAY + minute
        found = quiet_shop(times[bisect_left(times, now - 29 * DAY):bisect_right(times, now)], now)
        if found:
            return minute / 3600
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=41)
    parser.add_argument("--shops", type=int, default=25)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10, 20, 40, 80, 150])
    args = parser.parse_args()
    print("payments/day  false-alarm days  wrongly alarmed on weekly holiday  full swap found same day (median hours)  one of two codes swapped")
    for per_day in args.sizes:
        rng = Random(args.seed * 1000 + per_day)
        false = checked = off = holidays = 0
        delays, partial = [], []
        for number in range(args.shops):
            holiday = rng.choice((None, None, rng.randrange(7)))
            base = trade(rng, per_day, 37, weekly_off=holiday, wobble=.3)
            for day in range(30, 37):
                rang = alarms(base, day) is not None
                if holiday is not None and day % 7 == holiday:
                    holidays += 1
                    off += rang
                else:
                    checked += 1
                    false += rang
            # Swap the code at 11:00 on an open day.
            day = next(d for d in range(30, 37) if holiday is None or d % 7 != holiday)
            moment = START + day * DAY + 11 * 3600
            for keep, results in ((0, delays), (.5, partial)):
                hour = alarms([t for t in base if t < moment or rng.random() < keep], day)
                results.append(hour - 11 if hour and hour >= 11 else None)
        found, some = [d for d in delays if d is not None], [d for d in partial if d is not None]
        print(f"{per_day:12}  {false}/{checked} ({100*false/checked:.1f}%)  {off}/{holidays}  "
              f"{len(found)}/{len(delays)} ({median(found) if found else '-'} h)  {len(some)}/{len(partial)}")


if __name__ == "__main__":
    main()
