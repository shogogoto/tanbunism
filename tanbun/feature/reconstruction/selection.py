"""Resourceに属する選択IDの検証を、プレビューと保存で共有する."""

from uuid import UUID

from fastapi import HTTPException
from neomodel import adb

from tanbun.feature.entry.namespace import fetch_info_by_resource_uid


async def verify_selection(resource_id: UUID, selected: list[UUID]):
    """公開Resourceを読み取り、外部の単文が混入していないことを確認する."""
    info = await fetch_info_by_resource_uid(resource_id)
    rows, _ = await adb.cypher_query(
        "MATCH (s:Sentence {resource_uid:$resource}) WHERE s.uid IN $selected "
        "RETURN count(DISTINCT s)",
        {"resource": resource_id.hex, "selected": [uid.hex for uid in selected]},
    )
    if rows[0][0] != len(set(selected)):
        raise HTTPException(422, "このリソース内の単文だけを選択してください。")
    return info
