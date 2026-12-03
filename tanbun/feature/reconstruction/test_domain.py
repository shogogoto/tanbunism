"""元のファイルではなく、選択範囲の階層と意味的関係を復元する."""

from uuid import uuid4

import networkx as nx
import pytest

from tanbun.feature.domain.graph.edge_type import EdgeType
from tanbun.feature.parsing.primitive.quoterm.domain import Quoterm
from tanbun.feature.parsing.tree2net import parse2net_uncached

from .domain import outline, reconstruct, selectable
from .inline import conclusion_parts
from .inspection import inspect_memo


def snapshot(text):
    """DBと同じUUID識別のグラフを、実パーサーで作る."""
    network = parse2net_uncached(text)
    identities = {n: uuid4() for n in network.g}
    graph = nx.relabel_nodes(network.g, identities)
    nodes = {uid: n for n, uid in identities.items()}
    terms = {
        identities[sentence]: term
        for term, sentence, data in network.g.edges(data=True)
        if data["type"] == EdgeType.DEF
    }
    return graph, nodes, terms, identities[network.root]


def export(text, choose=None):
    """全単文または指定の本文だけを書き出す."""
    graph, nodes, terms, root = snapshot(text)
    selected = [
        uid
        for uid, n in nodes.items()
        if selectable(n) and (choose is None or str(n) in choose)
    ]
    result = reconstruct(graph, nodes, terms, root, selected, title="デモ")
    assert "\n".join(line.text for line in result.lines) + "\n" == result.text
    assert all(
        line.source_id is None or line.source_id in selected for line in result.lines
    )
    return result


def test_output_lines_keep_source_id_for_inline_conclusions():
    """一つの単文から派生した出力行も、同じ単文として選択解除する."""
    result = export("# 書籍\n  筆算: インド->アラビア->ヨーロッパ\n")
    assert result.lines[0].source_id is None
    body = result.lines[1:]
    assert len(body) == 3  # noqa: PLR2004
    assert len({line.source_id for line in body}) == 1
    assert body[0].source_id is not None
    assert [line.text for line in body] == [
        "  筆算: インド",
        "    -> アラビア",
        "      -> ヨーロッパ",
    ]


def semantic_edges(network):
    """再登場の引用位置を解決した、意味的な関係を比較する."""
    canonical = {
        n: next(iter(EdgeType.QUOTERM.succ(network.g, n)))
        if isinstance(n, Quoterm)
        else n
        for n in network.g
    }
    return {
        (str(canonical[a]), str(canonical[b]), data["type"])
        for a, b, data in network.g.edges(data=True)
        if data["type"] in {EdgeType.TO, EdgeType.EXAMPLE, EdgeType.ANTI}
    }


def test_below_and_sibling_preserve_nested_order():
    """階層と兄弟順を本文とともに復元する."""
    source = "# 元\n  親\n    子1\n      孫\n    子2\n  次\n"
    result = export(source)
    assert result.text == source.replace("# 元", "# デモ")
    assert result.valid
    assert not result.warnings


def test_inline_conclusion_chain_and_repeated_heading_marker():
    """行内の帰結を入れ子に展開し、タイトルの#を重ねない."""
    source = "# 零の発見\n  筆算: インド->アラビア->ヨーロッパと伝えられた\n"
    graph, nodes, terms, root = snapshot(source)
    selected = [uid for uid, n in nodes.items() if selectable(n)]
    result = reconstruct(graph, nodes, terms, root, selected, title="# # 零の発見")
    assert result.text == (
        "# 零の発見\n  筆算: インド\n    -> アラビア\n      -> ヨーロッパと伝えられた\n"
    )
    assert result.valid
    assert len(semantic_edges(parse2net_uncached(result.text))) == 2  # noqa: PLR2004


@pytest.mark.parametrize(
    "text",
    [
        "{A->B}を使う",
        "`A->B`を引用",
        "$A->B$という式",
        r"A\->B",
        "https://example.test/A->B",
        "A<->B",
        "A->",
        "->B",
    ],
)
def test_inline_marked_math_and_literal_arrows_are_protected(text):
    """式・埋め込みなどを勝手に関係へ変換しない."""
    assert conclusion_parts(text) == [text]


def test_fragment_inspection_still_detects_missing_definitions():
    """仮ルートでタイトルの省略だけを許し、未定義参照は見逃さない."""
    assert inspect_memo("用語: 説明\n{用語}を使う\n").is_valid
    assert not inspect_memo("{未定義}を使う\n").is_valid


def test_skipped_sibling_keeps_order_and_missing_parent_becomes_root():
    """選択外を挟んだ兄弟の順序を保ち、欠けた親は追加しない."""
    result = export("# 元\n  親\n    子1\n    子2\n    子3\n", {"子1", "子3"})
    assert result.text == "# デモ\n  子1\n  子3\n"
    assert result.valid


