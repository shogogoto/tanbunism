"""Articleの下書き・所有者分離・引用の凍結・競合検知をDB込みで確認する."""
# ruff: noqa: PLR2004

import asyncio
from uuid import uuid4

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.resource.repo.restore import restore_graph
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.user.testing import aauth_header, aregister


async def owner(email="article@example.com"):
    """本人の認証情報と下書き要求を作る."""
    user = await aregister(email)
    headers = await aauth_header(user.email)
    draft = {"uid": str(uuid4()), "title": "考えかけの文章", "text": "", "sources": []}
    return user, headers, draft


async def clipping(ac, user, headers):
    """出典を持つ本人の切り抜きを保存する."""
    _, resource = await save_text(user.uid, "# 元の本\n  知識を組み立てる\n")
    _, nodes, _ = await restore_graph(resource.uid)
    sentence_id = next(
        uid for uid, node in nodes.items() if str(node) == "知識を組み立てる"
    )
    response = await ac.post(
        "/clippings",
        headers=headers,
        json={
            "uid": str(uuid4()),
            "resource_id": str(resource.uid),
            "selected_ids": [str(sentence_id)],
            "title": "引用したい部分",
            "text": "知識を組み立てる\n",
        },
    )
    assert response.status_code == 200, response.text
    return response.json(), sentence_id, resource.uid


@mark_async_test()
async def test_private_draft_crud_invalid_syntax_and_read_only_analysis(ac):
    """空・書きかけも保存でき、検査では書き込まない。一覧は小さく保つ."""
    _, headers, draft = await owner()
    response = await ac.post("/articles", headers=headers, json=draft)
    assert response.status_code == 200, response.text
    article = response.json()
    assert not article["text"]
    assert article["revision"] == 1
    assert response.headers["cache-control"] == "no-store"
    [summary] = (await ac.get("/articles", headers=headers)).json()
    assert "text" not in summary
    assert "sources" not in summary
    path = f"/articles/{article['uid']}"
    assert (await ac.get(path, headers=headers)).json() == article
    update = {
        "title": "自分の考え",
        "text": "未定義の{概念}\n",
        "sources": [],
        "revision": 1,
    }
    response = await ac.put(path, headers=headers, json=update)
    assert response.status_code == 200, response.text
    assert response.json()["revision"] == 2
    analysis = await ac.post(
        "/articles/analysis",
        headers=headers,
        json={k: v for k, v in update.items() if k != "revision"},
    )
    assert analysis.status_code == 200, analysis.text
    assert analysis.json()["diagnostics"]
    assert (await ac.get(path, headers=headers)).json()["revision"] == 2
    assert (await ac.delete(path + "?revision=1", headers=headers)).status_code == 409
    assert (await ac.delete(path + "?revision=2", headers=headers)).status_code == 204
    assert (await ac.get(path, headers=headers)).status_code == 404


@mark_async_test()
async def test_owner_isolation_and_cannot_forge_sources_or_publication(ac):
    """他人の下書きや引用を読めず、入力から公開・owner・リンクを捏造できない."""
    user, headers, draft = await owner()
    source, _, _ = await clipping(ac, user, headers)
    ref = {"kind": "clipping", "uid": source["uid"]}
    saved = (
        await ac.post("/articles", headers=headers, json={**draft, "sources": [ref]})
    ).json()
    _, foreign, other_draft = await owner("article-other@example.com")
    path = f"/articles/{saved['uid']}"
    assert (await ac.get("/articles", headers=foreign)).json() == []
    assert (await ac.get(path, headers=foreign)).status_code == 404
    assert (
        await ac.put(
            path,
            headers=foreign,
            json={"title": "盗む", "text": "", "sources": [], "revision": 1},
        )
    ).status_code == 404
    assert (await ac.delete(path + "?revision=1", headers=foreign)).status_code == 404
    assert (
        await ac.post("/articles/sources", headers=foreign, json=ref)
    ).status_code == 404
    assert (
        await ac.post(
            "/articles",
            headers=foreign,
            json={**other_draft, "sources": [ref]},
        )
    ).status_code == 404
    assert (
        await ac.post(
            "/articles",
            headers=headers,
            json={**draft, "uid": str(uuid4()), "public": True},
        )
    ).status_code == 422
    assert (
        await ac.post(
            "/articles",
            headers=headers,
            json={
                **draft,
                "uid": str(uuid4()),
                "sources": [{**ref, "href": "javascript:alert(1)"}],
            },
        )
    ).status_code == 422
    assert (await ac.get(path, headers=headers)).json() == saved


