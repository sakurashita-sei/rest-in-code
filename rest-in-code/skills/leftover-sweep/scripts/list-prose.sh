#!/usr/bin/env bash
# List the prose people wrote in this repository: documents, code comments and TODOs.
# SKILL.mdが読み込み時に実行する。失敗するとスキルごと読み込まれないので、必ず0で終わる。

# 本文に直接入るのは約30,000文字まで。3つの一覧を足しても収まる大きさにする
DOCS_MAX=18000
HEADINGS_MAX=5000
COMMENTS_MAX=7000

root=$(git rev-parse --show-toplevel 2>/dev/null)
if [ -z "$root" ]; then
  echo "Gitリポジトリではないので、一覧を作れない。文書とコードのコメントを自分で開いて読む。"
  exit 0
fi
cd "$root" || exit 0

search() { git -c core.quotepath=off grep -n -I --untracked "$@" 2>/dev/null; }
size() { printf '%s' "$1" | LC_ALL=C wc -c | tr -d ' '; }
# 行の途中で切ると文字が壊れるので、行単位で切る
cut_to() { LC_ALL=C awk -v max="$1" '{ n += length($0) + 1; if (n > max) { print "（長いので、ここから先は省いた）"; exit } print }'; }

# .rest-in-codeはこのプラグインの設定と捨てた機能の記録で、残骸ではない
SKIP=(':(exclude,icase)*changelog*' ':(exclude).claude' ':(exclude).rest-in-code' ':(exclude)*.min.*' ':(exclude)*.lock')
DOC_FILES=('*.md' '*.mdx' '*.rst' '*.adoc')
NOT_DOCS=(':(exclude)*.md' ':(exclude)*.mdx' ':(exclude)*.rst' ':(exclude)*.adoc')

docs=$(search '' -- "${DOC_FILES[@]}" "${SKIP[@]}")
if [ "$(size "$docs")" -le "$DOCS_MAX" ]; then
  echo "### 文書（CHANGELOGを除く全文）"
  printf '%s\n' "$docs"
else
  echo "### 文書の見出し（全文は長いので省いた。消えた機能を使う人や支える人が読むものを、開いて読む）"
  search -E '^(#{1,3}|=+) ' -- "${DOC_FILES[@]}" "${SKIP[@]}" | cut_to "$HEADINGS_MAX"
fi

echo
comments=$(search -E '(^|[[:space:]])(//|#|<!--|/\*) |TODO|FIXME' -- . "${NOT_DOCS[@]}" "${SKIP[@]}")
if [ "$(size "$comments")" -le "$COMMENTS_MAX" ]; then
  echo "### コードのコメントとTODO"
  printf '%s\n' "$comments"
else
  echo "### TODOとFIXME（コメントは多いので省いた。消えた機能を呼んでいたファイルと、同じフォルダのコメントを読む）"
  search -E 'TODO|FIXME' -- . "${NOT_DOCS[@]}" "${SKIP[@]}" | cut_to "$COMMENTS_MAX"
fi
exit 0