@pytest.mark.parametrize("prefix", ["<-", "->", "ex.", "xe.", "<->", "~="])
def test_relations_use_original_notation_and_keep_nested_details(prefix):
    """関係先の配下も入れ子にし、関係方向を再解析で照合する."""
    source = f"# 元\n  中心\n    {prefix} 関係先\n      詳細\n"
    result = export(source)
    assert result.text == source.replace("# 元", "# デモ")
    assert result.valid
    assert semantic_edges(parse2net_uncached(source)) == semantic_edges(
        parse2net_uncached(result.text),
    )


def test_cycle_uses_reference_without_inventing_or_losing_semantic_edges():
    """意味的な循環は既存の引用記法で有限に表す."""
    source = "# 元\n  A: 文A\n    -> B: 文B\n      -> `A`\n"
    result = export(source)
    assert result.valid, result.warnings
    assert "-> `A`" in result.text
    assert result.text.count("A: 文A") == 1
    assert semantic_edges(parse2net_uncached(source)) == semantic_edges(
        parse2net_uncached(result.text),
    )


def test_shared_unnamed_target_gets_alias_and_keeps_its_structural_parent():
    """再登場する無名単文はaliasで参照し、既存の親から移動させない."""
    graph, nodes, terms, root = snapshot("# 元\n  親\n    子\n  他\n")
    ids = {str(n): uid for uid, n in nodes.items()}
    EdgeType.TO.add_edge(graph, ids["他"], ids["子"])
    chosen = [uid for uid, n in nodes.items() if selectable(n)]
    result = reconstruct(graph, nodes, terms, root, chosen, title="デモ")
    assert result.valid, result.warnings
    assert result.text.count("| 子") == 1
    assert "-> `demo_" in result.text
    assert "  親\n    demo_" in result.text


def test_names_aliases_and_nested_marks_survive_and_missing_definition_warns():
    """定義を保ち、選択外の埋め込み先は警告する."""
    source = "# 元\n  M | 記憶, memory: 保持する働き\n  長期{記憶}: 長く保持する\n"
    complete = export(source)
    assert complete.valid, complete.warnings
    assert "M | 記憶, memory: 保持する働き" in complete.text
    assert "長期{記憶}: 長く保持する" in complete.text
    partial = export(source, {"長く保持する"})
    assert not partial.valid
    assert partial.warnings
    assert "保持する働き" not in partial.text


def test_unselected_relation_target_is_not_added():
    """関係を持つことだけを理由に選択外を出力しない."""
    result = export("# 元\n  中心\n    -> 帰結\n", {"中心"})
    assert result.text == "# デモ\n  中心\n"


def test_rejects_unknown_selection_and_corrupt_outline_cycles():
    """未知IDや壊れた階層の循環を拒否する."""
    graph, nodes, terms, root = snapshot("# 元\n  中心\n")
    with pytest.raises(ValueError, match="リソース内"):
        reconstruct(graph, nodes, terms, root, [uuid4()], title="デモ")
    center = next(uid for uid, n in nodes.items() if str(n) == "中心")
    EdgeType.SIBLING.add_edge(graph, center, center)
    with pytest.raises(ValueError, match="循環"):
        outline(graph, root)


@pytest.mark.parametrize("include_title", [True, False])
@pytest.mark.parametrize("include_headings", [True, False])
def test_title_and_selected_section_headings_are_independent(
    include_title,
    include_headings,
):
    """選択を含む小見出しだけを復元し、タイトル無しの本文も検査できる."""
    graph, nodes, terms, root = snapshot(
        "# 元\n  ## OS\n    ### 方式\n      時分割方式: 短時間で切り替える\n"
        "      無関係\n  ## 別の節\n    別の文\n",
    )
    selected = [uid for uid, n in nodes.items() if str(n) == "短時間で切り替える"]
    result = reconstruct(
        graph,
        nodes,
        terms,
        root,
        selected,
        title="デモ",
        include_title=include_title,
        include_headings=include_headings,
    )
    assert result.valid, result.warnings
    assert result.text.startswith("# デモ\n") == include_title
    assert ("## OS" in result.text) == include_headings
    assert ("### 方式" in result.text) == include_headings
    assert all(
        line == line.lstrip()
        for line in result.text.splitlines()
        if line.lstrip().startswith("#")
    )
    assert "別の節" not in result.text
    assert "無関係" not in result.text
    if not include_title and not include_headings:
        assert result.text == "時分割方式: 短時間で切り替える\n"


def test_flush_headings_keep_paragraph_and_relation_indents_and_section_order():
    """見出しの深さは#の個数で示し、本文の階層・帰結は保持する."""
    source = "# 元\n## OS\n### 方式\n  A: 文\n    -> 帰結\n## 次\n  次の文\n"
    graph, nodes, terms, root = snapshot(source)
    result = reconstruct(
        graph,
        nodes,
        terms,
        root,
        [uid for uid, n in nodes.items() if selectable(n)],
        title="デモ",
        include_headings=True,
    )
    assert result.text == source.replace("# 元", "# デモ")
    assert result.valid, result.warnings
    assert semantic_edges(parse2net_uncached(source)) == semantic_edges(
        parse2net_uncached(result.text),
    )
