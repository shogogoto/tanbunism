"""UUIDを保持したグラフから、階層と関係を持つメモを組み立てる."""

from collections import Counter
from dataclasses import dataclass
from uuid import UUID

import networkx as nx
from lark import Token
from pydantic import BaseModel

from tanbun.feature.domain.graph.edge_type import EdgeType
from tanbun.feature.domain.types import Duplicable
from tanbun.feature.parsing.primitive.quoterm.domain import Quoterm
from tanbun.feature.parsing.primitive.term import Term
from tanbun.feature.parsing.sysnet.sysnode import KNode

from .inline import conclusion_parts, memo_title
from .inspection import inspect_memo

MAX_SELECTED = 100
MAX_RELATIONS = 1000
MAX_DEPTH = 40
MAX_TEXT_CHARS = 64000


class ReconstructedMemoLine(BaseModel):
    """出力の一部分。複数行・再登場も元の単文IDでまとめて選択する."""

    text: str
    source_id: UUID | None = None


class ReconstructedMemo(BaseModel):
    """再構成結果。検査エラーがあってもデモ用の本文と理由を返す."""

    text: str
    warnings: list[str]
    valid: bool
    lines: list[ReconstructedMemoLine]


def selectable(node: KNode) -> bool:
    """見出し・引用位置・付加情報は選択する単文本体ではない."""
    return (
        isinstance(node, (str, Duplicable))
        and not isinstance(node, (Token, Quoterm))
        and not str(node).lstrip().startswith(("#", "@"))
    )


def outline(g: nx.MultiDiGraph, root: UUID) -> tuple[list[UUID], dict[UUID, UUID]]:
    """BELOWの最初の子からSIBLINGを辿る。欠けた兄弟も順序計算には使う."""
    order, parents = [], {}
    # Relation targets are not BELOW children of the document root, but their
    # own detail blocks still have parents. Build that lookup independently.
    for parent in g.nodes:
        pending = list(EdgeType.BELOW.succ(g, parent))
        siblings_seen = set()
        while pending:
            child = pending.pop()
            if child in siblings_seen:
                msg = "階層または兄弟順に循環があるため、メモを再構成できません。"
                raise ValueError(msg)
            siblings_seen.add(child)
            parents.setdefault(child, parent)
            pending.extend(EdgeType.SIBLING.succ(g, child))
    seen = set()
    stack = [(root, None, frozenset())]
    while stack:
        node, parent, ancestors = stack.pop()
        if node in ancestors:
            msg = "階層または兄弟順に循環があるため、メモを再構成できません。"
            raise ValueError(msg)
        if node in seen:
            continue
        seen.add(node)
        order.append(node)
        path = ancestors | {node}
        siblings = list(EdgeType.SIBLING.succ(g, node))
        children = list(EdgeType.BELOW.succ(g, node))
        stack.extend((n, parent, path) for n in reversed(siblings))
        stack.extend((n, node, path) for n in reversed(children))
    order.extend(sorted(set(g.nodes) - seen, key=str))
    return order, parents


@dataclass(frozen=True)
class _Line:
    node: UUID
    depth: int
    prefix: str = ""
    reference: bool = False
    edge: tuple | None = None


