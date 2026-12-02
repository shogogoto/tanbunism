"""test."""

import networkx as nx
import pytest
from neomodel import adb
from pytest_unordered import unordered

from tanbun.conftest import async_fixture, mark_async_test
from tanbun.feature.domain.graph.edge_type import EdgeType
from tanbun.feature.domain.types import UUIDy, to_uuid
from tanbun.feature.entry.resource.repo.restore import restore_sysnet
from tanbun.feature.entry.resource.repo.save import sn2db
from tanbun.feature.entry.resource.usecase import save_text
from tanbun.feature.parsing.sysnet import SysNet
from tanbun.feature.repo.cypher import Paging
from tanbun.feature.tanbun.label import LSentence
from tanbun.feature.tanbun.repo import adj_tanbun, search_tanbun
from tanbun.feature.tanbun.repo.cypher import q_stats
from tanbun.feature.user.label import LUser

from .clause import OrderBy, WherePhrase


@async_fixture()
async def u() -> LUser:  # noqa: D103
    return await LUser(email="onex@gmail.com").save()


@mark_async_test()
@pytest.mark.parametrize(
    "where",
    [
        WherePhrase.CONTAINS,
        WherePhrase.STARTS_WITH,
        WherePhrase.ENDS_WITH,
        WherePhrase.EQUAL,
    ],
)
async def test_search_across_term_markers(u: LUser, where: WherePhrase) -> None:
    """用語埋め込みが検索文字列を分断せず、件数と一覧が一致する."""
    await save_text(u.uid, "# search\n  方法: 手順の定義\n  科学の{方法}\n")
    result = await search_tanbun("科学の方法", where=where)
    assert result.total == 1
    assert [row.sentence for row in result.data] == ["科学の{方法}"]
    literal = await search_tanbun("科学の{方法}", where=where)
    assert literal.total == 1


@mark_async_test()
async def test_regex_search_preserves_embedding_syntax(u: LUser) -> None:
    """正規表現は埋め込み記号を削除せず評価する."""
    await save_text(u.uid, "# regex\n  方法: 手順\n  科学の{方法}\n")
    result = await search_tanbun(r"科学の\{方法\}", where=WherePhrase.REGEX)
    assert result.total == 1


@mark_async_test()
async def test_search_tanbun_by_txt(u: LUser):
    """文の所属などを取得."""
    s = """
    # titleX
    ## h11
        A, A1, A2: a
            when. 20C
            <- premise1
            <- premise2
            -> P: aaa
                -> leaf
            aaaa
        B: bA123
        A11, TNTN: ちん
        D: bbbaaaaa
        stcA1
    ## h12
        x: xxx
        y: {x}yy
    """
    _sn, _ = await save_text(u.uid, s)
    res = await search_tanbun("A1")
    assert [a.sentence for a in res.data] == unordered(["a", "ちん", "bA123", "stcA1"])
    assert res.total == 4  # noqa: PLR2004

    # 用語ありだけにフィルター
    res = await search_tanbun("A1", only_with_term=True)
    assert [a.sentence for a in res.data] == unordered(["a", "ちん", "bA123"])
    assert res.total == 3  # noqa: PLR2004

    a = await LSentence.nodes.get(val="xxx")
    adjs = await adj_tanbun([a.uid])
    assert adjs[0].referreds[0].sentence == "{x}yy"


@mark_async_test()
async def test_search_tanbun_with_resource_uid(u: LUser):
    """リソースで検索範囲を絞る."""
    s1 = """
        # title1
            111
            222
            333
    """

    s2 = """
        # title2
            aaa
            bbb
            ccc
            ddd
    """
    _, r1 = await save_text(u.uid, s1)
    _, r2 = await save_text(u.uid, s2)
    res = await search_tanbun("")
    assert res.total == 7  # noqa: PLR2004
    res = await search_tanbun("", filter_resource_uids=[r1.uid])
    assert len(res.data) == 3  # noqa: PLR2004
    assert res.total == 3  # noqa: PLR2004
    res = await search_tanbun("", filter_resource_uids=[r2.uid])
    assert len(res.data) == 4  # noqa: PLR2004
    assert res.total == 4  # noqa: PLR2004
    res = await search_tanbun("", filter_resource_uids=[r1.uid, r2.uid])
    assert len(res.data) == 7  # noqa: PLR2004
    assert res.total == 7  # noqa: PLR2004


async def get_stats_by_id_for_test(uid: UUIDy) -> list[int] | None:
    """systats相当のものをDBから取得する(動作確認用)."""
    q = rf"""
        MATCH (tgt:Sentence) WHERE tgt.uid= $uid
        {q_stats("tgt")}
        WITH stats AS st
        RETURN
            st.n_premise
            , st.n_conclusion
            , st.n_abstract
            , st.n_example
            , st.n_referred
            , st.n_refer
            , st.n_detail
    """
    rows, _ = await adb.cypher_query(
        q,
        params={"uid": to_uuid(uid).hex},
        resolve_objects=True,
    )
    return rows[0] if rows else None


