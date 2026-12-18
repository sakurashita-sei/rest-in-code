"""Find discarded features that a change may bring back."""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys
import unicodedata
from typing import NamedTuple

from diffs import FOLDER, LOCK_FILES, NOTES, Change, changes, files_in, git, names_defined, succeeds, untracked, words

LIST = NOTES + '.md'
# 1つのファイルについて見せる行の数
HITS_SHOWN = 5
# 短い行や短い名前は、関係のないコードにも同じものがある
LONG_LINE = 20
SAME_LINES = 3
LONG_NAME = 4


class Feature(NamedTuple):
    name: str
    date: str
    words: tuple[str, ...]
    commit: str  # 一覧に書いてあるハッシュ。なければ空
    detail: str


class Hit(NamedTuple):
    number: int  # 0はファイル全体
    text: str
    why: str


def normalize(text: str) -> str:
    """Drop what differs between couponCode, coupon_code and COUPON-CODE."""
    return re.sub(r'[-_\s]', '', unicodedata.normalize('NFKC', text)).lower()


def parse(text: str) -> list[Feature]:
    """Read the rows of the table in the list."""
    rows = [[c.strip() for c in re.split(r'(?<!\\)\|', line.strip().strip('|'))] for line in text.splitlines() if line.lstrip().startswith('|')]
    rule = next((i for i, row in enumerate(rows) if all(re.fullmatch(r':?-+:?', c) for c in row)), len(rows))
    found = []
    for row in rows[rule + 1:]:
        name, date, keys, commit = (row + [''] * 4)[:4]
        link = re.match(r'\[(.+?)\]\((.+?)\)', name)
        quoted = re.findall(r'`([^`]+)`', keys) or re.split(r'[、,]', keys)
        hash_ = re.search(r'\b[0-9a-f]{7,40}\b', commit)
        found.append(Feature(link[1] if link else name, date, tuple(k.strip() for k in quoted if len(normalize(k)) > 1),
                             hash_[0] if hash_ else '', FOLDER + link[2] if link else ''))
    return found


def problem(text: str) -> str:
    """Say what keeps the list from being read, or return an empty string."""
    if not re.search(r'^\s*\|[\s:|-]*-[\s:|-]*$', text, flags=re.M):
        return '表がない'
    if re.search(r'^\s*(?:[-*+]|#{2,})\s', text, flags=re.M):
        return '表の外に、箇条書きか見出しがある'
    without = [f.name for f in parse(text) if not f.words]
    return f'検索する語がない行がある（{"、".join(without)}）' if without else ''


def listed_in(root: pathlib.Path) -> dict[str, str]:
    """Map each feature to the last commit that added its row to the list."""
    found: dict[str, str] = {}
    log = git(root, 'log', '--format=commit %H', '-p', '-U0', '--no-renames', '--no-color', '--no-ext-diff', '--', LIST)
    for part in re.split(r'^commit (?=[0-9a-f]{40}$)', log, flags=re.M)[1:]:
        # 語を足しただけの行は、古い行が消えて新しい行が入る。それは捨てたコミットではない
        old, new = ({f.name for f in parse('|-|\n' + '\n'.join(re.findall(rf'^\{sign}(\|.*)$', part, flags=re.M)))} for sign in '-+')
        for name in new - old:
            found.setdefault(name, part[:40])
    return found


class Removed(NamedTuple):
    files: set[str]
    names: set[str]
    lines: set[str]


def removed_by(root: pathlib.Path, commit: str) -> Removed:
    """Return what the commit took away."""
    scope = (f'{commit}^', commit)
    diff = changes(root, *scope)
    present = words([line for c in diff.values() for line in c.added])
    gone = {f: c.gone for f, c in diff.items() if not f.startswith(NOTES) and not LOCK_FILES.search(pathlib.PurePath(f).name)}
    names = {n for f, lines in gone.items() for n in names_defined(f, lines) - present if len(n) >= LONG_NAME}
    return Removed({f for f in files_in(root, 'D', *scope) if f in gone}, names,
                   {line.strip() for lines in gone.values() for line in lines if len(line.strip()) >= LONG_LINE})


