"""実DBの公開Resourceから、選択範囲だけを非保存で取り出す."""
# ruff: noqa: PLR2004

from uuid import uuid4

from neomodel import adb

from tanbun.conftest import mark_async_test
from tanbun.feature.entry.resource.repo.restore import restore_graph
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.user.testing import aregister


@mark_async_test()
async def test_public_resource_reconstruction_is_read_only_and_keeps_relations(ac):
    """既存の公開詳細と同じくログイン不要。再構成で元のグラフを更新しない."""
    user = await aregister("memo@example.com")
    _, resource = await save_text(
        user.uid,
        "# 元\n  中心\n    <- 前提\n    ex. 具体例\n",
    )
    before = await restore_graph(resource.uid)
    graph, nodes, _ = before
    selected = [
        str(uid) for uid, n in nodes.items() if str(n) in {"中心", "前提", "具体例"}
    ]
    response = await ac.post(
        f"/resource/{resource.uid}/reconstruction",
        json={"selected_ids": selected, "title": "読書メモのデモ"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert "\n".join(line["text"] for line in result["lines"]) + "\n" == result["text"]
    assert result["valid"] is True
    assert "    <- 前提\n" in result["text"]
    assert "    ex. 具体例\n" in result["text"]
    after_graph, after_nodes, _ = await restore_graph(resource.uid)
    assert nodes == after_nodes
    assert set(graph.edges(keys=True)) == set(after_graph.edges(keys=True))
    without_title = await ac.post(
        f"/resource/{resource.uid}/reconstruction",
        json={
            "selected_ids": selected,
            "include_title": False,
            "include_headings": True,
        },
    )
    assert without_title.status_code == 200
    assert not without_title.json()["text"].startswith("#")
    assert without_title.json()["valid"] is True


@mark_async_test()
async def test_foreign_resource_node_is_rejected_even_if_linked_to_local_graph(ac):
    """復元グラフの外部参照先も、今回の選択には入れられない."""
    user = await aregister("memo-boundary@example.com")
    _, local = await save_text(user.uid, "# 元\n  中心\n")
    _, foreign = await save_text(user.uid, "# 別\n  別の文\n")
    _, nodes, _ = await restore_graph(foreign.uid)
    foreign_id = next(uid for uid, n in nodes.items() if str(n) == "別の文")
    await adb.cypher_query(
        "MATCH (s:Sentence {resource_uid:$local}), (f:Sentence {uid:$foreign}) "
        "CREATE (s)-[:TO]->(f)",
        {"local": local.uid.hex, "foreign": foreign_id.hex},
    )
    response = await ac.post(
        f"/resource/{local.uid}/reconstruction",
        json={"selected_ids": [str(foreign_id)]},
    )
    assert response.status_code == 422


@mark_async_test()
async def test_invalid_requests_are_rejected_before_reconstruction(ac):
    """空選択・件数超過・タイトル改行・余計な本文は拒否する."""
    path = f"/resource/{uuid4()}/reconstruction"
    for body in [
        {"selected_ids": []},
        {"selected_ids": [str(uuid4()) for _ in range(101)]},
        {"selected_ids": [str(uuid4())], "title": "見出し\n  注入"},
        {"selected_ids": [str(uuid4())], "text": "任意の本文"},
    ]:
        assert (await ac.post(path, json=body)).status_code == 422
