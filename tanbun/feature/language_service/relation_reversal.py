"""関係の向きを維持した、親単文と関係先の表示順の入れ替え."""

from __future__ import annotations

from dataclasses import dataclass

from tanbun.feature.parsing.tree_parse import parse2tree

from .symbols import RELATION_PREFIX

INVERSE = {"->": "<-", "<-": "->", "ex.": "xe.", "xe.": "ex.", "<->": "<->", "~=": "~="}


@dataclass(frozen=True)
class RelationReversal:
    """末尾行を含むブロック全体の置換案。本文は保存しない."""

    start_line: int
    end_line: int
    new_text: str
    label: str


def reverse_relations(text: str, line: int) -> tuple[RelationReversal, ...]:
    """現在の親行または関係行から、安全に反転できる直接の関係を返す."""
    lines = text.splitlines(keepends=True)
    if not 0 <= line < len(lines) or not lines[line].strip():
        return ()
    if RELATION_PREFIX.match(lines[line].lstrip()):
        parent = _parent(lines, line)
        targets = [line]
    else:
        if not _plain(lines[line].strip()):
            return ()
        parent = line
        descendants = [
            index
            for index in range(line + 1, _end(lines, line))
            if lines[index].strip()
        ]
        child_indent = min((_indent(lines[index]) for index in descendants), default=0)
        targets = [
            index for index in descendants if _indent(lines[index]) == child_indent
        ]
    if parent is None or not _plain(lines[parent].strip()):
        return ()
    end = _end(lines, parent)
    while end > parent + 1 and not lines[end - 1].strip():
        end -= 1
    block = lines[parent:end]
    # 継続行や混在インデントを推測して変形しない。
    if any(
        "\t" in raw[: len(raw) - len(raw.lstrip())] or raw.rstrip().endswith("\\")
        for raw in block
    ):
        return ()
    try:
        parse2tree("# reversal\n" + "".join(block).rstrip("\r\n") + "\n")
    except Exception:  # noqa: BLE001 - incomplete blocks are not refactorable
        return ()
    return tuple(
        result
        for target in targets
        if (result := _reverse(lines, parent, target, end)) is not None
    )


def _plain(content: str) -> bool:
    return bool(content) and not (
        content.startswith(("#", "@", "!", "when.")) or RELATION_PREFIX.match(content)
    )


def _indent(raw: str) -> int:
    return len(raw) - len(raw.lstrip(" "))


def _parent(lines: list[str], line: int) -> int | None:
    indent = _indent(lines[line])
    for index in range(line - 1, -1, -1):
        if lines[index].strip() and _indent(lines[index]) < indent:
            return index
    return None


def _end(lines: list[str], line: int) -> int:
    indent = _indent(lines[line])
    for index in range(line + 1, len(lines)):
        if lines[index].strip() and _indent(lines[index]) <= indent:
            return index
    return len(lines)


def _reverse(
    lines: list[str],
    parent: int,
    target: int,
    end: int,
) -> RelationReversal | None:
    content = lines[target].lstrip()
    relation = RELATION_PREFIX.match(content)
    if relation is None or (inverse := INVERSE.get(relation.group().strip())) is None:
        return None
    body = content[relation.end() :].rstrip("\r\n")
    if not _plain(body):
        return None
    base = _indent(lines[parent])
    delta = _indent(lines[target]) - base
    child_end = min(_end(lines, target), end)
    newline = "\r\n" if lines[parent].endswith("\r\n") else "\n"
    promoted = " " * base + body
    descendants = [
        raw[delta:] if raw.strip() else raw for raw in lines[target + 1 : child_end]
    ]
    original = (
        " " * (base + delta) + inverse + " " + lines[parent][base:].rstrip("\r\n")
    )
    remaining = [
        " " * delta + raw if raw.strip() else raw
        for raw in [*lines[parent + 1 : target], *lines[child_end:end]]
    ]
    # 置換範囲には末尾改行を含めず、その有無はエディタの元バッファに任せる。
    replacement = newline.join(
        raw.rstrip("\r\n") for raw in [promoted, *descendants, original, *remaining]
    )
    return RelationReversal(parent, end - 1, replacement, body)
