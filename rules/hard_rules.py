HARD_RULE_NAMES = frozenset({"Velocity_Amount", "International_High_Limit", "High_Value_Risky_Category"})


def combine_scores(ml_score, max_rule_score, has_hard_rule, threshold):
    rule_score = min(max_rule_score / 100, 1.0) if max_rule_score > 1 else max_rule_score
    if has_hard_rule or max_rule_score >= 80 or (rule_score >= threshold and ml_score >= 0.15):
        return max(rule_score, ml_score)
    return ml_score
