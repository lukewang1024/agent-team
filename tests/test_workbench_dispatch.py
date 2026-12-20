import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader(
    "agent_team_dispatch", str(Path(__file__).resolve().parents[1] / "bin/agent-team")
)
team = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(team)


class WorkbenchDispatchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        environment = patch.dict(os.environ, {
            "XDG_CONFIG_HOME": self.directory.name, "XDG_CACHE_HOME": self.directory.name,
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.agent_team_config = Path(self.directory.name, "agent-team", "config.json")
        self.agent_team_config.parent.mkdir()
        self.request = {
            "direction": "00000000-0000-4000-8000-000000000001",
            "tier": "terra", "role": "executor",
            "legacy": {"cli": "codex", "model": "gpt-terra", "effort": "high", "speed": "standard"},
        }

    def resolve(self, **fields):
        return team.dispatch_resolve({**self.request, **fields})

    def test_precedence_and_role_specific_scene(self):
        self.agent_team_config.write_text(json.dumps({"workbench_dispatch": {
            "default": {"cli": "claude", "model": "opus"},
        }}))
        defaults = {
            "default": {"cli": "traex", "model": "daily-trae"},
            "tiers": {"terra": {"effort": "high"}},
            "scenes": {"review": {"default": {"cli": "claude", "model": "sonnet"}}},
            "roles": {"executor": {"scenes": {
                "review": {"default": {"cli": "codex", "model": "sol", "effort": "max"}}
            }}},
        }
        self.assertEqual(self.resolve()["selected"]["cli"], "claude")
        self.assertEqual(self.resolve(defaults=defaults)["source"], "direction")
        self.assertEqual(self.resolve(defaults=defaults)["selected"],
                         {"cli": "traex", "model": "daily-trae", "effort": "high"})
        common = self.resolve(defaults=defaults, role="subdirection", scene="review")
        self.assertEqual(common["source"], "direction-scene")
        self.assertEqual(common["selected"], {"cli": "claude", "model": "sonnet"})
        role = self.resolve(defaults=defaults, scene="review")
        self.assertEqual(role["selected"]["model"], "sol")
        explicit = self.resolve(defaults=defaults, scene="review",
                                override={"cli": "traex", "model": "one-time"})
        self.assertEqual(explicit["source"], "explicit")
        self.assertEqual(explicit["selected"], {"cli": "traex", "model": "one-time"})

    def test_legacy_profiles_and_missing_benchmark_evidence(self):
        inherited = self.resolve()
        self.assertTrue(inherited["legacy"])
        self.assertEqual(inherited["selected"], self.request["legacy"])
        converted = team.dispatch_defaults({"cli": "traex", "model": "previous",
                                             "tiers": {"terra": {"effort": "medium"}}})
        self.assertEqual(self.resolve(defaults=converted)["selected"]["effort"], "medium")
        with self.assertRaisesRegex(RuntimeError, "no current benchmark"):
            self.resolve(scene="daily")
        self.assertEqual(self.resolve(scene="daily", override=self.request["legacy"])["source"], "explicit")
        with self.assertRaisesRegex(RuntimeError, "scene ID"):
            self.resolve(scene="bad scene")

    def test_presets_and_benchmark_selection_use_existing_agent_team_apis(self):
        with patch.object(team, "scene_settings", return_value={"model": "trae-hard", "effort": "high"}) as preset:
            selected = self.resolve(defaults={"default": {"cli": "traex", "preset": "hard"}})
        self.assertEqual(selected["selected"], {"cli": "traex", "model": "trae-hard", "effort": "high"})
        preset.assert_called_once_with("hard", tool="traex")
        item = {"id": "daily-evidence", "source_key": "daily", "model": "gpt-daily", "effort": "low",
                "method": team.RECOMMENDATION_METHOD}
        with patch.object(team, "read_recommendation_cache", return_value={"recommendations": {"items": [item]}}), \
             patch.object(team, "recommendation_settings", return_value=item) as recommendation:
            selected = self.resolve(scene="daily")
        self.assertEqual(selected["selected"]["model"], "gpt-daily")
        recommendation.assert_called_once_with("daily-evidence")
    def test_desktop_blocks_an_old_automatic_cua_choice_and_preserves_explicit_settings(self):
        historical = {
            "id": "computer-legacy-v2", "source_key": "computer", "model": "gpt-6.1-terra", "effort": "xhigh",
            "worker_model": "gpt-6.1-terra", "worker_effort": "high", "method": "scenario-multisource-v2",
            "metrics": {"lead": {"source": "cua"}, "worker": {"source": "cua"}},
        }
        cache = {"recommendations": {"items": [historical]}}
        with patch.object(team, "read_recommendation_cache", return_value=cache):
            with self.assertRaisesRegex(RuntimeError, "ModelDial has no comparable desktop"):
                self.resolve(scene="computer")
            explicit = self.resolve(scene="computer", override=self.request["legacy"])
            self.assertEqual(explicit["source"], "explicit")
            self.assertEqual(explicit["selected"], self.request["legacy"])
        with patch.object(team, "read_recommendation_cache",
                          return_value={"history": [cache], "recommendations": {"items": []}}):
            profile = {"cli": "codex", "recommendation": "computer-legacy-v2"}
            settings = self.resolve(scene="computer", defaults={"scenes": {"computer": {"default": profile}}})
            self.assertEqual(settings["selected"],
                             {"cli": "codex", "model": "gpt-6.1-terra", "effort": "xhigh", "speed": "standard"})
