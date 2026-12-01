"""切り抜きは出典と選択IDを伴う、編集可能な本文スナップショット."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tanbun.feature.reconstruction.domain import MAX_SELECTED, MAX_TEXT_CHARS
from tanbun.feature.reconstruction.inline import memo_title


class ClippingContent(BaseModel):
    """保存できる本文。元Resourceへ書き戻すものではない."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    include_title: bool | None = None
    include_headings: bool | None = None

    @field_validator("title")
    @classmethod
    def valid_title(cls, value: str) -> str:
        """見出し記号は一つにし、複数行や空白だけの名前を拒否する."""
        if not value.strip() or "\n" in value or "\r" in value:
            msg = "タイトルは一行で入力してください。"
            raise ValueError(msg)
        return memo_title(value)


class NewClipping(ClippingContent):
    """クライアント生成IDを使い、通信失敗後の再保存でも二重登録しない."""

    uid: UUID
    resource_id: UUID
    selected_ids: list[UUID] = Field(min_length=1, max_length=MAX_SELECTED)


class ClippingUpdate(ClippingContent):
    """他の画面で更新された内容を古い草稿で上書きしない."""

    revision: int = Field(ge=1)
    selected_ids: list[UUID] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_SELECTED,
    )


class ClippingSummary(BaseModel):
    """一覧には大きな本文を含めない."""

    uid: UUID
    title: str
    resource_id: UUID
    resource_name: str
    revision: int
    created: int
    updated: int


class Clipping(ClippingSummary):
    """出典の更新・削除後にも保存時点の本文を読むことができる."""

    selected_ids: list[UUID]
    text: str
    valid: bool
    warnings: list[str]
    include_title: bool | None = None
    include_headings: bool | None = None