def reconstruct(
    g: nx.MultiDiGraph,
    nodes: dict[UUID, KNode],
    terms: dict[UUID, Term],
    root: UUID,
    selected: list[UUID],
    *,
    title: str,
    include_title: bool = True,
    include_headings: bool = False,
) -> ReconstructedMemo:
    """選択外の文を追加せず、表示と参照を分けて有限の単文メモに戻す."""
    chosen = set(selected)
    if not chosen or len(chosen) > MAX_SELECTED:
        msg = f"単文を1〜{MAX_SELECTED}件選択してください。"
        raise ValueError(msg)
    if any(n not in nodes or not selectable(nodes[n]) for n in chosen):
        msg = "このリソース内の単文だけを選択してください。"
        raise ValueError(msg)
    order, parents = outline(g, root)
    if include_headings:
        chosen |= _heading_ancestors(chosen, parents, nodes, root)
    rank = {n: i for i, n in enumerate(order)}
    ordered = sorted(chosen, key=lambda n: rank.get(n, len(rank)))
    canonical = _canonical_nodes(g, nodes)
    parents = {n: canonical[p] for n, p in parents.items()}
    relations, warnings = _selected_relations(g, chosen, canonical)
    lines = _plan(ordered, parents, relations)
    references = Counter(line.node for line in lines if line.reference)
    names = _reference_names(ordered, terms, references)
    rendered = _render_memo(
        lines,
        nodes,
        terms,
        names,
        title=title,
        include_title=include_title,
    )
    text = "\n".join(line.text for line in rendered) + "\n"
    if len(text) > MAX_TEXT_CHARS:
        msg = "再構成したメモが長すぎます。選択範囲を小さくしてください。"
        raise ValueError(msg)
    inspection = inspect_memo(text)
    warnings.extend(issue.message for issue in inspection.errors)
    return ReconstructedMemo(
        text=text,
        warnings=list(dict.fromkeys(warnings)),
        valid=not inspection.errors,
        lines=rendered,
    )


def _render_memo(lines, nodes, terms, names, *, title, include_title):
    output = (
        [ReconstructedMemoLine(text=f"# {memo_title(title)}")] if include_title else []
    )
    section_depth = 0
    for line in lines:
        value = str(nodes[line.node]).lstrip()
        if not line.reference and value.startswith("#"):
            output.append(ReconstructedMemoLine(text=value))
            section_depth = line.depth
            continue
        depth = (
            max(1, line.depth - section_depth)
            if section_depth
            else line.depth - int(not include_title)
        )
        rendered = _Line(
            line.node,
            depth,
            line.prefix,
            line.reference,
            line.edge,
        )
        output.extend(
            ReconstructedMemoLine(
                text=text,
                source_id=line.node if selectable(nodes[line.node]) else None,
            )
            for text in _render_line(rendered, nodes, terms, names)
        )
    return output


def _heading_ancestors(chosen, parents, nodes, root):
    """選択単文を包む小見出しだけを加え、他の節や単文を混ぜない."""
    headings = set()
    for node in chosen:
        seen = {node}
        parent = parents.get(node)
        while parent is not None and parent != root and parent not in seen:
            seen.add(parent)
            if str(nodes.get(parent, "")).lstrip().startswith("#"):
                headings.add(parent)
            parent = parents.get(parent)
    return headings


def _render_line(line, nodes, terms, names):
    if line.reference:
        return [f"{'  ' * line.depth}{line.prefix}`{names[line.node]}`"]
    parts = conclusion_parts(str(nodes[line.node]))
    result = []
    for index, part in enumerate(parts):
        depth = line.depth + index
        if depth > MAX_DEPTH:
            msg = "帰結の連鎖が深すぎます。選択範囲を小さくしてください。"
            raise ValueError(msg)
        content = (
            _declaration(part, terms.get(line.node), names.get(line.node))
            if index == 0
            else part
        )
        indentation = "  " * depth
        content = content.replace("\n", f"\\\n{indentation}  ")
        result.append(f"{indentation}{line.prefix if index == 0 else '-> '}{content}")
    return result


def _declaration(value, term, reference_name):
    alias = term.alias if term else None
    if reference_name and not (term and (term.alias or term.names)):
        alias = reference_name
    declarations = ", ".join(term.names) if term else ""
    body = str(value)
    content = f"{declarations}: {body}" if declarations else body
    return f"{alias} | {content}" if alias else content


def _canonical_nodes(g, nodes):
    # A Quoterm is an occurrence of an existing definition, not another concept.
    canonical = {n: n for n in g.nodes}
    for n, value in nodes.items():
        if isinstance(value, Quoterm):
            targets = list(EdgeType.QUOTERM.succ(g, n))
            if targets:
                canonical[n] = targets[0]
    return canonical


