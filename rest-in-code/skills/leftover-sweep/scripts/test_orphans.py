"""Tests for list-orphans.sh.

Run: python3 -m unittest discover -s skills/leftover-sweep/scripts
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / 'list-orphans.sh'
# 実行する人のgit設定に左右されないようにする
ENV = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull,
       'GIT_AUTHOR_NAME': 'dev', 'GIT_AUTHOR_EMAIL': 'dev@example.com',
       'GIT_COMMITTER_NAME': 'dev', 'GIT_COMMITTER_EMAIL': 'dev@example.com'}

FILES = {
    'src/shared/dates.js': 'export function countDaysInclusive(first, last) {}\nexport function requireDay(day) {}\n'
                           'const limit = 14;\n',
    'src/loaner/lending.js': "import { countDaysInclusive, requireDay } from '../shared/dates.js';\n"
                             'countDaysInclusive(lentOn, dueOn);\nrequireDay(lentOn);\nconst limit = 7;\n',
    'src/intake/intake.js': "import { requireDay } from '../shared/dates.js';\nrequireDay(day);\nrequireDay(next);\n",
    'db/views.sql': 'CREATE VIEW legacy_total_view AS SELECT 1;\n',
    'db/report.sql': '-- legacy_total_view で合計を出す\nSELECT 2;\n',
}


class ListOrphans(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tmp.name) / 'repo'
        for name, text in FILES.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        self.git('init', '-q')
        self.commit('始め')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=ENV, check=True, capture_output=True, text=True).stdout

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)

    def run_script(self, *args, cwd=None):
        done = subprocess.run(['bash', str(SCRIPT), *args], cwd=cwd or self.repo, env=ENV, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_lists_a_shared_function_that_only_the_removed_code_used(self):
        self.git('rm', '-rq', 'src/loaner')
        out = self.run_script()
        self.assertIn('[countDaysInclusive] src/shared/dates.js:1:export function countDaysInclusive', out)

    def test_leaves_out_a_name_that_others_still_use(self):
        self.git('rm', '-rq', 'src/loaner')
        self.assertNotIn('[requireDay]', self.run_script())

    def test_leaves_out_a_short_name(self):
        # 短い名前は、関係のない場所にも同じ名前があるので、載せると読む量だけが増える
        self.git('rm', '-rq', 'src/loaner')
        self.assertNotIn('[limit]', self.run_script())

    def test_reads_a_removed_line_that_starts_with_two_hyphens(self):
        self.git('rm', '-q', 'db/report.sql')
        self.assertIn('[legacy_total_view] db/views.sql:1:', self.run_script())

    def test_reads_the_removal_of_a_given_commit(self):
        self.git('rm', '-rq', 'src/loaner')
        self.commit('代車を消す')
        (self.repo / 'README.md').write_text('後のコミット\n', encoding='utf-8')
        self.commit('別の変更')
        self.assertIn('[countDaysInclusive]', self.run_script('HEAD~1'))
        self.assertNotIn('[countDaysInclusive]', self.run_script('HEAD'))

    def test_says_how_to_pass_a_commit_when_nothing_is_removed(self):
        out = self.run_script()
        self.assertIn('まだコミットしていない削除はない', out)
        self.assertIn(f'bash "{SCRIPT}" <コミット>', out)

    def test_refuses_an_argument_that_is_not_a_commit(self):
        self.git('rm', '-rq', 'src/loaner')
        target = self.repo / 'written.txt'
        for argument in (f'--output={target}', 'nosuch; touch written.txt', 'HEAD~9'):
            out = self.run_script(argument)
            self.assertIn('というコミットは見つからない', out)
            self.assertNotIn('[countDaysInclusive]', out)
        self.assertFalse(target.exists())

    def test_works_from_a_subfolder(self):
        self.git('rm', '-rq', 'src/loaner')
        self.assertIn('[countDaysInclusive] src/shared/dates.js:1:', self.run_script(cwd=self.repo / 'src' / 'shared'))

    def test_limits_the_names_when_the_removal_is_large(self):
        names = [f'onlyUsedHere{i:03d}' for i in range(80)]
        (self.repo / 'src/shared/many.js').write_text(''.join(f'export const {n} = 1;\n' for n in names), encoding='utf-8')
        (self.repo / 'src/loaner/many.js').write_text(''.join(f'use({n});\n' for n in names), encoding='utf-8')
        self.commit('たくさんの名前')
        self.git('rm', '-rq', 'src/loaner')
        out = self.run_script()
        self.assertIn('先頭の60個だけを載せた', out)
        self.assertEqual(sum(line.startswith('[') for line in out.splitlines()), 60)

    def test_ends_normally_outside_a_repository(self):
        plain = pathlib.Path(self.tmp.name) / 'plain'
        plain.mkdir()
        done = subprocess.run(['bash', str(SCRIPT)], cwd=plain, env={**ENV, 'GIT_CEILING_DIRECTORIES': self.tmp.name},
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0)
        self.assertIn('Gitリポジトリではない', done.stdout)


if __name__ == '__main__':
    unittest.main()
