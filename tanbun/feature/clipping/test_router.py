"""切り抜きのDB保存・利用者分離・競合・元メモ削除後の保持を検証する."""
# ruff: noqa: PLR2004

import asyncio
from uuid import uuid4

from neomodel import adb

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.resource.repo.restore import restore_graph
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.user.testing import aauth_header, aregister

from .title import unique_title


async def fixture():
    """切り抜き元と保存リクエストを用意する."""
    user = await aregister("clippings@example.com")
    _, resource = await save_text(user.uid, "# 元\n  知識を分解する\n")
    _, nodes, _ = await restore_graph(resource.uid)
    selected = next(uid for uid, node in nodes.items() if str(node) == "知識を分解する")
    return await aauth_header(user.email), {
        "uid": str(uuid4()),
        "resource_id": str(resource.uid),
        "selected_ids": [str(selected)],
        "title": "# デモ",
        "text": "# デモ\n  知識を分解する\n",
    }


def test_unique_title_respects_length_and_existing_numbers():
    """同名の連番を飛ばし、長いタイトルでも120文字以内."""
    assert unique_title("デモ", {"デモ", "デモ (2)"}) == "デモ (3)"
    title = "あ" * 120
    assert len(unique_title(title, {title})) == 120


@mark_async_test()
async def test_parallel_same_title_creations_get_numbers_and_retry_is_idempotent(ac):
    """別IDの同名保存は連番。同じIDの再送は連番を増やさず、他人とは独立."""
    headers, draft = await fixture()
    drafts = [{**draft, "uid": str(uuid4())} for _ in range(3)]
    responses = await asyncio.gather(
        *(ac.post("/clippings", headers=headers, json=body) for body in drafts),
    )
    assert all(r.status_code == 200 for r in responses)
    assert {r.json()["title"] for r in responses} == {"デモ", "デモ (2)", "デモ (3)"}
    for body, response in zip(drafts, responses, strict=True):
        retry = await ac.post("/clippings", headers=headers, json=body)
        assert retry.json() == response.json()
    assert len((await ac.get("/clippings", headers=headers)).json()) == 3
    first = responses[0].json()
    edited = await ac.put(
        f"/clippings/{first['uid']}",
        headers=headers,
        json={
            "title": "編集した名前",
            "text": "用語: タイトル無しの本文\n",
            "revision": 1,
        },
    )
    assert edited.status_code == 200
    assert edited.json()["valid"] is True
    retry = await ac.post("/clippings", headers=headers, json=drafts[0])
    assert retry.json() == edited.json()
    changed = await ac.post(
        "/clippings",
        headers=headers,
        json={**drafts[0], "text": "変更"},
    )
    assert changed.status_code == 409
    other = await aregister("other-title@example.com")
    other_headers = await aauth_header(other.email)
    response = await ac.post(
        "/clippings",
        headers=other_headers,
        json={**draft, "uid": str(uuid4())},
    )
    assert response.json()["title"] == "デモ"


