"""Tests that the help and the README name the same skills as the plugin has.

Run: python3 -m unittest discover -s skills/help/scripts
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
SKILLS = ROOT / 'skills'
HELP = SKILLS / 'help' / 'SKILL.md'
README = ROOT / 'README.md'


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding='utf-8')


def frontmatter(text: str) -> str:
    return text.split('\n---', 1)[0]


def section(text: str, heading: str) -> str:
    """Return the lines under `## heading` up to the next heading of the same level."""
    match = re.search(r'^## ' + re.escape(heading) + r'\n(.*?)(?=^## |\Z)', text, re.M | re.S)
    if not match:
        raise AssertionError(f'「## {heading}」が見つからない')
    return match.group(1)


def table_names(text: str) -> set:
    """Return the names in the first column of the tables, written as `name`."""
    return set(re.findall(r'^\|\s*`([a-z][a-z-]*)`\s*\|', text, re.M))


def commands(text: str) -> set:
    return set(re.findall(r'/rest-in-code:([a-z][a-z-]*)', text))


class Help(unittest.TestCase):
    def setUp(self):
        self.skills = {}
        for path in sorted(SKILLS.glob('*/SKILL.md')):
            head = frontmatter(read(path))
            name = re.search(r'^name:\s*(\S+)', head, re.M).group(1)
            self.skills[name] = head

    def test_every_skill_is_in_help_and_readme(self):
        names = set(self.skills)
        self.assertEqual(table_names(section(read(HELP), 'スキル')), names, 'ヘルプのスキル表')
        self.assertEqual(table_names(section(read(README), 'プラグインの構造')), names, 'READMEのスキル表')

    def test_commands_are_the_skills_a_user_can_call(self):
        callable_ = {name for name, head in self.skills.items()
                     if not re.search(r'^user-invocable:\s*false\s*$', head, re.M)}
        self.assertEqual(commands(read(HELP)), callable_, 'ヘルプのコマンド')
        self.assertEqual(commands(read(README)), callable_, 'READMEのコマンド')

    def test_help_is_not_invoked_by_the_model(self):
        self.assertRegex(self.skills['help'], r'(?m)^disable-model-invocation:\s*true\s*$')


if __name__ == '__main__':
    unittest.main()
