"""Articleの下書きと、元資料から独立した引用スナップショット."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_ARTICLE_TEXT = 100_000
MAX_SOURCES = 20


class SourceKind(StrEnum):
    """素材の取得元。Article本文の名前空間とは別のもの."""

    CLIPPING = "clipping"
    BOOKMARK = "bookmark"
    TERM = "term"


class SourceRef(BaseModel):
    """取得要求にはIDだけを渡し、本文やリンクはサーバーで取得する."""

    model_config = ConfigDict(extra="forbid")
    kind: SourceKind
    uid: UUID


class ArticleSource(SourceRef):
    """保存時点の引用。元のコンテンツの更新や削除には追従しない."""

    title: str
    text: str
    href: str
    resource_name: str
    resource_id: UUID | None = None


class ArticleContent(BaseModel):
    """構文エラーのある書きかけも保存できる."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=MAX_ARTICLE_TEXT)
    sources: list[SourceRef] = Field(default_factory=list, max_length=MAX_SOURCES)

    @field_validator("title")
    @classmethod
    def one_line_title(cls, value: str) -> str:
        """管理用タイトルは一行の空でない名前にする."""
        if not value.strip() or "\n" in value or "\r" in value:
            msg = "タイトルは一行で入力してください。"
            raise ValueError(msg)
        return value.strip()

    @field_validator("sources")
    @classmethod
    def unique_sources(cls, values: list[SourceRef]) -> list[SourceRef]:
        """同じ素材を二重登録しない。選択順は維持する."""
        if len({(value.kind, value.uid) for value in values}) != len(values):
            msg = "同じ素材が重複しています。"
            raise ValueError(msg)
        return values


class NewArticle(ArticleContent):
    """作成要求の再送による重複を防ぐクライアント生成ID."""

    uid: UUID


class ArticleUpdate(ArticleContent):
    """古い編集を新しい本文に被せないためのrevision."""

    revision: int = Field(ge=1)


class ArticleSummary(BaseModel):
    """一覧では本文・素材を取り出さない."""

    uid: UUID
    title: str
    revision: int
    created: int
    updated: int
    published_revision: int | None = None
    published_at: int | None = None


class Article(ArticleSummary):
    """本人の文章と、明示的に取り込んだ引用資料."""

    text: str
    sources: list[ArticleSource]


class PublicationRequest(BaseModel):
    """保存済みのどの版を公開・非公開にするかを明示する."""

    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class PublicArticleSummary(BaseModel):
    """公開時に明示した内容と公開プロフィールだけを返す."""

    uid: UUID
    title: str
    published_at: int
    author_name: str
    author_username: str | None = None


class PublicArticle(PublicArticleSummary):
    """下書き・素材から独立した、公開操作時点の本文."""

    text: str
