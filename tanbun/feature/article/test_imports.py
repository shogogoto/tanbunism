"""Articleのimportと名前空間の解決をDB込みで検証する."""
# ruff: noqa: PLR2004

from uuid import uuid4

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.tanbun.label import LSentence

from .test_router import owner


@mark_async_test()
async def test_handwritten_import_is_bound_by_unique_owned_title(ac):
    """手入力も使え、最初の保存でResource IDを確定する."""
    user, headers, draft = await owner()
    _, resource = await save_text(user.uid, "# 手入力の本\n  概念: 定義\n")
    text = '@import "手入力の本" as Z\n{Z.概念}'
    result = await ac.post(
        "/articles/analysis",
        headers=headers,
        json={"title": "題", "text": text},
    )
    assert result.status_code == 200, result.text
    assert not result.json()["diagnostics"]
    saved = await ac.post("/articles", headers=headers, json={**draft, "text": text})
    assert saved.status_code == 200, saved.text
    assert (
        saved.json()["imports"][0]["resource_id"].replace("-", "") == resource.uid.hex
    )
    assert saved.json()["imports"][0]["alias"] == "Z"


@mark_async_test()
async def test_import_resolves_names_separately_and_survives_save(ac):
    """同名用語を別名で区別し、定義の本文を再帰的に取り込まず名前解決する."""
    user, headers, draft = await owner()
    _, first = await save_text(user.uid, "# 一冊目\n  概念, 概念の別名: 最初の定義\n")
    _, second = await save_text(
        user.uid,
        "# 二冊目\n  概念: 別の定義\n  不要な用語: 公開しない内容\n",
    )
    scoped = await ac.get(
        "/articles/terms",
        headers=headers,
        params={"q": "概", "resource_id": str(second.uid)},
    )
    assert {row["resource_id"].replace("-", "") for row in scoped.json()} == {
        second.uid.hex,
    }
    content = {
        "title": "考察",
        "sources": [],
        "text": (
            '@import "一冊目" as A\n@import "二冊目" as B\n'
            "\n主題: {A.概念}と{B.概念}\n  -> `A.概念の別名`"
        ),
        "imports": [
            {"alias": "A", "resource_id": str(first.uid)},
            {"alias": "B", "resource_id": str(second.uid)},
        ],
    }
    analysis = await ac.post("/articles/analysis", headers=headers, json=content)
    assert analysis.status_code == 200, analysis.text
    assert not analysis.json()["diagnostics"], analysis.text
    saved = await ac.post("/articles", headers=headers, json={**draft, **content})
    assert saved.status_code == 200, saved.text
    article = saved.json()
    assert {item["alias"] for item in article["imports"]} == {"A", "B"}
    assert article["imports"][1]["definitions"][0]["text"] == "別の定義"
    assert "不要な用語" not in saved.text
    assert (
        await ac.get(f"/articles/{article['uid']}", headers=headers)
    ).json() == article
    frozen = article["imports"][0]["definitions"][0]
    node = await LSentence.nodes.get(uid=frozen["sentence_id"].replace("-", ""))
    node.val = "元のResourceで定義を書き換えた"
    await node.save()
    again = await ac.post(
        "/articles/analysis",
        headers=headers,
        json={**content, "article_id": article["uid"]},
    )
    assert again.status_code == 200, again.text
    assert not again.json()["diagnostics"], again.text
    updated = await ac.put(
        f"/articles/{article['uid']}",
        headers=headers,
        json={**content, "revision": 1},
    )
    assert (
        updated.json()["imports"][0]["definitions"]
        == article["imports"][0]["definitions"]
    )


@mark_async_test()
async def test_missing_names_invalid_declarations_and_foreign_ids_remain_errors(ac):
    """importしても未定義名を隠さず、他人の定義は解析にも使えない."""
    user, headers, _ = await owner()
    _, resource = await save_text(user.uid, "# 本\n  概念: 定義\n")
    content = {
        "title": "考察",
        "text": '@import "本" as A\n{A.存在しない用語}',
        "imports": [{"alias": "A", "resource_id": str(resource.uid)}],
    }
    analysis = await ac.post("/articles/analysis", headers=headers, json=content)
    assert analysis.status_code == 200
    assert any(
        "A.存在しない用語" in issue["message"]
        for issue in analysis.json()["diagnostics"]
    )
    assert analysis.json()["diagnostics"][0]["source_range"]["line"] == 1
    malformed = await ac.post(
        "/articles/analysis",
        headers=headers,
        json={**content, "text": '@import "本" as A\n@import "別の本" as A\n{A.概念}'},
    )
    assert any(
        issue["code"] == "duplicate-import" for issue in malformed.json()["diagnostics"]
    )
    _, foreign, _ = await owner("imports-foreign@example.com")
    assert (
        await ac.post("/articles/analysis", headers=foreign, json=content)
    ).status_code == 404
    assert (
        await ac.post(
            "/articles/analysis",
            headers=headers,
            json={**content, "imports": [{"alias": "A", "resource_id": str(uuid4())}]},
        )
    ).status_code == 404


@mark_async_test()
async def test_only_confirmed_referenced_definitions_are_published(ac):
    """公開確認した参照定義だけを公開版へコピーし、未使用の定義は漏らさない."""
    user, headers, draft = await owner()
    _, resource = await save_text(
        user.uid,
        "# 本\n  概念: 確認して公開する定義\n  秘密: 公開しない内容\n",
    )
    article = (
        await ac.post(
            "/articles",
            headers=headers,
            json={
                **draft,
                "text": '@import "本" as A\n{A.概念}',
                "imports": [{"alias": "A", "resource_id": str(resource.uid)}],
            },
        )
    ).json()
    path = f"/articles/{article['uid']}"
    result = await ac.post(
        path + "/publication",
        headers=headers,
        json={"revision": 1, "include_imported_definitions": True},
    )
    assert result.status_code == 200, result.text
    public = (await ac.get(f"/articles/public/{article['uid']}")).json()
    assert public["definitions"] == [
        {
            "alias": "A",
            "name": "概念",
            "text": "確認して公開する定義",
            "resource_name": "# 本",
        },
    ]
    assert "公開しない内容" not in str(public)
    assert public["imports"] == [
        {"alias": "A", "resource_id": str(resource.uid), "resource_name": "# 本"},
    ]
    updated = await ac.put(
        path,
        headers=headers,
        json={"title": draft["title"], "text": "非公開の書き換え", "revision": 2},
    )
    assert updated.status_code == 200, updated.text
    assert (await ac.get(f"/articles/public/{article['uid']}")).json() == public
