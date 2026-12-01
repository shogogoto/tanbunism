"""本人専用の栞API。キャッシュではなくDBを正とする."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from tanbun.feature.quiz.domain.domain import ReadableQuiz
from tanbun.feature.quiz.repo.restore import restore_quiz_sources
from tanbun.feature.user.router_util import ActiveUser

from . import usecase
from .domain import BookmarkDraft, BookmarkFeed, BookmarkKind, FolderDraft
from .targets import resolve_targets

router = APIRouter(prefix="/bookmarks", tags=["bookmarks"])


@router.get("")
async def list_bookmarks(user: ActiveUser, response: Response) -> BookmarkFeed:
    """本人の栞を取得する。共有ブラウザ等のHTTPキャッシュへ残さない."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.read_feed(user.uid)


@router.post("/folders")
async def create_folder(body: FolderDraft, user: ActiveUser) -> BookmarkFeed:
    """フォルダ作成."""
    return await usecase.put_folder(user.uid, body)


@router.put("/folders/{uid}")
async def edit_folder(uid: UUID, body: FolderDraft, user: ActiveUser) -> BookmarkFeed:
    """フォルダの名前・親を変更する."""
    return await usecase.put_folder(user.uid, body, uid)


@router.delete("/folders/{uid}")
async def delete_folder(uid: UUID, user: ActiveUser) -> BookmarkFeed:
    """中身を残してフォルダを削除する."""
    return await usecase.remove_folder(user.uid, uid)


@router.get("/quiz/{uid}")
async def read_bookmarked_quiz(
    uid: UUID,
    user: ActiveUser,
    response: Response,
) -> ReadableQuiz:
    """本人が保存した有効クイズを再表示する。学習登録や回答は変更しない."""
    response.headers["Cache-Control"] = "no-store"
    feed = await usecase.read_feed(user.uid)
    if not any(
        b.kind == BookmarkKind.QUIZ and b.target_id == uid for b in feed.bookmarks
    ):
        raise HTTPException(404, "ブックマークしたクイズが見つかりません。")
    if not await resolve_targets(BookmarkKind.QUIZ, [uid.hex]):
        raise HTTPException(404, "クイズを取得できません。")
    sources = await restore_quiz_sources([uid])
    if not sources:
        raise HTTPException(404, "クイズを取得できません。")
    return sources[0].to_readable()


@router.put("/{kind}/{target}")
async def save_bookmark(
    kind: BookmarkKind,
    target: UUID,
    body: BookmarkDraft,
    user: ActiveUser,
) -> BookmarkFeed:
    """保存・フォルダ移動・メモ更新."""
    return await usecase.put_bookmark(user.uid, kind, target, body)


@router.delete("/{kind}/{target}")
async def delete_bookmark(
    kind: BookmarkKind,
    target: UUID,
    user: ActiveUser,
) -> BookmarkFeed:
    """本人の栞を解除する."""
    return await usecase.remove_bookmark(user.uid, kind, target)
