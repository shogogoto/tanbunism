"""Articleの下書きと、元資料から独立した引用スナップショット."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_ARTICLE_TEXT = 100_000
MAX_SOURCES = 20


class ImportRef(BaseModel):
    """Article内の短い名前空間を、改名されても変わらないResource IDへ結ぶ."""

    model_config = ConfigDict(extra="forbid")
    alias: str = Field(pattern=r"^[A-Z]+$", max_length=8)
    resource_id: UUID


class ImportedDefinition(BaseModel):
    """明示的に参照した用語の定義だけを保持する."""

    name: str
    sentence_id: UUID
    text: str


class ArticleImport(ImportRef):
    """Resourceの名前空間と、記事が使っている定義の保存時点の内容."""

    resource_name: str
    definitions: list[ImportedDefinition] = Field(default_factory=list)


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
    imports: list[ImportRef] = Field(default_factory=list, max_length=100)

    @field_validator("imports")
    @classmethod
    def unique_import_aliases(cls, values: list[ImportRef]) -> list[ImportRef]:
        """同じ別名を異なる参照先へ二重に割り当てない."""
        if len({value.alias for value in values}) != len(values):
            msg = "importの別名が重複しています。"
            raise ValueError(msg)
        return values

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
    imports: list[ArticleImport] = Field(default_factory=list)


class PublicationRequest(BaseModel):
    """保存済みのどの版を公開・非公開にするかを明示する."""

    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    include_imported_definitions: bool = False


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
    imports: list[PublicImport] = Field(default_factory=list)
    definitions: list[PublicDefinition] = Field(default_factory=list)


class PublicImport(ImportRef):
    """公開時に固定する出典リンク。私有の定義や素材は含まない."""

    resource_name: str


class PublicArticleSearch(BaseModel):
    """公開版だけのページ分割された検索結果."""

    data: list[PublicArticleSummary]
    has_more: bool


class PublicDefinition(BaseModel):
    """著者が確認して公開した、参照用語の説明と出典名."""

    alias: str
    name: str
    text: str
    resource_name: str


class ArticleAnalysisContent(ArticleContent):
    """編集中の記事IDがあれば本人の保存済みimportも参照する."""

    article_id: UUID | None = None
