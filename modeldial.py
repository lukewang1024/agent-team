"""ModelDial publication, evidence cohorts, and exact agent model/effort matching."""

from collections import Counter, defaultdict
import hashlib
import json
import math
import re

import scenario_engine

SOURCE = "https://modeldial.com/data/overview.json"
BOARD = "https://modeldial.com/en/leaderboard/intelligence"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
FORMAT = "overview-mainline-v1"
CLOSURE_POLICY = "mainline-closure-c2-c3-50-50-v1"
NATIVE_CONNECTION = {"codex": "codex-local", "claude": "Claude"}
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._/+:@-]{0,127}")
EFFORT = re.compile(r"[a-z][a-z0-9_-]{0,23}")
SCENES = {
    "daily": {"floor": 75, "lead": (2.0, 1.0), "worker": (5.0, 2.0)},
    "background": {"floor": 60, "lead": (12.0, 1.0), "worker": (18.0, 1.5)},
    "hard": {"floor": 85, "lead": (1.0, 1.0), "worker": (5.0, 2.0)},
}


UNMEASURED_SCENES = {
    "computer": {
        "source": "modeldial",
        "code": "desktop_evidence_insufficient",
        "task_scope": "desktop_interaction",
        "measured_pairs": 0,
        "reason": "ModelDial has no comparable desktop automation measurements by model and reasoning effort.",
    },
}


def canonical_model(model):
    """Normalize casing and documented publisher prefixes, without guessing variants."""
    value = model.lower()
    for prefix in ("google/gemini-", "anthropic/claude-"):
        if value.startswith(prefix):
            return value.split("/", 1)[1]
    return value


def pair(record):
    return canonical_model(record["model"]), record["effort"]


def numeric(value, minimum=0, maximum=math.inf):
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


def indexed(rows):
    result = {}
    for row in rows:
        identifier = row.get("candidate_id") if isinstance(row, dict) else None
        if not isinstance(identifier, str) or not identifier:
            raise ValueError("ModelDial configuration ID is missing")
        if identifier in result:
            raise ValueError("ModelDial has duplicate configuration IDs")
        result[identifier] = row
    return result


def resource(metric):
    cost = metric.get("estimated_api_cost_usd")
    elapsed = metric.get("elapsed_ms")
    return {
        "cost_usd": cost if numeric(cost) else None,
        "minutes": elapsed / 60000 if numeric(elapsed) else None,
        "cost_coverage": metric.get("cost_coverage"),
        "elapsed_basis": metric.get("elapsed_basis"),
        "time_estimated": metric.get("time_estimated"),
        "result_id": metric.get("result_id"),
    }


def closure_observation(item, evaluation, metric, board):
    if not evaluation:
        return None, "autonomous_coverage_missing"
    closure = evaluation.get("mainline_closure") or {}
    score = closure.get("score")
    case_scores = [closure.get("c2_score"), closure.get("c3_score")]
    measured = resource(metric)
    if (evaluation.get("model_id") != item.get("model_id")
            or evaluation.get("reasoning_effort") != item.get("reasoning_effort")
            or not evaluation.get("result_id")
            or evaluation["result_id"] != measured["result_id"]
            or closure.get("policy_id") != CLOSURE_POLICY
            or not all(isinstance(evaluation.get(key), str) and evaluation[key]
                       for key in ("policy_id", "profile_id", "contract_sha256", "cycle_id"))
            or not numeric(score, 0, 100) or score != item.get("mainline_closure_score")
            or not all(numeric(value, 0, 100) for value in case_scores)
            or not math.isclose(sum(case_scores) / 2, score, rel_tol=0, abs_tol=0.0050001)):
        return None, "measurement_identity_or_policy_mismatch"
    if (measured["cost_coverage"] not in ("complete", "estimated")
            or closure.get("cost_coverage") != measured["cost_coverage"]
            or not measured["cost_usd"] or measured["cost_usd"] <= 0
            or not measured["minutes"] or measured["minutes"] <= 0
            or measured["time_estimated"] is True
            or not numeric(closure.get("elapsed_seconds"))
            or not numeric(closure.get("estimated_api_cost_usd"))
            or not math.isclose(closure["elapsed_seconds"], measured["minutes"] * 60,
                                rel_tol=0, abs_tol=0.001)
            or not math.isclose(closure["estimated_api_cost_usd"], measured["cost_usd"],
                                rel_tol=0, abs_tol=0.0000005)):
        return None, "cost_or_time_coverage_incomplete"
    return {
        **measured,
        "quality": score,
        "case_scores": case_scores, "cycle_id": evaluation["cycle_id"],
        "cohort": [board, evaluation["contract_sha256"], evaluation["policy_id"],
                   evaluation["profile_id"], CLOSURE_POLICY, item["connection_id"],
                   measured["cost_coverage"]],
    }, None


