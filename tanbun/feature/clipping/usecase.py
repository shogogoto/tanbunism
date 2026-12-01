"""所有確認、保存の冪等性と古い編集の拒否。書き込みの自動再送はしない."""

from hashlib import sha256
from uuid import UUID

from fastapi import HTTPException

from tanbun.config.transactions import atomic
from tanbun.feature.reconstruction.inspection import inspect_memo
from tanbun.feature.reconstruction.selection import verify_selection

from . import repo
from .domain import Clipping, ClippingUpdate, NewClipping
from .title import unique_title


def diagnostics(text: str) -> dict:
    """編集された本文も既存のパーサーで検査する."""
    errors = inspect_memo(text).errors
    return {"valid": not errors, "warnings": [issue.message for issue in errors]}


async def read(owner: str, uid: UUID) -> Clipping:
    """IDを知っていても他人の切り抜きは取得できない."""
    result = await repo.read_clipping(owner, uid.hex)
    if result is None:
        raise HTTPException(404, "切り抜きが見つかりません。")
    return result


async def create(owner: str, draft: NewClipping) -> Clipping:
    """保存時点の本文を保持する。同じ保存IDの再送は上書きしない."""
    async with atomic():
        await repo.lock_owner(owner)
        fingerprint = sha256(draft.model_dump_json().encode()).hexdigest()
        existing = await repo.read_clipping(owner, draft.uid.hex)
        if existing:
            if not await repo.matches_creation(owner, draft.uid.hex, fingerprint):
                raise HTTPException(
                    409,
                    "同じ保存IDの内容が異なります。切り抜き一覧を確認してください。",
                )
            return existing
        if await repo.uid_exists(draft.uid.hex):
            raise HTTPException(
                409,
                "保存IDが使われています。もう一度作成してください。",
            )
        current = await repo.list_clippings(owner)
        if len(current) >= 200:  # noqa: PLR2004
            raise HTTPException(422, "切り抜きの上限は200件です。")
        info = await verify_selection(draft.resource_id, draft.selected_ids)
        content = draft.model_dump()
        content["title"] = unique_title(draft.title, {c.title for c in current})
        saved = Clipping(
            **content,
            resource_name=info.resource.name,
            revision=1,
            created=0,
            updated=0,
            **diagnostics(draft.text),
        )
        await repo.create(owner, saved, fingerprint)
        return await read(owner, draft.uid)


async def update(owner: str, uid: UUID, draft: ClippingUpdate) -> Clipping:
    """選択の変更と本文スナップショットを同じrevisionで更新する."""
    async with atomic():
        await repo.lock_owner(owner)
        saved = await read(owner, uid)
        check_revision(saved, draft.revision)
        if draft.selected_ids is not None:
            await verify_selection(saved.resource_id, draft.selected_ids)
        content = draft.model_dump(exclude_unset=True, exclude={"revision"})
        if content.get("selected_ids") is None:
            content.pop("selected_ids", None)
        updated = saved.model_copy(
            update={
                **content,
                "revision": saved.revision + 1,
                **diagnostics(draft.text),
            },
        )
        await repo.update(owner, updated)
        return await read(owner, uid)


def check_revision(saved: Clipping, revision: int) -> None:
    """古い画面からの更新・削除を拒否する."""
    if saved.revision != revision:
        raise HTTPException(
            409,
            "別の画面で更新されています。編集内容をコピーしてから開き直してください。",
        )


async def delete(owner: str, uid: UUID, revision: int) -> None:
    """本人が確認したrevisionだけを削除する."""
    async with atomic():
        await repo.lock_owner(owner)
        saved = await read(owner, uid)
        check_revision(saved, revision)
        await repo.delete(owner, uid.hex)
