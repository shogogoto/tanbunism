"""既存の公開コンテンツから、栞の表示と遷移先を一括で解決する."""

from uuid import UUID

from neomodel import adb

from .domain import BookmarkKind

_TARGETS = {
    BookmarkKind.RESOURCE: """
        MATCH (resource:Resource {uid: id})
        WHERE EXISTS { MATCH (resource)-[:OWNED|PARENT*1..50]->(owner:User)
                       WHERE owner.is_active = true }
        RETURN id, resource.title AS title
    """,
    BookmarkKind.TANBUN: """
        MATCH (sentence:Sentence {uid: id})
        MATCH (resource:Resource {uid: sentence.resource_uid})
        WHERE EXISTS { MATCH (resource)-[:OWNED|PARENT*1..50]->(owner:User)
                       WHERE owner.is_active = true }
        RETURN id, sentence.val AS title
    """,
    BookmarkKind.QUIZ: """
        MATCH (creator:User)-[:CREATE]->(quiz:Quiz {uid: id})
        MATCH (quiz)-[:QUIZ_TARGET]->(sentence:Sentence)
        MATCH (:Resource {uid: sentence.resource_uid})
        WHERE creator.is_active = true
          AND NOT EXISTS { MATCH (quiz)-[:BROKEN_BY]->() }
          AND (NOT quiz.quiz_type IN ['TERM2SENT', 'SENT2TERM']
               OR EXISTS { MATCH (:Term)-[:DEF]->(sentence) })
          AND NOT EXISTS {
              MATCH (quiz)-[:QUIZ_OPTION]->(option:Sentence)
              WHERE quiz.quiz_type IN ['TERM2SENT', 'SENT2TERM']
                AND NOT EXISTS { MATCH (:Term)-[:DEF]->(option) }
          }
        RETURN id, head(collect(sentence.val)) AS title
    """,
}


async def resolve_targets(kind: BookmarkKind, ids: list[str]) -> dict[str, str]:
    """対象種類ごとに一度だけ問い合わせる。リスト取得でN+1を作らない."""
    if not ids:
        return {}
    rows, _ = await adb.cypher_query(
        "UNWIND $ids AS id " + _TARGETS[kind],
        {"ids": ids},
    )
    return dict(rows)


def target_href(kind: BookmarkKind, target_id: UUID) -> str:
    """リンク先は利用者の自由入力を使わず、既存画面だけに制限する."""
    if kind == BookmarkKind.QUIZ:
        return f"/bookmarks?quiz={target_id}"
    return f"/{kind.value}/{target_id}"
