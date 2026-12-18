#!/usr/bin/env bash
# List the names that the removed lines mention and that now remain in only one or two places.
# A name defined in shared code and used only by the removed code shows up here with its definition alone.
# leftover-recheckのSKILL.mdが読み込み時に実行する。失敗するとスキルごと読み込まれないので、必ず0で終わる。
#
# Usage: list-orphans.sh [<commit that removed the code>]
#   引数がなければ、まだコミットしていない削除（HEADとの差分）を見る。

# 残りがこの数以下の名前を出す。定義と、その書き出し（exportなど）の2か所までを見る
FEW=2
# 短い名前は、関係のない場所にも出てくるので数えない
NAME='[A-Za-z_][A-Za-z0-9_]{5,}'
# 大きな削除では名前が増えるので、載せる数を限る
NAMES_MAX=60
OUTPUT_MAX=6000

root=$(git rev-parse --show-toplevel 2>/dev/null)
if [ -z "$root" ]; then
  echo "Gitリポジトリではないので、一覧を作れない。消えたコードが使っていた名前を、自分で1つずつ検索する。"
  exit 0
fi
self="$(cd "$(dirname "$0")" 2>/dev/null && pwd)/$(basename "$0")"
cd "$root" || exit 0

commit="$1"
if [ -n "$commit" ]; then
  # オプションに見える引数や、存在しないコミットは受け付けない
  case "$commit" in -*) commit= ;; esac
  if [ -z "$commit" ] || ! git rev-parse --verify --quiet "$commit^{commit}" >/dev/null 2>&1; then
    echo "「$1」というコミットは見つからない。消えたコードが使っていた名前を、自分で1つずつ検索する。"
    exit 0
  fi
  range=("$commit^" "$commit")
else
  range=(HEAD)
fi

# list-prose.shと同じものを除く
SKIP=(':(exclude,icase)*changelog*' ':(exclude).claude' ':(exclude).rest-in-code' ':(exclude)*.min.*' ':(exclude)*.lock')
for d in $(git ls-files -co --exclude-standard 2>/dev/null | awk -F/ 'NF > 1 && /^\./ { print $1 }' | LC_ALL=C sort -u); do
  case "$d" in .github|.claude|.rest-in-code) continue ;; esac
  for ext in md mdx rst adoc html; do SKIP+=(":(exclude,glob)$d/**/*.$ext"); done
done
search() { git -c core.quotepath=off grep -I --untracked "$@" 2>/dev/null; }
# 行の途中で切ると文字が壊れるので、行単位で切る
cut_to() { LC_ALL=C awk -v max="$1" '{ n += length($0) + 1; if (n > max) { print "（長いので、ここから先は省いた）"; exit } print }'; }

# 「--」で始まる行を消した差分は「---」になるので、ファイル名の行と区別するために@@の後だけを読む
names=$(git diff "${range[@]}" --no-renames --no-ext-diff -U0 2>/dev/null \
  | awk '/^diff --git /{ hunk = 0; next } /^@@ /{ hunk = 1; next } hunk && /^-/{ print substr($0, 2) }' \
  | grep -oE "$NAME" | LC_ALL=C sort -u)
if [ -z "$names" ]; then
  if [ -n "$commit" ]; then
    echo "このコミットで消えた行はない。"
  else
    echo "まだコミットしていない削除はない。削除がコミット済みなら、そのコミットを付けて自分で実行する。"
    echo "bash \"$self\" <コミット>"
  fi
  exit 0
fi

# 名前がいくつあっても時間が変わらないように、今ある名前を1回だけ読んで数える
few=$({ printf '%s\n' "$names"; echo; search -h -o -E "$NAME" -- . "${SKIP[@]}"; } \
  | awk -v few="$FEW" '!tree { if ($0 == "") tree = 1; else want[$0] = 1; next }
      ($0 in want) { count[$0]++ }
      END { for (name in count) if (count[name] <= few) print name }' | LC_ALL=C sort)
if [ -z "$few" ]; then
  echo "消えた行にあった名前は、どれも1つも残っていないか、$((FEW + 1))か所以上に残っている。"
  exit 0
fi
total=$(printf '%s\n' "$few" | wc -l | tr -d ' ')
if [ "$total" -gt "$NAMES_MAX" ]; then
  echo "（${total}個のうち、先頭の${NAMES_MAX}個だけを載せた）"
  few=$(printf '%s\n' "$few" | head -n "$NAMES_MAX")
fi

# 行の頭に、その行で当たった名前を付ける
{ printf '%s\n' "$few"; echo; printf '%s\n' "$few" | search -n -w -F -f - -- . "${SKIP[@]}"; } \
  | awk '!lines { if ($0 == "") lines = 1; else want[$0] = 1; next }
      { rest = $0; sub(/^[^:]*:[0-9]+:/, "", rest)  # ファイル名に入っている名前は数えない
        while (match(rest, /[A-Za-z_][A-Za-z0-9_]*/)) {
          word = substr(rest, RSTART, RLENGTH); rest = substr(rest, RSTART + RLENGTH)
          if ((word in want) && !((NR, word) in done)) { done[NR, word] = 1; print "[" word "] " $0 }
        } }' | LC_ALL=C sort -s -t ']' -k1,1 | cut_to "$OUTPUT_MAX"
exit 0
