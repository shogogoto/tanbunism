"""辞書構築と一行の一括埋め込み。DB・LSP・HTTPには依存しない."""
# ruff: noqa: RUF001 - fullwidth colon is part of the language

import pytest

from . import (
    SourceDocument,
    build_term_dictionary,
    complete_embeddings,
    preview_document_embeddings,
)


def embed(line, definitions="長期記憶: 説明\n長期: 説明\n記憶: 説明\n作動記憶: 説明"):
    """独立した辞書を先に構築し、編集案を末尾から適用する."""
    dictionary = build_term_dictionary((SourceDocument("terms", definitions),))
    result = complete_embeddings(line, 0, dictionary)
    for edit in reversed(result.edits):
        span = edit.source_range
        line = line[: span.start_character] + edit.new_text + line[span.end_character :]
    return line, result


def test_leftmost_longest_repeats_and_idempotence():
    """同じ始点なら最長、反復は全て、再実行しても二重に埋め込まない."""
    text, result = embed("長期記憶から作動記憶へ。記憶と長期記憶")
    assert text == "{長期記憶}から{作動記憶}へ。{記憶}と{長期記憶}"
    assert len(result.edits) == 4  # noqa: PLR2004
    assert embed(text)[0] == text


def test_leftmost_wins_even_if_later_match_is_longer():
    """文字被覆の最大化ではなく、左から進むという仕様を固定する."""
    assert embed("abcde", "ab: first\nbcde: second")[0] == "{ab}cde"


@pytest.mark.parametrize(
    "line",
    [
        "# 長期記憶",
        "  @author 記憶",
        "! 記憶",
        "+++ 記憶",
        "when. 記憶",
        "記憶: 説明",
        "記憶：説明",
        "",
        "{記憶}",
        "`記憶`",
        "{未完の記憶",
        "`未完の記憶",
        "{外{記憶}側}",
    ],
)
def test_protected_lines_and_regions_are_not_changed(line):
    """メタデータ・定義名・既存参照・未完の参照を維持する."""
    assert embed(line)[0] == line


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("新語: 長期記憶", "新語: {長期記憶}"),
        ("A | 新語, 別名：記憶", "A | 新語, 別名：{記憶}"),
        ("A | 長期記憶を説明", "A | {長期記憶}を説明"),
        ("  <-> 長期記憶", "  <-> {長期記憶}"),
        ("記憶と{長期記憶}と`記憶`と記憶", "{記憶}と{長期記憶}と`記憶`と{記憶}"),
    ],
)
def test_definition_bodies_relations_and_plain_parts(line, expected):
    """行の記法を保ち、説明や関係先の平文だけを編集する."""
    assert embed(line)[0] == expected


def test_names_synonyms_aliases_and_compound_lookup_keys():
    """既存の辞書抽出と同じ名前を使い、同義名・aliasも照合する."""
    definitions = "L | 長期記憶, long memory: 説明\n作動{記憶}: 説明\n記憶: 説明"
    assert embed("Lとlong memoryと作動記憶", definitions)[0] == (
        "{L}と{long memory}と{作動記憶}"
    )


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("長期記憶: 記憶", "長期{記憶}: {記憶}"),
        ("  長期記憶, 作動記憶：説明", "  長期{記憶}, 作動{記憶}：説明"),
        ("記憶L | 長期記憶: 説明", "記憶L | 長期{記憶}: 説明"),
        ("  <-> 長期記憶: 説明", "  <-> 長期{記憶}: 説明"),
        ("長期{記憶}と記憶: 説明", "長期{記憶}と{記憶}: 説明"),
    ],
)
def test_embed_inside_definition_names_without_changing_aliases(line, expected):
    """定義名の内部でも補完し、既存マークやaliasを変えない."""
    definitions = f"記憶: 説明\n{line}"
    assert embed(line, definitions)[0] == expected
    assert embed(expected, f"記憶: 説明\n{expected}")[0] == expected


def test_definition_name_longest_match_excludes_its_own_names_and_alias():
    """宣言自身の最長名を飛ばして別定義の部分語を探す。相互の自己参照も避ける."""
    line = "L | 作動記憶装置, L装置: 説明"
    definitions = f"記憶: 説明\n作動記憶: 説明\n{line}"
    assert embed(line, definitions)[0] == "L | {作動記憶}装置, L装置: 説明"
    assert embed("記憶と記憶, 記憶: 説明", "記憶と記憶, 記憶: 説明")[0] == (
        "記憶と記憶, 記憶: 説明"
    )


def test_ambiguous_term_inside_name_blocks_body_edits_too():
    """定義名内の重複候補でも行全体を中止し、説明だけを部分編集しない."""
    line = "長期記憶: 心"
    text, result = embed(line, f"記憶: 一\n記憶: 二\n心: 説明\n{line}")
    assert text == line
    assert result.edits == ()
    assert result.ambiguous_terms == ("記憶",)


