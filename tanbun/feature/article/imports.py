"""Articleのimport宣言と名前空間参照。通常の読書メモの構文は変更しない."""

import json
import re
from dataclasses import dataclass, replace

from fastapi import HTTPException
from neomodel import adb

from tanbun.feature.language_service.analysis import DocumentAnalysis, analyze
from tanbun.feature.parsing.check.unresolved import find_term_references
from tanbun.feature.parsing.issue import ParseIssue, SourceRange
from tanbun.feature.repo.search_text import q_plain_search_text

from .domain import ArticleImport, ImportedDefinition, ImportRef

DECLARATION = re.compile(r'^\s*@import\s+("(?:[^"\\]|\\.)*")\s+as\s+([A-Z]{1,8})\s*$')
QUALIFIED = re.compile(r"^([A-Z]{1,8})\.(.+)$")
MAX_IMPORTED_TEXT = 500_000


@dataclass(frozen=True)
class ImportDocument:
    """import行を空行に置き換え、元の行番号と宣言の位置を保つ."""

    text: str
    declarations: dict[str, tuple[str, int]]
    issues: tuple[ParseIssue, ...]


def import_issue(code: str, message: str, line: int) -> ParseIssue:
    """importの診断を通常の文書診断と同じ形式にする."""
    return ParseIssue(code=code, message=message, source_range=SourceRange(line, 0, 1))


def parse_import_document(text: str) -> ImportDocument:
    """JSON文字列のResource名と大文字の別名を読む。無効な行も診断として残す."""
    lines, declarations, issues = [], {}, []
    for index, line in enumerate(text.splitlines()):
        if not line.lstrip().startswith("@import"):
            lines.append(line)
            continue
        lines.append("")
        match = DECLARATION.fullmatch(line)
        if match is None:
            issues.append(
                import_issue(
                    "invalid-import",
                    '@import "Resource名" as A の形式で指定してください。',
                    index,
                ),
            )
            continue
        title, alias = match.groups()
        try:
            name = json.loads(title)
        except ValueError:
            issues.append(
                import_issue("invalid-import", "Resource名の引用符が不正です。", index),
            )
            continue
        if alias in declarations:
            issues.append(
                import_issue(
                    "duplicate-import",
                    f"importの別名「{alias}」が重複しています。",
                    index,
                ),
            )
        else:
            declarations[alias] = (name, index)
    return ImportDocument("\n".join(lines), declarations, tuple(issues))


async def _load_bindings(
    owner: str,
    refs: list[ImportRef],
    saved: list[ArticleImport],
    document: ImportDocument,
) -> dict[str, ArticleImport]:
    """表示名ではなくIDで所有者を確認し、名前空間の結び付きを作る."""
    previous = {(item.alias, item.resource_id): item for item in saved}
    rows, _ = (
        await adb.cypher_query(
            "MATCH (r:Resource) WHERE r.uid IN $ids "
            "MATCH (r)-[:PARENT*0..]->()-[:OWNED]->(:User {uid:$owner}) "
            "RETURN DISTINCT r.uid,r.title",
            {"ids": [ref.resource_id.hex for ref in refs], "owner": owner},
        )
        if refs
        else ([], [])
    )
    resources = dict(rows)
    bindings = {}
    for ref in refs:
        if ref.alias not in document.declarations:
            continue
        old = previous.get((ref.alias, ref.resource_id))
        title = old.resource_name if old else resources.get(ref.resource_id.hex)
        if title is None:
            raise HTTPException(404, "importするResourceが見つかりません。")
        bindings[ref.alias] = ArticleImport(
            alias=ref.alias,
            resource_id=ref.resource_id,
            resource_name=title,
        )
    bindings.update(await _bind_named_declarations(owner, document, bindings))
    return bindings


async def _bind_named_declarations(
    owner: str,
    document: ImportDocument,
    known: dict[str, ArticleImport],
) -> dict[str, ArticleImport]:
    """手入力の宣言は本人の同名Resourceが一つだけのときに限りIDへ結ぶ."""
    pending = {
        alias: name
        for alias, (name, _) in document.declarations.items()
        if alias not in known
    }
    if not pending:
        return {}
    rows, _ = await adb.cypher_query(
        "UNWIND $titles AS title "
        "MATCH (r:Resource) WHERE r.title=title OR r.title='# '+title "
        "MATCH (r)-[:PARENT*0..]->()-[:OWNED]->(:User {uid:$owner}) "
        "RETURN DISTINCT title,r.uid,r.title",
        {"titles": list(set(pending.values())), "owner": owner},
    )
    found = {}
    for name, uid, title in rows:
        found.setdefault(name, []).append((uid, title))
    return {
        alias: ArticleImport(
            alias=alias,
            resource_id=found[name][0][0],
            resource_name=found[name][0][1],
        )
        for alias, name in pending.items()
        if len(found.get(name, [])) == 1
    }


