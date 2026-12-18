#!/usr/bin/env python3
"""Stop `git commit` until the leftovers of a removal have been checked.

Usage:
  gate.py hook             Read a PreToolUse event from stdin and deny an unchecked commit.
  gate.py record [REASON]  Remember the removals in the working tree as checked. Without a new row in the
                           list of discarded features, say in REASON why nothing was discarded.
  gate.py returns [BASE]   List the discarded features that the changes since BASE may bring back.
  gate.py record-returns   Remember what `returns` lists for the working tree as checked.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import shlex
import sys

# プラグインの置き場所に、実行のたびにファイルを作らない
sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import returns  # noqa: E402
from diffs import LOCK_FILES, NOTES, changes, files_in, git, names_defined, succeeds, untracked, words  # noqa: E402

# 1つのファイルで、足した行よりこれだけ多く消えていたら、名前が取れなくても確認の対象にする
MANY_LINES = 10
NAMES_SHOWN = 20

GIT = r'\bgit(?:\s+(?:-[cC]\s+(?:"[^"]*"|\'[^\']*\'|\S+)|-\S+))*\s+'
COMMIT = re.compile(GIT + r'commit(?![\w-])')
# コミットの前にステージを変える操作。同じコマンドの中にあると、ステージだけを見ても中身が分からない
STAGING = re.compile(GIT + r'(?:add|rm|mv|stage|restore|reset|apply|checkout|stash)(?![\w-])')
# 記録とコミットを1つのコマンドで続けて書いた形。フックはコマンドの前に動くので、記録はまだファイルにない
RECORDING = re.compile(r'gate\.(?:sh|py)["\']?\s+(record(?:-returns)?)(?![\w-])[ \t]*(?:\d?>[ \t]*(?:&\d|[^\s;&|]+)[ \t]*)*([^\s;&|]?)')
NEEDS_ROW = ('捨てた機能の一覧に新しい行がないので、確認済みにしなかった。\n'
             '使う人ができていたことが1つでもできなくなるか、方針をやめる変更なら、zombie-guardスキルで一覧に書いてから、もう一度実行する。\n'
             '改名、移動、整理のように何もなくならない変更か、一覧に書いてある機能の続きなら、理由を付けて実行する。例：gate.sh record "改名だけ"')
# 値を1つ取るオプション。次の語はファイル名ではない
VALUE_OPTIONS = {'-m', '--message', '-F', '--file', '-C', '--reuse-message', '-c', '--reedit-message', '-t', '--template',
                 '--author', '--date', '--fixup', '--squash', '--trailer', '--cleanup'}


def removals(root: pathlib.Path, *scope: str) -> dict[str, dict[str, object]]:
    """Return the files whose change removes something that others may still mention."""
    diff = changes(root, *scope)
    # 別の場所へ移しただけの名前は、消えていない。まだ追跡していないファイルも移動先になる
    present = words([line for c in diff.values() for line in c.added] + [line for lines in untracked(root).values() for line in lines])
    deleted = files_in(root, 'D', *scope)
    result: dict[str, dict[str, object]] = {}
    for file, (gone, added, _) in diff.items():
        if LOCK_FILES.search(pathlib.PurePath(file).name) or file.startswith(NOTES):
            continue
        names = sorted(names_defined(file, gone) - present)
        if names or file in deleted or len(gone) - len(added) >= MANY_LINES:
            digest = hashlib.sha256('\n'.join(gone).encode()).hexdigest()
            result[file] = {'names': names, 'deleted': file in deleted, 'digest': digest}
    return result


def record_file(root: pathlib.Path) -> pathlib.Path:
    # .gitの中に置けば、コミットにもgit statusにも入らない
    return (root / git(root, 'rev-parse', '--git-dir').strip() / 'rest-in-code' / 'checked.json').resolve()


def load_record(root: pathlib.Path) -> set[tuple[str, str]]:
    try:
        return {(f, d) for f, d in json.loads(record_file(root).read_text(encoding='utf-8'))}
    except (OSError, ValueError, TypeError):
        return set()


def repository(folder: pathlib.Path) -> pathlib.Path | None:
    """Return the root of the repository, or None when there is nothing to compare with."""
    if not folder.is_dir() or not succeeds(folder, 'rev-parse', '--verify', '-q', 'HEAD'):
        return None
    return pathlib.Path(git(folder, 'rev-parse', '--show-toplevel').strip())


def target_folder(command: str, start: int, end: int, cwd: pathlib.Path) -> pathlib.Path:
    """Follow the `cd` before the commit and the `-C` in it."""
    moves = re.findall(r'(?:^|[;&|(\n])\s*cd\s+("[^"]*"|\'[^\']*\'|[^\s;&|]+)', command[:start])
    moves += re.findall(r'\s-C\s+("[^"]*"|\'[^\']*\'|\S+)', command[start:end])
    for move in moves:
        path = cwd / pathlib.Path(move.strip('"\'')).expanduser()
        cwd = path if path.is_dir() else cwd
    return cwd


def only_staged(command: str, end: int) -> bool:
    """Tell whether the commit takes exactly what is staged now."""
    if STAGING.search(command):
        return False
    try:
        lexer = shlex.shlex(command[end:], posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return False
    skip = False
    for word in words:
        if skip:
            skip = False
        elif re.fullmatch(r'[;&|()<>]+', word):
            break
        elif word in VALUE_OPTIONS or re.fullmatch(r'-[a-zA-Z]*[mFCct]', word) and 'a' not in word:
            skip = True
        elif not word.startswith('-') or word in ('--', '--all', '--include', '--only', '--patch', '--interactive'):
            return False
        elif re.match(r'-[a-zA-Z]', word) and set('aiop') & set(re.split(r'[mFCctS]', word[1:])[0]):
            return False
    return True


def deny(reason: str) -> None:
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                             'permissionDecisionReason': reason}}, ensure_ascii=False))


def unchecked_removals(root: pathlib.Path, scope: str) -> str | None:
    """Describe the removals nobody has checked, or return None."""
    checked = load_record(root)
    left = {f: r for f, r in removals(root, scope).items() if (f, r['digest']) not in checked}
    if not left:
        return None
    names = [n for r in left.values() for n in r['names']]
    more = f' ほか{len(names) - NAMES_SHOWN}件' if len(names) > NAMES_SHOWN else ''
    files = [f + ('（ファイルごと削除）' if r['deleted'] else '') for f, r in left.items()]
    more_files = f' ほか{len(files) - NAMES_SHOWN}件' if len(files) > NAMES_SHOWN else ''
    return ('消したものの残骸を確認していないので、コミットを止めた。\n'
            f'対象のファイル：{"、".join(files[:NAMES_SHOWN])}{more_files}\n'
            f'消えた名前：{"、".join(names[:NAMES_SHOWN]) or "（取り出せなかった。差分を読む）"}{more}\n'
            'pre-commit-sweepスキルを使う。leftover-sweepスキルで残骸を調べてから、同じコミットをやり直す。')


def check(command: str, cwd: pathlib.Path) -> None:
    for m in COMMIT.finditer(command):
        if re.match(r'[^;&|\n]*\s--dry-run\b', command[m.end():]):
            continue
        root = repository(target_folder(command, m.start(), m.end(), cwd))
        # マージで入ってくる変更は、元のコミットで確認している
        if root is None or succeeds(root, 'rev-parse', '--verify', '-q', 'MERGE_HEAD'):
            continue
        scope = '--cached' if only_staged(command, m.end()) else 'HEAD'
        recording = dict(RECORDING.findall(command[:m.start()]))
        left = unchecked_removals(root, scope)
        if left and 'record' in recording:
            left = None if recording['record'] or returns.has_new_row(root) else NEEDS_ROW
        reasons = [left,
                   None if 'record-returns' in recording else returns.unchecked(root, scope, bool(STAGING.search(command)))]
        if any(reasons):
            deny('\n\n'.join(filter(None, reasons)))
            return


def main() -> int:
    if sys.argv[1:2] == ['returns'] and len(sys.argv) < 4 or sys.argv[1:] == ['record-returns']:
        root = repository(pathlib.Path.cwd())
        if root is None:
            print('Gitリポジトリではないか、まだコミットがないので、変更を比べられない。')
            return 1
        return returns.record(root) if sys.argv[1] == 'record-returns' else returns.show(root, *sys.argv[2:])
    if sys.argv[1:2] == ['record']:
        root = repository(pathlib.Path.cwd())
        if root is None:
            print('Gitリポジトリではないか、まだコミットがないので、記録するものがない。')
            return 1
        # ステージした分だけを先にコミットすることもあるので、両方を記録する
        pairs = {(f, r['digest']) for scope in ('HEAD', '--cached') for f, r in removals(root, scope).items()}
        if pairs and not ''.join(sys.argv[2:]).strip() and not returns.has_new_row(root):
            print(NEEDS_ROW)
            return 1
        path = record_file(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(sorted(pairs), ensure_ascii=False), encoding='utf-8')
        print(f'{len({f for f, _ in pairs})}個のファイルの削除を、確認済みとして記録した。')
        return 0
    if sys.argv[1:] == ['hook']:
        data = json.load(sys.stdin)
        command = (data.get('tool_input') or {}).get('command') or ''
        if not COMMIT.search(command):
            return 0
        try:
            check(command, pathlib.Path(data.get('cwd') or '.'))
        except Exception as e:  # 確認できないまま通すと、止まらなかったことに誰も気づけない
            deny(f'残骸の確認プログラムが失敗したので、コミットを止めた（{type(e).__name__}: {e}）。\n'
                 'ユーザーにこのエラーを伝え、確認せずにコミットしてよいかを聞く。')
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
