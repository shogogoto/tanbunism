"""更新差分repo test."""

from time import sleep

import networkx as nx
import pytest
from neomodel import adb
from pytest_unordered import unordered

from tanbun.conftest import async_fixture, mark_async_test
from tanbun.feature.domain.graph import nxprint
from tanbun.feature.entry.resource.repo.diff_update.domain.domain import (
    identify_duplicate_updiff,
)
from tanbun.feature.entry.resource.repo.diff_update.repo import update_resource_diff
from tanbun.feature.entry.resource.repo.restore import restore_sysnet
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.parsing.tree2net import parse2net
from tanbun.feature.user.label import LUser


@async_fixture()
async def u() -> LUser:  # noqa: D103
    return await LUser(email="one@gmail.com").save()


async def common(  # noqa: D103
    u: LUser,
    old: str,
    upd: str,
    do_print: bool = False,  # noqa: FBT001, FBT002
    do_sleep: bool = False,  # noqa: FBT001, FBT002
) -> None:
    _, rm = await save_text(u.uid, old)
    sn = parse2net(upd)
    await update_resource_diff(rm.uid, sn, do_print)
    db_sn, _ = await restore_sysnet(rm.uid)
    dupmap = identify_duplicate_updiff(sn, db_sn)
    if do_print:
        print("--------- TXT")  # noqa: T201
        nxprint(sn.g, True)  # noqa: FBT003
        print("--------- DB")  # noqa: T201
        nxprint(db_sn.g, True)  # noqa: FBT003
        # print("--------- TXT - DB edges")
        # pp(set(sn.g.edges()) - set(db_sn.g.edges()))
        print(f"{dupmap=}")  # noqa: T201
    if do_sleep:
        sleep(1000)  # noqa: ASYNC251

    # 元のuidを尊重するため、updのsnのduplicable uidは変更される
    # なのでそれを補正して比較
    g = nx.relabel_nodes(sn.g, dupmap) if len(dupmap) > 0 else sn.g

    assert g.edges() == unordered(db_sn.g.edges())


@mark_async_test()
@pytest.mark.parametrize("alias_only", [False, True])
async def test_add_embedded_terms_to_existing_modal_logic_sentence(
    u: LUser,
    alias_only: bool,  # noqa: FBT001
) -> None:
    """既存の用語を後から本文へ埋め込んでも差分更新できる."""
    old = """# 様相論理
  必然: いかなる場合にも真
  可能: ある場合には真
  □P ≡ ¬◇¬P 必然的にP ≡ Pでないことが不可能
"""
    if alias_only:
        old += "  P1 | 別名だけの単文\n"
    updated = old.replace(
        "□P ≡ ¬◇¬P 必然的にP ≡ Pでないことが不可能",
        "□P ≡ ¬◇¬P {必然}的にP ≡ Pでないことが不{可能}",
    )
    await common(u, old, updated)


@mark_async_test()
async def test_update_previously_unlabeled_alias_definition(u: LUser) -> None:
    """以前の保存処理でラベルを失った別名定義も再送で復元できる."""
    old = "# title\n  P1 | 別名だけの単文\n  必然である\n"
    _, resource = await save_text(u.uid, old)
    await adb.cypher_query(
        """
        MATCH (term:Term)-[:DEF]->(:Sentence {resource_uid: $uid})
        REMOVE term:Term
        """,
        params={"uid": resource.uid.hex},
    )
    updated = parse2net(old.replace("必然である", "{P1}は必然である"))
    for _ in range(2):
        await update_resource_diff(resource.uid, updated)
        restored, _uids = await restore_sysnet(resource.uid)
        assert set(updated.terms) == set(restored.terms)
        assert updated.g.edges() == unordered(restored.g.edges())


@mark_async_test()
@pytest.mark.parametrize("definition", ["P1 | 別名だけの単文", "P1 | 用語, 別名: 定義"])
async def test_insert_definition_preserves_alias(u: LUser, definition: str) -> None:
    """差分追加でも別名と複数の用語名を保存する."""
    old = "# title\n  最初の単文\n"
    await common(u, old, f"{old}  {definition}\n  {{P1}}を参照\n")


@mark_async_test()
async def test_update_add_sent(u: LUser) -> None:
    """単文追加."""
    old = """
        # title1
            aaa
            bbb
    """
    upd = """
        # title1
            aaa
                aaa1
            bbb
            ccc
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_edge(u: LUser) -> None:
    """関係のみ更新."""
    old = """
        # title1
            aaa
                bbb
            ccc
    """
    upd = """
        # title1
            aaa
            bbb
                -> ccc
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_terms(u: LUser) -> None:
    """用語更新."""
    # aaa 用語追加
    # bbb 用語削除
    # ccc 用語変更
    # ddd 3名の用語を削除
    # eee 名の削除と追加
    old = """
        # title1
            zero: 000
            aaa
            B: bbb
            C: ccc
            D,D1,D2: ddd
            E,E1: eee
    """
    upd = """
        # title1
            zero: 000
            A: aaa
            bbb
            CC: ccc
            ddd
            E1,E2,E3: eee
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_defs(u: LUser) -> None:
    """用語と単文を同時に変更."""
    old = """
        # title1
            A: aaa
            B: bbb
    """
    upd = """
        # title1
            A,A1,A2: aad
            B: bbbbb
    """
    await common(u, old, upd)


@mark_async_test()
async def test_switch_term(u: LUser) -> None:
    """単文そのままに用語だけを入れ替える."""
    old = """
        # title1
            A: aaa
            B: bbb
    """
    upd = """
        # title1
            B: aaa
            A: bbb
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_nosentence_def(u: LUser) -> None:
    """無単文定義対応."""
    old = """
        # title1
            A:
            B: bbb
            C: ccc
    """
    upd = """
        # title1
            A: aaa
            B:
            C: ccc
            D:
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_duplicable(u: LUser) -> None:
    """重複可能文."""
    old = """
        # title1
            +++ aaa +++
            +++ xxx +++
    """
    upd = """
        # title1
            +++ bbb +++
            +++ xxx +++
            +++ xxx +++
            +++yyy+++
            +++yyy+++
    """
    await common(u, old, upd)


@mark_async_test()
async def test_update_when(u: LUser) -> None:
    """when付加情報."""
    old = """
        # title1
            aaa
                when. 2025
            bbb
            ccc
                when. -9
    """
    upd = """
        # title1
            aaa
                when. 9999
            bbb
                when. 1000
            ccc
    """
    await common(u, old, upd)
