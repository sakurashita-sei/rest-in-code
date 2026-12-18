"""Read git diffs for the two checks of the commit gate."""
from __future__ import annotations

import pathlib
import re
import subprocess
from typing import NamedTuple

# 依存を更新するたびに大きく変わるが、人が書いた名前は入っていない
LOCK_FILES = re.compile(r'(?:\.lock|-lock\.(?:json|ya?ml)|\.lockb|^go\.sum)$')
# このプラグインが使うフォルダー。設定のconfig.jsonもここにある
FOLDER = '.rest-in-code/'
# 捨てた機能の記録（一覧のdiscarded.mdと、経緯を置くdiscarded/）。ここに書いてある名前は、残骸でも復活でもない
NOTES = FOLDER + 'discarded'
CONFIG_SUFFIXES = {'.json', '.yml', '.yaml', '.toml', '.ini', '.env', '.properties', '.example'}

# その行で定義している名前。関数の中だけの変数は残骸の元にならないので、字下げのないものだけを見る
DEFINITIONS = (
    re.compile(r'\b(?:function\*?|class|def|func|fn|interface|enum|struct|trait|module)\s+([A-Za-z_$][\w$]*)'),
    re.compile(r'^(?:export\s+)?(?:const|let|var|val|type|static|final|public)\s+([A-Za-z_$][\w$]*)'),
    re.compile(r'^([A-Z][A-Z0-9_]{2,})\s*[:=]'),
    re.compile(r'\b(?:CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ADD\s+COLUMN)\s+[`"]?(\w+)', re.I),
    re.compile(r'^\s*\.([A-Za-z_][\w-]+)[^;]*\{'),
)
CONFIG_KEY = re.compile(r'^\s*(?:-\s+)?["\']?([A-Za-z_][\w.\-]*)["\']?\s*[:=]')


def git(root: pathlib.Path, *args: str) -> str:
    """Run git and return its output; raise when it fails."""
    p = subprocess.run(['git', '-c', 'core.quotepath=off', *args], cwd=root, check=True, capture_output=True)
    return p.stdout.decode('utf-8', 'replace')


def succeeds(root: pathlib.Path, *args: str) -> bool:
    return subprocess.run(['git', *args], cwd=root, capture_output=True).returncode == 0


class Change(NamedTuple):
    gone: list[str]
    added: list[str]
    numbers: list[int]  # 足した行の行番号


def changes(root: pathlib.Path, *scope: str) -> dict[str, Change]:
    """Map each changed file to its removed and added lines."""
    # 改名は「古いほうの削除」として扱う。古い名前を指す文章が残るため
    text = git(root, 'diff', *scope, '--no-renames', '--no-color', '--no-ext-diff', '--no-textconv', '-U0',
               '--src-prefix=a/', '--dst-prefix=b/')
    found: dict[str, Change] = {}
    name, in_hunk, number = '', False, 0
    for line in text.split('\n'):
        if line.startswith('diff --git '):
            # 改名を追わないので、a/とb/の後ろは同じ名前になる
            rest = line[len('diff --git '):].strip('"')
            name, in_hunk = rest[2:(len(rest) - 1) // 2] if ' b/' in rest else rest, False
            found[name] = Change([], [], [])
        elif line.startswith('@@'):
            in_hunk, number = True, int(re.search(r'\+(\d+)', line)[1])
        elif in_hunk and line[:1] == '-':
            found[name].gone.append(line[1:])
        elif in_hunk and line[:1] == '+':
            found[name].added.append(line[1:])
            found[name].numbers.append(number)
            number += 1
    return found


def names_defined(file: str, lines: list[str]) -> set[str]:
    patterns = list(DEFINITIONS)
    if pathlib.PurePath(file).suffix in CONFIG_SUFFIXES or pathlib.PurePath(file).name.startswith('.env'):
        patterns.append(CONFIG_KEY)
    return {m for line in lines for p in patterns for m in p.findall(line)}


def words(lines: list[str]) -> set[str]:
    """Return the names that appear in the lines, whole and split at dots and hyphens."""
    whole = {w for line in lines for w in re.findall(r'[\w$.\-]+', line)}
    return whole | {part for word in whole for part in re.split(r'[.\-]', word)}


def untracked(root: pathlib.Path) -> dict[str, list[str]]:
    """Map each text file that git does not know yet to its lines."""
    found = {}
    for file in git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0'):
        path = root / file
        if file and path.is_file() and path.stat().st_size < 1_000_000:
            text = path.read_text(encoding='utf-8', errors='replace')
            if '\0' not in text:
                found[file] = text.splitlines()
    return found


def files_in(root: pathlib.Path, kind: str, *scope: str) -> set[str]:
    """Return the files that the diff adds (kind A) or deletes (kind D)."""
    names = git(root, 'diff', *scope, '--no-renames', f'--diff-filter={kind}', '--name-only', '-z')
    return set(filter(None, names.split('\0')))
