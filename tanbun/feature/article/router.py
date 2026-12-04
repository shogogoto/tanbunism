"""Articleの編集は所有者限定、公開版の読み取りだけを匿名に開放する."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from tanbun.feature.language_service.analysis import DocumentAnalysis
from tanbun.feature.user.router_util import ActiveUser

from . import repo, usecase
from .domain import (
    Article,
    ArticleAnalysisContent,
    ArticleSource,
    ArticleSummary,
    ArticleUpdate,
    NewArticle,
    PublicArticle,
    PublicArticleSearch,
    PublicArticleSummary,
    PublicationRequest,
    SourceRef,
)
from .imports import analyze_imported_article, resolve_imports
from .sources import resolve_sources
from .terms import TermCandidate, search_terms

router = APIRouter(prefix="/articles", tags=["articles"])


@router.get("/terms")
async def term_candidates(
    user: ActiveUser,
    response: Response,
    q: Annotated[str, Query(min_length=1, max_length=128)],
    limit: Annotated[int, Query(ge=1, le=20)] = 12,
    resource_id: UUID | None = None,
) -> list[TermCandidate]:
    """本人の用語名だけを補完検索する。全文解析や書き込みはしない."""
    response.headers["Cache-Control"] = "no-store"
    return await search_terms(user.uid.hex, q, limit, resource_id)


@router.get("/public")
async def list_public_articles(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[PublicArticleSummary]:
    """ログイン不要の公開記事一覧。取り下げをキャッシュに残さない."""
    response.headers["Cache-Control"] = "no-store"
    return await repo.list_public(limit, offset)


@router.get("/public/search")
async def search_public_articles(
    response: Response,
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> PublicArticleSearch:
    """匿名でも公開記事を検索できる。私有の下書きは検索しない."""
    response.headers["Cache-Control"] = "no-store"
    return await repo.search_public(q, limit, offset)


@router.get("/public/{uid}")
async def read_public_article(uid: UUID, response: Response) -> PublicArticle:
    """存在しない記事と非公開記事を同じ404として扱う."""
    response.headers["Cache-Control"] = "no-store"
    article = await repo.read_public(uid.hex)
    if article is None:
        raise HTTPException(
            404,
            "公開記事が見つかりません。",
            headers={"Cache-Control": "no-store"},
        )
    return article


@router.get("")
async def list_articles(user: ActiveUser, response: Response) -> list[ArticleSummary]:
    """本人の下書き一覧を返す."""
    response.headers["Cache-Control"] = "no-store"
    return await repo.list_articles(user.uid.hex)


@router.post("/analysis")
async def analyze_article(
    body: ArticleAnalysisContent,
    user: ActiveUser,
    response: Response,
) -> DocumentAnalysis:
    """自分の本文だけを既存の言語サービスで検査する。引用とは混ぜない."""
    response.headers["Cache-Control"] = "no-store"
    saved = (
        await usecase.read(user.uid.hex, body.article_id) if body.article_id else None
    )
    imports, issues = await resolve_imports(
        user.uid.hex,
        body.text,
        body.imports,
        saved.imports if saved else [],
    )
    return analyze_imported_article(body.title, body.text, imports, issues)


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


@router.post("/{uid}/publication")
async def publish_article(
    uid: UUID,
    body: PublicationRequest,
    user: ActiveUser,
    response: Response,
) -> Article:
    """本人が保存済みの本文を明示的に公開する."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.set_publication(
        user.uid.hex,
        uid,
        body.revision,
        publish=True,
        include_imported_definitions=body.include_imported_definitions,
    )


@router.delete("/{uid}/publication")
async def unpublish_article(
    uid: UUID,
    user: ActiveUser,
    response: Response,
    revision: Annotated[int, Query(ge=1)],
) -> Article:
    """公開URLを取り下げる。下書きは削除しない."""
    response.headers["Cache-Control"] = "no-store"
    return await usecase.set_publication(user.uid.hex, uid, revision, publish=False)
