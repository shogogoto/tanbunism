"""下書きは所有者で絞り、公開版は明示的な公開プロパティだけから取得する."""

import json

from neomodel import adb

from tanbun.feature.repo.search_text import q_text_match

from .domain import (
    Article,
    ArticleImport,
    ArticleSource,
    ArticleSummary,
    PublicArticle,
    PublicArticleSearch,
    PublicArticleSummary,
    PublicDefinition,
    PublicImport,
)


async def lock_owner(owner: str) -> None:
    """同一所有者の件数・作成ID・revisionの検査と保存を直列化する."""
    await adb.cypher_query(
        "MATCH (u:User {uid:$owner}) SET u.article_lock=true REMOVE u.article_lock",
        {"owner": owner},
    )


async def list_articles(owner: str) -> list[ArticleSummary]:
    """素材や大きな本文を取得せず一覧にする."""
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article {owner_id:$owner}) "
        "RETURN a{.uid,.title,.revision,.created,.updated,"
        ".published_revision,.published_at} "
        "ORDER BY a.updated DESC,a.uid",
        {"owner": owner},
    )
    return [ArticleSummary(**row[0]) for row in rows]


async def read(owner: str, uid: str) -> Article | None:
    """他人の下書きはIDを知っていても取得できない."""
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article {owner_id:$owner,uid:$uid}) RETURN properties(a)",
        {"owner": owner, "uid": uid},
    )
    if not rows:
        return None
    data = rows[0][0]
    data["sources"] = [
        ArticleSource(**item) for item in json.loads(data["sources_json"])
    ]
    data["imports"] = [
        ArticleImport(**item) for item in json.loads(data.get("imports_json", "[]"))
    ]
    return Article(**data)


async def creation_state(owner: str, uid: str, fingerprint: str) -> tuple[bool, bool]:
    """ID衝突と本人による同じ作成要求の再送を区別する."""
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article {uid:$uid}) "
        "RETURN a.owner_id=$owner AND a.request_fingerprint=$fingerprint",
        {"owner": owner, "uid": uid, "fingerprint": fingerprint},
    )
    return bool(rows), bool(rows and rows[0][0])


async def save(owner: str, article: Article, fingerprint: str | None = None) -> None:
    """呼び出し側のtransaction内で検証済みデータだけを保存する."""
    properties = {
        "title": article.title,
        "text": article.text,
        "revision": article.revision,
        "imports_json": json.dumps(
            [item.model_dump(mode="json") for item in article.imports],
            ensure_ascii=False,
        ),
        "sources_json": json.dumps(
            [source.model_dump(mode="json") for source in article.sources],
            ensure_ascii=False,
        ),
    }
    if fingerprint is not None:
        properties["request_fingerprint"] = fingerprint
        await adb.cypher_query(
            "CREATE (a:Article {uid:$uid,owner_id:$owner,created:timestamp()}) "
            "SET a += $properties,a.updated=timestamp() "
            "WITH a MATCH (u:User {uid:$owner}) CREATE (a)-[:OWNED]->(u)",
            {"owner": owner, "uid": article.uid.hex, "properties": properties},
        )
    else:
        await adb.cypher_query(
            "MATCH (a:Article {owner_id:$owner,uid:$uid}) "
            "SET a += $properties,a.updated=timestamp()",
            {"owner": owner, "uid": article.uid.hex, "properties": properties},
        )


async def delete(owner: str, uid: str) -> None:
    """元資料・学習情報には触れない."""
    await adb.cypher_query(
        "MATCH (a:Article {owner_id:$owner,uid:$uid}) DETACH DELETE a",
        {"owner": owner, "uid": uid},
    )


async def publish(
    owner: str,
    uid: str,
    definitions: list[PublicDefinition],
    imports: list[PublicImport],
) -> None:
    """保存済みの本文のみを公開版へコピーする。素材は含めない."""
    await adb.cypher_query(
        "MATCH (a:Article {owner_id:$owner,uid:$uid}) "
        "SET a.published_title=a.title,a.published_text=a.text,"
        "a.published_revision=a.revision+1,a.revision=a.revision+1,"
        "a.published_definitions_json=$definitions,"
        "a.published_imports_json=$imports,"
        "a.published_at=timestamp(),a.updated=timestamp()",
        {
            "owner": owner,
            "uid": uid,
            "imports": json.dumps(
                [item.model_dump(mode="json") for item in imports],
                ensure_ascii=False,
            ),
            "definitions": json.dumps(
                [definition.model_dump() for definition in definitions],
                ensure_ascii=False,
            ),
        },
    )


async def unpublish(owner: str, uid: str) -> None:
    """下書きは残し、公開版だけを取り下げる."""
    await adb.cypher_query(
        "MATCH (a:Article {owner_id:$owner,uid:$uid}) "
        "SET a.revision=a.revision+1,a.updated=timestamp() "
        "REMOVE a.published_title,a.published_text,a.published_revision,"
        "a.published_at,a.published_definitions_json,a.published_imports_json",
        {"owner": owner, "uid": uid},
    )


def public_projection(*, with_text: bool) -> str:
    """公開レスポンスは許可した項目だけで構成する."""
    text = (
        ",text:a.published_text,definitions_json:a.published_definitions_json"
        ",imports_json:a.published_imports_json"
        if with_text
        else ""
    )
    return (
        "a{.uid,title:a.published_title,.published_at,"
        "author_name:coalesce(u.display_name,u.username,'Tanbunismユーザー'),"
        f"author_username:u.username{text}}}"
    )


async def list_public(limit: int = 50, offset: int = 0) -> list[PublicArticleSummary]:
    """公開済みの記事のみを新しい順で返す."""
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article)-[:OWNED]->(u:User {is_active:true}) "
        "WHERE a.published_at IS NOT NULL "
        f"RETURN {public_projection(with_text=False)} "
        "ORDER BY a.published_at DESC,a.uid SKIP $offset LIMIT $limit",
        {"offset": offset, "limit": limit},
    )
    return [PublicArticleSummary(**row[0]) for row in rows]


async def read_public(uid: str) -> PublicArticle | None:
    """所有者向け取得を流用せず、公開版だけを読む."""
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article {uid:$uid})-[:OWNED]->(u:User {is_active:true}) "
        "WHERE a.published_at IS NOT NULL "
        f"RETURN {public_projection(with_text=True)}",
        {"uid": uid},
    )
    if not rows:
        return None
    data = rows[0][0]
    data["definitions"] = json.loads(data.pop("definitions_json") or "[]")
    data["imports"] = json.loads(data.pop("imports_json") or "[]")
    return PublicArticle(**data)


async def search_public(query: str, limit: int, offset: int) -> PublicArticleSearch:
    """下書きや引用を検索せず、公開本文とタイトルだけを照合する."""
    title = q_text_match("toLower(a.published_title)", "toLower($q)")
    text = q_text_match("toLower(a.published_text)", "toLower($q)")
    rows, _ = await adb.cypher_query(
        "MATCH (a:Article)-[:OWNED]->(u:User {is_active:true}) "
        f"WHERE a.published_at IS NOT NULL AND ({title} OR {text}) "
        f"RETURN {public_projection(with_text=False)} "
        "ORDER BY a.published_at DESC,a.uid SKIP $offset LIMIT $limit",
        {"q": query.strip(), "offset": offset, "limit": limit + 1},
    )
    return PublicArticleSearch(
        data=[PublicArticleSummary(**row[0]) for row in rows[:limit]],
        has_more=len(rows) > limit,
    )