@mark_async_test()
async def test_stats_from_db(u: LUser):
    """systats相当のものをDBから取得する."""
    s = """
    # titleX
        0
            <- -1
                <- -11
                <- -12
            <- -2
                <- -21
                <- -22
            -> 1
                -> 11
                -> 12
            -> 2
                -> 21
                -> 22
                    -> 221
        A: a
        B: b{A}b
        C: c{B}c
            -> ccc
        detail
            d1
            d2
            d3
                d31
                d32
    """
    _, r = await save_text(u.uid, s)
    _sn, uids = await restore_sysnet(r.uid)
    assert await get_stats_by_id_for_test(uids["0"]) == [6, 7, 0, 0, 0, 0, 0]
    assert await get_stats_by_id_for_test(uids["1"]) == [7, 2, 0, 0, 0, 0, 0]
    assert await get_stats_by_id_for_test(uids["a"]) == [0, 0, 0, 0, 2, 0, 0]
    assert await get_stats_by_id_for_test(uids["b{A}b"]) == [0, 0, 0, 0, 1, 1, 0]
    assert await get_stats_by_id_for_test(uids["detail"]) == [
        0,
        0,
        0,
        0,
        0,
        0,
        5,
    ]


@mark_async_test()
async def test_paging(u: LUser):
    """ページングのテスト."""
    sn, r = await save_text(u.uid, "# titleY\n")
    g = nx.balanced_tree(3, 4, create_using=nx.MultiDiGraph)
    g = nx.relabel_nodes(g, {i: str(i) for i in g.nodes})
    nx.set_edge_attributes(g, EdgeType.TO, "type")
    h = nx.compose(sn.g, g)
    EdgeType.BELOW.add_edge(h, sn.root, "0")
    sn = SysNet(root=sn.root, g=h)
    await sn2db(sn, r.uid)
    sn, _uids = await restore_sysnet(r.uid)
    n_nodes = len(sn.g.nodes) - 1
    assert n_nodes == 121  # title除いて121の文  # noqa: PLR2004
    res = await search_tanbun(".*", WherePhrase.REGEX, Paging(page=1))
    assert res.total == n_nodes
    assert len(res.data) == 100  # noqa: PLR2004

    res = await search_tanbun(".*", WherePhrase.REGEX, Paging(page=2))
    assert len(res.data) == 21  # noqa: PLR2004

    res = await search_tanbun(".*", WherePhrase.REGEX, Paging(page=3))
    assert len(res.data) == 0


async def to_chain(u: LUser) -> SysNet:
    """Set up fixture."""
    sn, r = await save_text(u.uid, "# titleY\n")
    g = nx.path_graph(30, create_using=nx.MultiDiGraph)
    g = nx.relabel_nodes(g, {i: str(i) for i in g.nodes})
    nx.set_edge_attributes(g, EdgeType.TO, "type")
    h = nx.compose(sn.g, g)
    EdgeType.BELOW.add_edge(h, sn.root, "0")
    sn = SysNet(root=sn.root, g=h)
    await sn2db(sn, r.uid)
    sn, _uids = await restore_sysnet(r.uid)
    return sn


@mark_async_test()
async def test_search_tanbun_ordering(u: LUser):
    """検索結果の順番を確認."""
    _sn = await to_chain(u)
    order_by = OrderBy(
        n_detail=0,
        n_premise=-1,
        n_conclusion=0,
        n_refer=0,
        n_referred=-0,
    )
    res = await search_tanbun(
        ".*",
        WherePhrase.REGEX,
        order_by=order_by,
    )
    assert [a.sentence for a in res.data] == [str(i) for i in range(30)]


@mark_async_test()
async def test_details(u: LUser):
    """詳細の取得が変だったから."""
    s = """
    # titleX
        detail1
            d1
                when. 114
                d11
                d12
            d2
            d3
                d31
                d32
                    d33
        detail2
            x1
            X2: x2
            X3, X31: x3
                when. 514
                x4
                    x5
                    x6
    ## other
        detail3
            dd1
            dd2

    """
    _, r = await save_text(u.uid, s)
    _sn, _uids = await restore_sysnet(r.uid)
    detail1 = await LSentence.nodes.get(val="detail1")
    detail2 = await LSentence.nodes.get(val="detail2")
    adjs1 = await adj_tanbun([detail1.uid])
    adjs2 = await adj_tanbun([detail2.uid])
    assert [str(k) for k in adjs1[0].details] == ["d1T(114)", "d2", "d3"]
    assert [str(k) for k in adjs2[0].details] == [
        "x1",
        "x2[X2]",
        "x3[X3(X31)]T(514)",
    ]
    # 旧nameクエリでは x2[X2] が取得できなかった x2 だけで名前取得できなかった


@mark_async_test()
async def test_score_with_quoterm(u: LUser):
    """quotermありのスコア."""
    s1 = """
    # title
    ## h1
      A: aaa
        -> direct
    ### h12
      `A`
        ccc
        ddd
        -> to1
    ## h21
      `A`
        zzz
        yyy
        -> to2
            -> to21
            -> to22
      ahan
        iyan1
          ex. iyan2
    """
    _sn, _mr1 = await save_text(u.uid, s1)
    result = await search_tanbun("aaa")
    # zzz, yyy, ahan, iyan1の4つがdetalになる
    assert result.data[0].stats.n_detail == 4  # noqa: PLR2004
    assert result.data[0].stats.n_conclusion == 5  # noqa: PLR2004
    # assert result.data[0].stats.dist_axiom == 0
    # assert result.data[0].stats.dist_leaf == 1
