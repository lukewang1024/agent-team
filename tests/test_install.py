import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('installer', ROOT / 'install.py')
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class InstallTests(unittest.TestCase):
    def test_yolo_shortcuts_only_add_permission_flags(self):
        flags = {
            'traex': ['--yolo'],
            'claude': ['--dangerously-skip-permissions'],
            'opencode': ['--auto'],
            'agy': ['--dangerously-skip-permissions'],
            'pi': [],
        }
        with tempfile.TemporaryDirectory() as directory:
            fake_bin = Path(directory)
            for tool in flags:
                executable = fake_bin / tool
                executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
                executable.chmod(0o755)
            env = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ.get('PATH', ''))
            for tool, flag in flags.items():
                with self.subTest(tool=tool):
                    result = subprocess.run(
                        [str(ROOT / 'bin' / f'{tool}-yolo'), '--model', 'chosen-model'],
                        check=True, capture_output=True, text=True, env=env,
                    )
                    self.assertEqual(result.stdout.splitlines(), [*flag, '--model', 'chosen-model'])

    def test_install_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'bin'
            with contextlib.redirect_stdout(io.StringIO()):
                INSTALLER.install(ROOT, target)
                INSTALLER.install(ROOT, target)
            self.assertEqual((target / 'agent-team').resolve(), ROOT / 'bin/agent-team')
            self.assertFalse((target / 'codex-budget').exists())
            self.assertFalse((target / 'codex-expert').exists())
            self.assertFalse((target / 'codex-team-expert').exists())
            self.assertEqual((target / 'traex-budget').resolve(), ROOT / 'bin/traex-budget')
            expected = len([path for path in (ROOT / 'bin').iterdir() if path.is_file()])
            self.assertEqual(len(list(target.iterdir())), expected)

    def test_removed_codex_shortcuts_are_unlinked_but_unrelated_files_survive(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            for name in ('codex-budget','codex-expert','codex-team-budget','codex-team-expert'):
                (target / name).symlink_to(ROOT / 'bin' / name)
            with contextlib.redirect_stdout(io.StringIO()):
                INSTALLER.install(ROOT, target)
            self.assertFalse(any((target / name).is_symlink() for name in ('codex-budget','codex-expert','codex-team-budget','codex-team-expert')))
            owned = target / 'codex-expert'; owned.write_text('user-owned')
            with contextlib.redirect_stdout(io.StringIO()):
                INSTALLER.install(ROOT, target)
            self.assertEqual(owned.read_text(), 'user-owned')

    def test_unrelated_entrypoint_is_preserved_before_any_install(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            conflict = target / 'claude-team'
            conflict.write_text('user file')
            with self.assertRaisesRegex(RuntimeError, 'Refusing'):
                INSTALLER.install(ROOT, target)
            self.assertEqual(conflict.read_text(), 'user file')
            self.assertFalse((target / 'agent-team').exists())
