"""公開版の固定・所有者限定操作・匿名アクセスの境界."""
# ruff: noqa: PLR2004

import asyncio
from uuid import uuid4

from tanbun.conftest import mark_async_test

from .test_router import clipping, owner


@mark_async_test()
async def test_publication_is_explicit_and_never_exposes_sources_or_drafts(ac):
    """下書き保存では公開版が変わらず、公開操作だけが内容を更新する."""
    user, headers, draft = await owner()
    source, _, _ = await clipping(ac, user, headers)
    draft |= {
        "text": "公開する考察",
        "sources": [{"kind": "clipping", "uid": source["uid"]}],
    }
    article = (await ac.post("/articles", headers=headers, json=draft)).json()
    path = f"/articles/{article['uid']}"
    public = f"/articles/public/{article['uid']}"
    assert (await ac.get(public)).status_code == 404
    assert (await ac.get("/articles/public")).json() == []

    result = await ac.post(path + "/publication", headers=headers, json={"revision": 1})
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["revision"] == result.json()["published_revision"] == 2
    published = await ac.get(public)
    assert published.status_code == 200, published.text
    assert published.headers["cache-control"] == "no-store"
    assert published.json()["text"] == draft["text"]
    assert set(published.json()) == {
        "uid",
        "title",
        "text",
        "published_at",
        "author_name",
        "author_username",
        "definitions",
        "imports",
    }
    assert user.email not in published.text
    [summary] = (await ac.get("/articles/public")).json()
    assert "text" not in summary
    [own_summary] = (await ac.get("/articles", headers=headers)).json()
    assert own_summary["published_revision"] == 2

    update = await ac.put(
        path,
        headers=headers,
        json={
            "title": "秘密の下書き",
            "text": "まだ見せない文章",
            "sources": draft["sources"],
            "revision": 2,
        },
    )
    assert update.status_code == 200, update.text
    assert (await ac.get(public)).json() == published.json()
    assert (await ac.get("/articles/public")).json() == [summary]
    stale = await ac.post(path + "/publication", headers=headers, json={"revision": 2})
    assert stale.status_code == 409
    changed = await ac.post(
        path + "/publication",
        headers=headers,
        json={"revision": 3},
    )
    assert changed.status_code == 200, changed.text
    assert (await ac.get(public)).json()["text"] == "まだ見せない文章"


@mark_async_test()
async def test_only_owner_can_publish_or_withdraw_and_withdrawal_hides_content(ac):
    """URLを知っても公開操作できず、取り下げで本文・一覧の両方から消える."""
    _, headers, draft = await owner()
    draft["text"] = "公開本文"
    article = (await ac.post("/articles", headers=headers, json=draft)).json()
    path = f"/articles/{article['uid']}"
    public = f"/articles/public/{article['uid']}"
    _, foreign, _ = await owner("foreign-publication@example.com")
    for auth, expected in [({}, 401), (foreign, 404)]:
        assert (
            await ac.post(path + "/publication", headers=auth, json={"revision": 1})
        ).status_code == expected
        assert (
            await ac.delete(path + "/publication?revision=1", headers=auth)
        ).status_code == expected
    assert (
        await ac.post(path + "/publication", headers=headers, json={"revision": 1})
    ).status_code == 200
    assert (await ac.get(path, headers=foreign)).status_code == 404
    assert (
        await ac.delete(path + "/publication?revision=1", headers=headers)
    ).status_code == 409
    withdrawn = await ac.delete(path + "/publication?revision=2", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["published_at"] is None
    assert withdrawn.json()["text"] == "公開本文"
    assert (await ac.get(public)).status_code == 404
    assert (await ac.get("/articles/public")).json() == []
    assert (await ac.get(path, headers=headers)).json()["revision"] == 3
    assert (
        await ac.post(path + "/publication", headers=headers, json={"revision": 3})
    ).status_code == 200
    assert (await ac.delete(path + "?revision=4", headers=headers)).status_code == 204
    assert (await ac.get(public)).status_code == 404


@mark_async_test()
async def test_publication_validation_and_concurrent_operations(ac):
    """空本文の公開は拒否し、保存と公開の競合では片方だけを成功させる."""
    _, headers, draft = await owner()
    article = (await ac.post("/articles", headers=headers, json=draft)).json()
    path = f"/articles/{article['uid']}"
    assert (
        await ac.post(path + "/publication", headers=headers, json={"revision": 1})
    ).status_code == 422
    assert (await ac.get(f"/articles/public/{uuid4()}")).status_code == 404
    assert (await ac.get("/articles/public?limit=101")).status_code == 422
    assert (await ac.get("/articles/public?offset=-1")).status_code == 422
    update = {"title": draft["title"], "text": "公開候補", "sources": [], "revision": 1}
    assert (await ac.put(path, headers=headers, json=update)).status_code == 200
    responses = await asyncio.gather(
        ac.post(path + "/publication", headers=headers, json={"revision": 2}),
        ac.put(path, headers=headers, json={**update, "revision": 2}),
    )
    assert sorted(response.status_code for response in responses) == [200, 409]


@mark_async_test()
async def test_public_index_pagination_and_inactive_author_are_safe(ac):
    """公開一覧はページ分割でき、無効化した著者の公開本文は返さない."""
    user, headers, draft = await owner()
    for number in range(2):
        saved = await ac.post(
            "/articles",
            headers=headers,
            json={
                **draft,
                "uid": str(uuid4()),
                "title": f"記事{number}",
                "text": "本文",
            },
        )
        uid = saved.json()["uid"]
        assert (
            await ac.post(
                f"/articles/{uid}/publication",
                headers=headers,
                json={"revision": 1},
            )
        ).status_code == 200
    first = (await ac.get("/articles/public?limit=1")).json()
    second = (await ac.get("/articles/public?limit=1&offset=1")).json()
    assert len(first) == len(second) == 1
    assert first[0]["uid"] != second[0]["uid"]
    user.is_active = False
    await user.save()
    assert (await ac.get("/articles/public")).json() == []
    assert (await ac.get(f"/articles/public/{uid}")).status_code == 404
