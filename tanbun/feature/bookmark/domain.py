"""ブックマーク・フォルダの保存形式と階層の検証."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BookmarkKind(StrEnum):
    """栞を付けられる既存コンテンツ."""

    QUIZ = "quiz"
    TANBUN = "tanbun"
    RESOURCE = "resource"


class BookmarkDraft(BaseModel):
    """登録・移動・メモ編集。未分類はfolder_id=null."""

    model_config = ConfigDict(extra="forbid")
    folder_id: UUID | None = None
    note: str = Field(default="", max_length=2000)


class FolderDraft(BaseModel):
    """フォルダの名前・親をまとめて変更する."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    parent_id: UUID | None = None


class BookmarkFolder(FolderDraft):
    """保存されたフォルダ."""

    uid: UUID


class Bookmark(BookmarkDraft):
    """DB上の栞と、その都度解決した元コンテンツの情報."""

    uid: UUID
    kind: BookmarkKind
    target_id: UUID
    created: int
    updated: int
    title: str
    href: str | None
    available: bool


class BookmarkFeed(BaseModel):
    """本人のフォルダと栞だけを返す."""

    folders: list[BookmarkFolder]
    bookmarks: list[Bookmark]


def validate_folders(folders: list[BookmarkFolder]) -> None:
    """親の存在・循環・過剰な深さを検証する."""
    parents = {folder.uid: folder.parent_id for folder in folders}
    for folder in folders:
        seen = {folder.uid}
        parent = folder.parent_id
        while parent is not None:
            if parent not in parents:
                msg = "親フォルダが見つかりません。"
                raise ValueError(msg)
            if parent in seen:
                msg = "フォルダを自分自身や子孫の中には移動できません。"
                raise ValueError(msg)
            seen.add(parent)
            if len(seen) > 20:  # noqa: PLR2004
                msg = "フォルダの階層は20段までです。"
                raise ValueError(msg)
            parent = parents[parent]
