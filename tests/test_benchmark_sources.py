import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import benchmark_sources as sources
import modeldial
from modeldial_catalogs import antigravity_models, debug_models, parse_opencode_models, parse_pi_models


def modeldial_document(extra=()):
    entries, metrics, evaluations = [], {}, []
    for cid, connection, model, effort, quality, cost, elapsed in (
        ("original-high", "codex-local", "gpt-6.2-sol", "high", 90, 2, 90),
        ("original-medium", "codex-local", "gpt-6.2-sol", "medium", 80, 1, 60),
        ("dominated-low", "codex-local", "gpt-6.2-sol", "low", 80, 3, 60),
        ("mixed-measure", "other", "gpt-6.2-sol", "high", 100, 0.01, 10),
        ("published-alias", "openrouter", "google/gemini-4-neon", "high", 87, 2, 80),
        ("not-local-default", "openrouter", "google/gemini-4-neon", "default", 99, 1, 10),
        *extra,
    ):
        entries.append({"candidate_id": cid, "connection_id": connection, "model_id": model,
                        "reasoning_effort": effort, "mainline_closure_score": quality,
                        "score_policy": "five-axis"})
        metrics[cid] = {"mainline_closure": {
            "estimated_api_cost_usd": cost, "elapsed_ms": 1000 * elapsed,
            "cost_coverage": "complete", "result_id": "result-" + cid,
        }}
        evaluations.append({
            "candidate_id": cid, "model_id": model, "reasoning_effort": effort,
            "result_id": "result-" + cid, "policy_id": "scoring", "profile_id": "published",
            "contract_sha256": "sha256:contract", "cycle_id": "release", "mainline_closure": {
                "score": quality, "c2_score": quality, "c3_score": quality,
                "cost_coverage": "complete", "elapsed_seconds": elapsed,
                "estimated_api_cost_usd": cost, "policy_id": modeldial.CLOSURE_POLICY,
            },
        })
    return {"snapshot": {"batch_id": "batch-1", "published_at": "2026-11-18", "entries": entries},
            "publicationKey": "sha256:test", "metrics": metrics,
            "autonomousExecution": {"board_id": "autonomous", "revision": "active", "rows": evaluations}}


def cua_row(model, effort, quality, cost, seconds, **extra):
    return {"model": model, "model_metadata": {"access_source":
            "https://developers.openai.com/api/docs/models/" + model.lower().replace(" ", "-")},
            "effort": effort, "performance": quality / 100, "cost_usd": cost,
            "time_per_task_sec": seconds, "run_id": "run-" + effort, "row_type": "evaluation",
            "variant": "Codex", "provisional": False, "ablation": False, **extra}


def cua_document(rows):
    return '<script type="application/json" data-results-data>' + json.dumps(rows) + '</script>'


class Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


class Opener:
    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, 0

    def open(self, request, timeout):
        self.calls += 1
        if self.error: raise self.error
        return Response(self.data.encode())


