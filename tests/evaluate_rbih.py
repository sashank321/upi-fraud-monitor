"""Do our warning signs about a recipient find mule accounts in data we did not invent?

Data: RBIH-NFPC-Phase-2 by the Reserve Bank Innovation Hub, https://www.kaggle.com/datasets/abhyudayrbih/rbih-nfpc-phase-2, CC BY-NC-SA 4.0.
It is SYNTHETIC, built from real mule patterns, and its labels contain deliberate errors. It is not included here. Needs pandas and pyarrow.

PASS MARKS, fixed before any payment-level result was seen:
- Return a payment only if at least half of the flagged accounts are mules.
- Ask the payer only if flagged accounts are at least twice as likely to be mules, at the low end of a 95% interval.
- Otherwise do not use the sign.
Signs and limits are fixed below. They are read on the "learn" files, and the choice is checked once on the "unseen" files.

A decision is made each time someone pays an account for the first time. Signs use only what happened before that moment.
Payments after an account was flagged as a mule are left out.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "data/rbih"
DAY = 86400.0


def signs(account, rows):
    """One row per first payment from a new payer, with every sign known at that moment."""
    at, amount, credit = rows["at"].to_numpy(), rows.amount.to_numpy(), rows.credit.to_numpy()
    paid_in, paid_out = np.where(credit, amount, 0).cumsum(), np.where(credit, 0, amount).cumsum()
    # Only UPI credits from a payer this account has not seen before.
    first = np.flatnonzero(credit & rows.upi.to_numpy() & ~rows.duplicated("counterparty_id").to_numpy() & rows.counterparty_id.notna().to_numpy())
    if not len(first):
        return None
    before = first - 1
    day_ago = np.searchsorted(at, at[first] - DAY) - 1

    def window(total):
        return np.where(before >= 0, total[before], 0) - np.where(day_ago >= 0, total[day_ago], 0)
    inside, outside = window(paid_in), window(paid_out)
    payer = rows.counterparty_id.to_numpy()
    half, whole = [], []
    for i in first:
        lo, near = np.searchsorted(at, [at[i] - DAY, at[i] - 1800])
        some = credit[lo:i]
        whole.append(len(set(payer[lo:i][some])))
        half.append(len(set(payer[near:i][credit[near:i]])))
    half, whole = np.array(half), np.array(whole)
    large = np.where(credit & (amount >= 45000) & (amount < 50000), 1, 0).cumsum()
    week = np.searchsorted(at, at[first] - 7 * DAY) - 1
    near_limit = np.where(before >= 0, large[before], 0) - np.where(week >= 0, large[week], 0)
    age = (at[first] - account.opened) / DAY
    quiet = np.where(before >= 0, (at[first] - at[before]) / DAY, 0)
    out = pd.DataFrame({
        "account": account.Index, "mule": account.is_mule, "amount": amount[first],
        "new account (our rule)": (age < 30) & (amount[first] > 200),
        "burst of payers (our rule)": (half >= 4) & (5 * half >= 2 * whole),
        "asleep 90 days": (quiet >= 90) & (age >= 90),
        "money leaves within a day": (inside >= 10000) & (outside >= .8 * inside),
        "many just under 50,000": near_limit >= 3,
        "phone number changed in 30 days": (at[first] - account.mobile >= 0) & (at[first] - account.mobile < 30 * DAY),
    })
    names = list(out.columns[3:])
    out["any two signs"] = out[names].sum(axis=1) >= 2
    out["new account and money leaves"] = out["new account (our rule)"] & out["money leaves within a day"]
    return out


def load(split):
    accounts = pd.read_parquet(DATA / "accounts.parquet", columns=["account_id", "account_opening_date", "last_mobile_update_date"])
    accounts = accounts.merge(pd.read_parquet(DATA / "train_labels.parquet"), on="account_id").set_index("account_id")
    seconds = lambda column: (pd.to_datetime(column, format="ISO8601") - pd.Timestamp(0)).dt.total_seconds()
    accounts["opened"], accounts["mobile"] = seconds(accounts.account_opening_date), seconds(accounts.last_mobile_update_date)
    accounts["flagged"] = seconds(accounts.mule_flag_date).fillna(np.inf)
    files, columns = json.loads((DATA / "split.json").read_text()), ["account_id", "transaction_timestamp", "channel", "amount", "txn_type", "counterparty_id"]
    # The last file is not a slice of accounts. It holds extra activity for accounts in every other file, including much of the mule activity.
    added = pd.concat(pd.read_parquet(DATA / name.replace("/", "_"), columns=columns) for name in files["added"])
    found = []
    for name in files[split]:
        rows = pd.read_parquet(DATA / name.replace("/", "_"), columns=columns)
        whole = set(rows.account_id) - {rows.account_id.iloc[0], rows.account_id.iloc[-1]}  # These two may continue in the next file.
        rows = pd.concat([rows, added])
        rows = rows[rows.account_id.isin(whole)]
        rows = rows[rows.account_id.isin(accounts.index) & (rows.amount > 0)]
        rows["at"] = seconds(rows.transaction_timestamp)
        rows["credit"], rows["upi"] = rows.txn_type == "C", rows.channel.isin(["UPC", "UPD"])
        rows = rows.sort_values(["account_id", "at"])
        for key, group in rows.groupby("account_id", sort=False):
            account = accounts.loc[key]
            account = type("Account", (), {**account.to_dict(), "Index": key})
            result = signs(account, group[group["at"].to_numpy() < account.flagged])
            if result is not None:
                found.append(result)
    return pd.concat(found, ignore_index=True)


def report(payments):
    names = list(payments.columns[3:])
    accounts = payments.groupby("account").agg({"mule": "first", **{name: "max" for name in names}})
    base = accounts.mule.mean()
    print(f"{len(accounts)} accounts, {int(accounts.mule.sum())} mules ({base:.1%}). {len(payments)} first payments, {payments.mule.mean():.1%} of them to mules.")
    rng = np.random.default_rng(1)
    draws = [rng.integers(0, len(accounts), len(accounts)) for _ in range(1000)]
    mule = accounts.mule.to_numpy().astype(bool)
    print(f"{'sign':34}{'accounts':>9}{'mules':>7}{'share':>8}  {'times as likely (95%)':24}{'mules found':>12}{'honest accounts hit':>21}{'honest payments hit':>21}  verdict")
    for name in names:
        hit = accounts[name].to_numpy().astype(bool)
        share = mule[hit].mean() if hit.any() else 0
        lifts = [mule[d][hit[d]].mean() / max(mule[d][~hit[d]].mean(), 1e-9) for d in draws if hit[d].any()]
        low, high = np.percentile(lifts, [2.5, 97.5]) if lifts else (0, 0)
        lift = share / max(mule[~hit].mean(), 1e-9)
        verdict = "return" if share >= .5 else "ask" if low >= 2 else "do not use"
        honest = payments[payments.mule == 0]
        print(f"{name:34}{hit.sum():9}{(hit & mule).sum():7}{share:8.1%}  {f'{lift:.1f} ({low:.1f} to {high:.1f})':24}{(hit & mule).sum() / mule.sum():12.1%}{(hit & ~mule).sum() / (~mule).sum():21.1%}{honest[name].mean():21.1%}  {verdict}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("learn", "unseen"))
    split = parser.parse_args().split
    cache = DATA / f"signs-{split}.parquet"
    if not cache.exists():
        load(split).to_parquet(cache)
    report(pd.read_parquet(cache))