@mark_async_test()
async def test_saved_snapshot_can_be_listed_edited_and_deleted(ac):
    """別GETでも本文を読み直せ、編集・削除できる。一覧は本文を含まない."""
    headers, draft = await fixture()
    response = await ac.post("/clippings", headers=headers, json=draft)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["title"] == "デモ"
    assert saved["revision"] == 1
    assert saved["valid"] is True
    uid = saved["uid"]
    read = await ac.get(f"/clippings/{uid}", headers=headers)
    assert read.headers["cache-control"] == "no-store"
    assert read.json() == saved
    [summary] = (await ac.get("/clippings", headers=headers)).json()
    assert "text" not in summary
    assert summary["resource_name"]
    changed = await ac.put(
        f"/clippings/{uid}",
        headers=headers,
        json={
            "title": "編集した切り抜き",
            "text": "# 編集\n  本文を追記\n",
            "revision": 1,
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["revision"] == 2
    assert changed.json()["created"] == saved["created"]
    assert (
        await ac.delete(f"/clippings/{uid}?revision=2", headers=headers)
    ).status_code == 204
    assert (await ac.get("/clippings", headers=headers)).json() == []


@mark_async_test()
async def test_authentication_and_foreign_access_are_rejected(ac):
    """ログイン必須で、他人のIDを指定しても取得・更新・削除できない."""
    headers, draft = await fixture()
    assert (await ac.get("/clippings")).status_code == 401
    assert (await ac.post("/clippings", json=draft)).status_code == 401
    saved = (await ac.post("/clippings", headers=headers, json=draft)).json()
    other = await aregister("other-clippings@example.com")
    foreign = await aauth_header(other.email)
    path = f"/clippings/{saved['uid']}"
    assert (await ac.get("/clippings", headers=foreign)).json() == []
    assert (await ac.get(path, headers=foreign)).status_code == 404
    assert (
        await ac.put(
            path,
            headers=foreign,
            json={
                "title": "横取り",
                "text": "# 変更\n",
                "revision": 1,
            },
        )
    ).status_code == 404
    assert (await ac.delete(path + "?revision=1", headers=foreign)).status_code == 404
    assert (await ac.get(path, headers=headers)).json() == saved


@mark_async_test()
async def test_parallel_save_is_idempotent_and_stale_edits_are_rejected(ac):
    """通信失敗後の同じ保存は一件だけ。古い本文で上書き・削除させない."""
    headers, draft = await fixture()
    results = await asyncio.gather(
        *(ac.post("/clippings", headers=headers, json=draft) for _ in range(4)),
    )
    assert [r.status_code for r in results] == [200] * 4
    assert len((await ac.get("/clippings", headers=headers)).json()) == 1
    uid = results[0].json()["uid"]
    update = {"title": "変更", "text": "# 変更\n  本文\n", "revision": 1}
    results = await asyncio.gather(
        *(ac.put(f"/clippings/{uid}", headers=headers, json=update) for _ in range(2)),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert (
        await ac.delete(f"/clippings/{uid}?revision=1", headers=headers)
    ).status_code == 409


@mark_async_test()
async def test_source_changes_or_deletion_do_not_change_saved_text(ac):
    """本文スナップショットは出典の削除後も保持し、編集できる."""
    headers, draft = await fixture()
    saved = (await ac.post("/clippings", headers=headers, json=draft)).json()
    await adb.cypher_query(
        "MATCH (s:Sentence {uid:$uid}) DETACH DELETE s",
        {"uid": draft["selected_ids"][0].replace("-", "")},
    )
    path = f"/clippings/{saved['uid']}"
    assert (await ac.get(path, headers=headers)).json()["text"] == draft["text"]
    response = await ac.put(
        path,
        headers=headers,
        json={
            "title": "残しておく",
            "text": "# 保存\n  残した本文\n",
            "revision": 1,
        },
    )
    assert response.status_code == 200


@mark_async_test()
async def test_invalid_content_and_wrong_resource_selection_do_not_persist(ac):
    """入力上限、タイトル改行、別Resourceの選択を拒否する."""
    headers, draft = await fixture()
    for changes in [
        {"title": "a\nb"},
        {"text": ""},
        {"text": "x" * 64001},
        {"selected_ids": [str(uuid4())]},
        {"resource_id": str(uuid4())},
    ]:
        response = await ac.post(
            "/clippings",
            headers=headers,
            json={**draft, **changes},
        )
        assert response.status_code in {404, 422}, response.text
    assert (await ac.get("/clippings", headers=headers)).json() == []


async def selection_sources():
    """選択を変更する元リソースと、混ぜてはいけない別リソースを用意."""
    author = await aregister("local-selection@example.com")
    _, local = await save_text(author.uid, "# 選択元\n  元の文\n  選び直した文\n")
    _, local_nodes, _ = await restore_graph(local.uid)
    _, foreign = await save_text(author.uid, "# 他\n  他の単文\n")
    _, nodes, _ = await restore_graph(foreign.uid)
    foreign_id = next(uid for uid, n in nodes.items() if str(n) == "他の単文")
    return (
        str(local.uid),
        {str(n): str(uid) for uid, n in local_nodes.items()},
        str(foreign_id),
    )


@mark_async_test()
async def test_selection_and_output_options_are_restored_after_update(ac):
    """チェックの変更を同じ切り抜きに保存し、出力設定も読み戻せる."""
    headers, draft = await fixture()
    resource_id, choices, foreign_id = await selection_sources()
    draft = {**draft, "resource_id": resource_id, "selected_ids": [choices["元の文"]]}
    response = await ac.post(
        "/clippings",
        headers=headers,
        json={
            **draft,
            "include_title": True,
            "include_headings": False,
        },
    )
    saved = response.json()
    path = f"/clippings/{saved['uid']}"
    changes = {
        "title": "新しいタイトル",
        "text": "選び直した文\n",
        "revision": 1,
        "selected_ids": [choices["選び直した文"]],
        "include_title": False,
        "include_headings": True,
    }
    bad = await ac.put(
        path,
        headers=headers,
        json={**changes, "selected_ids": [str(foreign_id)]},
    )
    assert bad.status_code == 422
    assert (await ac.get(path, headers=headers)).json()["revision"] == 1
    updated = await ac.put(path, headers=headers, json=changes)
    assert updated.status_code == 200, updated.text
    result = (await ac.get(path, headers=headers)).json()
    assert result["selected_ids"] == [choices["選び直した文"]]
    assert result["selected_ids"] != saved["selected_ids"]
    assert result["include_title"] is False
    assert result["include_headings"] is True
    assert result["revision"] == 2
    assert len((await ac.get("/clippings", headers=headers)).json()) == 1