class BenchmarkSourceTests(unittest.TestCase):
    def test_modeldial_joins_full_publication_and_keeps_partial_rows_out_of_ranking(self):
        doc = modeldial_document()
        doc["metrics"]["not-local-default"]["mainline_closure"]["cost_coverage"] = "partial"
        parsed = sources.parse_modeldial(json.dumps(doc))
        self.assertEqual(len(parsed["rows"]), 6)
        self.assertEqual(modeldial.public_coverage(parsed)["duplicate_pair_count"], 1)
        self.assertEqual(modeldial.public_coverage(parsed)["closure_configurations"], 5)
        missing = parsed["rows"][-1]
        self.assertIsNone(missing["observation"])
        self.assertEqual(missing["axes"]["mainline_closure"]["cost_coverage"], "partial")
        self.assertEqual(parsed["license"], "CC BY 4.0")
        doc["snapshot"]["entries"].append(doc["snapshot"]["entries"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            sources.parse_modeldial(json.dumps(doc))

    def test_native_pareto_and_transferable_coverage_use_exact_efforts(self):
        benchmark = sources.parse_modeldial(json.dumps(modeldial_document()))
        catalog = modeldial.project_catalog(
            "codex", [{"id": "gpt-6.2-sol", "efforts": ["low", "medium", "high", "max"]}])
        comparison = modeldial.rank(benchmark, "codex", catalog, "daily")
        self.assertEqual(comparison["issue"], "single_model")
        self.assertEqual(comparison["selected"]["candidate_id"], "original-high")
        self.assertEqual({r["candidate_id"] for r in comparison["cohorts"][0]["candidates"]},
                         {"original-high", "original-medium"})
        self.assertEqual(comparison["missing"],
                         [{"model": "gpt-6.2-sol", "effort": "max", "reason": "unmeasured"}])
        work = modeldial.rank(benchmark, "codex", catalog, "hard", "worker", {("gpt-6.2-sol", "high")})
        self.assertEqual(work["selected"]["candidate_id"], "original-high")
        agy = modeldial.project_catalog("antigravity", antigravity_models(
            "gemini-4-neon-high\tGemini 4 Neon (High)\ngemini-4-neon-low\tGemini 4 Neon (Low)"))
        transfer = modeldial.rank(benchmark, "antigravity", agy, "daily")
        self.assertEqual(transfer["measured_pairs"], 1)
        self.assertEqual(transfer["issue"], "single_configuration")
        self.assertIsNone(transfer["selected"])
        option = transfer["cohorts"][0]["candidates"][0]
        self.assertEqual(option["profile"]["model"], "gemini-4-neon-high")
        self.assertFalse(option["native_evidence"])
        self.assertIsNone(modeldial.rank(benchmark, "codex", [], "daily")["selected"])

    def test_family_audit_keeps_recorded_effort_product_identity_and_launch_catalog(self):
        document = modeldial_document((
            ("neon-xhigh", "openrouter", "google/gemini-4-neon", "xhigh", 88, 3, 90),
            ("hydrogen-default", "openrouter", "google/gemini-4-hydrogen", "default", 99, 1, 10),
            ("argon-product", "gemini-4-argon", "gemini-4-argon", "unknown", 99, 1, 10),
            ("argon-model", "gemini-api", "gemini-4-argon", "high", 85, 1, 60),
            ("deepseek-max", "deepseek", "deepseek/deepseek-v4.1-flash-1214", "max", 62.7, .114, 881),
        ))
        document["effortDisplayNames"] = {"google/gemini-4-hydrogen": {"default": "xhigh"}}
        document["productEvaluations"] = [{"product_id": "gemini-4-argon", "evaluation_id": "argon-product"}]
        benchmark = sources.parse_modeldial(json.dumps(document))
        agy = modeldial.project_catalog("antigravity", antigravity_models(
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
            "gemini-4-hydrogen-xhigh\tGemini 4 Hydrogen (XHigh)\n"
            "gemini-pro-orchestrator\tOrchestrator (Carbon)"))
        audit = modeldial.family_coverage(benchmark, {"antigravity": {"pairs": agy, "models_only": [],
                                          "status": "catalog_verified"}}, "gemini")
        published = {row["candidate_id"]: row for row in audit["published"]}
        hydrogen = published["hydrogen-default"]
        self.assertEqual((hydrogen["effort"], hydrogen["display_effort"]), ("default", "xhigh"))
        self.assertEqual(published["argon-product"]["issue"], "product_or_non_coding_evaluation")
        self.assertIsNone(published["argon-product"]["measurement"])
        self.assertIsNotNone(published["argon-model"]["measurement"])
        models = {model["id"]: model["efforts"] for model in audit["catalogs"][0]["models"]}
        hydrogen_level, = models["gemini-4-hydrogen"]
        self.assertEqual(hydrogen_level["coverage"], "display_alias_only")
        self.assertEqual(hydrogen_level["references"][0]["recorded_effort"], "default")
        neon = modeldial.rank(benchmark, "antigravity", agy, "daily")
        self.assertEqual({point["effort"] for point in neon["cohorts"][0]["candidates"]}, {"high", "xhigh"})
        self.assertIsNone(neon["selected"])

        slug = "DeepSeek-V4.1-Flash-1214"
        traex = modeldial.project_catalog("traex", debug_models({"models": [{"slug": slug,
            "config_name": slug.lower(), "supported_reasoning_levels": [{"effort": "low"}, {"effort": "max"}]}]}))
        deepseek = modeldial.rank(benchmark, "traex", traex, "background")
        self.assertEqual(deepseek["cohorts"][0]["candidates"][0]["profile"]["model"], slug)
        self.assertEqual(deepseek["missing"], [{"model": slug.lower(), "effort": "low", "reason": "unmeasured"}])
        self.assertEqual(modeldial.rank(benchmark, "traex", traex, "daily")["below_floor"][0]["effort"], "max")

    def test_advisory_catalogs_require_explicit_outgoing_effort(self):
        pid = "gemini-4-neon"
        metadata = {"id": pid, "api": {"id": pid}, "variants": {"low": {},
            "high": {"thinkingConfig": {"thinkingLevel": "high"}},
            "xhigh": {"reasoningEffort": "high"}}}
        row, = parse_opencode_models(f"google-vertex/{pid}\n{json.dumps(metadata)}\n")
        self.assertEqual(row["efforts"], ["high"])
        benchmark = sources.parse_modeldial(json.dumps(modeldial_document()))
        option = modeldial.rank(benchmark, "opencode", modeldial.project_catalog("opencode", [row]),
                                "daily")["cohorts"][0]["candidates"][0]
        self.assertFalse(option["selectable"])
        self.assertEqual(option["profile"]["model"], f"google-vertex/{pid}")
        pi, = parse_pi_models({"data": {"models": [{"provider": "google-vertex", "id": pid,
            "reasoning": True, "thinkingLevelMap": {"medium": "low", "low": "low"}}]}})
        self.assertEqual(pi["efforts"], ["low"])
        ambiguous = modeldial.rank(benchmark, "opencode", modeldial.project_catalog("opencode", [row,
            {**row, "id": f"other/{pid}"}]), "daily")
        self.assertEqual(ambiguous["issue"], "ambiguous_evidence")
        self.assertEqual(ambiguous["cohorts"], [])

    def test_desktop_rejects_wrong_agent_provisional_and_invalid_model_identity(self):
        rows = [cua_row("GPT-6.1 Terra", "medium", 70, 0.5, 60),
                cua_row("GPT-6.1 Terra", "high", 75, 0.8, 90),
                cua_row("GPT-5.6 Luna", "low", 50, 0.1, 40, variant="Direct API")]
        parsed = sources.parse_cua(cua_document(rows), sources.CUA_OSWORLD, "osworld-50", 50)
        self.assertEqual([(x["model"], x["effort"]) for x in parsed["rows"]],
                         [("gpt-6.1-terra", "medium"), ("gpt-6.1-terra", "high")])
        self.assertEqual(parsed["rows"][0]["minutes"], 1)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            sources.parse_cua(cua_document(rows + [rows[0]]), sources.CUA_OSWORLD, "osworld-50", 50)
        rows[1]["provisional"] = True
        with self.assertRaisesRegex(ValueError, "fewer than two"):
            sources.parse_cua(cua_document(rows), sources.CUA_OSWORLD, "osworld-50", 50)

    def test_failed_refresh_preserves_success_and_retries_without_overlapping(self):
        opener = Opener(json.dumps(modeldial_document()))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_CACHE_HOME": tmp, "XDG_STATE_HOME": tmp}):
            self.assertEqual(sources.sync("modeldial", opener=opener, now=1000)["status"], "updated")
            bad = Opener(error=urllib.error.URLError("private diagnostic"))
            self.assertEqual(sources.sync("modeldial", opener=bad, force=True, now=1100)["status"], "failed")
            saved = sources.read_cache("modeldial")
            self.assertEqual(saved["fetched_at"], 1000)
            self.assertNotIn("private diagnostic", json.dumps(saved))
            self.assertEqual(sources.sync("modeldial", opener=opener, now=1399)["status"], "not_due")
            lock_path = str(sources.cache_path("modeldial")) + ".lock"
            with open(lock_path, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertEqual(sources.sync("modeldial", opener=opener, now=1400)["status"], "busy")
            self.assertEqual(sources.sync("modeldial", opener=opener, now=1400)["status"], "updated")
            self.assertEqual(Path(sources.cache_path("modeldial")).stat().st_mode & 0o777, 0o600)
            archive, = Path(tmp, "agent-team", "modeldial").glob("*.json.gz")
            self.assertEqual(gzip.decompress(archive.read_bytes()).decode(), opener.data)


if __name__ == "__main__":
    unittest.main()
