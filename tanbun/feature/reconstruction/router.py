"""単一リソースの書き出し。読み取りのみでDBやファイルは更新しない."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from tanbun.feature.entry.resource.repo.restore import restore_graph

from .domain import MAX_SELECTED, ReconstructedMemo, reconstruct
from .selection import verify_selection

router = APIRouter(tags=["reconstruction"])


class ReconstructionRequest(BaseModel):
    """本文や関係をクライアントから信用せず、同一Resource内のUUIDで指定する."""

    model_config = ConfigDict(extra="forbid")
    selected_ids: list[UUID] = Field(min_length=1, max_length=MAX_SELECTED)
    title: str = Field(default="読書メモ", min_length=1, max_length=120)
    include_title: bool = True
    include_headings: bool = False


@router.post("/resource/{resource_id}/reconstruction")
async def reconstruct_resource(
    resource_id: UUID,
    body: ReconstructionRequest,
    response: Response,
) -> ReconstructedMemo:
    """公開Resource詳細と同じ読み取り範囲で、選択した知識を再構成する."""
    response.headers["Cache-Control"] = "no-store"
    if not body.title.strip() or "\n" in body.title or "\r" in body.title:
        raise HTTPException(422, "タイトルは一行で入力してください。")
    await verify_selection(resource_id, body.selected_ids)
    graph, nodes, terms = await restore_graph(resource_id)
    try:
        return reconstruct(
            graph,
            nodes,
            terms,
            resource_id,
            body.selected_ids,
            title=body.title,
            include_title=body.include_title,
            include_headings=body.include_headings,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
