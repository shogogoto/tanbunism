# Article

本人の文章と、出典付きの引用・参照資料を分けて保存する。
完成記事だけでなく、知識を組み立てる途中の作業場として使う。

- `domain.py`: Article・素材ID・保存済み素材の境界、入力上限。
- `sources.py`: 本人の切り抜き・ブックマークから素材を取得するadapter。
- `repo.py`: 所有者限定のDBアクセス。引用はJSONのスナップショット。
- `usecase.py`: 所有確認、作成要求の冪等性、revision、transaction。
- `router.py`: 編集・公開操作はActiveUserが必要。公開版の読み取りだけは匿名で利用可能。HTTPキャッシュはno-store。

本文が空・構文エラーでも下書き保存できる。`POST /articles/analysis`は
既存のlanguage_serviceで自分の本文だけを読み取り専用で検査する。
引用の用語を本文へ暗黙に持ち込まず、引用と考察を同じグラフへ混ぜない。

`POST /articles/sources`は保存前の素材確認。保存要求には`kind`と`uid`だけを渡し、
タイトル・本文・リンクの捏造は拒否する。新規素材はArticle保存時に取得し、
その後は元の切り抜き・栞の変更や削除があっても保存済みの内容を維持する。
切り抜きは本文と出典、単文の栞は本文、Resource・クイズの栞は参照リンクを保持する。
Resourceの全本文やクイズの選択肢を取得したかのようには表示しない。

件数は所有者ごとに200件、素材は20件、本文は10万字、引用本文合計は50万字まで。
同じ作成IDと要求の明示的な再送は同じArticleを返す。更新・削除はrevisionが必要。
書き込みを自動再試行しない。Article削除で元の資料・学習履歴は消さない。

機能外の接続点はAPI router登録とschema label登録のみ。
通常のスキーマ導入手順でArticleのID制約・owner_idインデックスを導入する。
本番DBへの下書き投入やスキーマ導入を開発時に勝手に実行しない。

`POST /articles/{uid}/publication`で保存済みのタイトル・本文を公開版へコピーする。
`DELETE /articles/{uid}/publication?revision=...`で取り下げる。どちらも所有者ロックと
revisionで競合を検知し、版番号を進める。下書き保存は公開版を変更しない。
素材・Resource・切り抜き・ブックマークは自動公開しない。引用を見せたい場合は、
著者が本文に含めた内容を公開確認画面で確認する。

`GET /articles/public`はlimit/offset付きの公開記事一覧、`GET /articles/public/{uid}`は
公開本文。公開プロフィールの表示名・username以外の所有者情報は返さない。
非公開・不存在・取り下げ・削除済みの記事は同じ404。アカウント無効化後は公開しない。
公開用クエリで許可した項目だけを選び、下書き取得を流用しない。
新しいlabel・制約は追加せず、既存Articleの追加プロパティとして公開版を保存する。

未実装: `@import`・alias付き用語参照、複数Resourceのグラフ統合、名寄せ、
SNS・コメント・共同編集。既存パーサーの構文は変更しない。

検証: `poetry run pytest -q -x --tb=short tanbun/feature/article`
（既存Composeのテスト用Neo4jを使用。）
