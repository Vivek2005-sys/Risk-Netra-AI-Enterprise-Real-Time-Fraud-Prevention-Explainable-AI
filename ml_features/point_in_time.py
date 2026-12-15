"""Point-in-time features shared by batch training and transaction scoring."""
from bisect import bisect_left
from datetime import timedelta
from math import fsum, sqrt


DAY = timedelta(days=1)
HIGH_RISK_CATEGORIES = {"Luxury Goods", "Financial Services", "Gaming"}


def sample_std(values, mean):
    if len(values) < 2:
        return 0.0
    return sqrt(fsum((x - mean) ** 2 for x in values) / (len(values) - 1))


def artifact_value(artifact, history, start, end):
    name = artifact.name.lower()
    agg = artifact.aggregation.upper()
    if "distinct_categories" in name:
        return len({r.merchant_category for r in history[start:end] if r.merchant_category})
    if "distinct_merchants" in name:
        return len({r.merchant for r in history[start:end] if r.merchant})
    if "vpn_txn" in name:
        return sum(bool(r.is_active_vpn) for r in history[start:end])
    if "international_txn" in name:
        return sum(bool(r.is_international) for r in history[start:end])
    if "txn_count" in name or agg == "COUNT":
        return end - start
    values = [r.amount for r in history[start:end]]
    if not values:
        return 0.0
    if agg == "MAX":
        return max(values)
    if agg == "MIN":
        return min(values)
    total = fsum(values)
    if agg == "SUM":
        return total
    mean = total / len(values)
    if agg == "AVG":
        return mean
    if agg == "STD":
        return sample_std(values, mean)
    raise ValueError(f"Unsupported artifact aggregation {agg!r} for {artifact.name}")


def transaction_features(history, dates, moment, amount, category, artifacts):
    """History is sorted ascending. Every window includes its left edge and excludes all peers at moment."""
    end = bisect_left(dates, moment)
    out = dict(hour_of_day=moment.hour, is_night_txn=int(moment.hour < 5),
               is_high_risk_category=int(category in HIGH_RISK_CATEGORIES))
    for days in (7, 30, 90):
        start = bisect_left(dates, moment - days * DAY, 0, end)
        prior = history[start:end]
        amounts = [r.amount for r in prior]
        total = fsum(amounts)
        count = end - start
        mean = total / count if count else 0.0
        std = sample_std(amounts, mean)
        prefix = f"last{days}days_"
        out[prefix + "txn_count"] = count
        out[prefix + "amount_sum"] = round(total, 2)
        out[prefix + "amount_avg"] = round(mean, 2)
        out[prefix + "amount_std"] = round(std, 2)
        if days == 7:
            categories = {r.merchant_category for r in prior}
            categories.add(category)
            out["merchant_diversity_7d"] = len(categories)
    # The last iteration supplies the 90-day baseline. Use its unrounded statistics.
    out["amount_z_score"] = round((amount - mean) / std, 3) if count > 5 and std > 0 else 0.0
    recent = dates[max(start, end - 5):end] + [moment]
    gaps = [(right - left).total_seconds() / 60 for left, right in zip(recent, recent[1:])]
    out["minutes_since_last_txn_clean"] = round(gaps[-1], 2) if gaps else 99999.0
    out["gap_volatility_5tx_clean"] = round(sample_std(gaps, fsum(gaps) / len(gaps)), 2) if gaps else 0.0
    # Velocity rules include this payment and strictly earlier payments in the last hour.
    out["txn_count_1hr"] = 1 + end - bisect_left(dates, moment - timedelta(hours=1), 0, end)
    last_day = end - bisect_left(dates, moment - DAY, 0, end)
    out["txn_count_24h"] = last_day
    month = out["last30days_txn_count"]
    out["velocity_acceleration_24h"] = round(last_day / (month / 30), 2) if month else 0.0
    for art in artifacts:
        start = bisect_left(dates, moment - timedelta(hours=art.lookback_hours), 0, end)
        out[art.name] = round(artifact_value(art, history, start, end), 2)
    return out