def parse(raw):
    data = json.loads(raw)
    try:
        snapshot = data["snapshot"]
        autonomous = data["autonomousExecution"]
        metrics = data["metrics"]
        hidden = set(data.get("hiddenModelIds", []))
        board = autonomous["board_id"]
        published = snapshot["published_at"]
        batch = snapshot["batch_id"]
        revision = autonomous["revision"]
    except (AttributeError, TypeError, KeyError) as error:
        raise ValueError("ModelDial overview format changed") from error
    if (not isinstance(metrics, dict)
            or not isinstance(snapshot.get("entries"), list)
            or not isinstance(autonomous.get("rows"), list)
            or not all(isinstance(value, str) and value for value in (board, published, batch, revision))):
        raise ValueError("ModelDial overview format changed")
    evaluations = indexed(autonomous["rows"])
    products = {row.get("product_id") for row in data.get("productEvaluations", [])}
    rows = []
    for identifier, item in indexed(snapshot["entries"]).items():
        model, effort, connection = (item.get(key) for key in
                                     ("model_id", "reasoning_effort", "connection_id"))
        if not (isinstance(model, str) and MODEL.fullmatch(model)
                and isinstance(effort, str) and EFFORT.fullmatch(effort)
                and isinstance(connection, str) and connection):
            raise ValueError("ModelDial model or effort identity changed")
        axes = {axis: {"quality": item.get(axis + "_score"), **resource(metric)}
                for axis, metric in metrics.get(identifier, {}).items()}
        eligible = item.get("score_policy") == "five-axis" and model not in products
        if not eligible:
            observation, issue = None, "product_or_non_coding_evaluation"
        else:
            observation, issue = closure_observation(
                item, evaluations.get(identifier), metrics.get(identifier, {}).get("mainline_closure", {}), board)
        rows.append({
            "candidate_id": identifier, "model": model, "effort": effort, "connection": connection,
            "hidden": model in hidden or identifier in hidden, "axes": axes,
            "scores": {axis: item.get(axis + "_score") for axis in
                       ("overall", "backend", "frontend", "knowledge", "aesthetic",
                        "maintainability", "mainline_closure")},
            "score_policy": item.get("score_policy"), "observation": observation, "issue": issue,
        })
    if not any(row["observation"] for row in rows):
        raise ValueError("ModelDial has no comparable autonomous-delivery configurations")
    return {
        "format": FORMAT, "source": SOURCE, "board": batch, "published_at": published,
        "publication_key": data.get("publicationKey"), "sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "autonomous_revision": revision, "autonomous_published_at": autonomous.get("published_at"),
        "license": "CC BY 4.0", "license_url": LICENSE, "rows": rows,
    }


def public_coverage(benchmark):
    rows = benchmark["rows"]
    return {
        "configurations": len(rows), "model_count": len({pair(row)[0] for row in rows}),
        "connections": dict(Counter(row["connection"] for row in rows)),
        "duplicate_pair_count": sum(count > 1 for count in Counter(map(pair, rows)).values()),
        "closure_configurations": sum(bool(row["observation"]) for row in rows),
        "issues": dict(Counter(row["issue"] for row in rows if row["issue"])),
    }


def native_evidence(cli, connection):
    return NATIVE_CONNECTION.get(cli) == connection


