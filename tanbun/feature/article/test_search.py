"""記事検索は公開スナップショットだけを返す."""
# ruff: noqa: PLR2004

from uuid import uuid4

from tanbun.conftest import mark_async_test

from .test_router import owner


@mark_async_test()
async def test_public_search_matches_title_body_markers_and_excludes_private_edits(ac):
    """本文の埋め込みをまたいで検索し、後で書いた私有の本文は漏らさない."""
    _, headers, draft = await owner()
    ids = []
    for title, text, publish in [
        ("Markdown記事", "{必然}的にP", True),
        ("別の記事", "Markdownを読む", True),
        ("秘密のMarkdown", "秘密の下書き", False),
    ]:
        article = (
            await ac.post(
                "/articles",
                headers=headers,
                json={**draft, "uid": str(uuid4()), "title": title, "text": text},
            )
        ).json()
        if publish:
            ids.append(article["uid"])
            assert (
                await ac.post(
                    f"/articles/{article['uid']}/publication",
                    headers=headers,
                    json={"revision": 1},
                )
            ).status_code == 200
    response = await ac.get("/articles/public/search?q=mArKdOwN&limit=1")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["has_more"]
    first = response.json()["data"][0]
    second = (
        await ac.get("/articles/public/search?q=markdown&limit=1&offset=1")
    ).json()
    assert not second["has_more"]
    assert first["uid"] != second["data"][0]["uid"]
    assert "text" not in first
    assert "imports" not in first
    assert (await ac.get("/articles/public/search?q=必然的にP")).json()["data"][0][
        "uid"
    ] == ids[0]
    assert (await ac.get("/articles/public/search?q=秘密")).json()["data"] == []
    update = await ac.put(
        f"/articles/{ids[0]}",
        headers=headers,
        json={"title": "隠したタイトル", "text": "秘密の追記", "revision": 2},
    )
    assert update.status_code == 200, update.text
    assert (await ac.get("/articles/public/search?q=秘密")).json()["data"] == []
    assert len((await ac.get("/articles/public/search?q=markdown")).json()["data"]) == 2
    assert (
        await ac.delete(f"/articles/{ids[0]}/publication?revision=3", headers=headers)
    ).status_code == 200
    assert len((await ac.get("/articles/public/search?q=markdown")).json()["data"]) == 1
    for query in ["limit=101", "offset=-1", "q=" + "x" * 201]:
        assert (await ac.get("/articles/public/search?" + query)).status_code == 422
