"""非公開下書きの所有確認・競合検知・作成の冪等性."""

from hashlib import sha256
from uuid import UUID

from fastapi import HTTPException

from tanbun.config.transactions import atomic

from . import repo
from .domain import Article, ArticleUpdate, NewArticle, PublicDefinition, PublicImport
from .imports import resolve_imports
from .sources import resolve_sources


async def read(owner: str, uid: UUID) -> Article:
    """保存済みの本人の下書きを取得する."""
    article = await repo.read(owner, uid.hex)
    if article is None:
        raise HTTPException(404, "Articleが見つかりません。")
    return article


async def create(owner: str, draft: NewArticle) -> Article:
    """同じ作成IDの再送は編集後も現在のArticleを返し、本文を戻さない."""
    async with atomic():
        await repo.lock_owner(owner)
        fingerprint = sha256(draft.model_dump_json().encode()).hexdigest()
        exists, matches = await repo.creation_state(owner, draft.uid.hex, fingerprint)
        if exists:
            if not matches:
                raise HTTPException(
                    409,
                    "保存IDが使われています。Article一覧を確認してください。",
                )
            return await read(owner, draft.uid)
        if len(await repo.list_articles(owner)) >= 200:  # noqa: PLR2004
            raise HTTPException(422, "Articleの上限は200件です。")
        imports, _issues = await resolve_imports(owner, draft.text, draft.imports, [])
        article = Article(
            **draft.model_dump(exclude={"sources", "imports"}),
            sources=await resolve_sources(owner, draft.sources, []),
            imports=imports,
            revision=1,
            created=0,
            updated=0,
        )
        await repo.save(owner, article, fingerprint)
        return await read(owner, article.uid)


def check_revision(article: Article, revision: int) -> None:
    """別タブや端末からの更新を古い草稿で上書きしない."""
    if article.revision != revision:
        raise HTTPException(
            409,
            "別の画面で更新されています。本文をコピーしてから開き直してください。",
        )


async def update(owner: str, uid: UUID, draft: ArticleUpdate) -> Article:
    """既存の引用は出典が消えても保持し、新規引用だけを確認する."""
    async with atomic():
        await repo.lock_owner(owner)
        article = await read(owner, uid)
        check_revision(article, draft.revision)
        imports, _issues = await resolve_imports(
            owner,
            draft.text,
            draft.imports,
            article.imports,
        )
        updated = article.model_copy(
            update={
                "title": draft.title,
                "text": draft.text,
                "sources": await resolve_sources(owner, draft.sources, article.sources),
                "imports": imports,
                "revision": article.revision + 1,
            },
        )
        await repo.save(owner, updated)
        return await read(owner, uid)


async def delete(owner: str, uid: UUID, revision: int) -> None:
    """確認したrevisionだけを削除する."""
    async with atomic():
        await repo.lock_owner(owner)
        article = await read(owner, uid)
        check_revision(article, revision)
        await repo.delete(owner, uid.hex)


async def set_publication(
    owner: str,
    uid: UUID,
    revision: int,
    *,
    publish: bool,
    include_imported_definitions: bool = False,
) -> Article:
    """保存・公開・取り下げを同じ所有者ロックとrevisionで直列化する."""
    async with atomic():
        await repo.lock_owner(owner)
        article = await read(owner, uid)
        check_revision(article, revision)
        if publish:
            if not article.text.strip():
                raise HTTPException(422, "本文を入力して保存してから公開してください。")
            definitions = (
                [
                    PublicDefinition(
                        alias=item.alias,
                        name=definition.name,
                        text=definition.text,
                        resource_name=item.resource_name,
                    )
                    for item in article.imports
                    for definition in item.definitions
                ]
                if include_imported_definitions
                else []
            )
            imports = [
                PublicImport(
                    alias=item.alias,
                    resource_id=item.resource_id,
                    resource_name=item.resource_name,
                )
                for item in article.imports
            ]
            await repo.publish(owner, uid.hex, definitions, imports)
        elif article.published_at is not None:
            await repo.unpublish(owner, uid.hex)
        return await read(owner, uid)