def test_preview_includes_definition_names_and_keeps_dictionary_keys():
    """一覧にも名の補完を出す。適用後も同じlookup keyで参照できる."""
    text = "# title\n  記憶: 説明\n  長期記憶: 説明\n  長期記憶\n"
    rows = preview_document_embeddings(text)
    assert [row.line for row in rows] == [2, 3]
    assert rows[0].after == "  長期{記憶}: 説明"
    assert rows[1].after == "  {長期記憶}"
    updated = text.replace(rows[0].before, rows[0].after)
    before = build_term_dictionary((SourceDocument("document", text),))
    after = build_term_dictionary((SourceDocument("document", updated),))
    assert before.keys() == after.keys()


def test_only_selected_ambiguous_terms_abort_the_entire_edit():
    """無関係な重複や最長一致で採用しない短い候補の重複は妨げない."""
    definitions = "記憶: 一\n記憶: 二\n長期記憶: 三\n作動記憶: 四"
    assert embed("長期記憶", definitions)[0] == "{長期記憶}"
    original = "作動記憶と記憶"
    text, result = embed(original, definitions)
    assert text == original
    assert result.edits == ()
    assert result.ambiguous_terms == ("記憶",)
    assert "記憶" in result.warning


def test_dictionary_preserves_workspace_duplicates_but_deduplicates_sources():
    """同じURIは最後の内容を使い、同一宣言の同表記を重複扱いしない."""
    dictionary = build_term_dictionary((
        SourceDocument("a", "古い用語: 説明"),
        SourceDocument("b", "記憶: 別定義"),
        SourceDocument("a", "記憶 | 記憶, 記憶: 説明"),
    ))
    assert set(dictionary) == {"記憶"}
    assert len(dictionary["記憶"]) == 2  # noqa: PLR2004
    assert complete_embeddings("記憶", 0, dictionary).edits == ()


def test_current_line_unicode_ranges_crlf_and_invalid_lines():
    """Pythonの位置を返す。他行とCRLFを変えず、存在しない行は編集しない."""
    text = "記憶: 説明\r\n  😀記憶\r\n記憶\r\n"
    dictionary = build_term_dictionary((SourceDocument("a", text),))
    [edit] = complete_embeddings(text, 1, dictionary).edits
    assert (
        edit.source_range.line,
        edit.source_range.start_character,
        edit.source_range.end_character,
    ) == (1, 3, 5)
    assert complete_embeddings(text, -1, dictionary).edits == ()
    assert complete_embeddings(text, 99, dictionary).edits == ()


def test_current_document_dictionary_contains_only_local_definitions():
    """参照だけで定義のない外部用語は、辞書や編集案へ含めない."""
    current = SourceDocument("current", "記憶: この本の説明\n記憶と外部用語")
    dictionary = build_term_dictionary((current,))
    assert [location.uri for location in dictionary["記憶"]] == [current.uri]
    assert "外部用語" not in dictionary
    result = complete_embeddings(current.text, 1, dictionary)
    assert result.warning is None
    assert [edit.new_text for edit in result.edits] == ["{記憶}"]


def test_current_document_real_duplicates_still_abort():
    """現在文書の実際の再定義は隠さない."""
    current = SourceDocument("current", "記憶: 一\n記憶: 二\n記憶")
    dictionary = build_term_dictionary((current,))
    result = complete_embeddings(current.text, 2, dictionary)
    assert result.ambiguous_terms == ("記憶",)
    assert result.edits == ()


def test_document_preview_groups_by_line_and_keeps_blocked_rows():
    """既存の埋め込みや定義名を除き、候補・変更後の行・警告を返す."""
    text = (
        "# title\r\n  記憶: 説明\r\n  心: 一\r\n  心: 二\r\n"
        "  記憶と記憶\r\n  記憶と心\r\n  {記憶}\r\n"
    )
    rows = preview_document_embeddings(text)
    assert [row.line for row in rows] == [4, 5]
    assert rows[0].before == "  記憶と記憶"
    assert rows[0].after == "  {記憶}と{記憶}"
    assert len(rows[0].completion.edits) == 2  # noqa: PLR2004
    assert rows[1].after == rows[1].before
    assert rows[1].completion.edits == ()
    assert "心" in rows[1].completion.warning


def test_document_preview_builds_dictionary_once_and_matches_single_line_results(
    monkeypatch,
):
    """全行走査で辞書や最長一致用索引を行ごとに作り直さない."""
    from unittest.mock import Mock  # noqa: PLC0415

    from . import embedding  # noqa: PLC0415

    text = "# title\n  記憶: 説明\n" + "  記憶と{記憶}\n" * 20
    dictionary = build_term_dictionary((SourceDocument("document", text),))
    build = Mock(wraps=embedding.build_term_dictionary)
    index = Mock(wraps=embedding._candidate_index)  # noqa: SLF001 - ensure one index per file
    monkeypatch.setattr(embedding, "build_term_dictionary", build)
    monkeypatch.setattr(embedding, "_candidate_index", index)
    rows = preview_document_embeddings(text)
    build.assert_called_once()
    index.assert_called_once()
    assert all(
        row.completion == complete_embeddings(text, row.line, dictionary)
        for row in rows
    )
    assert len(rows) == 20  # noqa: PLR2004
    assert preview_document_embeddings("# title\n") == ()
