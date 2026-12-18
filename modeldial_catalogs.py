"""Read advertised options without sending a prompt or opening a user session."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import selectors
import shutil
import tempfile
import subprocess
import time

import modeldial


def debug_models(data):
    rows = []
    for entry in data.get("models", []):
        if entry.get("visibility") not in (None, "list") or entry.get("hidden") is True:
            continue
        efforts = [level.get("effort") for level in entry.get("supported_reasoning_levels", [])]
        model_id = entry.get("slug")
        # Workbench checks the versioned model returned by model/list, which
        # is the slug rather than Trae's lowercase config_name.
        rows.append({"id": model_id, "efforts": efforts})
    return rows


def antigravity_models(output):
    models = {}
    for line in output.splitlines():
        match = re.fullmatch(r"\s*([a-z0-9][a-z0-9._:-]*)(?:\t+| {2,})(.+)", line, re.IGNORECASE)
        if not match:
            continue
        identifier, label = match.groups()
        level = re.search(r" \((none|low|medium|high|xhigh|max)\)$", label, re.IGNORECASE)
        effort = level[1].lower() if level else None
        if not effort or not identifier.endswith("-" + effort):
            models.setdefault(identifier, {"id": identifier, "efforts": []})
            continue
        base = identifier[:-(len(effort) + 1)]
        entry = models.setdefault(base, {"id": base, "efforts": []})
        presets = entry.setdefault("presets", {})
        if effort not in presets:
            presets[effort] = identifier
            entry["efforts"].append(effort)
    return list(models.values())


def command(args, env):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, timeout=8, check=True, cwd=Path.home(), env=env).stdout


def json_line_reply(args, request, matches, env, cwd):
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=cwd, env=env) as child, selectors.DefaultSelector() as selector:
        try:
            child.stdin.write((json.dumps(request) + "\n").encode())
            child.stdin.flush()
            selector.register(child.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 6
            pending = b""
            while (remaining := deadline - time.monotonic()) > 0 and selector.select(remaining):
                chunk = child.stdout.read1(65536)
                if not chunk or len(pending) > 1024 * 1024:
                    break
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(message, dict) and matches(message):
                        return message
            return {}
        finally:
            if child.poll() is None:
                child.kill()


def claude_models(env):
    args = ["claude", "--print", "--input-format", "stream-json", "--output-format", "stream-json",
            "--verbose", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
            "--setting-sources", "user"]
    request = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}
    response = json_line_reply(
        args, request, lambda message: message.get("type") == "control_response"
        and message.get("response", {}).get("request_id") == "models", env, Path.home())
    return [{"id": row.get("value"), "resolved": row.get("resolvedModel"),
             "efforts": row.get("supportedEffortLevels") or []}
            for row in response.get("response", {}).get("response", {}).get("models", [])]


def exact_levels(mapping):
    return [level for level, value in mapping.items() if level == value and modeldial.EFFORT.fullmatch(level)]


def parse_opencode_models(output):
    models = []
    decoder = json.JSONDecoder()
    for line in re.finditer(r"^([^\s]+/[^\s]+)\r?\n(?=\{)", output, re.MULTILINE):
        identifier = line[1]
        try:
            metadata, _ = decoder.raw_decode(output, line.end())
        except ValueError:
            continue
        if not isinstance(metadata, dict) or identifier.partition("/")[2] != metadata.get("id"):
            continue
        api_id = (metadata.get("api") or {}).get("id")
        resolved = api_id if isinstance(api_id, str) and modeldial.model_family(api_id) else identifier
        if identifier.startswith("google-vertex/") and "/" not in resolved:
            resolved = "google-vertex/" + resolved
        # A variant label alone does not specify the emitted effort.
        mapping = {
            level: (variant.get("reasoningEffort") or (variant.get("thinkingConfig") or {}).get("thinkingLevel"))
            for level, variant in (metadata.get("variants") or {}).items() if isinstance(variant, dict)
        }
        models.append({"id": identifier, "resolved": resolved, "efforts": exact_levels(mapping)})
    return models


def parse_pi_models(response):
    return [
        {"id": model["provider"] + "/" + model["id"], "resolved": model["id"],
         "efforts": exact_levels(model.get("thinkingLevelMap") or {}) if model.get("reasoning") else []}
        for model in response.get("data", {}).get("models", [])
        if isinstance(model.get("provider"), str) and isinstance(model.get("id"), str)
    ]


def pi_models(env):
    args = ["pi", "--mode", "rpc", "--no-session", "--no-extensions"]
    request = {"id": "modeldial", "type": "get_available_models"}
    with tempfile.TemporaryDirectory(prefix="modeldial-pi-") as directory:
        response = json_line_reply(args, request, lambda message: message.get("id") == "modeldial"
                                   and message.get("success") is True, env, directory)
    return parse_pi_models(response)


PROBES = {
    "codex": lambda env: debug_models(json.loads(command(["codex", "debug", "models"], env))),
    "antigravity": lambda env: antigravity_models(command(["agy", "models"], env)),
    "claude": claude_models,
    "traex": lambda env: debug_models(json.loads(command(["traex", "debug", "models"], env))),
    "opencode": lambda env: parse_opencode_models(command(["opencode", "models", "--pure", "--verbose"], env)),
    "pi": pi_models,
}


def live_catalog(cli, env):
    try:
        models = PROBES[cli](env)
        available = [row for row in models if isinstance(row.get("id"), str)
                     and (cli not in ("opencode", "pi") or modeldial.model_family(row["id"]))]
        pairs = modeldial.project_catalog(cli, available)
        paired_ids = {row["id"] for row in pairs}
        models_only = [{"id": row["id"], "model": row.get("resolved") or row["id"]}
                       for row in available if modeldial.MODEL.fullmatch(row["id"])
                       and row["id"] not in paired_ids and modeldial.model_family(row["id"])]
        return {"status": "catalog_verified" if models else "catalog_unavailable",
                "pairs": pairs, "models_only": models_only}
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return {"status": "catalog_unavailable", "pairs": [], "models_only": []}


def live_catalogs(env):
    with ThreadPoolExecutor(max_workers=len(PROBES)) as pool:
        catalogs = dict(zip(PROBES, pool.map(lambda cli: live_catalog(cli, env), PROBES)))
    # These CLIs expose no read-only, prelaunch effort catalog through the
    # Workbench integration. Their presence cannot establish a model pairing.
    for cli, binary in (("dsh", "dsh"), ("gemini", "gemini")):
        if shutil.which(binary, path=env.get("PATH")):
            catalogs[cli] = {"status": "effort_catalog_unavailable", "pairs": [], "models_only": []}
    return catalogs
