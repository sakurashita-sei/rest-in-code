"""Tests for returns.py, run through gate.py."""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

import test_gate

LIST = '.rest-in-code/discarded.md'
HEAD = '# 捨てた機能\n\n| 機能 | 捨てた日 | 検索する語 | 削除コミット |\n|---|---|---|---|\n'
ROW = '| [クーポン](discarded/クーポン.md) | 2026-12-01 | `coupon`、`クーポン`、`割引 コード` | この行と同じ |\n'


class ReturnsTest(test_gate.RepoCase):
    def setUp(self) -> None:
        """Discard the coupon feature and list it in the same commit."""
        super().setUp()
        self.git('rm', '-q', 'coupon.js')
        self.write('cart.js', test_gate.CART.split('\n\n', 1)[1])
        self.write(LIST, HEAD + ROW)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'クーポンを削除')

    def run_gate(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(test_gate.GATE), *args], cwd=self.repo, capture_output=True, text=True)

    def returns(self, *args: str) -> str:
        p = self.run_gate('returns', *args)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    # --- 見つけるもの
    def test_keyword_in_an_added_line(self) -> None:
        self.write('cart.js', 'export const a = 1;\n// クーポンで引いた額\n')
        out = self.returns()
        self.assertIn('cart.js:2', out)
        self.assertIn('2026-12-01', out)
        self.assertIn('.rest-in-code/discarded/クーポン.md', out)

    def test_keyword_ignores_case_and_separators(self) -> None:
        for line in ('const COUPON_LIMIT = 3;', 'applyCoupon(cart);', '// 割引コードを入力する', '// ＣＯＵＰＯＮの番号', '<div class="cou-pon">'):
            with self.subTest(line):
                self.write('new.js', f'{line}\n')
                self.assertIn('new.js:1', self.returns())

    def test_file_that_was_deleted_comes_back(self) -> None:
        self.write('coupon.js', 'export const x = 1;\n')
        self.assertRegex(self.returns(), r'coupon\.js.*消したファイル')

    def test_name_and_lines_come_back_without_a_keyword(self) -> None:
        """The words in the list miss it, so only the removal commit can tell."""
        self.write(LIST, HEAD + ROW.replace('`coupon`、`クーポン`、`割引 コード`', '`voucher`'))
        self.git('commit', '-qam', '検索する語を変える')
        self.write('price.js', 'export function applyCoupon(x) {}\n')
        self.assertRegex(self.returns(), r'price\.js:1.*applyCoupon')
        long = [f'  const step{n} = cart.total - {n} * 100;' for n in range(4)]
        self.write('old.js', '\n'.join(long) + '\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'ほかの機能')
        self.git('rm', '-q', 'old.js')
        self.write(LIST, (self.repo / LIST).read_text(encoding='utf-8') + '| 段階値引き | 2026-12-02 | `zzz` | この行と同じ |\n')
        self.git('add', '-A')
        self.git('commit', '-qm', '段階値引きを削除')
        self.write('renamed.js', '\n'.join(long) + '\n')
        self.assertRegex(self.returns(), r'段階値引き[\s\S]*renamed\.js.*4行')

    def test_hash_written_in_the_list(self) -> None:
        removed = self.git('rev-parse', 'HEAD').strip()
        self.git('rm', '-q', LIST)
        self.git('commit', '-qm', '記録がない状態')
        self.write(LIST, HEAD + ROW.replace('この行と同じ', f'`{removed[:8]}`').replace('`coupon`、`クーポン`、`割引 コード`', '`voucher`'))
        self.git('add', '-A')
        self.git('commit', '-qm', '後から記録')
        self.write('price.js', 'export function applyCoupon(x) {}\n')
        out = self.returns()
        self.assertIn('applyCoupon', out)
        self.assertIn(removed[:7], out)

    def test_editing_the_row_keeps_the_removal_commit(self) -> None:
        removed = self.git('rev-parse', 'HEAD').strip()
        self.write(LIST, HEAD + ROW.replace('`coupon`', '`coupon`、`SPRING`'))
        self.git('commit', '-qam', '検索する語を足す')
        self.write('a.js', '// SPRING\n')
        self.assertIn(removed[:7], self.returns())

    def test_unknown_hash_falls_back_to_the_words(self) -> None:
        self.write(LIST, HEAD + ROW.replace('この行と同じ', '`deadbeef`'))
        self.git('commit', '-qam', 'x')
        self.write('a.js', '// coupon\n')
        self.assertIn('a.js:1', self.returns())

    def test_branch_is_compared_with_its_base(self) -> None:
        base = self.git('rev-parse', '--abbrev-ref', 'HEAD').strip()
        self.git('checkout', '-qb', 'work')
        self.write('a.js', '// coupon\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'x')
        self.assertNotIn('a.js', self.returns())
        self.assertIn('a.js:1', self.returns(base))
        self.assertEqual(self.run_gate('returns', 'no-such-branch').returncode, 1)

    # --- 見つけないもの
    def test_unrelated_moved_and_removed_lines(self) -> None:
        self.write('a.js', '// クーポンの広告を数える\nexport const a = 1;\n')
        self.git('add', '-A')
        self.git('commit', '-qm', '別の機能')
        self.git('mv', 'a.js', 'b.js')
        self.write('cart.js', 'export const tax = 1;\n')
        self.assertIn('0件', self.returns())
        self.git('rm', '-qf', 'b.js')
        self.assertIn('0件', self.returns())

    def test_records_and_history_files_are_not_returns(self) -> None:
        self.write('CHANGELOG.md', '- クーポンを廃止\n')
        self.write('.rest-in-code/discarded/クーポン.md', '# クーポン\n')
        self.write('package-lock.json', '{ "coupon": 1 }\n')
        self.assertIn('0件', self.returns())

    def test_removing_the_notes_is_not_a_removal(self) -> None:
        self.git('rm', '-q', LIST)
        self.assertIsNone(self.hook('git commit -m x'))

    def test_plugin_config_beside_the_notes_is_still_checked(self) -> None:
        # 設定は記録と同じフォルダーにあるが、記録ではない。キーを消したら、ほかの設定ファイルと同じに確かめる
        self.write('.rest-in-code/config.json', '{\n  "mode": "auto",\n  "reportFormat": "table"\n}\n')
        self.git('add', '-A')
        self.git('commit', '-qm', '設定')
        self.write('.rest-in-code/config.json', '{\n  "mode": "auto"\n}\n')
        self.assertIn('reportFormat', self.hook('git commit -am x'))

    def test_feature_being_discarded_now_is_not_a_return(self) -> None:
        self.write(LIST, HEAD + ROW + '| 税の切り上げ | 2026-12-02 | `切り上げ` | この行と同じ |\n')
        self.write('adr.md', '税の切り上げは廃止した\n')
        self.assertIn('0件', self.returns())

    def test_without_a_list(self) -> None:
        self.git('rm', '-q', LIST)
        self.git('commit', '-qm', 'x')
        self.write('a.js', '// coupon\n')
        self.assertIn(LIST, self.returns())
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_number_of_rows_read_is_shown(self) -> None:
        """A list that cannot be read must not look like a clean result."""
        self.assertIn('記録1件', self.returns())
        self.write(LIST, '# 捨てた機能\n\nクーポン、2026-12-01\n')
        self.git('commit', '-qam', 'x')
        self.assertIn('記録0件', self.returns())

    # --- フック
    def test_commit_is_stopped_until_checked(self) -> None:
        self.write('a.js', '// coupon\n')
        reason = self.hook('git add -A && git commit -m x')
        self.assertIn('zombie-guard', reason)
        self.assertIn('クーポン', reason)
        self.assertIn('a.js:1', reason)
        self.assertEqual(self.run_gate('record-returns').returncode, 0)
        self.assertIsNone(self.hook('git add -A && git commit -m x'))
        self.git('add', '-A')
        self.assertIsNone(self.hook('git commit -m x'))
        self.write('b.js', '// coupon\n')
        self.assertIn('b.js:1', self.hook('git add -A && git commit -m x'))

    def test_only_what_the_commit_takes(self) -> None:
        self.write('a.js', '// coupon\n')
        self.assertIsNone(self.hook('git commit -am x'))
        self.write('b.js', 'export const b = 1;\n')
        self.git('add', 'b.js')
        self.assertIsNone(self.hook('git commit -m x'))
        self.git('add', 'a.js')
        self.assertIn('a.js:1', self.hook('git commit -m x'))

    def test_each_record_covers_its_own_check(self) -> None:
        self.git('rm', '-q', 'config.json')
        self.write('a.js', '// coupon\n')
        both = self.hook('git add -A && git commit -m x')
        self.assertIn('zombie-guard', both)
        self.assertIn('pre-commit-sweep', both)
        self.assertNotIn('pre-commit-sweep', self.hook('sh "/x/gate.sh" record "整理だけ" && git add -A && git commit -m x'))
        self.assertNotIn('zombie-guard', self.hook('sh "/x/gate.sh" record-returns && git add -A && git commit -m x'))
        self.record()
        self.assertNotIn('pre-commit-sweep', self.hook('git add -A && git commit -m x'))
        self.run_gate('record-returns')
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_list_that_cannot_be_read_is_stopped(self) -> None:
        for text in ('# 廃止した機能\n\n## クーポン\n- 再実装しない\n', HEAD + ROW + '| 税 | 2026-12-02 |  | この行と同じ |\n', HEAD + ROW + '- 税の切り上げ\n'):
            with self.subTest(text[-20:]):
                self.write(LIST, text)
                reason = self.hook('git commit -am x')
                self.assertIn('記録する', reason)
                self.assertIn(LIST, reason)
                self.assertIn('記録する', self.returns())
        self.git('commit', '-qam', '読めないまま入った')
        self.write('b.js', 'export const b = 1;\n')
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_removal_needs_a_row_or_a_reason(self) -> None:
        """Forgetting the list must not pass, because the feature could then come back unnoticed."""
        self.git('rm', '-q', 'config.json')
        p = self.run_gate('record')
        self.assertEqual(p.returncode, 1)
        self.assertIn('zombie-guard', p.stdout + p.stderr)
        self.assertIsNotNone(self.hook('git commit -m x'))
        for c in ('sh "/x/gate.sh" record; git commit -m x', 'sh "/x/gate.sh" record && git commit -m x', 'sh "/x/gate.sh" record 2>&1; git add -A; git commit -m x',
                  'sh "/x/gate.sh" record > /dev/null && git add -A && git commit -m x'):
            with self.subTest(c):
                self.assertIn('一覧', self.hook(c))
        self.assertIsNone(self.hook('sh "/x/gate.sh" record "設定の整理だけ" && git commit -m x'))
        self.write(LIST, HEAD + ROW + '| 税率の設定 | 2026-12-02 | `couponLimit` | この行と同じ |\n')
        self.assertIsNone(self.hook('sh "/x/gate.sh" record && git add -A && git commit -m x'))
        self.assertEqual(self.run_gate('record').returncode, 0)
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_removing_the_row_lets_the_feature_back(self) -> None:
        self.write(LIST, HEAD)
        self.write('a.js', '// coupon\n')
        self.assertIsNone(self.hook('git add -A && git commit -m x'))

    def test_launcher_passes_the_arguments(self) -> None:
        self.write('a.js', '// coupon\n')
        sh = shutil.which('sh') or 'sh'
        p = subprocess.run([sh, str(test_gate.LAUNCHER), 'returns', 'HEAD'], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ''))
        self.assertIn('a.js:1', p.stdout)
        # テストを-Bなしで動かすと、テスト自身のキャッシュはできる。見るのは、フックが自分のキャッシュをプラグインのフォルダーに書かないこと
        cached = {path.name.split('.')[0] for path in (test_gate.GATE.parent / '__pycache__').glob('*.pyc')}
        self.assertEqual(cached & {'gate', 'diffs', 'returns'}, set())


class WithoutPythonTest(test_gate.LauncherCase):
    def test_user_is_asked_when_there_is_a_list(self) -> None:
        self.path = self.path_with()
        self.write('new.js', 'export const a = 1;\n')
        self.git('add', '-A')
        self.assertIsNone(self.launch('git commit -m x'))
        self.write(LIST, HEAD + ROW)
        folder = self.repo / 'src'
        folder.mkdir()
        for cwd in (self.repo, folder):
            with self.subTest(str(cwd)):
                self.assertEqual(self.launch('git commit -m x', cwd)['permissionDecision'], 'ask')
