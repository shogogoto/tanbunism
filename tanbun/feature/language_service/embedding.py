"""辞書を先に作り、現在行の平文だけへ用語の埋め込みを補う."""

from __future__ import annotations

from dataclasses import dataclass

from tanbun.feature.parsing.issue import SourceRange
from tanbun.feature.parsing.tree2net.lineparse import DEF_SEPS

from .definition import DefinitionLocation, SourceDocument
from .symbols import RELATION_PREFIX, extract_term_occurrences

type TermDictionary = dict[str, tuple[DefinitionLocation, ...]]


@dataclass(frozen=True)
class EmbeddingEdit:
    """一つの平文用語の置換。位置はUnicode code point単位."""

    source_range: SourceRange
    new_text: str


@dataclass(frozen=True)
class EmbeddingCompletion:
    """一行分の編集案。重複定義がある場合は編集を一切返さない."""

    edits: tuple[EmbeddingEdit, ...] = ()
    ambiguous_terms: tuple[str, ...] = ()

    @property
    def warning(self) -> str | None:
        """LSP/Webで共用する実行中止の理由."""
        if not self.ambiguous_terms:
            return None
        names = "、".join(f"「{name}」" for name in self.ambiguous_terms)
        return f"{names}は複数箇所で定義されているため、埋め込み補完できません。"


def build_term_dictionary(
    documents: tuple[SourceDocument, ...],
    *,
    current_uri: str | None = None,
) -> TermDictionary:
    """定義位置を保持し、定義ジャンプと同じく現在文書の定義を優先する."""
    sources = {document.uri: document for document in documents}
    entries: dict[str, dict[tuple[str, int], DefinitionLocation]] = {}
    for document in sources.values():
        for symbol in extract_term_occurrences(document.text):
            if not symbol.label or any(char in symbol.label for char in "{}`\r\n"):
                continue
            # 同じ宣言のaliasと同義名が同じ表記でも、再定義とは数えない。
            entries.setdefault(symbol.label, {}).setdefault(
                (document.uri, symbol.source_range.line),
                DefinitionLocation(document.uri, symbol.source_range),
            )
    dictionary = {}
    for name, locations in entries.items():
        local = tuple(place for place in locations.values() if place.uri == current_uri)
        dictionary[name] = local or tuple(locations.values())
    return dictionary


def complete_embeddings(
    text: str,
    line: int,
    dictionary: TermDictionary,
) -> EmbeddingCompletion:
    """左から最長一致で一括補完。採用候補の再定義だけをエラーにする."""
    lines = text.splitlines()
    if not 0 <= line < len(lines):
        return EmbeddingCompletion()
    raw = lines[line]
    start = _sentence_start(raw)
    if start is None:
        return EmbeddingCompletion()
    by_first: dict[str, list[str]] = {}
    for name in sorted(dictionary, key=lambda name: (-len(name), name)):
        if name:
            by_first.setdefault(name[0], []).append(name)
    edits = []
    ambiguous = set()
    for begin, end in _plain_ranges(raw, start):
        cursor = begin
        while cursor < end:
            match = next(
                (
                    name
                    for name in by_first.get(raw[cursor], ())
                    if raw.startswith(name, cursor, end)
                ),
                None,
            )
            if match is None:
                cursor += 1
                continue
            if len(dictionary[match]) > 1:
                ambiguous.add(match)
            edits.append(
                EmbeddingEdit(
                    SourceRange(line, cursor, cursor + len(match)),
                    f"{{{match}}}",
                ),
            )
            cursor += len(match)
    if ambiguous:
        return EmbeddingCompletion(ambiguous_terms=tuple(sorted(ambiguous)))
    return EmbeddingCompletion(edits=tuple(edits))


def _sentence_start(raw: str) -> int | None:
    """行頭の記法と定義名を保護し、説明文の開始位置を返す."""
    start = len(raw) - len(raw.lstrip())
    content = raw[start:]
    relation = RELATION_PREFIX.match(content)
    if relation:
        start += relation.end()
        content = raw[start:]
    if not content or content.startswith(("#", "@", "!", "+++", "when.")):
        return None
    symbols = extract_term_occurrences(raw)
    if symbols:
        end = max(symbol.source_range.end_character for symbol in symbols)
        separators = [raw.find(sep, end) for sep in DEF_SEPS if sep in raw[end:]]
        start = min(separators) + 1 if separators else raw.find("|", end) + 1
    return start


def _plain_ranges(raw: str, start: int):
    """既存の参照や未完のマーク内を除く.

    Yields:
        編集可能な平文の開始・終了位置。

    """
    cursor = start
    while cursor < len(raw):
        begin = cursor
        while cursor < len(raw) and raw[cursor] not in "{}`":
            cursor += 1
        if begin < cursor:
            yield begin, cursor
        if cursor == len(raw):
            return
        opening = raw[cursor]
        if opening == "}":
            cursor += 1
            continue
        if opening == "`":
            closing = raw.find("`", cursor + 1)
            if closing < 0:
                return
            cursor = closing + 1
            continue
        depth = 1
        cursor += 1
        while cursor < len(raw) and depth:
            depth += (raw[cursor] == "{") - (raw[cursor] == "}")
            cursor += 1
