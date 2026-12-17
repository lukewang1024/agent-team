"""Read advertised options without sending a prompt or opening a user session."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import selectors
import subprocess
import time

import modeldial


def debug_models(data, include_aliases=False):
    rows = []
    for entry in data.get("models", []):
        if entry.get("visibility") not in (None, "list") or entry.get("hidden") is True:
            continue
        efforts = [level.get("effort") for level in entry.get("supported_reasoning_levels", [])]
        model_id = entry.get("slug")
        # Trae config names are accepted as launch IDs and the current model
        # list identifies the versioned slug to match against the benchmark.
        rows.append({"id": (entry.get("config_name") or model_id) if include_aliases else model_id,
                     "resolved": model_id, "efforts": efforts})
    return rows


def antigravity_models(output):
    models = {}
    for line in output.splitlines():
        match = re.fullmatch(
            r"\s*([a-z0-9][a-z0-9._:-]*)(?:\t+| {2,})[^\r\n]+ \((none|low|medium|high|xhigh|max)\)",
            line, re.IGNORECASE)
        if not match:
            continue
        identifier, effort = match[1], match[2].lower()
        if not identifier.endswith("-" + effort):
            continue
        base = identifier[:-(len(effort) + 1)]
        entry = models.setdefault(base, {"id": base, "presets": {}, "efforts": []})
        if effort not in entry["presets"]:
            entry["presets"][effort] = identifier
            entry["efforts"].append(effort)
    return list(models.values())


def command(args, env):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, timeout=8, check=True, cwd=Path.home(), env=env).stdout


def claude_models(env):
    args = ["claude", "--print", "--input-format", "stream-json", "--output-format", "stream-json",
            "--verbose", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
            "--setting-sources", "user"]
    request = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=Path.home(), env=env) as child, selectors.DefaultSelector() as selector:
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
                    reply = message.get("response", {})
                    if message.get("type") != "control_response" or reply.get("request_id") != "models":
                        continue
                    return [{"id": row.get("value"), "resolved": row.get("resolvedModel"),
                             "efforts": row.get("supportedEffortLevels") or []}
                            for row in reply.get("response", {}).get("models", [])]
            return []
        finally:
            child.kill()


PROBES = {
    "codex": lambda env: debug_models(json.loads(command(["codex", "debug", "models"], env))),
    "antigravity": lambda env: antigravity_models(command(["agy", "models"], env)),
    "claude": claude_models,
    "traex": lambda env: debug_models(json.loads(command(["traex", "debug", "models"], env)), include_aliases=True),
}


def live_catalog(cli, env):
    try:
        return modeldial.project_catalog(cli, PROBES[cli](env))
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return []


def live_catalogs(env):
    with ThreadPoolExecutor(max_workers=len(PROBES)) as pool:
        return dict(zip(PROBES, pool.map(lambda cli: live_catalog(cli, env), PROBES)))