async def _load_definitions(
    owner: str,
    text: str,
    bindings: dict[str, ArticleImport],
    saved: list[ArticleImport],
) -> dict[tuple[str, str], list[ImportedDefinition]]:
    """使用している名前だけを検索し、以前保存した定義は再取得しない."""
    previous = {(item.alias, item.resource_id): item for item in saved}
    requested = {}
    for reference in find_term_references(text):
        match = QUALIFIED.fullmatch(reference.name)
        if match and match[1] in bindings:
            requested[match[1], match[2]] = bindings[match[1]]
    lookups, resolved = [], {}
    for (alias, name), binding in requested.items():
        old = previous.get((alias, binding.resource_id))
        frozen = (
            next(
                (
                    definition
                    for definition in old.definitions
                    if definition.name == name
                ),
                None,
            )
            if old
            else None
        )
        if frozen:
            resolved[alias, name] = [frozen]
        else:
            lookups.append({
                "alias": alias,
                "name": name,
                "resource_id": binding.resource_id.hex,
            })
    if lookups:
        rows, _ = await adb.cypher_query(
            "UNWIND $lookups AS lookup "
            "MATCH (r:Resource {uid:lookup.resource_id})"
            "-[:PARENT*0..]->()-[:OWNED]->(:User {uid:$owner}) "
            "MATCH (s:Sentence {resource_uid:r.uid})"
            "<-[:DEF]-(:Term)-[:ALIAS*0..]->(term:Term) "
            f"WHERE {q_plain_search_text('term.val')}=lookup.name "
            "RETURN DISTINCT lookup.alias,lookup.name,s.uid,s.val",
            {"lookups": lookups, "owner": owner},
        )
        for alias, name, uid, definition in rows:
            resolved.setdefault((alias, name), []).append(
                ImportedDefinition(name=name, sentence_id=uid, text=definition),
            )
    return resolved


async def resolve_imports(
    owner: str,
    text: str,
    refs: list[ImportRef],
    saved: list[ArticleImport],
) -> tuple[list[ArticleImport], tuple[ParseIssue, ...]]:
    """所有Resourceの必要な定義だけを検索し、保存済みの定義は凍結する."""
    document = parse_import_document(text)
    bindings = await _load_bindings(owner, refs, saved, document)
    issues = list(document.issues)
    for alias, (_, line) in document.declarations.items():
        if alias not in bindings:
            issues.append(
                import_issue(
                    "unbound-import",
                    f"import「{alias}」の参照先を用語補完で選択してください。",
                    line,
                ),
            )
    resolved = await _load_definitions(owner, document.text, bindings, saved)
    for (alias, name), definitions in resolved.items():
        if len(definitions) == 1:
            bindings[alias].definitions.append(definitions[0])
        else:
            issues.append(
                import_issue(
                    "ambiguous-import-term",
                    f"{alias}.{name}は複数の定義があります。",
                    document.declarations[alias][1],
                ),
            )
    imports = list(bindings.values())
    if (
        sum(len(definition.text) for item in imports for definition in item.definitions)
        > MAX_IMPORTED_TEXT
    ):
        raise HTTPException(
            422,
            "importした定義が大きすぎます。参照を減らしてください。",
        )
    return imports, tuple(issues)


def analyze_imported_article(
    title: str,
    text: str,
    imports: list[ArticleImport],
    issues: tuple[ParseIssue, ...],
) -> DocumentAnalysis:
    """解決した名前だけを解析用の別名定義へ接続し、元の行番号で診断を返す."""
    body = parse_import_document(text).text
    wrapped = not body.lstrip().startswith("# ")
    prepared = (
        "# " + title + "\n" + "\n".join("  " + line for line in body.splitlines())
        if wrapped
        else body
    )
    names = [
        f"{item.alias}.{definition.name}"
        for item in imports
        for definition in item.definitions
    ]
    if names:
        prepared += "\n## Article imports\n" + "\n".join(
            f"  {name} | Article imported definition {index}"
            for index, name in enumerate(names)
        )
    analysis = analyze(prepared.rstrip("\r\n") + "\n")
    diagnostics = []
    for issue in analysis.diagnostics:
        line = issue.source_range.line - int(wrapped)
        if 0 <= line < len(text.splitlines()):
            shift = 2 if wrapped else 0
            source = issue.source_range
            diagnostics.append(
                replace(
                    issue,
                    source_range=SourceRange(
                        line,
                        max(0, source.start_character - shift),
                        max(0, source.end_character - shift),
                    ),
                ),
            )
    return replace(
        analysis,
        diagnostics=(*issues, *diagnostics),
        statistics=replace(analysis.statistics, line_count=len(text.splitlines())),
    )
