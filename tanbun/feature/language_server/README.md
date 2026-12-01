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
現在行の「用語の埋め込み補完」Code Actionを提供する。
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

定義名・行頭メタデータ・見出し・コメント・既存の埋め込み・引用用語は変更しない。
未完の `{…` やbacktick内も保護する。採用する候補に現在ファイル内の再定義があれば、
その行の編集を全て中止して警告する。無関係な重複や、最長一致で採用されない
短い候補の重複は妨げない。開いている文書はディスクより未保存の内容を優先する。
辞書は要求時に現在のバッファから構築し、永続キャッシュはまだ持たない。
定義ジャンプ・参照検索・renameのworkspace検索範囲は変更しない。

## 共通言語サービス

診断、補完、定義検索の本体は`language_service`に置き、LSPはそのadapterとして扱う。
Web editorも`/language/analysis`、`/language/completion`、`/language/definition`、
`/language/references`、`/language/embedding-completion`から同じ処理を利用でき、
これらのendpointはNeo4jに依存しない。HTTPの埋め込み補完は他の文書APIと同じく
渡した文書内の辞書を使い、`edits`と`warning`を非保存で返す。

埋め込み補完の本体は `language_service/embedding.py`。
`build_term_dictionary(documents)` で定義位置を保持した辞書を先に作り、
`complete_embeddings(text, line, dictionary)` で現在行を処理する。
LSP/Web固有の文字位置変換や表示処理はadapterが担当する。
`language_service`と`language_server`のテストはDBなしで実行できる。