def is_history(file: str) -> bool:
    name = pathlib.PurePath(file).name
    return file.startswith(NOTES) or 'changelog' in name.lower() or bool(LOCK_FILES.search(name))


def hits_in(file: str, change: Change, feature: Feature, removed: Removed, moved: set[str], new_files: set[str]) -> list[Hit]:
    """Return the added lines of one file that look like the feature."""
    hits = [Hit(0, '', '削除コミットで消したファイルが、また作られている')] if file in removed.files & new_files else []
    keys = {normalize(w): w for w in feature.words}
    lines = [(n, line) for n, line in zip(change.numbers, change.added) if line.strip() and line.strip() not in moved]
    for number, line in lines:
        flat = normalize(line)
        key = next((w for k, w in keys.items() if k in flat), None)
        again = sorted(names_defined(file, [line]) & removed.names)
        if key:
            hits.append(Hit(number, line.strip(), f'検索する語「{key}」'))
        elif again:
            hits.append(Hit(number, line.strip(), f'削除コミットで消えた名前`{again[0]}`'))
    same = [(n, line.strip()) for n, line in lines if line.strip() in removed.lines]
    if not hits and len(same) >= SAME_LINES:
        hits.append(Hit(same[0][0], same[0][1], f'削除コミットで消えた行と同じ行が{len(same)}行ある'))
    return hits


def listed_before(root: pathlib.Path) -> set[str]:
    """Return the features that the last commit already lists."""
    return {f.name for f in parse(git(root, 'show', f'HEAD:{LIST}'))} if succeeds(root, 'cat-file', '-e', f'HEAD:{LIST}') else set()


def has_new_row(root: pathlib.Path) -> bool:
    path = root / LIST
    return path.is_file() and bool({f.name for f in parse(path.read_text(encoding='utf-8'))} - listed_before(root))


def find(root: pathlib.Path, scope: str, with_untracked: bool) -> tuple[list[Feature], dict[Feature, dict[str, list[Hit]]], dict[str, str]]:
    """Return the features read, the hits by feature and file, and the removal commits."""
    features = parse((root / LIST).read_text(encoding='utf-8')) if (root / LIST).is_file() else []
    if not features:
        return [], {}, {}
    diff = changes(root, scope)
    new_files = files_in(root, 'A', scope)
    moved = {line.strip() for c in diff.values() for line in c.gone}
    if with_untracked:
        fresh = untracked(root)
        new_files |= set(fresh)
        diff.update({f: Change([], lines, list(range(1, len(lines) + 1))) for f, lines in fresh.items()})
    diff = {f: c for f, c in diff.items() if not is_history(f)}
    found: dict[Feature, dict[str, list[Hit]]] = {}
    commits: dict[str, str] = {}
    if any(c.added for c in diff.values()) or new_files:
        commits = listed_in(root)
        # 今の変更で一覧に足した機能は、いま捨てているところなので、戻ってきたものではない
        known = listed_before(root)
        for feature in (f for f in features if f.name in known):
            commit = feature.commit or commits.get(feature.name, '')
            readable = commit and succeeds(root, 'rev-parse', '--verify', '-q', f'{commit}^')
            commits[feature.name] = commit if readable else ''
            removed = removed_by(root, commit) if readable else Removed(set(), set(), set())
            files = {f: hits_in(f, c, feature, removed, moved, new_files) for f, c in diff.items()}
            if any(files.values()):
                found[feature] = {f: h for f, h in files.items() if h}
    return features, found, commits


def keys_of(found: dict[Feature, dict[str, list[Hit]]]) -> set[str]:
    """Identify each hit by its feature, file and text, so that a moved line number does not matter."""
    return {hashlib.sha256('\0'.join((feature.name, file, hit.text or hit.why)).encode()).hexdigest()
            for feature, files in found.items() for file, hits in files.items() for hit in hits}


def record_file(root: pathlib.Path) -> pathlib.Path:
    return (root / git(root, 'rev-parse', '--git-dir').strip() / 'rest-in-code' / 'returns.json').resolve()


