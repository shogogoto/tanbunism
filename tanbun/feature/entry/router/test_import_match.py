"""本文を送らない事前照合の境界と、通常importと同じ省略条件を検証する."""

from uuid import UUID

from fastapi import status
from httpx import AsyncClient
from neomodel import adb

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.domain import resource_text_hash
from tanbun.feature.user.testing import async_auth_header


def metadata(index: int, text: str, path: list[str]) -> dict:
    """ブラウザと同じ照合用メタデータ."""
    return {
        "index": index,
        "title": text.splitlines()[0],
        "txt_hash": str(resource_text_hash(text)),
        "path": path,
        "heading_count": 0,
        "size": len(text.encode()),
    }


@mark_async_test()
async def test_match_imports_and_repair(ac: AsyncClient) -> None:
    """変更なし・変更・新規・移動・構造欠損を本文の解析なしで分類する."""
    headers = await async_auth_header()
    text = "# title\n  sentence\n"
    path = ["folder", "memo.tb"]
    saved = await ac.post(
        "/resource-text",
        headers=headers,
        json={"txt": text, "path": path},
    )
    assert saved.status_code == status.HTTP_200_OK, saved.text
    resource_id = str(UUID(saved.json()["resource_id"]))

    async def check(item: dict) -> dict:
        response = await ac.post(
            "/resource-text/match",
            headers=headers,
            json={"files": [item]},
        )
        assert response.status_code == status.HTTP_200_OK, response.text
        assert response.headers["cache-control"] == "no-store"
        return response.json()[0]

    item = metadata(0, text, path)
    result = await check(item)
    assert result == {"index": 0, "status": "unchanged", "resource_id": resource_id}
    assert (await check({**item, "txt_hash": "0"}))["status"] == "changed"
    assert (await check({**item, "path": ["moved", "memo.tb"]}))["status"] == "changed"
    renamed = await check({**item, "path": ["folder", "renamed.tb"]})
    assert renamed["status"] == "unchanged"
    assert (await check({**item, "title": "# new"}))["status"] == "new"
    assert (await check({**item, "title": None}))["status"] == "unknown"
    await adb.cypher_query(
        "MATCH (r:Resource)-[b:BELOW]->() DELETE b",
    )
    assert (await check(item))["status"] == "changed"


@mark_async_test()
async def test_match_is_private_and_validated(ac: AsyncClient) -> None:
    """他ユーザーの内容を漏らさず、本文や曖昧な照合要求を拒否する."""
    text = "# private\n  sentence\n"
    item = metadata(0, text, ["memo.tb"])
    first = await async_auth_header("first@example.com")
    await ac.post(
        "/resource-text",
        headers=first,
        json={"txt": text, "path": ["memo.tb"]},
    )
    second = await async_auth_header("second@example.com")
    response = await ac.post(
        "/resource-text/match",
        headers=second,
        json={"files": [item]},
    )
    assert response.json() == [{"index": 0, "status": "new", "resource_id": None}]
    response = await ac.post("/resource-text/match", json={"files": [item]})
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    invalid = [
        [item, item],
        [{**item, "txt": text}],
        [{**item, "txt_hash": str(1 << 63)}],
    ]
    for files in invalid:
        response = await ac.post(
            "/resource-text/match",
            headers=first,
            json={"files": files},
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    response = await ac.post(
        "/resource-text/match",
        headers=first,
        json={"files": [item, {**item, "index": 1}]},
    )
    assert [row["status"] for row in response.json()] == ["unknown", "unknown"]


@mark_async_test()
async def test_match_checks_headings_and_stats(ac: AsyncClient) -> None:
    """既存の所有関係で照合でき、修復が必要なResourceは省略しない."""
    headers = await async_auth_header()
    text = "# title\n## heading\n  sentence\n"
    saved = await ac.post(
        "/resource-text",
        headers=headers,
        json={"txt": text, "path": ["memo.tb"]},
    )
    assert saved.is_success, saved.text
    item = {**metadata(0, text, ["memo.tb"]), "heading_count": 1}
    await adb.cypher_query("MATCH (r:Resource) REMOVE r.resource_key")

    async def check() -> str:
        response = await ac.post(
            "/resource-text/match",
            headers=headers,
            json={"files": [item]},
        )
        assert response.is_success, response.text
        return response.json()[0]["status"]

    assert await check() == "unchanged"
    item["heading_count"] = 2
    assert await check() == "changed"
    item["heading_count"] = 1
    await adb.cypher_query("MATCH ()-[s:STATS]->() DELETE s")
    assert await check() == "changed"
