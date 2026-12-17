"""Pareto and utility ranking for comparable ModelDial observations."""

import math

def choose(rows, cost_weight, time_weight, close_points, limit=5):
    if not rows:
        return None
    # Scores and resources all belong to the same scene and source set.
    frontier = [a for a in rows if not any(
        b["quality"] >= a["quality"] and b["cost_proxy"] <= a["cost_proxy"]
        and b["minutes_proxy"] <= a["minutes_proxy"]
        and (b["quality"] > a["quality"] or b["cost_proxy"] < a["cost_proxy"]
             or b["minutes_proxy"] < a["minutes_proxy"])
        for b in rows if b is not a)]

    def utility(row):
        return (row["quality"] - cost_weight * math.log2(row["cost_proxy"])
                - time_weight * math.log2(row["minutes_proxy"] / 10))

    ordered = sorted(frontier, key=lambda row: (-utility(row), -row["quality"],
                                                row["cost_proxy"], row["minutes_proxy"],
                                                row["model"], row["effort"]))
    highest = ordered[0]
    close = [row for row in ordered if utility(row) >= utility(highest) - close_points]
    chosen = min(close, key=lambda row: (row["cost_proxy"], row["minutes_proxy"],
                                         -utility(row), row["model"], row["effort"]))
    ordered = [chosen] + [row for row in ordered if row is not chosen]
    return {"cost_points_per_doubling": cost_weight, "time_points_per_doubling": time_weight,
            "close_points": close_points, "decision_rule": "lowest_cost_within_fixed_utility_margin",
            "candidate_count": len(rows), "model_count": len({row["model"] for row in rows}),
            "highest_utility_pair": {"model": highest["model"], "effort": highest["effort"]},
            "candidates": [dict(row, utility=round(utility(row), 3)) for row in ordered[:limit]]}


def modeldial_rank(benchmark, profile, role, catalog, allowed_pairs):
    import modeldial

    scene = profile["id"]
    if benchmark.get("format") != modeldial.FORMAT or scene not in modeldial.SCENES:
        return None
    ranking = modeldial.rank(benchmark, "codex", modeldial.codex_catalog(catalog),
                             scene, role, allowed_pairs)
    selected = ranking["selected"]
    if not selected:
        return None
    cohort = next(group for group in ranking["cohorts"] if selected in group["candidates"])
    return {**cohort, "scene": scene, "label": profile["label"], "role": role,
            "source": "modeldial", "source_url": modeldial.BOARD, "board": benchmark["board"],
            "publication_key": benchmark["publication_key"], "quality_floor": ranking["quality_floor"],
            "confidence": ranking["confidence"], "measured_pairs": ranking["measured_pairs"],
            "advertised_pairs": ranking["advertised_pairs"]}
