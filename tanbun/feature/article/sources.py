"""本人の切り抜き・栞から出典付き素材を取得する境界."""

from fastapi import HTTPException
from neomodel import adb

from tanbun.feature.bookmark import usecase as bookmark_usecase
from tanbun.feature.bookmark.domain import BookmarkKind
from tanbun.feature.clipping import usecase as clipping_usecase

from .domain import ArticleSource, SourceKind, SourceRef


async def resolve_sources(
    owner: str,
    refs: list[SourceRef],
    saved: list[ArticleSource],
) -> list[ArticleSource]:
    """既にある素材は凍結し、新しく追加するIDだけを所有確認して取得する."""
    previous = {(source.kind, source.uid): source for source in saved}
    new_bookmarks = [
        ref
        for ref in refs
        if ref.kind == SourceKind.BOOKMARK and (ref.kind, ref.uid) not in previous
    ]
    feed = await bookmark_usecase.read_feed(owner) if new_bookmarks else None
    bookmarks = {bookmark.uid: bookmark for bookmark in feed.bookmarks} if feed else {}
    sentence_ids = [
        bookmark.target_id.hex
        for bookmark in bookmarks.values()
        if bookmark.kind == BookmarkKind.TANBUN
        and bookmark.uid in {ref.uid for ref in new_bookmarks}
    ]
    resources = {}
    if sentence_ids:
        rows, _ = await adb.cypher_query(
            "MATCH (s:Sentence) WHERE s.uid IN $ids "
            "MATCH (r:Resource {uid:s.resource_uid}) RETURN s.uid,r.uid,r.title",
            {"ids": sentence_ids},
        )
        resources = {row[0]: (row[1], row[2]) for row in rows}
    result = []
    for ref in refs:
        if (source := previous.get((ref.kind, ref.uid))) is not None:
            result.append(source)
        elif ref.kind == SourceKind.CLIPPING:
            clipping = await clipping_usecase.read(owner, ref.uid)
            result.append(
                ArticleSource(
                    **ref.model_dump(),
                    title=clipping.title,
                    text=clipping.text,
                    href=f"/resource/{clipping.resource_id}",
                    resource_name=clipping.resource_name,
                    resource_id=clipping.resource_id,
                ),
            )
        else:
            bookmark = bookmarks.get(ref.uid)
            if bookmark is None or not bookmark.available or not bookmark.href:
                raise HTTPException(404, "追加できるブックマークが見つかりません。")
            # 単文は引用本文として保持する。他は内容を捏造せず参照リンクにする。
            resource_id = None
            resource_name = "クイズ"
            if bookmark.kind == BookmarkKind.RESOURCE:
                resource_id, resource_name = bookmark.target_id, bookmark.title
            elif bookmark.kind == BookmarkKind.TANBUN:
                resource_id, resource_name = resources.get(
                    bookmark.target_id.hex,
                    (None, "単文"),
                )
            result.append(
                ArticleSource(
                    **ref.model_dump(),
                    title=bookmark.title,
                    text=bookmark.title if bookmark.kind == BookmarkKind.TANBUN else "",
                    href=bookmark.href,
                    resource_name=resource_name,
                    resource_id=resource_id,
                ),
            )
    if sum(len(source.text) for source in result) > 500_000:  # noqa: PLR2004
        raise HTTPException(
            422,
            "引用する素材の本文が大きすぎます。素材を減らしてください。",
        )
    return result
