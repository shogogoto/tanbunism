# Tanbun Language Server

Tanbunの読書メモをパースし、構文エラーと意味エラーをLSP diagnosticsとして返す。
Neo4jやWeb APIには依存しない。

## 起動

```console
tb lsp
```

Language Server Protocolの標準入出力通信なので、通常は直接実行せずエディタから起動する。

## Neovim

```lua
vim.filetype.add({ extension = { tb = "tanbun", kn = "tanbun" } })

vim.api.nvim_create_autocmd("FileType", {
  pattern = "tanbun",
  callback = function()
    vim.lsp.start({
      name = "tanbun",
      cmd = { "tb", "lsp" },
      root_dir = vim.fs.root(0, { ".git" }) or vim.fn.getcwd(),
    })
  end,
})
```

現時点ではdiagnostics、文書内用語のcompletion、definition、references、rename、
現在行の「用語の埋め込み補完」「関係を保って順番を反転」Code Actionを提供する。
`{...}`の用語埋め込みとbacktickのquotermで、用語名・同義名・aliasを補完できる。
行頭（インデント可）の`@`では、`author`（著者）、`published`（第一出版日）、
`url`（出典URL）を補完できる。選択すると`@author `のように値の前の空白まで挿入する。
同じ参照上でNeovimの`gd`などを実行すると、まず同一文書、次にworkspace内の
`.tb`/`.kn`ファイルから用語定義を探して移動できる。定義移動はNeo4jやWeb APIに
依存しない。
用語の定義または参照上でNeovimの`gr`相当のreferences操作を実行すると、
用語埋め込みと引用用語をworkspace全体から探す。検索後には種類別件数と所要時間を
通知する。定義移動でも検索件数と所要時間を通知する。
標準LSPのreferences応答にはグループ見出しがないため、LSPでは種類順に連続して返す。
Web APIでは種類ごとのグループ構造を返す。

用語名・同義名・alias、またはその参照上で`vim.lsp.buf.rename()`を実行すると、
workspace内の`.tb`/`.kn`にある同じ表記の定義と参照をまとめて変更できる。
`prepareRename`で対象範囲と現在の名前を返し、`rename`で標準の`WorkspaceEdit`を返す。
ファイルをサーバーから直接保存せず、未保存のバッファ内容を優先して編集案を作る。
括弧・引用符・周囲の空白・平文・見出し・メタデータ・コメントは維持する。
同義名やaliasは、選択した表記だけを変更する。同じ表記の再定義はすべて対象になる。
複合用語に埋め込まれた用語を変更すると、派生する複合用語名への参照も追従する。
複合用語全体の構造を書き換えるrename、未定義参照、構文を壊す名前、既存名への衝突は拒否する。
起動時と文書のopen・save時に、解析状態、所要時間、行数、用語数、ノード数、関係数をクライアントへ通知する。
Quick Fix、アップロードは後続機能とする。

## 用語の埋め込み補完

現在行で `vim.lsp.buf.code_action()` を実行し、「用語の埋め込み補完」を選択する。
現在ファイル内の用語名・同義名・aliasだけを辞書にし、平文を左から照合する。
別ファイルの用語は候補にも重複判定にも含めず、workspaceの走査はしない。
同じ開始位置では最長の用語を優先し、一行分の編集案をまとめて返す。
例えば `長期記憶から作動記憶へ` を `{長期記憶}から{作動記憶}へ` にする。
選択範囲が複数行でも対象は開始行のみ。サーバーからは保存せず、通常のUndoが使える。

定義名の内部も対象にする。`記憶`が定義済みなら、`長期記憶: 説明`を
`長期{記憶}: 説明`へ補完できる。宣言自身の名前・同義名・aliasは、
その定義名の中へ埋め込まない。aliasの宣言部分も変更しない。
行頭メタデータ・見出し・コメント・既存の埋め込み・引用用語は変更しない。
未完の `{…` やbacktick内も保護する。採用する候補に現在ファイル内の再定義があれば、
その行の編集を全て中止して警告する。無関係な重複や、最長一致で採用されない
短い候補の重複は妨げない。開いている文書はディスクより未保存の内容を優先する。
辞書は要求時に現在のバッファから構築し、永続キャッシュはまだ持たない。
定義ジャンプ・参照検索・renameのworkspace検索範囲は変更しない。

### ファイル全体を一覧で確認する (Neovim)

一度、付属のLuaモジュールを読み込む。利用者のNeovim設定はサーバーから変更しない。
パスは自分のcheckoutまたはインストール先に合わせる。

```lua
local review = dofile("/path/to/tanbunism/tanbun/feature/language_server/neovim/embedding.lua")
review.setup()
```

