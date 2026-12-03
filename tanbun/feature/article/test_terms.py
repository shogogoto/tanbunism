"""用語名だけの軽量補完と定義の所有者分離."""
# ruff: noqa: PLR2004

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.resource.usecase import save_text

from .test_router import owner


@mark_async_test()
async def test_term_completion_scopes_to_owned_resources_and_limits_results(ac):
    """用語・別名のみを前方一致で検索し、他人のResourceは候補にしない."""
    user, headers, _ = await owner()
    await save_text(
        user.uid,
        "# 自分の本\n  用語, 用の別名: 定義の本文\n  用語2: 別の定義\n",
    )
    foreign, other_headers, _ = await owner("term-foreign@example.com")
    await save_text(foreign.uid, "# 他人の秘密\n  用語: 他人の定義\n")
    result = await ac.get("/articles/terms", headers=headers, params={"q": "用"})
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert {row["name"] for row in result.json()} == {"用語", "用の別名", "用語2"}
    assert {row["resource_name"] for row in result.json()} == {"# 自分の本"}
    limited = await ac.get(
        "/articles/terms",
        headers=headers,
        params={"q": "用", "limit": 1},
    )
    assert len(limited.json()) == 1
    assert (await ac.get("/articles/terms", params={"q": "用"})).status_code == 401
    assert (
        await ac.get("/articles/terms", headers=headers, params={"q": " "})
    ).json() == []
    assert (
        await ac.get(
            "/articles/terms",
            headers=headers,
            params={"q": "用", "limit": 21},
        )
    ).status_code == 422
    [candidate] = [row for row in result.json() if row["name"] == "用語"]
    ref = {"kind": "term", "uid": candidate["sentence_id"]}
    assert (
        await ac.post("/articles/sources", headers=other_headers, json=ref)
    ).status_code == 404
    source = await ac.post("/articles/sources", headers=headers, json=ref)
    assert source.status_code == 200, source.text
    assert source.json()["text"] == "定義の本文"
    assert "用語" in source.json()["title"]


@mark_async_test()
async def test_term_sources_are_saved_as_snapshots_and_not_published_implicitly(ac):
    """選択した定義は下書きに保存するが、公開版へ自動で含めない."""
    user, headers, draft = await owner()
    _, resource = await save_text(user.uid, "# 出典\n  概念: 公開しない定義\n")
    [candidate] = (
        await ac.get("/articles/terms", headers=headers, params={"q": "概念"})
    ).json()
    ref = {"kind": "term", "uid": candidate["sentence_id"]}
    saved = await ac.post(
        "/articles",
        headers=headers,
        json={**draft, "text": "{概念}について考える", "sources": [ref]},
    )
    assert saved.status_code == 200, saved.text
    article = saved.json()
    assert article["sources"][0]["resource_id"].replace("-", "") == resource.uid.hex
    assert (
        await ac.post(
            f"/articles/{article['uid']}/publication",
            headers=headers,
            json={"revision": 1},
        )
    ).status_code == 200
    public = await ac.get(f"/articles/public/{article['uid']}")
    assert "公開しない定義" not in public.text
    assert "sources" not in public.json()
