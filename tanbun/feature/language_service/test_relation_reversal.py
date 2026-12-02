"""表示順を変えても意味的な関係と付加情報を変えない."""

from collections import Counter

import pytest

from tanbun.feature.domain.graph.edge_type import EdgeType
from tanbun.feature.domain.types import Duplicable
from tanbun.feature.parsing.tree2net import parse2net_uncached

from .relation_reversal import reverse_relations


def apply_reversal(text, edit):
    """末尾改行を範囲外に残し、エディタと同じ範囲を置換する."""
    lines = text.splitlines(keepends=True)
    ending = lines[edit.end_line][len(lines[edit.end_line].rstrip("\r\n")) :]
    return (
        "".join(lines[: edit.start_line])
        + edit.new_text
        + ending
        + "".join(lines[edit.end_line + 1 :])
    )


def semantic_graph(text):
    """表示順・階層だけを除き、定義・時刻・意味の方向を比較する."""
    graph = parse2net_uncached(text.rstrip("\r\n") + "\n").g

    def key(node):
        return (type(node), str(node)) if isinstance(node, Duplicable) else node

    return {key(node) for node in graph}, Counter(
        (key(u), key(v), data["type"])
        for u, v, data in graph.edges(data=True)
        if data["type"] not in {EdgeType.BELOW, EdgeType.SIBLING}
    )


@pytest.mark.parametrize("line", [1, 2])
def test_user_example_preserves_time_definition_and_direction(line):
    """親行でも関係行でも同じ編集となり、whenは帰納論理に残る."""
    before = (
        "# メモ\n"
        "  ライプニッツ的理想: 事実に関する論争を証拠に関する規則の導入で解決\n"
        "    -> 帰納論理: 科学の同意の不一致は単に証拠が足りなていないだけ\n"
        "      when. 193X ~ 195X\n"
    )
    expected = (
        "# メモ\n"
        "  帰納論理: 科学の同意の不一致は単に証拠が足りなていないだけ\n"
        "    when. 193X ~ 195X\n"
        "    <- ライプニッツ的理想: 事実に関する論争を証拠に関する規則の導入で解決\n"
    )
    [edit] = reverse_relations(before, line)
    assert apply_reversal(before, edit) == expected
    assert semantic_graph(before) == semantic_graph(expected)


@pytest.mark.parametrize(
    ("marker", "inverse"),
    [
        ("->", "<-"),
        ("<-", "->"),
        ("ex.", "xe."),
        ("xe.", "ex."),
        ("<->", "<->"),
        ("~=", "~="),
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("terminal", [False, True])
def test_supported_relations_keep_both_subtrees_and_surroundings(
    marker,
    inverse,
    newline,
    terminal,
):
    """両側の配下、他の関係、改行形式と末尾改行の有無を維持する."""
    before = newline.join([
        "# メモ",
        "  前の単文",
        "  親",
        "    when. 1900",
        "    親の補足",
        "      -> 別の帰結",
        f"    {marker} 子",
        "      when. 1950",
        "      子の補足",
        "        ex. 具体例",
        "  後の単文",
    ]) + (newline if terminal else "")
    expected = newline.join([
        "# メモ",
        "  前の単文",
        "  子",
        "    when. 1950",
        "    子の補足",
        "      ex. 具体例",
        f"    {inverse} 親",
        "      when. 1900",
        "      親の補足",
        "        -> 別の帰結",
        "  後の単文",
    ]) + (newline if terminal else "")
    [edit] = reverse_relations(before, 6)
    after = apply_reversal(before, edit)
    assert after == expected
    assert semantic_graph(before) == semantic_graph(after)


def test_parent_with_multiple_relations_returns_separate_choices():
    """親の複数関係を勝手に選ばず、関係行からはその一つだけ扱う."""
    text = "# メモ\n  親\n    -> 子1\n    -> 子2\n"
    assert [edit.label for edit in reverse_relations(text, 1)] == ["子1", "子2"]
    [edit] = reverse_relations(text, 3)
    after = apply_reversal(text, edit)
    assert after == "# メモ\n  子2\n    <- 親\n      -> 子1\n"
    assert semantic_graph(text) == semantic_graph(after)


def test_keeps_blank_lines_outside_the_replacement_and_in_both_subtrees():
    """空行は本文と一緒に移し、ブロック末尾の区切りは範囲外に保つ."""
    text = "# メモ\n  親\n\n    補足\n    -> 子\n\n      子の補足\n\n  次\n"
    [edit] = reverse_relations(text, 4)
    after = apply_reversal(text, edit)
    assert after == "# メモ\n  子\n\n    子の補足\n    <- 親\n\n      補足\n\n  次\n"
    assert semantic_graph(text) == semantic_graph(after)


@pytest.mark.parametrize("suffix", ["", "\n", "\r\n"])
def test_last_block_without_following_sibling(suffix):
    """EOFで末尾改行を増減せず、絵文字と本文をそのまま残す."""
    text = "# メモ\n  😀親\n    -> 子\n      when. 1950" + suffix
    [edit] = reverse_relations(text, 2)
    after = apply_reversal(text, edit)
    assert after == "# メモ\n  子\n    when. 1950\n    <- 😀親" + suffix


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("", 0),
        ("# メモ\n", -1),
        ("# メモ\n", 10),
        ("# メモ\n  親\n    ref. 出典\n", 2),
        ("# メモ\n  親\n    when. 1950\n", 2),
        ("# メモ\n  親\n    -> 子\n      -> 孫\n", 3),
        ("# メモ\n  親\\\n    継続\n    -> 子\n", 3),
        ("# メモ\n\t親\n\t\t-> 子\n", 2),
        ("# メモ\n  親\n    ->\n", 2),
    ],
)
def test_does_not_guess_unsafe_or_unsupported_structures(text, line):
    """逆記号がない関係、連鎖の中間、継続行、不正な入力は変更しない."""
    assert reverse_relations(text, line) == ()
