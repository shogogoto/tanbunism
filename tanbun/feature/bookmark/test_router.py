"""栞のDB保存・ユーザー分離・階層・二重送信を実HTTPで検証する."""
# ruff: noqa: PLR2004

import asyncio
from uuid import uuid4

from neomodel import adb

from tanbun.conftest import mark_async_test
from tanbun.feature.quiz.candidate.types import CandidateType
from tanbun.feature.quiz.domain.parts import QuizType
from tanbun.feature.quiz.fixture import fx_u
from tanbun.feature.quiz.generation.repo import generate_quiz
from tanbun.feature.tanbun.label import LSentence
from tanbun.feature.user.testing import aauth_header, aregister


async def contents():
    """実リソース・単文・クイズと認証情報を用意する."""
    user = await fx_u()
    sentence = await LSentence.nodes.first(val="ccc")
    quiz = await generate_quiz(
        QuizType.SENT2TERM,
        CandidateType.NEAR,
        sentence.uid,
        4,
        user.uid,
    )
    return await aauth_header(user.email), {
        "resource": sentence.resource_uid,
        "tanbun": sentence.uid,
        "quiz": str(quiz.quiz_id),
    }


@mark_async_test()
async def test_all_targets_roundtrip_note_folder_and_quiz_preview(ac):
    """3種類を保存し、新しいGETでも同じ内容を取得できる."""
    headers, targets = await contents()
    folder = await ac.post(
        "/bookmarks/folders",
        headers=headers,
        json={"name": "執筆の材料"},
    )
    assert folder.status_code == 200, folder.text
    folder_id = folder.json()["folders"][0]["uid"]
    for kind, uid in targets.items():
        response = await ac.put(
            f"/bookmarks/{kind}/{uid}",
            headers=headers,
            json={"folder_id": folder_id, "note": f"{kind}のメモ"},
        )
        assert response.status_code == 200, response.text
    before = response.json()
    assert len(before["bookmarks"]) == 3
    assert all(row["available"] and row["href"] for row in before["bookmarks"])
    read = await ac.get("/bookmarks", headers=headers)
    assert read.headers["cache-control"] == "no-store"
    assert read.json() == before
    quiz = await ac.get(f"/bookmarks/quiz/{targets['quiz']}", headers=headers)
    assert quiz.status_code == 200, quiz.text
    assert quiz.json()["quiz_id"].replace("-", "") == targets["quiz"].replace("-", "")
    assert quiz.json()["options"]


@mark_async_test()
async def test_private_ownership_and_foreign_folder_rejected(ac):
    """取得・移動・編集・クイズ閲覧で、他人の栞やフォルダを使わせない."""
    headers, targets = await contents()
    other = await aregister("other-bookmarks@example.com")
    other_headers = await aauth_header(other.email)
    folder = (
        await ac.post("/bookmarks/folders", headers=headers, json={"name": "秘密"})
    ).json()["folders"][0]
    path = f"/bookmarks/quiz/{targets['quiz']}"
    assert (await ac.get("/bookmarks")).status_code == 401
    assert (await ac.put(path, json={})).status_code == 401
    assert (await ac.put(path, headers=headers, json={})).status_code == 200
    assert (await ac.get("/bookmarks", headers=other_headers)).json() == {
        "folders": [],
        "bookmarks": [],
    }
    assert (await ac.get(path, headers=other_headers)).status_code == 404
    assert (
        await ac.put(path, headers=other_headers, json={"folder_id": folder["uid"]})
    ).status_code == 404
    assert (
        await ac.put(
            f"/bookmarks/folders/{folder['uid']}",
            headers=other_headers,
            json={"name": "横取り"},
        )
    ).status_code == 404
    assert (await ac.delete(path, headers=other_headers)).status_code == 200
    assert len((await ac.get("/bookmarks", headers=headers)).json()["bookmarks"]) == 1


