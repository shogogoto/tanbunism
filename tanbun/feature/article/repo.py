"""ArticleのDBアクセスは必ず所有者で絞る."""

import json

from neomodel import adb

from .domain import Article, ArticleSource, ArticleSummary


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
        "RETURN a{.uid,.title,.revision,.created,.updated} "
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
