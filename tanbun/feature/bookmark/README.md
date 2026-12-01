# Bookmarks

本人だけが閲覧・編集できる、クイズ・単文・リソースの栞。
ブラウザのキャッシュではなくNeo4jを保存先とする。Articleや公開共有は含まない。

- `domain.py`: 入出力、フォルダの循環・深さ制限。
- `targets.py`: 既存の公開対象の検証、最新の表示名とリンクの一括解決。
- `repo.py`: 所有者で限定したDBアクセス。
- `usecase.py`: 所有確認、件数制限、トランザクション。
- `router.py`: `ActiveUser`を必須とするHTTP境界。

同一ユーザーの更新をUserノードのロックで直列化し、同じ対象の二重保存と
同時移動によるフォルダ循環を防ぐ。フォルダ削除では栞・メモを消さず未分類に戻し、
直接の子フォルダは最上位へ移動する。元コンテンツが消えても栞とメモは保持する。
クイズの表示は学習登録や回答履歴を変更しない。

機能外の接続点は`tanbun.api`のrouter登録と`tanbun.config.schema`のlabel登録。
デプロイ時は既存のスキーマ導入手順（`poetry run python -m tanbun.config.schema`）で
Bookmark/BookmarkFolderのID制約と所有者インデックスを導入する。
通常の一覧取得時にDDLやデータ移行は実行しない。

検証: `poetry run pytest -q --tb=short tanbun/feature/bookmark`
（Composeのテスト用Neo4jを使う。）