@mark_async_test()
async def test_quote_snapshot_survives_source_edit_and_deletion(ac):
    """資料の本文・出典は凍結し、以降の本文編集でも再取得しない."""
    user, headers, draft = await owner()
    source, _, _ = await clipping(ac, user, headers)
    ref = {"kind": "clipping", "uid": source["uid"]}
    preview = await ac.post("/articles/sources", headers=headers, json=ref)
    assert preview.status_code == 200, preview.text
    assert (await ac.get("/articles", headers=headers)).json() == []
    saved = (
        await ac.post("/articles", headers=headers, json={**draft, "sources": [ref]})
    ).json()
    quote = saved["sources"][0]
    assert quote["text"] == source["text"]
    assert quote["resource_name"] == "# 元の本"
    assert quote["href"].startswith("/resource/")
    changed = await ac.put(
        f"/clippings/{source['uid']}",
        headers=headers,
        json={"title": "出典を編集", "text": "変化した引用\n", "revision": 1},
    )
    assert changed.status_code == 200
    assert (
        await ac.delete(f"/clippings/{source['uid']}?revision=2", headers=headers)
    ).status_code == 204
    path = f"/articles/{saved['uid']}"
    assert (await ac.get(path, headers=headers)).json()["sources"] == [quote]
    update = await ac.put(
        path,
        headers=headers,
        json={
            "title": draft["title"],
            "text": "自分の考察",
            "sources": [ref],
            "revision": 1,
        },
    )
    assert update.status_code == 200, update.text
    assert update.json()["sources"] == [quote]


@mark_async_test()
async def test_bookmarks_can_be_added_only_by_owner_and_snapshot_is_retained(ac):
    """単文は引用、Resourceは参照リンク。削除後も保存済みArticleは保持する."""
    user, headers, draft = await owner()
    _, sentence_id, resource_id = await clipping(ac, user, headers)
    feed = await ac.put(f"/bookmarks/tanbun/{sentence_id}", headers=headers, json={})
    sentence = feed.json()["bookmarks"][0]
    feed = await ac.put(f"/bookmarks/resource/{resource_id}", headers=headers, json={})
    resource = next(
        item for item in feed.json()["bookmarks"] if item["kind"] == "resource"
    )
    refs = [{"kind": "bookmark", "uid": item["uid"]} for item in [sentence, resource]]
    saved = await ac.post("/articles", headers=headers, json={**draft, "sources": refs})
    assert saved.status_code == 200, saved.text
    quotes = saved.json()["sources"]
    assert quotes[0]["text"] == "知識を組み立てる"
    assert quotes[0]["resource_name"] == "# 元の本"
    assert not quotes[1]["text"]
    assert quotes[1]["href"].startswith("/resource/")
    _, foreign, other_draft = await owner("bookmark-foreign@example.com")
    assert (
        await ac.post(
            "/articles",
            headers=foreign,
            json={**other_draft, "sources": refs},
        )
    ).status_code == 404
    await ac.delete(f"/bookmarks/tanbun/{sentence_id}", headers=headers)
    path = f"/articles/{saved.json()['uid']}"
    assert (await ac.get(path, headers=headers)).json()["sources"] == quotes


@mark_async_test()
async def test_concurrent_creations_are_idempotent_and_stale_updates_conflict(ac):
    """応答消失後の再送で増殖せず、同じrevisionの同時更新は一つだけ成功する."""
    _, headers, draft = await owner()
    responses = await asyncio.gather(
        *(ac.post("/articles", headers=headers, json=draft) for _ in range(3)),
    )
    assert all(response.status_code == 200 for response in responses)
    assert len((await ac.get("/articles", headers=headers)).json()) == 1
    path = f"/articles/{responses[0].json()['uid']}"
    update = {"title": "編集済み", "text": "本文", "sources": [], "revision": 1}
    changes = await asyncio.gather(
        *(ac.put(path, headers=headers, json=update) for _ in range(2)),
    )
    assert sorted(response.status_code for response in changes) == [200, 409]
    retry = await ac.post("/articles", headers=headers, json=draft)
    assert retry.json()["revision"] == 2
    assert retry.json()["text"] == "本文"
    assert (
        await ac.post("/articles", headers=headers, json={**draft, "text": "別の要求"})
    ).status_code == 409


@mark_async_test()
async def test_auth_validation_and_no_duplicate_sources(ac):
    """未認証アクセス・過大入力・重複・未知のフィールドを拒否する."""
    _, headers, draft = await owner()
    assert (await ac.get("/articles")).status_code == 401
    assert (await ac.post("/articles", json=draft)).status_code == 401
    assert (
        await ac.post("/articles/analysis", json={"title": "題", "text": ""})
    ).status_code == 401
    for patch in [
        {"title": " "},
        {"title": "複数\n行"},
        {"text": "a" * 100001},
        {"owner_id": str(uuid4())},
    ]:
        assert (
            await ac.post("/articles", headers=headers, json={**draft, **patch})
        ).status_code == 422
    ref = {"kind": "clipping", "uid": str(uuid4())}
    assert (
        await ac.post(
            "/articles",
            headers=headers,
            json={**draft, "sources": [ref, ref]},
        )
    ).status_code == 422
    assert (await ac.get("/articles", headers=headers)).json() == []
