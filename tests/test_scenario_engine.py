import importlib.machinery
import importlib.util
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import modeldial
import scenario_engine as engine


ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("agent_team_modeldial_test", str(ROOT / "bin/agent-team"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
TEAM = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(TEAM)


def model_row(model, effort, quality, cost, minutes):
    identifier = f"codex-local:{model}:{effort}"
    return {
        "model": model, "effort": effort, "candidate_id": identifier,
        "connection": "codex-local", "hidden": False,
        "observation": {
            "quality": quality, "cost_usd": cost, "minutes": minutes,
            "cost_coverage": "complete", "result_id": "result-" + identifier,
            "case_scores": [quality, quality], "cycle_id": "default",
            "cohort": ["autonomous", "contract", "policy", "profile", modeldial.CLOSURE_POLICY,
                       "codex-local", "complete"],
        },
    }


def inputs():
    rows = [model_row("gpt-6.3-astra", "medium", 95, 3, 9),
            model_row("gpt-6.2-sol", "high", 90, 1, 8),
            model_row("gpt-6.2-sol", "medium", 84, .5, 5),
            model_row("gpt-6.1-terra", "xhigh", 78, .15, 3),
            model_row("gpt-6-luna", "medium", 24, .01, 1)]
    catalog = {}
    for row in rows:
        catalog.setdefault(row["model"], {"supported_reasoning_levels": []})["supported_reasoning_levels"].append(
            {"effort": row["effort"]})
    benchmark = {"format": modeldial.FORMAT, "source": modeldial.SOURCE, "board": "m1", "rows": rows,
                 "publication_key": "release-m1"}
    return benchmark, catalog


class ScenarioEngineTests(unittest.TestCase):
    def test_cost_time_quality_and_small_margin_are_explicit(self):
        benchmark, catalog = inputs()
        result = engine.modeldial_rank(benchmark, {"id": "daily", "label": "daily"}, "lead", catalog, None)
        lead = result["candidates"][0]
        self.assertEqual((lead["model"], lead["effort"]), ("gpt-6.3-astra", "medium"))
        self.assertEqual(lead["utility"], round(95 - 2 * math.log2(3) - math.log2(.9), 3))
        self.assertEqual(result["decision_rule"], "lowest_cost_within_fixed_utility_margin")
        self.assertEqual(result["close_points"], 1)

    def test_scenes_use_only_modeldial_and_respect_the_worker_ceiling(self):
        benchmark, catalog = inputs()
        snapshot = TEAM.calculate_scenario_recommendations(
            {"modeldial": benchmark, "terminal_bench": benchmark, "cua_osworld": benchmark,
             "cua_osworld2": benchmark}, catalog)
        items = {item["source_key"]: item for item in snapshot["recommendations"]["items"]}
        self.assertEqual(set(items), {"daily", "hard", "background"})
        self.assertEqual(set(snapshot["sources"]), {"modeldial"})
        unavailable, = snapshot["unavailable_scenes"]
        self.assertEqual((unavailable["key"], unavailable["code"], unavailable["measured_pairs"]),
                         ("computer", "desktop_evidence_insufficient", 0))
        for item in items.values():
            self.assertEqual(item["metrics"]["lead"]["source"], "modeldial")
            self.assertEqual(item["metrics"]["worker"]["source"], "modeldial")
            cfg = TEAM.recommendation_settings(item["id"], team=True, cache=snapshot)
            TEAM.validate_model_ceiling(cfg["model"], cfg["effort"], cfg["worker_model"], cfg["worker_effort"])
            self.assertNotIn("computer", {choice["id"] for choice in cfg["worker_recommendations"]})
            self.assertTrue(all(choice["source"] == "modeldial" for choice in cfg["worker_recommendations"]))

    def test_missing_or_legacy_modeldial_does_not_fall_back_to_another_source(self):
        benchmark, catalog = inputs()
        for sources in (
            {"terminal_bench": benchmark, "cua_osworld": benchmark, "cua_osworld2": benchmark},
            {"modeldial": {"board": "older-coding-publication", "rows": benchmark["rows"]}},
        ):
            snapshot = TEAM.calculate_scenario_recommendations(sources, catalog)
            self.assertFalse(snapshot["recommendations"]["items"])
            self.assertEqual({entry["key"] for entry in snapshot["unavailable_scenes"]},
                             {"daily", "computer", "hard", "background"})

    def test_dispatch_catalog_translation_preserves_existing_recommendation_ids(self):
        profiles = TEAM.scenario_profiles()
        benchmark, catalog = inputs()
        self.assertTrue(all(profile["label_en"] for profile in profiles["scenes"]))
        translated = TEAM.calculate_scenario_recommendations({"modeldial": benchmark}, catalog)
        previous = {**profiles, "scenes": [
            {key: value for key, value in scene.items() if key != "label_en"} for scene in profiles["scenes"]
        ]}
        with patch.object(TEAM, "scenario_profiles", return_value=previous):
            original = TEAM.calculate_scenario_recommendations({"modeldial": benchmark}, catalog)
        self.assertEqual(translated["snapshot_id"], original["snapshot_id"])
        self.assertEqual(translated["recommendations"], original["recommendations"])

    def test_catalog_requires_multiple_comparable_pairs_for_an_automatic_lead(self):
        benchmark, _ = inputs()
        catalog = {"gpt-6.2-sol": {"supported_reasoning_levels": [{"effort": "medium"}]}}
        snapshot = TEAM.calculate_scenario_recommendations({"modeldial": benchmark}, catalog)
        self.assertFalse(snapshot["recommendations"]["items"])
        comparison = modeldial.rank(benchmark, "codex", modeldial.codex_catalog(catalog), "daily")
        self.assertEqual(comparison["issue"], "single_configuration")
        self.assertEqual(comparison["cohorts"][0]["candidates"][0]["effort"], "medium")

    def test_scheduled_refresh_checks_only_modeldial(self):
        for state in ("updated", "not_due", "busy", "failed"):
            with self.subTest(state=state), patch.object(TEAM, "sync_terminal_bench") as terminal, \
                    patch.object(TEAM, "review_modeldial") as review, \
                    patch.object(TEAM, "sync_extra_benchmarks",
                                 return_value={"modeldial": {"status": state}}) as refresh:
                result = TEAM.sync_all_benchmarks(force=True)
                self.assertEqual(result["status"], state)
                self.assertEqual(list(result["sources"]), ["modeldial"])
                refresh.assert_called_once_with(["modeldial"], force=True)
                terminal.assert_not_called()
                self.assertEqual(review.call_count, int(state == "updated"))


if __name__ == "__main__":
    unittest.main()
