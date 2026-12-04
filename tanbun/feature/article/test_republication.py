"""既存の公開記事も明示操作で出典メタデータを更新できる."""
# ruff: noqa: PLR2004

from tanbun.conftest import mark_async_test

from .test_router import owner


@mark_async_test()
async def test_unchanged_article_can_be_explicitly_republished_with_revision_check(ac):
    """保存し直さなくても公開を更新でき、同じrevisionの再送は拒否する."""
    _, headers, draft = await owner()
    article = (
        await ac.post("/articles", headers=headers, json={**draft, "text": "公開本文"})
    ).json()
    path = f"/articles/{article['uid']}/publication"
    for revision in (1, 2):
        response = await ac.post(path, headers=headers, json={"revision": revision})
        assert response.status_code == 200, response.text
        assert response.json()["published_revision"] == revision + 1
    assert (
        await ac.post(path, headers=headers, json={"revision": 2})
    ).status_code == 409