@mark_async_test()
async def test_folder_rename_move_cycle_rejection_and_delete_preserves_contents(ac):
    """階層操作を保存し、削除時にも栞・メモ・子フォルダは消さない."""
    headers, targets = await contents()
    parent = (
        await ac.post("/bookmarks/folders", headers=headers, json={"name": "親"})
    ).json()["folders"][0]
    response = await ac.post(
        "/bookmarks/folders",
        headers=headers,
        json={"name": "子", "parent_id": parent["uid"]},
    )
    child = next(f for f in response.json()["folders"] if f["name"] == "子")
    path = f"/bookmarks/folders/{parent['uid']}"
    assert (
        await ac.put(
            path,
            headers=headers,
            json={"name": "親", "parent_id": child["uid"]},
        )
    ).status_code == 422
    assert (
        await ac.put(path, headers=headers, json={"name": "改名"})
    ).status_code == 200
    target = f"/bookmarks/tanbun/{targets['tanbun']}"
    await ac.put(
        target,
        headers=headers,
        json={"folder_id": parent["uid"], "note": "残してほしい"},
    )
    response = await ac.delete(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["folders"] == [{**child, "parent_id": None}]
    [bookmark] = response.json()["bookmarks"]
    assert bookmark["folder_id"] is None
    assert bookmark["note"] == "残してほしい"


@mark_async_test()
async def test_repeated_and_concurrent_save_are_idempotent(ac):
    """同じ対象の並列保存でも1件だけ。再保存でID・作成日時を変えない."""
    headers, targets = await contents()
    path = f"/bookmarks/resource/{targets['resource']}"
    responses = await asyncio.gather(
        *(ac.put(path, headers=headers, json={}) for _ in range(8)),
    )
    assert [response.status_code for response in responses] == [200] * 8
    [before] = responses[-1].json()["bookmarks"]
    response = await ac.put(path, headers=headers, json={"note": "変更"})
    [after] = response.json()["bookmarks"]
    assert after["uid"] == before["uid"]
    assert after["created"] == before["created"]
    assert after["note"] == "変更"


@mark_async_test()
async def test_concurrent_folder_moves_cannot_create_a_cycle(ac):
    """AをBへ・BをAへ同時移動しても、片方を拒否する."""
    user = await aregister("folder-race@example.com")
    headers = await aauth_header(user.email)
    for name in ["A", "B"]:
        response = await ac.post(
            "/bookmarks/folders",
            headers=headers,
            json={"name": name},
        )
    a, b = response.json()["folders"]
    responses = await asyncio.gather(
        *(
            ac.put(
                f"/bookmarks/folders/{folder['uid']}",
                headers=headers,
                json={"name": folder["name"], "parent_id": parent["uid"]},
            )
            for folder, parent in [(a, b), (b, a)]
        ),
    )
    assert sorted(response.status_code for response in responses) == [200, 422]


@mark_async_test()
async def test_deleted_target_preserves_note_and_can_still_be_removed(ac):
    """元が消えても栞は編集・解除でき、古い内容や壊れたリンクは表示しない."""
    headers, targets = await contents()
    path = f"/bookmarks/tanbun/{targets['tanbun']}"
    await ac.put(path, headers=headers, json={"note": "削除後も残す"})
    await adb.cypher_query(
        "MATCH (s:Sentence {uid:$uid}) DETACH DELETE s",
        {"uid": targets["tanbun"]},
    )
    [item] = (await ac.get("/bookmarks", headers=headers)).json()["bookmarks"]
    assert item["note"] == "削除後も残す"
    assert item["available"] is False
    assert item["href"] is None
    assert (
        await ac.put(path, headers=headers, json={"note": "更新もできる"})
    ).status_code == 200
    assert (await ac.delete(path, headers=headers)).json()["bookmarks"] == []
    assert (await ac.delete(path, headers=headers)).status_code == 200


@mark_async_test()
async def test_invalid_inputs_and_unknown_targets_do_not_persist(ac):
    """任意URL・未知種別・空名・不正な親・存在しない対象を拒否する."""
    user = await aregister("invalid-bookmarks@example.com")
    headers = await aauth_header(user.email)
    assert (
        await ac.post("/bookmarks/folders", headers=headers, json={"name": "  "})
    ).status_code == 422
    assert (
        await ac.post(
            "/bookmarks/folders",
            headers=headers,
            json={"name": "test", "parent_id": str(uuid4())},
        )
    ).status_code == 422
    assert (
        await ac.put(f"/bookmarks/resource/{uuid4()}", headers=headers, json={})
    ).status_code == 404
    assert (
        await ac.put(f"/bookmarks/unknown/{uuid4()}", headers=headers, json={})
    ).status_code == 422
    assert (
        await ac.put(
            f"/bookmarks/resource/{uuid4()}",
            headers=headers,
            json={"href": "javascript:alert(1)"},
        )
    ).status_code == 422
    assert (await ac.get("/bookmarks", headers=headers)).json() == {
        "folders": [],
        "bookmarks": [],
    }
