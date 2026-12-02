"""ArticleのAPIは全て認証済み所有者に限定する."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from tanbun.feature.language_service.analysis import DocumentAnalysis, analyze
from tanbun.feature.user.router_util import ActiveUser

from . import repo, usecase
from .domain import (
    Article,
    ArticleContent,
    ArticleSource,
    ArticleSummary,
    ArticleUpdate,
    NewArticle,
    SourceRef,
)
from .sources import resolve_sources

router = APIRouter(prefix="/articles", tags=["articles"])


@router.get("")
async def list_articles(user: ActiveUser, response: Response) -> list[ArticleSummary]:
    """本人の下書き一覧を返す."""
    response.headers["Cache-Control"] = "no-store"
    return await repo.list_articles(user.uid.hex)


@router.post("/analysis")
async def analyze_article(
    body: ArticleContent,
    user: ActiveUser,
    response: Response,
) -> DocumentAnalysis:
    """自分の本文だけを既存の言語サービスで検査する。引用とは混ぜない."""
    response.headers["Cache-Control"] = "no-store"
    text = (
        body.text
        if body.text.lstrip().startswith("# ")
        else "# "
        + body.title
        + "\n"
        + "\n".join("  " + line for line in body.text.splitlines())
    )
    return analyze(text.rstrip("\r\n") + "\n")


@router.get("/{uid}")
async def read_article(uid: UUID, user: ActiveUser, response: Response) -> Article:
    """IDを知っていても他人の下書きは返さない."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.read(user.uid.hex, uid)


@router.post("/sources")
async def preview_source(
    body: SourceRef,
    user: ActiveUser,
    response: Response,
) -> ArticleSource:
    """素材の選択時も本人のIDだけを解決する。Articleの保存はしない."""
    response.headers["Cache-Control"] = "no-store"
    [source] = await resolve_sources(user.uid.hex, [body], [])
    return source


@router.post("")
async def create_article(
    body: NewArticle,
    user: ActiveUser,
    response: Response,
) -> Article:
    """空本文や構文が書きかけでも保存する."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.create(user.uid.hex, body)


@router.put("/{uid}")
async def update_article(
    uid: UUID,
    body: ArticleUpdate,
    user: ActiveUser,
    response: Response,
) -> Article:
    """本文・タイトル・引用資料を同じrevisionで更新する."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.update(user.uid.hex, uid, body)


@router.delete("/{uid}", status_code=204)
async def delete_article(
    uid: UUID,
    user: ActiveUser,
    revision: Annotated[int, Query(ge=1)],
) -> Response:
    """元のResource・引用資料は削除しない."""
    await usecase.delete(user.uid.hex, uid, revision)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
