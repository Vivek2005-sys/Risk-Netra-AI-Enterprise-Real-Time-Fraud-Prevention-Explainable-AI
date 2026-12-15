"""Turn local SHAP contributions and the exact scoring inputs into analyst-facing text."""
import math
import re

import numpy as np


FLAGS = {
    "is_active_vpn": ("VPN off", "VPN on"),
    "is_international": ("a domestic transaction", "an international transaction"),
    "is_night_txn": ("a purchase outside the midnight-to-5 AM window", "a purchase between midnight and 5 AM"),
    "is_high_risk_category": ("a category outside the model's high-risk list", "a category on the model's high-risk list"),
}
PROFILE_LABELS = {
    "txn_count": "transaction count",
    "avg": "average purchase amount",
    "sum": "total spending",
    "std": "variation in purchase amounts",
    "max": "largest purchase",
    "min": "smallest purchase",
}


def observed_fact(feature, value):
    """Describe the observation independently of whether SHAP raised or lowered risk."""
    label = feature.replace("_", " ")
    if not math.isfinite(value):
        return f"no recorded value for {label}"
    number = f"{value:,.2f}".rstrip("0").rstrip(".")
    if feature in FLAGS and value in (0, 1):
        return FLAGS[feature][int(value)]
    if feature == "amount":
        return f"this purchase was for {number}"
    if feature == "hour_of_day":
        return f"the purchase took place between {int(value):02d}:00 and {int(value):02d}:59"
    if feature == "minutes_since_last_txn_clean":
        if value == 99999:
            return "no previous purchase in the available history"
        return f"a gap of {number} minutes since the previous purchase"
    if feature == "amount_z_score":
        if value == 0:
            return "the spending comparison showed no gap or had too little history to measure one"
        direction = "above" if value > 0 else "below"
        distance = f"{abs(value):,.2f}".rstrip("0").rstrip(".")
        return f"the amount was {direction} the customer's average by {distance} times the usual variation in their purchase amounts"
    if feature == "gap_volatility_5tx_clean":
        return f"recorded variation of {number} minutes in the gaps between recent purchases"
    if feature == "merchant_diversity_7d":
        return f"the purchase history showed {number} distinct merchant categories over 7 days"
    profile = re.fullmatch(r"(?:last(\d+)days|p(\d+)d)_(txn_count|amount_\w+|\w+_amount)", feature)
    if profile:
        days, legacy_days, metric = profile.groups()
        metric = metric.replace("amount_", "").replace("_amount", "")
        if metric == "txn_count":
            return f"the customer made {number} purchases in the previous {days or legacy_days} days"
        if metric == "sum":
            return f"the customer spent a total of {number} in the previous {days or legacy_days} days"
        if metric == "avg":
            return f"the recorded average purchase over the past {days or legacy_days} days was {number}"
        if metric in PROFILE_LABELS:
            return f"a {days or legacy_days}-day {PROFILE_LABELS[metric]} of {number}"
    return f"{label} recorded as {number}"


def generate_explanation(explainer, X_input, feature_cols, ml_score, decision_threshold=0.20):
    if explainer is None:
        return [], "No explanation is available for this model score."
    try:
        raw = explainer.shap_values(X_input)
        values = np.asarray(raw[1] if isinstance(raw, list) else raw)
        if values.ndim == 3:
            values = values[:, :, 1]
        if values.shape != (1, len(feature_cols)) or list(X_input.columns) != list(feature_cols):
            raise ValueError("SHAP values and scoring inputs do not align")
        impacts = values[0]
        if not np.isfinite(impacts).all():
            raise ValueError("Non-finite SHAP contribution")
        details = []
        factors = {"raised": [], "lowered": []}
        for index in np.argsort(-np.abs(impacts), kind="stable")[:3]:
            impact = float(impacts[index])
            if impact == 0:
                break
            feature = feature_cols[index]
            value = float(X_input.iloc[0, index])
            fact = observed_fact(feature, value)
            direction = "raised" if impact > 0 else "lowered"
            reason = f"What {direction} concern: {fact}."
            details.append(dict(feature=feature, impact_value=impact, description=reason,
                                observed_value=value if math.isfinite(value) else None))
            factors[direction].append(fact)
        relation = "reached" if ml_score >= decision_threshold else "stayed below"
        summary = f"The fraud score was {ml_score:.2%}. It {relation} the {decision_threshold:.0%} alert level."
        sentences = [summary]
        for direction, facts in factors.items():
            if facts:
                observations = ". ".join(fact[0].upper() + fact[1:] for fact in facts)
                sentences.append(f"What {direction} concern: {observations}.")
        if not details:
            sentences.append("No individual factor changed the score.")
        return details, " ".join(sentences)
    except Exception as error:
        return [{"error": f"SHAP explanation failed: {error}"}], "No explanation is available for this model score."
