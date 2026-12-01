"""切り抜きの一覧・保存・編集・削除は全て本人専用."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from tanbun.feature.user.router_util import ActiveUser

from . import repo, usecase
from .domain import Clipping, ClippingSummary, ClippingUpdate, NewClipping

router = APIRouter(prefix="/clippings", tags=["clippings"])


@router.get("")
async def list_clippings(user: ActiveUser, response: Response) -> list[ClippingSummary]:
    """一覧に本文を含めない."""
    response.headers["Cache-Control"] = "no-store"
    return await repo.list_clippings(user.uid.hex)


@router.get("/{uid}")
async def read_clipping(uid: UUID, user: ActiveUser, response: Response) -> Clipping:
    """保存時点の内容を取得する."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.read(user.uid.hex, uid)


@router.post("")
async def create_clipping(
    body: NewClipping,
    user: ActiveUser,
    response: Response,
) -> Clipping:
    """保存IDを使って二重登録を防ぐ."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.create(user.uid.hex, body)


@router.put("/{uid}")
async def update_clipping(
    uid: UUID,
    body: ClippingUpdate,
    user: ActiveUser,
    response: Response,
) -> Clipping:
    """本文とタイトルを更新する."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.update(user.uid.hex, uid, body)


@router.delete("/{uid}", status_code=204)
async def delete_clipping(
    uid: UUID,
    user: ActiveUser,
    revision: Annotated[int, Query(ge=1)],
) -> Response:
    """元の読書メモは残して、本人の切り抜きだけ削除する."""
    await usecase.delete(user.uid.hex, uid, revision)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
