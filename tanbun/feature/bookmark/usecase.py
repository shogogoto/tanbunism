"""栞の所有者・元コンテンツ・フォルダ階層を検証してから保存する."""

from uuid import UUID, uuid4

from fastapi import HTTPException

from tanbun.config.transactions import atomic
from tanbun.feature.domain.types import UUIDy, to_uuid

from . import repo
from .domain import (
    Bookmark,
    BookmarkDraft,
    BookmarkFeed,
    BookmarkFolder,
    BookmarkKind,
    FolderDraft,
    validate_folders,
)
from .targets import resolve_targets, target_href


async def read_feed(user_id: UUIDy) -> BookmarkFeed:
    """元コンテンツが消えても栞とメモは残し、表示だけを取得不能にする."""
    owner = to_uuid(user_id).hex
    saved = await repo.read_bookmarks(owner)
    titles = {}
    for kind in BookmarkKind:
        ids = [item["target_id"] for item in saved if item["kind"] == kind.value]
        titles[kind] = await resolve_targets(kind, ids)
    bookmarks = []
    for item in saved:
        kind = BookmarkKind(item["kind"])
        title = titles[kind].get(item["target_id"])
        bookmarks.append(
            Bookmark(
                **item,
                title=title or "元のコンテンツを取得できません",
                available=title is not None,
                href=target_href(kind, UUID(item["target_id"]))
                if title is not None
                else None,
            ),
        )
    return BookmarkFeed(folders=await repo.read_folders(owner), bookmarks=bookmarks)


async def put_bookmark(
    user_id: UUIDy,
    kind: BookmarkKind,
    target: UUID,
    draft: BookmarkDraft,
) -> BookmarkFeed:
    """本人のフォルダと存在する公開対象だけを登録する."""
    owner = to_uuid(user_id).hex
    async with atomic():
        await repo.lock_owner(owner)
        folders = await repo.read_folders(owner)
        if draft.folder_id is not None and draft.folder_id not in {
            f.uid for f in folders
        }:
            raise HTTPException(404, "フォルダが見つかりません。")
        existing = await repo.read_bookmarks(owner)
        is_saved = any(
            b["kind"] == kind.value and b["target_id"] == target.hex for b in existing
        )
        if not is_saved and not await resolve_targets(kind, [target.hex]):
            raise HTTPException(404, "保存できるコンテンツが見つかりません。")
        if not is_saved and len(existing) >= 10000:  # noqa: PLR2004
            raise HTTPException(422, "ブックマークの上限は10000件です。")
        await repo.save_bookmark(owner, kind, target, draft)
        return await read_feed(user_id)


async def remove_bookmark(
    user_id: UUIDy,
    kind: BookmarkKind,
    target: UUID,
) -> BookmarkFeed:
    """解除は冪等で、他人の所有情報には触れない."""
    async with atomic():
        owner = to_uuid(user_id).hex
        await repo.lock_owner(owner)
        await repo.delete_bookmark(owner, kind, target)
        return await read_feed(user_id)


async def put_folder(
    user_id: UUIDy,
    draft: FolderDraft,
    uid: UUID | None = None,
) -> BookmarkFeed:
    """親を同じ所有者内に制限し、同時移動による循環も防ぐ."""
    async with atomic():
        owner = to_uuid(user_id).hex
        await repo.lock_owner(owner)
        folders = await repo.read_folders(owner)
        if uid is not None and uid not in {f.uid for f in folders}:
            raise HTTPException(404, "フォルダが見つかりません。")
        if uid is None and len(folders) >= 200:  # noqa: PLR2004
            raise HTTPException(422, "フォルダの上限は200件です。")
        uid = uid or uuid4()
        updated = BookmarkFolder(uid=uid, **draft.model_dump())
        try:
            validate_folders([f for f in folders if f.uid != uid] + [updated])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        await repo.save_folder(owner, uid, draft)
        return await read_feed(user_id)


async def remove_folder(user_id: UUIDy, uid: UUID) -> BookmarkFeed:
    """フォルダ削除は内容を未分類へ退避する."""
    async with atomic():
        owner = to_uuid(user_id).hex
        await repo.lock_owner(owner)
        await repo.delete_folder(owner, uid)
        return await read_feed(user_id)
