"""常に所有者で限定した切り抜きのDBアクセス."""

from neomodel import adb

from .domain import Clipping, ClippingSummary


async def lock_owner(owner: str) -> None:
    """同一ユーザーの件数制限・revision比較・保存を直列化する."""
    await adb.cypher_query(
        "MATCH (u:User {uid:$owner}) SET u.clipping_lock=true REMOVE u.clipping_lock",
        {"owner": owner},
    )


async def list_clippings(owner: str) -> list[ClippingSummary]:
    """本文や選択IDをDBから取り出さず一覧にする."""
    rows, _ = await adb.cypher_query(
        "MATCH (c:Clipping {owner_id:$owner}) "
        "RETURN c{.uid,.title,.resource_id,.resource_name,.revision,.created,.updated} "
        "ORDER BY c.updated DESC, c.uid",
        {"owner": owner},
    )
    return [ClippingSummary(**row[0]) for row in rows]


async def read_clipping(owner: str, uid: str) -> Clipping | None:
    """本人の本文だけを読む。元Resourceの存在には依存しない."""
    rows, _ = await adb.cypher_query(
        "MATCH (c:Clipping {owner_id:$owner,uid:$uid}) RETURN properties(c)",
        {"owner": owner, "uid": uid},
    )
    return Clipping(**rows[0][0]) if rows else None


async def create(owner: str, clipping: Clipping, fingerprint: str) -> None:
    """検証済みの新しいスナップショットを保存する."""
    properties = clipping.model_dump(mode="json")
    properties["uid"] = clipping.uid.hex
    properties["resource_id"] = clipping.resource_id.hex
    properties["selected_ids"] = [uid.hex for uid in clipping.selected_ids]
    properties["request_fingerprint"] = fingerprint
    await adb.cypher_query(
        "CREATE (c:Clipping) SET c=$properties, c.owner_id=$owner, "
        "c.created=timestamp(), c.updated=timestamp() "
        "WITH c MATCH (u:User {uid:$owner}) CREATE (c)-[:OWNED]->(u)",
        {"owner": owner, "properties": properties},
    )


async def matches_creation(owner: str, uid: str, fingerprint: str) -> bool:
    """連番付与・本文編集後も、元の作成要求の再送だけを認める."""
    rows, _ = await adb.cypher_query(
        "MATCH (c:Clipping {owner_id:$owner,uid:$uid}) "
        "RETURN c.request_fingerprint=$fingerprint",
        {"owner": owner, "uid": uid, "fingerprint": fingerprint},
    )
    return bool(rows and rows[0][0])


async def uid_exists(uid: str) -> bool:
    """ID衝突で制約エラーを起こす前に拒否する。内容は取得しない."""
    rows, _ = await adb.cypher_query(
        "MATCH (c:Clipping {uid:$uid}) RETURN count(c)>0",
        {"uid": uid},
    )
    return rows[0][0]


async def update(owner: str, clipping: Clipping) -> None:
    """出典と作成日時を変えず、選択・出力設定・本文を同時に更新する."""
    await adb.cypher_query(
        "MATCH (c:Clipping {owner_id:$owner,uid:$uid}) "
        "SET c.title=$title,c.text=$text,c.valid=$valid,c.warnings=$warnings, "
        "c.selected_ids=$selected_ids,c.include_title=$include_title, "
        "c.include_headings=$include_headings,c.revision=$revision,c.updated=timestamp()",
        {
            "owner": owner,
            "uid": clipping.uid.hex,
            "title": clipping.title,
            "text": clipping.text,
            "valid": clipping.valid,
            "warnings": clipping.warnings,
            "revision": clipping.revision,
            "selected_ids": [uid.hex for uid in clipping.selected_ids],
            "include_title": clipping.include_title,
            "include_headings": clipping.include_headings,
        },
    )


async def delete(owner: str, uid: str) -> None:
    """元メモや他人のデータを消さず、指定した本人の切り抜きだけ削除する."""
    await adb.cypher_query(
        "MATCH (c:Clipping {owner_id:$owner,uid:$uid}) DETACH DELETE c",
        {"owner": owner, "uid": uid},
    )