def load_record(root: pathlib.Path) -> set[str]:
    try:
        return set(json.loads(record_file(root).read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return set()


def record(root: pathlib.Path) -> int:
    # ステージした分だけを先にコミットすることもあるので、両方を記録する
    keys = keys_of(find(root, 'HEAD', True)[1]) | keys_of(find(root, '--cached', False)[1])
    path = record_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(keys)), encoding='utf-8')
    print(f'捨てた機能に似た{len(keys)}か所を、確認済みとして記録した。')
    return 0


def unchecked(root: pathlib.Path, scope: str, with_untracked: bool) -> str | None:
    """Describe the hits nobody has checked, or return None."""
    path = root / LIST
    text = path.read_text(encoding='utf-8') if path.is_file() else ''
    # 読めない一覧は、復活がなかったように見える。書いたその場で直させる
    wrong = problem(text) if text else ''
    if wrong and not (succeeds(root, 'cat-file', '-e', f'HEAD:{LIST}') and git(root, 'show', f'HEAD:{LIST}').split() == text.split()):
        return (f'捨てた機能の一覧（{LIST}）が読めないので、コミットを止めた。{wrong}。\n'
                'zombie-guardスキルの「記録する」にある形で書き直してから、同じコミットをやり直す。')
    _, found, _ = find(root, scope, with_untracked)
    checked = load_record(root)
    left = {feature: {f: [h for h in hits if not keys_of({feature: {f: [h]}}) <= checked] for f, hits in files.items()} for feature, files in found.items()}
    parts = []
    for feature, files in left.items():
        places = [f'{f}:{h.number}' if h.number else f for f, hits in files.items() for h in hits]
        if places:
            more = f' ほか{len(places) - HITS_SHOWN}か所' if len(places) > HITS_SHOWN else ''
            parts.append(f'{feature.name}（{feature.date}に廃止）：{"、".join(places[:HITS_SHOWN])}{more}')
    if not parts:
        return None
    return ('捨てた機能が戻っている可能性があるので、コミットを止めた。\n' + '\n'.join(parts)
            + '\nzombie-guardスキルを使い、本当に戻っているのか、同じ言葉を使う別のものなのかを調べる。')


def show(root: pathlib.Path, base: str = '') -> int:
    """Print every hit with the evidence for it."""
    scope, label = 'HEAD', '最後のコミットからの変更'
    if base:
        if not succeeds(root, 'merge-base', base, 'HEAD'):
            print(f'比べる元「{base}」が見つからない。ブランチ名かコミットを指定する。', file=sys.stderr)
            return 1
        scope, label = git(root, 'merge-base', base, 'HEAD').strip(), f'{base}から分かれた後の変更'
    if not (root / LIST).is_file():
        print(f'{LIST}がない。捨てた機能の記録がまだないので、突き合わせるものがない。')
        return 0
    features, found, commits = find(root, scope, True)
    print(f'記録{len(features)}件と、{label}（まだGitに入れていないファイルを含む）を突き合わせた。候補は{len(found)}件。')
    wrong = problem((root / LIST).read_text(encoding='utf-8'))
    if wrong:
        print(f'一覧に読めないところがある。{wrong}。zombie-guardスキルの「記録する」にある形に直す。')
    for feature, files in found.items():
        commit = commits[feature.name]
        print(f'\n### {feature.name}（{feature.date}に廃止）')
        print(f'- 経緯：{feature.detail or "書かれていない"}')
        print(f'- 削除コミット：{commit[:7] + "（git showで、消したものを読める）" if commit else "たどれない。検索する語だけで探した"}')
        for file, hits in files.items():
            for hit in hits[:HITS_SHOWN]:
                print(f'- `{file}:{hit.number}` {hit.why}：{hit.text[:120]}' if hit.number else f'- `{file}` {hit.why}')
            if len(hits) > HITS_SHOWN:
                print(f'- `{file}` ほか{len(hits) - HITS_SHOWN}行')
    return 0