def _selected_relations(g, chosen, canonical):
    relations = set()
    warnings = []
    for start, end, data in g.edges(data=True):
        a, b = canonical[start], canonical[end]
        kind = data["type"]
        if kind == EdgeType.RESOLVED and a in chosen and b not in chosen:
            warnings.append(
                "選択外に参照先の定義があります。必要な定義も選択してください。",
            )
        if a not in chosen or b not in chosen:
            continue
        if kind in {EdgeType.ANTI, EdgeType.SIMILAR}:
            a, b = sorted((a, b), key=str)
        if kind in _RELATIONS:
            relations.add((a, b, kind))
    if len(relations) > MAX_RELATIONS:
        msg = "選択した単文間の関係が多すぎます。選択範囲を小さくしてください。"
        raise ValueError(msg)
    return relations, warnings


_RELATIONS = {
    EdgeType.TO: ("-> ", "<- "),
    EdgeType.EXAMPLE: ("ex. ", "xe. "),
    EdgeType.ANTI: ("<-> ", "<-> "),
    EdgeType.SIMILAR: ("~= ", "~= "),
    EdgeType.REF: ("ref. ", None),
    EdgeType.BY: ("by. ", None),
    EdgeType.WHERE: ("where. ", None),
}


def _plan(ordered, parents, relations):  # noqa: C901 - bounded graph traversal
    """階層配置を優先する。別の親を持つ関係先は前方参照にする."""
    chosen = set(ordered)
    children = {n: [] for n in ordered}
    for n in ordered:
        if parents.get(n) in chosen:
            children[parents[n]].append(n)
    roots = [n for n in ordered if parents.get(n) not in chosen]
    neighbors = _neighbor_index(ordered, relations)
    seen, used, result = set(), set(), []
    stack = [_Line(n, 1) for n in reversed(roots)]
    while stack:
        line = stack.pop()
        if line.edge is not None:
            if line.edge in used:
                continue
            used.add(line.edge)
        node = line.node
        if line.depth > MAX_DEPTH:
            msg = "再構成したメモが深すぎます。選択範囲を小さくしてください。"
            raise ValueError(msg)
        if line.reference or node in seen:
            if not line.prefix and node in roots:
                continue
            result.append(_Line(node, line.depth, line.prefix, reference=True))
            continue
        seen.add(node)
        result.append(line)
        related = []
        for target, prefix, edge in neighbors[node]:
            # A structurally placed source will emit its forward relation at
            # its own position; don't pull it into a different detail block.
            if edge[0] == target and target in parents and target not in seen:
                continue
            related.append(
                _Line(
                    target,
                    line.depth + 1,
                    prefix,
                    reference=target in parents,
                    edge=edge,
                ),
            )
        stack.extend(reversed(related))
        stack.extend(_Line(n, line.depth + 1) for n in reversed(children[node]))
    if seen != chosen:
        msg = "階層が循環しているため、メモを再構成できません。"
        raise ValueError(msg)
    return result


def _neighbor_index(ordered, relations):
    """正方向を先に、同種の関係先は元の文章順にする。UUID順に依存しない."""
    neighbors = {n: [] for n in ordered}
    rank = {n: i for i, n in enumerate(ordered)}
    for edge in relations:
        a, b, kind = edge
        forward, backward = _RELATIONS[kind]
        neighbors[a].append((b, forward, edge))
        if backward is not None:
            neighbors[b].append((a, backward, edge))
    for node, items in neighbors.items():
        items.sort(
            key=lambda item, source=node: (
                list(_RELATIONS).index(item[2][2]),
                item[2][0] != source,
                rank[item[0]],
            ),
        )
    return neighbors


def _reference_names(ordered, terms, references):
    """既存の名前を優先し、無名の再登場だけに衝突しないaliasを作る."""
    occupied = {
        name.replace("{", "").replace("}", "")
        for term in terms.values()
        for name in (*term.names, term.alias or "")
    }
    names = {}
    for index, node in enumerate(ordered, 1):
        if node not in references:
            continue
        term = terms.get(node)
        if term and (term.alias or term.names):
            names[node] = term.alias or term.names[0].replace("{", "").replace("}", "")
            continue
        name = f"demo_{index}"
        while name in occupied:
            name += "_"
        occupied.add(name)
        names[node] = name
    return names
