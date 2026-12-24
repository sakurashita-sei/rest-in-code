# rest-in-code

捨てたコードは、安らかに眠らせる。

> **rest-in-code** is a Claude Code plugin that keeps removed features from coming back.
> When an AI agent deletes a feature, the code goes away, but comments, TODOs, tests and docs stay behind.
> The next session reads them as a live spec and rebuilds the feature.
> This plugin finds those leftovers, records what was discarded and why, and holds back a commit that seems to bring a discarded feature back until it has been checked.
> The skills, their reports and the rest of this README are written in Japanese.

## 概要

基本的にClaude Codeをサポートします。

AIで機能を消すと、コードは消えても、コメント、TODO、テスト、手順書などが残りやすい。
次に作業するAIはそれを「今も有効な仕様」と読み、捨てた機能を作り直してしまう。
このプラグインは、消した後の残骸を片付け、捨てたことを記録し、戻ってきたら知らせる。

インストールすると、次の場面で自動的に働く。

- 「この機能は廃止」「もう使わないので消して」と頼んだとき
- 削除や改名を含む変更を、Claudeにコミットさせたとき
- 捨てた機能に似たものを含む変更を、Claudeにコミットさせたとき

## インストール

Claude Codeで、次の2行を入力する。

```text
/plugin marketplace add https://github.com/sakurashita-sei/rest-in-code.git
/plugin install rest-in-code@rest-in-code
```

「Run /reload-plugins to apply.」と表示されたら、`/reload-plugins`を実行する。

新しい版を取り込むときは、端末で次のように実行し、Claude Codeを開き直す。

```bash
claude plugin marketplace update rest-in-code
claude plugin update rest-in-code@rest-in-code
```

必要なもの：

- Git（WindowsではGit for Windows）
- Python 3.8以上（コミット前の確認に使う）

Pythonがなければ、削除を含むコミットのたびに「確認できません。このままコミットしますか？」と聞く。
Claude Codeの権限モードがautoのときは、聞かずに、確認していないことを表示してコミットへ進む。
`leftover-sweep`は、Pythonがなくても動く。

## プラグインの構造

```text
.claude-plugin/
├── marketplace.json            配布元の定義
└── plugin.json                 プラグインの定義
hooks/hooks.json                git commitの前に確認を走らせるフック
skills/
├── help/                       スキルとフックの一覧を見せる
├── leftover-sweep/             消した機能の残骸を探して片付ける
├── leftover-recheck/           報告の前に、別のエージェントが探し直す
├── pre-commit-sweep/           コミットの前に残骸を確認する（フックが呼ぶスクリプトを含む）
└── zombie-guard/               捨てた機能を記録し、復活を見つける
```

| 名前 | 役割 |
|---|---|
| `leftover-sweep` | 消した機能の残骸を探し、1件ずつ根拠を調べて「残骸」「要確認」「対象外」に分ける |
| `leftover-recheck` | 「もう残っていない」と報告する前に、別のエージェントが一から探し直す。`leftover-sweep`が自動で呼ぶ |
| `pre-commit-sweep` | コミットの前に残骸を確認し、結果に応じてコミットする |
| `zombie-guard` | 捨てた機能を記録し、変更の中に戻ってきたものがないかを調べる。見つけても消さずに知らせる |
| `help` | スキルとフック、コマンド、設定を一覧にして見せる |
| フック | Claudeが`git commit`をしようとしたとき、確認していない削除や改名、捨てた機能に似た変更があれば止める |

フックはGitの差分と捨てた機能の記録を読むだけで、通信はしない。
書き込むのは、確認済みの印（`.git/rest-in-code/`の下）だけである。

フックが止めないものもある。

- 自分の端末で打った`git commit`
- 呼び出しを1行消しただけのような、小さな削除（定義や設定の名前が消えたとき、ファイルを消したとき、1つのファイルで10行以上減ったときに止まる）
- マージのコミット
- 名前も書き方も変えて作り直された機能（レビューで`zombie-guard`を使えば、差分を読んで探す）

## コマンド

| コマンド | 使う場面 |
|---|---|
| `/rest-in-code:leftover-sweep [コミットのハッシュ、または機能名]` | 消した機能の残骸を探して片付ける |
| `/rest-in-code:pre-commit-sweep` | コミットの前に、残骸が残っていないかを確かめる |
| `/rest-in-code:zombie-guard` | 捨てた機能を記録する。または、戻ってきていないかを調べる |
| `/rest-in-code:help` | インストールしたばかりのときに、何があるかを一覧で見る |

すでにコミットした削除を調べるときは、そのコミットのハッシュを付ける。
そのコミットで消えたものを手がかりに、リポジトリ全体から残骸を探す。

```text
/rest-in-code:leftover-sweep a1b2c3d
```

## 設定

プロジェクトの直下に`.rest-in-code/config.json`を置く。
なければ`confirm`になる。

```json
{ "mode": "confirm" }
```

| 値 | 残骸が見つかったとき |
|---|---|
| `confirm` | 一覧を見せ、消してコミットしてよいかを聞く |
| `auto` | 残骸を消してからコミットする |

機能の削除そのものを頼んだときは、どちらの設定でも、残骸を消すところまで行う。
使われているか分からないものや、取引先に渡すデータの項目などは、どちらの設定でも消さずに報告する。

## 捨てた機能の記録

機能を捨てる変更をClaudeにコミットさせると、次の2つが同じコミットに入る。

| ファイル | 中身 |
|---|---|
| `.rest-in-code/discarded.md` | 一覧。1つにつき1行で、名前、捨てた日、検索する語、削除コミットを書く |
| `.rest-in-code/discarded/<機能名>.md` | 経緯。何をしていたか、なぜ捨てたか、戻してよい条件を書く |

この一覧がなければ、復活の確認は働かない。
捨てた機能を本当に戻すときは、Claudeにそう伝えれば、一覧の行を消してからコミットする。

設定と記録は、どちらも`.rest-in-code/`に置く。
このフォルダーはコミットに入れる。

## 使うモデル

Sonnet以上のモデルで使う。
Haikuのような軽いモデルでは、残骸を見逃すことがある。

開発に使った2つの題材（残骸は9個と10個）で、同じ依頼を22回ずつ試した結果は次のとおり。

| モデル | 見逃した残骸（22回の合計） |
|---|---|
| Sonnet 5.5 | 0個 |
| Haiku 5.5 | 11個 |

軽いモデルで使うときは、報告のあとで、消した機能に関わる言葉を自分でも検索して確かめる。

## ライセンス

MITライセンスで公開している。
全文は[LICENSE](LICENSE)にある。
