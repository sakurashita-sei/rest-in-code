"""Tests for gate.py. Run: python3 -m unittest discover -s <this folder>"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

GATE = pathlib.Path(__file__).with_name('gate.py')
LAUNCHER = GATE.with_name('gate.sh')
FEATURE = 'export function applyCoupon(cart) {\n  return cart.total - 100;\n}\n'
CART = 'import { applyCoupon } from "./coupon.js";\n\nexport function total(cart) {\n  const sum = cart.total;\n  return sum;\n}\n'


class RepoCase(unittest.TestCase):
    """A repository with one feature, and the ways to run the gate in it."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 't')
        self.git('config', 'user.email', 't@example.com')
        self.write('coupon.js', FEATURE)
        self.write('cart.js', CART)
        self.write('config.json', '{\n  "couponLimit": 3,\n  "tax": 10\n}\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'init')

    def git(self, *args: str) -> str:
        return subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def hook(self, command: str, cwd: pathlib.Path | None = None) -> str | None:
        """Return the reason when the gate denies the command, or None when it lets it through."""
        data = {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': str(cwd or self.repo)}
        p = subprocess.run([sys.executable, str(GATE), 'hook'], input=json.dumps(data), capture_output=True, text=True, cwd=self.repo)
        self.assertEqual(p.returncode, 0, p.stderr)
        if not p.stdout.strip():
            return None
        out = json.loads(p.stdout)['hookSpecificOutput']
        self.assertEqual((out['hookEventName'], out['permissionDecision']), ('PreToolUse', 'deny'))
        return out['permissionDecisionReason']

    def record(self) -> None:
        subprocess.run([sys.executable, str(GATE), 'record', '整理だけ'], cwd=self.repo, check=True, capture_output=True)


class GateTest(RepoCase):
    # --- 止めるもの
    def test_deleted_file_is_stopped_and_named(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        reason = self.hook('git commit -m "クーポンを削除"')
        self.assertIn('coupon.js', reason)
        self.assertIn('applyCoupon', reason)

    def test_removed_function_is_stopped(self) -> None:
        self.write('coupon.js', '// empty\n')
        self.assertIn('applyCoupon', self.hook('git commit -am x'))

    def test_renamed_function_is_stopped(self) -> None:
        self.write('coupon.js', FEATURE.replace('applyCoupon', 'applyDiscount'))
        self.assertIn('applyCoupon', self.hook('git commit -am x'))

    def test_removed_config_key_is_stopped(self) -> None:
        self.write('config.json', '{\n  "tax": 10\n}\n')
        self.assertIn('couponLimit', self.hook('git add -A && git commit -m x'))

    def test_many_removed_lines_are_stopped(self) -> None:
        self.write('notes.md', 'クーポンの使い方\n' * 12)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'notes')
        self.write('notes.md', 'なし\n')
        self.assertIn('notes.md', self.hook('git commit -am x'))

    def test_renamed_file_is_stopped(self) -> None:
        self.git('mv', 'coupon.js', 'discount.js')
        self.assertIn('coupon.js', self.hook('git commit -m x'))

    def test_deleted_file_without_names_is_stopped(self) -> None:
        self.write('手順 書.md', 'クーポンの使い方\n')
        (self.repo / 'logo.png').write_bytes(b'\x89PNG\x00\x01')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'docs')
        self.git('rm', '-q', '手順 書.md', 'logo.png')
        reason = self.hook('git commit -m x')
        self.assertIn('手順 書.md', reason)
        self.assertIn('logo.png', reason)

    def test_forms_of_the_commit_command(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        heredoc = 'git commit -m "$(cat <<\'EOF\'\nクーポンを"削除"した\nEOF\n)"'
        for c in ('git commit', 'npm test && git commit -m x', f'git -C {self.repo} commit -m x', 'git -c a.b=c commit -m x',
                  f'cd {self.repo} && git commit -m x', heredoc, 'GIT_EDITOR=true git commit', 'bash -c "git commit -m x"'):
            with self.subTest(c):
                self.assertIsNotNone(self.hook(c, pathlib.Path('/') if str(self.repo) in c else None))

    def test_powershell_commands(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        for c in ('git commit -m "x"', "git add -A; git commit -m @'\nクーポンを\"削除\"した\n'@", 'npm test; if ($?) { git commit -m x }', 'git commit -m x | Out-Null'):
            with self.subTest(c):
                self.assertIsNotNone(self.hook(c))

    def test_subfolder(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        (self.repo / 'sub').mkdir()
        self.assertIsNotNone(self.hook('git commit -m x', self.repo / 'sub'))

    # --- 通すもの
    def test_additions_and_value_changes_pass(self) -> None:
        self.write('new.js', 'export const a = 1;\n')
        self.write('config.json', '{\n  "couponLimit": 5,\n  "tax": 10\n}\n')
        self.write('cart.js', CART.replace('  const sum = cart.total;\n  return sum;', '  return cart.total;'))
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_lock_files_pass(self) -> None:
        for name in ('uv.lock', 'package-lock.json', 'pnpm-lock.yaml', 'go.sum'):
            self.write(name, '"oldPackage": 1\n' * 30)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'locks')
        for name in ('uv.lock', 'package-lock.json', 'pnpm-lock.yaml', 'go.sum'):
            self.write(name, '"newPackage": 1\n')
        self.assertIsNone(self.hook('git commit -am x'))

    def test_moved_function_passes(self) -> None:
        self.write('coupon.js', '// moved\n')
        self.write('lib/coupon.js', FEATURE)
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_other_commands_pass(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        for c in ('git status', 'git log --grep=commit', 'git commit-graph write', 'git commit --dry-run', 'git show HEAD', 'ls'):
            with self.subTest(c):
                self.assertIsNone(self.hook(c))

    def test_unstaged_removal_does_not_stop_a_plain_commit(self) -> None:
        (self.repo / 'coupon.js').unlink()
        self.write('new.js', 'export const a = 1;\n')
        self.git('add', 'new.js')
        self.assertIsNone(self.hook('git commit -m "追加だけ"'))
        self.assertIsNotNone(self.hook('git commit -a -m x'))
        self.assertIsNotNone(self.hook('git commit -m x coupon.js'))

    def test_outside_a_repository_and_before_first_commit(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(self.hook('git commit -m x', pathlib.Path(d)))
            subprocess.run(['git', 'init', '-q'], cwd=d, check=True)
            self.assertIsNone(self.hook('git commit -m x', pathlib.Path(d)))

    # --- 確認済みの記録
    def test_record_lets_the_same_removal_through(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        self.record()
        self.assertIsNone(self.hook('git commit -m x'))
        self.assertEqual(self.git('status', '--short').split(), ['D', 'coupon.js'])

    def test_record_and_commit_in_one_command(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        self.assertIsNone(self.hook(f'sh "{LAUNCHER}" record "整理だけ" && git add -A && git commit -m x'))
        self.assertIsNotNone(self.hook(f'git commit -m x && sh "{LAUNCHER}" record'))

    def test_record_made_before_staging_still_counts(self) -> None:
        (self.repo / 'coupon.js').unlink()
        self.record()
        self.write('CHANGELOG.md', '- クーポンを廃止\n')
        self.git('add', '-A')
        self.assertIsNone(self.hook('git commit -m x'))

    def test_another_removal_after_the_record_is_stopped(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        self.record()
        self.write('config.json', '{\n  "tax": 10\n}\n')
        reason = self.hook('git commit -am x')
        self.assertIn('couponLimit', reason)
        self.assertNotIn('applyCoupon', reason)

    def test_record_survives_splitting_into_two_commits(self) -> None:
        self.write('config.json', '{\n  "tax": 10\n}\n')
        (self.repo / 'coupon.js').unlink()
        self.record()
        self.git('commit', '-q', '-m', 'a', 'config.json')
        self.assertIsNone(self.hook('git commit -am b'))

    def test_broken_record_is_treated_as_unchecked(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        self.record()
        for f in (self.repo / '.git').rglob('checked.json'):
            f.write_text('{', encoding='utf-8')
        self.assertIsNotNone(self.hook('git commit -m x'))

    def test_merge_commit_passes(self) -> None:
        main = self.git('branch', '--show-current').strip()
        self.git('checkout', '-q', '-b', 'other')
        self.git('rm', '-q', 'coupon.js')
        self.git('commit', '-q', '-m', 'remove')
        self.git('checkout', '-q', main)
        self.git('merge', '-q', '--no-ff', '--no-commit', 'other')
        self.assertIsNone(self.hook('git commit --no-edit'))


class LauncherCase(RepoCase):
    """Run the gate through gate.sh, with the Python found under different names."""

    def path_with(self, **pythons: str) -> str:
        """Make a PATH that has the shell tools, and only the given Python commands."""
        folder = pathlib.Path(tempfile.mkdtemp(dir=self.tmp.name + '-bin'))
        for tool in ('sh', 'git', 'cat', 'grep', 'awk', 'dirname'):
            (folder / tool).symlink_to(shutil.which(tool) or tool)
        for name, body in pythons.items():
            (folder / name).write_text('#!/bin/sh\n' + body + '\n', encoding='utf-8')
            (folder / name).chmod(0o755)
        return str(folder)

    def setUp(self) -> None:
        super().setUp()
        bins = pathlib.Path(self.tmp.name + '-bin')
        bins.mkdir()
        self.addCleanup(shutil.rmtree, bins)
        self.path = os.environ['PATH']

    def output(self, command: str, cwd: pathlib.Path | None = None, mode: str = 'default') -> dict[str, object] | None:
        data = {'permission_mode': mode, 'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': str(cwd or self.repo)}
        p = subprocess.run([shutil.which('sh') or 'sh', str(LAUNCHER), 'hook'], input=json.dumps(data), capture_output=True, text=True,
                           cwd=cwd or self.repo, env={**os.environ, 'PATH': self.path})
        self.assertEqual((p.returncode, p.stderr), (0, ''))
        return json.loads(p.stdout) if p.stdout.strip() else None

    def launch(self, command: str, cwd: pathlib.Path | None = None, mode: str = 'default') -> dict[str, str] | None:
        out = self.output(command, cwd, mode)
        return out['hookSpecificOutput'] if out else None

    def hook(self, command: str, cwd: pathlib.Path | None = None) -> str | None:
        out = self.launch(command, cwd)
        if out is None:
            return None
        self.assertEqual((out['hookEventName'], out['permissionDecision']), ('PreToolUse', 'deny'))
        return out['permissionDecisionReason']


class LauncherTest(LauncherCase, GateTest):
    def test_other_names_of_python(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        real, broken = f'exec "{sys.executable}" "$@"', 'echo "Python was not found" >&2; exit 49'
        old = 'case "$*" in *version_info*) exit 1;; esac; echo broken'
        py = f'[ "$1" = -3 ] || exit 1; shift; exec "{sys.executable}" "$@"'
        for pythons in ({'python3': real}, {'python': real}, {'python3': broken, 'python': real}, {'python3': broken, 'python': old, 'py': py}):
            with self.subTest(list(pythons)):
                self.path = self.path_with(**pythons)
                self.assertIn('applyCoupon', self.hook('git commit -m x'))

    def test_without_python_the_user_is_asked(self) -> None:
        self.path = self.path_with(python3='exit 49')
        (self.repo / 'coupon.js').unlink()
        for c in ('git commit -am x', 'git add -A && git commit -m x', 'git -c a.b=c commit -am x', 'git commit', f'cd {self.repo} && git commit -am x'):
            with self.subTest(c):
                out = self.launch(c)
                self.assertEqual(out['permissionDecision'], 'ask')
                self.assertIn('このままコミットしますか', out['permissionDecisionReason'])
        self.assertEqual(self.launch(f'git -C {self.repo} commit -am x', pathlib.Path('/'))['permissionDecision'], 'ask')

    def test_without_python_auto_mode_only_shows_a_message(self) -> None:
        self.path = self.path_with()
        (self.repo / 'coupon.js').unlink()
        out = self.output('git commit -am x', mode='auto')
        self.assertEqual(list(out), ['systemMessage'])
        self.assertIn('Python 3.8以上が見つからない', out['systemMessage'])
        self.assertIn('確認せずに', out['systemMessage'])

    def test_without_python_auto_mode_is_silent_when_nothing_is_removed(self) -> None:
        self.path = self.path_with()
        self.write('new.js', 'export const a = 1;\n')
        self.git('add', '-A')
        self.assertIsNone(self.output('git commit -m x', mode='auto'))

    def test_without_python_other_modes_ask(self) -> None:
        self.path = self.path_with()
        (self.repo / 'coupon.js').unlink()
        for mode in ('default', 'acceptEdits', 'plan', 'dontAsk', 'bypassPermissions'):
            with self.subTest(mode):
                self.assertEqual(self.launch('git commit -am x', mode=mode)['permissionDecision'], 'ask')

    def test_without_python_a_message_that_mentions_auto_mode_still_asks(self) -> None:
        self.path = self.path_with()
        (self.repo / 'coupon.js').unlink()
        out = self.launch('git commit -am \'{"permission_mode": "auto"}\'')
        self.assertEqual(out['permissionDecision'], 'ask')

    def test_auto_mode_still_stops_a_removal_when_python_works(self) -> None:
        self.git('rm', '-q', 'coupon.js')
        self.assertEqual(self.launch('git commit -m x', mode='auto')['permissionDecision'], 'deny')

    def test_without_python_the_rest_passes(self) -> None:
        self.path = self.path_with()
        self.write('new.js', 'export const a = 1;\n')
        self.git('add', '-A')
        self.assertIsNone(self.launch('git commit -m x'))
        (self.repo / 'coupon.js').unlink()
        for c in ('git status', 'git log --grep=commit', 'git commit-graph write', 'ls'):
            with self.subTest(c):
                self.assertIsNone(self.launch(c))

    def test_record_without_python_fails_and_says_why(self) -> None:
        p = subprocess.run([shutil.which('sh') or 'sh', str(LAUNCHER), 'record'], cwd=self.repo, capture_output=True, text=True,
                           env={**os.environ, 'PATH': self.path_with()})
        self.assertEqual(p.returncode, 1)
        self.assertIn('Python', p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main()