更新後のLSPを再起動し、対象ファイルで `:TanbunEmbeddingReview` を実行する。
全行を調べ、変更後の行をチェック付きのfloating一覧で表示する。
適用可能な行は最初から全選択し、重複定義で適用できない行は `!` と理由を表示する。

- `Space`: カーソル行の適用ON/OFF
- `a`: 全選択、`n`: 全解除 (適用不能な行は選択できない)
- `Enter`: 選択した行だけをまとめて適用
- `q` / `Esc`: 変更せず閉じる

適用しても保存はしない。通常のUndoでまとめて戻せる。
元バッファが変更・削除されていたり、読み取り専用なら適用しない。
一覧を開いた後に編集した場合は、候補を取り直す。

Code Actionメニューにも全行確認を表示したい場合は、LSPの起動設定に
`capabilities = review.capabilities()` を追加してLSPを再起動する。
既存のcapabilitiesがある場合は `experimental.tanbunEmbeddingReview = true` を追加する。
このフラグがないクライアントには、専用UIを必要とするCode Actionを表示しない。
コマンド `:TanbunEmbeddingReview` だけを使う場合はこの設定は不要。

候補は標準の `workspace/executeCommand` (`tanbun.previewEmbeddings`, 引数 `[uri]`)
で、未保存文書のversion・行ごとのbefore/after・編集案・警告として取得する。
Luaは選択と表示だけを担当し、用語の照合ルールは持たない。

## 関係を保って順番を反転

親の単文、またはその直下の関係行で `vim.lsp.buf.code_action()` を実行し、
「関係を保って順番を反転: …」を選択する。
例えば次のメモを、帰結の向きと日時の所属を保ったまま入れ替える。

```text
  ライプニッツ的理想: 証拠に関する規則で論争を解決
    -> 帰納論理: 不一致は証拠が足りないだけ
      when. 193X ~ 195X
```

```text
  帰納論理: 不一致は証拠が足りないだけ
    when. 193X ~ 195X
    <- ライプニッツ的理想: 証拠に関する規則で論争を解決
```

`->` / `<-`、`ex.` / `xe.`を入れ替える。`<->`と`~=`は同じ記号を維持する。
両側に付いた補足・日時・別の関係も、それぞれ元の単文に付いたまま移動する。
親に複数の直接の関係があれば、親行では関係先ごとに候補を出し、関係行ではその一つだけ扱う。
本文中の矢印は対象にしない。親自身も関係行である連鎖の中間や、逆記号のない
`ref.` / `by.` / `where.`、継続行・タブインデント・構文が不完全なブロックは扱わない。
別の箇所が書きかけでも、対象ブロックだけで構文を確認する。
単文内容と意味的な関係は維持するが、表示構造であるBELOW / SIBLINGは変わる。
選択範囲があっても開始行を基準にする。保存せずWorkspaceEditを返すため、通常のUndoで戻せる。
対応クライアントには文書versionを付け、古いバッファへの適用を防ぐ。
LSP更新後はサーバーを再起動する。

変形の本体は `language_service/relation_reversal.py` にあり、LSPは複数行の位置と
UTF-16等の文字単位の変換だけを担当する。Web UIやHTTP endpointは追加しない。

## 共通言語サービス

診断、補完、定義検索の本体は`language_service`に置き、LSPはそのadapterとして扱う。
Web editorも`/language/analysis`、`/language/completion`、`/language/definition`、
`/language/references`、`/language/embedding-completion`から同じ処理を利用でき、
これらのendpointはNeo4jに依存しない。HTTPの埋め込み補完は他の文書APIと同じく
渡した文書内の辞書を使い、`edits`と`warning`を非保存で返す。
`POST /language/embedding-preview` は `text` から全行の候補一覧を返す。
Webでも同じ行単位の確認画面を作れる (今回Web側のUIは変更していない)。

埋め込み補完の本体は `language_service/embedding.py`。
`build_term_dictionary(documents)` で定義位置を保持した辞書を先に作り、
`complete_embeddings(text, line, dictionary)` で現在行を処理する。
`preview_document_embeddings(text)` は辞書と最長一致用索引を一度だけ作り、
同じ照合処理で全行を走査する。補完対象のない行は一覧に含めない。
LSP/Web固有の文字位置変換や表示処理はadapterが担当する。
`language_service`と`language_server`のテストはDBなしで実行できる。
Neovimがある環境ではheadless実機で選択・適用・中止・Undo・古い候補の拒否も
検証する。Neovimのない環境ではこの実機テスト1件だけをskipする。
