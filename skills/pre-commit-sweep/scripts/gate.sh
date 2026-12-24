#!/bin/sh
# Run gate.py with the first Python 3 that works.
# Usage: gate.sh hook | record [REASON] | returns [BASE] | record-returns

# フックはgitを使うたびに動く。コミットでなければ、Pythonを起こさずに終わる
if [ "$1" = hook ]; then
  input=$(cat)
  case "$input" in *commit*) ;; *) exit 0 ;; esac
fi

script=$(dirname -- "$0")/gate.py
# Git Bashの/c/Users/...という書き方は、Windows版のPythonでは開けない
if command -v cygpath >/dev/null 2>&1; then script=$(cygpath -w "$script"); fi
export PYTHONUTF8=1

# Windowsのpython3は、ストアを案内するだけの偽物のことがある。名前の有無ではなく、動くかどうかで選ぶ
works() { "$@" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1 </dev/null; }
if works python3; then set -- python3 "$script" "$@"
elif works python; then set -- python "$script" "$@"
elif works py -3; then set -- py -3 "$script" "$@"
elif [ "$1" != hook ]; then
  echo 'Python 3.8以上が見つからないので、変更を調べることも、確認済みの記録を残すこともできない。' >&2
  exit 1
else
  # ここから先は、Pythonがないときの代わり。行が消えるコミットと、捨てた機能の一覧があるときのコミットを、ユーザーに聞く
  printf '%s' "$input" | grep -Eq 'git([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+commit([^[:alnum:]_-]|$)' || exit 0
  # 別のフォルダーでのコミットは、ここからは差分が見えないので聞く
  if ! printf '%s' "$input" | grep -Eq '(^|[^[:alnum:]_])cd[[:space:]]|git[[:space:]]+([^;&|]*[[:space:]])?-C[[:space:]]'; then
    removed=$(git diff HEAD --no-renames --no-ext-diff --numstat 2>/dev/null | awk '$2 != 0 { print; exit }')
    [ -n "$removed" ] || [ -f "$(git rev-parse --show-toplevel 2>/dev/null)/.rest-in-code/discarded.md" ] || exit 0
  fi
  # Claude Codeの権限モードがautoなら、止めずに知らせるだけにする。コマンドの中の引用符は\"になるので、同じ文字列があっても当たらない
  if printf '%s' "$input" | grep -Eq '"permission_mode"[[:space:]]*:[[:space:]]*"auto"'; then
    printf '%s\n' '{"systemMessage": "Python 3.8以上が見つからないので、消したものの残骸や、捨てた機能の復活がないかを確認せずに、コミットへ進みます。"}'
    exit 0
  fi
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "Python 3.8以上が見つからないので、消したものの残骸や、捨てた機能の復活がないかを確認できません。このままコミットしますか？"}}'
  exit 0
fi

if [ "${input+set}" ]; then printf '%s' "$input" | "$@"; else exec "$@"; fi
