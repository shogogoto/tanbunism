"""Article補完用の、所有リソースに限定した軽量な用語取得."""

from uuid import UUID

from neomodel import adb
from pydantic import BaseModel

from tanbun.feature.repo.cypher import q_call_term_names
from tanbun.feature.repo.search_text import q_text_match

from .domain import ArticleSource, SourceKind


class TermCandidate(BaseModel):
    """用語名・短い定義・出典だけを返し、本文全体は読み込まない."""

    name: str
    sentence_id: UUID
    definition: str
    resource_id: UUID
    resource_name: str


OWN_RESOURCE = (
    "MATCH (r:Resource {uid:s.resource_uid})"
    "-[:PARENT*0..]->()-[:OWNED]->(:User {uid:$owner}) "
)


async def search_terms(
    owner: str,
    query: str,
    limit: int,
    resource_id: UUID | None = None,
) -> list[TermCandidate]:
    """名前の前方一致だけを調べ、統計・グラフ・件数集計は取得しない."""
    query = query.strip()
    if not query or not query.replace("{", "").replace("}", "").replace("`", ""):
        return []
    rows, _ = await adb.cypher_query(
        f"MATCH (t:Term) WHERE {q_text_match('t.val', '$query', 'STARTS WITH')} "
        "MATCH (t)<-[:ALIAS*0..]-(:Term)-[:DEF]->(s:Sentence) "
        + OWN_RESOURCE
        + "WHERE $resource IS NULL OR r.uid=$resource "
        + "WITH DISTINCT t.val AS name,s,r "
        "ORDER BY CASE WHEN name=$query THEN 0 ELSE 1 END,size(name),name,r.uid,s.uid "
        "LIMIT $limit "
        "RETURN name,s.uid,substring(s.val,0,240),r.uid,r.title",
        {
            "owner": owner,
            "query": query,
            "limit": limit,
            "resource": resource_id.hex if resource_id else None,
        },
    )
    return [
        TermCandidate(
            name=name,
            sentence_id=uid,
            definition=text,
            resource_id=rid,
            resource_name=title,
        )
        for name, uid, text, rid, title in rows
    ]


async def read_term_sources(owner: str, ids: list[str]) -> dict[UUID, ArticleSource]:
    """選んだ定義を所有確認して読み、Articleの保存済み素材として凍結する."""
    if not ids:
        return {}
    rows, _ = await adb.cypher_query(
        "MATCH (s:Sentence) WHERE s.uid IN $ids "
        + OWN_RESOURCE
        + q_call_term_names("s")
        + " WITH DISTINCT s,r,names WHERE size(names)>0 "
        "RETURN s.uid,s.val,[n IN names | n.val],r.uid,r.title",
        {"owner": owner, "ids": ids},
    )
    return {
        UUID(uid): ArticleSource(
            kind=SourceKind.TERM,
            uid=UUID(uid),
            title=", ".join(names),
            text=text,
            href=f"/tanbun/{uid}",
            resource_id=UUID(rid),
            resource_name=title,
        )
        for uid, text, names, rid, title in rows
    }
