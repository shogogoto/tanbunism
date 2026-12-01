"""本人の所有キーで絞った栞のDBアクセス。書き込みは利用側のtransaction内."""

from uuid import UUID, uuid4

from neomodel import adb

from .domain import BookmarkDraft, BookmarkFolder, BookmarkKind, FolderDraft


async def lock_owner(user_id: str) -> None:
    """同一ユーザーの栞変更を直列化し、二重登録や階層の競合を防ぐ."""
    await adb.cypher_query(
        # A constant write acquires the exclusive lock before reading properties.
        # Read/modify/write via coalesce() can deadlock during lock upgrades.
        "MATCH (u:User {uid:$owner}) SET u.bookmark_lock=true REMOVE u.bookmark_lock",
        {"owner": user_id},
    )


async def read_folders(owner: str) -> list[BookmarkFolder]:
    """本人のフォルダだけを読む."""
    rows, _ = await adb.cypher_query(
        "MATCH (f:BookmarkFolder {owner_id:$owner}) "
        "RETURN properties(f) ORDER BY f.name, f.uid",
        {"owner": owner},
    )
    return [
        BookmarkFolder(**{k: v for k, v in row[0].items() if k != "owner_id"})
        for row in rows
    ]


async def read_bookmarks(owner: str) -> list[dict]:
    """本人の栞だけを新しい順で読む."""
    rows, _ = await adb.cypher_query(
        "MATCH (b:Bookmark {owner_id:$owner}) "
        "RETURN properties(b) ORDER BY b.created DESC, b.uid",
        {"owner": owner},
    )
    return [{k: v for k, v in row[0].items() if k != "owner_id"} for row in rows]


async def save_bookmark(
    owner: str,
    kind: BookmarkKind,
    target: UUID,
    draft: BookmarkDraft,
) -> None:
    """同じ対象は一件だけ。再保存では作成日時とIDを維持する."""
    await adb.cypher_query(
        """MERGE (b:Bookmark {owner_id:$owner, kind:$kind, target_id:$target})
        ON CREATE SET b.uid=$uid, b.created=timestamp()
        SET b.note=$note, b.folder_id=$folder, b.updated=timestamp()
        WITH b MATCH (u:User {uid:$owner}) MERGE (b)-[:OWNED]->(u)""",
        {
            "owner": owner,
            "kind": kind.value,
            "target": target.hex,
            "uid": uuid4().hex,
            "note": draft.note,
            "folder": draft.folder_id.hex if draft.folder_id else None,
        },
    )


async def delete_bookmark(owner: str, kind: BookmarkKind, target: UUID) -> None:
    """対象が削除済みでも本人の栞は解除できる."""
    await adb.cypher_query(
        "MATCH (b:Bookmark {owner_id:$owner, kind:$kind, target_id:$target}) "
        "DETACH DELETE b",
        {"owner": owner, "kind": kind.value, "target": target.hex},
    )


async def save_folder(owner: str, uid: UUID, draft: FolderDraft) -> None:
    """所有者確認と階層検証の後でフォルダを保存する."""
    await adb.cypher_query(
        """MERGE (f:BookmarkFolder {owner_id:$owner, uid:$uid})
        SET f.name=$name, f.parent_id=$parent
        WITH f MATCH (u:User {uid:$owner}) MERGE (f)-[:OWNED]->(u)""",
        {
            "owner": owner,
            "uid": uid.hex,
            "name": draft.name,
            "parent": draft.parent_id.hex if draft.parent_id else None,
        },
    )


async def delete_folder(owner: str, uid: UUID) -> None:
    """中の栞は未分類へ、直接の子フォルダはルートへ戻す。中身は消さない."""
    await adb.cypher_query(
        "MATCH (b:Bookmark {owner_id:$owner, folder_id:$uid}) REMOVE b.folder_id",
        {"owner": owner, "uid": uid.hex},
    )
    await adb.cypher_query(
        "MATCH (f:BookmarkFolder {owner_id:$owner, parent_id:$uid}) REMOVE f.parent_id",
        {"owner": owner, "uid": uid.hex},
    )
    await adb.cypher_query(
        "MATCH (f:BookmarkFolder {owner_id:$owner, uid:$uid}) DETACH DELETE f",
        {"owner": owner, "uid": uid.hex},
    )