def rank(benchmark, cli, catalog, scene, role="lead", allowed=None):
    settings = SCENES[scene]
    advertised = {(row["model"], row["effort"]): row for row in catalog}
    measured = defaultdict(list)
    seen = set()
    for row in benchmark.get("rows", []):
        key = pair(row)
        if key not in advertised or row["hidden"]:
            continue
        seen.add(key)
        observation = row["observation"]
        if observation:
            measured[key].append(row)
    groups, rejected, ambiguous = defaultdict(list), [], []
    for key, records in measured.items():
        native = [row for row in records if native_evidence(cli, row["connection"])]
        # Multiple source observations cannot become multiple options for one
        # advertised pair or be cherry-picked by their measured performance.
        records = native or records
        if len(records) != 1:
            ambiguous.append({"model": key[0], "effort": key[1],
                              "observations": sorted(row["candidate_id"] for row in records)})
            continue
        row = records[0]
        profile = advertised[key]["profile"]
        if allowed is not None and (profile["model"], profile["effort"]) not in allowed:
            continue
        observation = row["observation"]
        option = {
            "model": row["model"], "effort": row["effort"], "profile": profile,
            "candidate_id": row["candidate_id"], "connection": row["connection"],
            "quality": observation["quality"], "cost_proxy": observation["cost_usd"],
            "minutes_proxy": observation["minutes"], "cost_coverage": observation["cost_coverage"],
            "result_id": observation["result_id"], "case_scores": observation["case_scores"],
            "cycle_id": observation["cycle_id"], "native_evidence": bool(native),
        }
        if option["quality"] < settings["floor"]:
            rejected.append(option)
        else:
            groups[tuple(observation["cohort"])].append(option)
    cohorts = []
    for basis, options in sorted(groups.items()):
        result = scenario_engine.choose(options, *settings[role], 1.0, limit=len(options))
        result.update(cohort=basis, connection=basis[-2], cost_coverage=basis[-1])
        cohorts.append(result)
    peers = sum(group["candidate_count"] for group in cohorts)
    models = len({option["model"] for options in groups.values() for option in options})
    # Only one comparable native cohort with a real choice can supply a
    # default. Transfer evidence is surfaced for explicit model selection.
    constrained_worker = role == "worker" and allowed is not None
    native = [group for group in cohorts if native_evidence(cli, group["connection"])
              and (constrained_worker or group["candidate_count"] > 1)
              and group["cost_coverage"] == "complete"]
    selected = native[0]["candidates"][0] if len(native) == 1 else None
    issue = ("catalog_unavailable" if not catalog else "no_evidence" if not measured
             else "below_quality_floor" if not peers and rejected
             else "ambiguous_evidence" if not peers and ambiguous
             else "single_configuration" if peers == 1
             else "single_model" if models == 1
             else "incomparable_cohorts" if len(native) > 1
             else "transfer_only" if not selected and peers else None)
    return {
        "cli": cli, "scene": scene, "quality_floor": settings["floor"], "selected": selected,
        "issue": issue, "advertised_pairs": len(advertised), "measured_pairs": len(measured),
        "eligible_pairs": peers, "eligible_models": models, "cohorts": cohorts,
        "below_floor": rejected, "ambiguous": ambiguous,
        "missing": [{"model": key[0], "effort": key[1],
                     "reason": "incomplete" if key in seen else "unmeasured"}
                    for key in sorted(advertised.keys() - measured.keys())],
        "confidence": "controlled_two_case_observation_no_reported_interval",
    }


def project_catalog(cli, models):
    """Adapt verified CLI identifiers; a default alias without a version isn't evidence."""
    rows = {}
    for entry in models:
        launch_id = entry.get("id")
        resolved = entry.get("resolved", launch_id)
        if not isinstance(resolved, str) or not isinstance(launch_id, str):
            continue
        if not MODEL.fullmatch(resolved) or not MODEL.fullmatch(launch_id) or launch_id == "default":
            continue
        model = canonical_model(resolved)
        presets = entry.get("presets", {})
        for effort in entry.get("efforts", []):
            if not isinstance(effort, str) or not EFFORT.fullmatch(effort):
                continue
            selected = presets.get(effort, launch_id)
            if not isinstance(selected, str) or not MODEL.fullmatch(selected):
                continue
            profile = {"cli": cli, "model": selected, "effort": effort}
            if cli == "codex":
                profile["speed"] = "standard"
            rows.setdefault((model, effort), {"model": model, "effort": effort, "profile": profile})
    return list(rows.values())


def codex_catalog(models):
    return project_catalog("codex", [
        {"id": model, "efforts": [level.get("effort") for level in metadata.get("supported_reasoning_levels", [])]}
        for model, metadata in models.items()
    ])


def overview(benchmark, catalogs):
    return {
        "format": FORMAT, "source": BOARD, "license": LICENSE, "modified": True,
        "batch": benchmark["board"], "published_at": benchmark["published_at"],
        "autonomous_revision": benchmark["autonomous_revision"], "sha256": benchmark["sha256"],
        "coverage": public_coverage(benchmark),
        "unavailable_scenes": UNMEASURED_SCENES,
        "scenes": {
            **{scene: [rank(benchmark, cli, catalog, scene) for cli, catalog in catalogs.items()]
               for scene in SCENES},
            **{scene: [] for scene in UNMEASURED_SCENES},
        },
    }
