"""用語の埋め込み補完Code Actionとworkspace・UTF-16・警告の検証."""
# ruff: noqa: PLR2004

from unittest.mock import Mock

import pytest
from lsprotocol import types

from .test_rename import server_with_document


def actions(server, identifier, line, *, only=None, automatic=False):
    """指定行のCode Actionを実際の登録handlerに要求する."""
    return server.protocol.fm.features[types.TEXT_DOCUMENT_CODE_ACTION](
        types.CodeActionParams(
            text_document=identifier,
            range=types.Range(
                start=types.Position(line, 0),
                end=types.Position(line, 0),
            ),
            context=types.CodeActionContext(
                diagnostics=[],
                only=only,
                trigger_kind=(
                    types.CodeActionTriggerKind.Automatic
                    if automatic
                    else types.CodeActionTriggerKind.Invoked
                ),
            ),
        ),
    )


def test_code_action_current_line_utf16_unsaved_workspace_and_no_writes(tmp_path):
    """ディスクより未保存定義を優先し、対象行だけの編集を返す."""
    path = tmp_path / "terms.kn"
    path.write_text("# source\n  古い定義: 説明\n")
    text = "# title\n  😀長期記憶から記憶\n  記憶\n"
    server, identifier = server_with_document(tmp_path, text)
    server.workspace.put_text_document(
        types.TextDocumentItem(
            uri=path.as_uri(),
            language_id="tanbun",
            version=3,
            text="# source\n  長期記憶: 説明\n  記憶: 説明\n",
        ),
    )
    [action] = actions(server, identifier, 1)
    assert server.protocol.server_capabilities.code_action_provider
    assert action.title == "用語の埋め込み補完"
    assert action.kind == types.CodeActionKind.RefactorRewrite
    assert action.disabled is None
    edits = action.edit.changes[identifier.uri]
    assert [edit.new_text for edit in edits] == ["{長期記憶}", "{記憶}"]
    assert edits[0].range == types.Range(types.Position(1, 4), types.Position(1, 8))
    assert all(edit.range.start.line == 1 for edit in edits)
    assert server.workspace.get_text_document(identifier.uri).source == text
    assert path.read_text() == "# source\n  古い定義: 説明\n"


@pytest.mark.parametrize("automatic", [False, True])
def test_duplicate_used_term_disables_all_edits_and_warns_only_on_invocation(
    tmp_path,
    automatic,
):
    """ローカル定義がなく外部候補が複数なら、自動問い合わせ以外で警告する."""
    (tmp_path / "terms.kn").write_text("# source\n  記憶: 別の定義\n")
    (tmp_path / "other.kn").write_text("# other\n  記憶: さらに別の定義\n")
    server, identifier = server_with_document(tmp_path, "# title\n  記憶\n")
    server.window_show_message = Mock()
    [action] = actions(server, identifier, 1, automatic=automatic)
    assert action.edit is None
    assert action.command is None
    assert "記憶" in action.disabled.reason
    if automatic:
        server.window_show_message.assert_not_called()
    else:
        [warning] = server.window_show_message.call_args.args
        assert warning.type == types.MessageType.Warning
        assert warning.message == action.disabled.reason


def test_no_matching_terms_no_action_and_kind_filter_is_respected(tmp_path):
    """対象なし、対象外の行、QuickFixのみの要求は編集を返さない."""
    server, identifier = server_with_document(
        tmp_path,
        "# 記憶\n  記憶: 説明\n  記憶\n",
    )
    assert actions(server, identifier, 0) == []
    assert actions(server, identifier, 1) == []
    assert actions(server, identifier, 2, only=[types.CodeActionKind.QuickFix]) == []
    assert (
        len(actions(server, identifier, 2, only=[types.CodeActionKind.Refactor])) == 1
    )


def test_versioned_edits_protect_unsaved_target_version(tmp_path):
    """対応クライアントには、編集対象の文書versionを付けて返す."""
    server, identifier = server_with_document(
        tmp_path,
        "# title\n  記憶: 説明\n  記憶\n",
    )
    server.protocol.client_capabilities.workspace = types.WorkspaceClientCapabilities(
        workspace_edit=types.WorkspaceEditClientCapabilities(document_changes=True),
    )
    [action] = actions(server, identifier, 2)
    assert action.edit.changes is None
    [change] = action.edit.document_changes
    assert change.text_document.uri == identifier.uri
    assert change.text_document.version == 2
    assert change.edits[0].new_text == "{記憶}"


def test_local_definition_is_not_ambiguous_with_same_name_in_another_book(tmp_path):
    """定義ジャンプ同様、別文書にある同名定義より現在文書を優先する."""
    (tmp_path / "other.kn").write_text("# other\n  記憶: 別の本の説明\n")
    server, identifier = server_with_document(
        tmp_path,
        "# title\n  記憶: 説明\n  記憶\n",
    )
    server.window_show_message = Mock()
    [action] = actions(server, identifier, 2)
    assert action.disabled is None
    assert action.edit.changes[identifier.uri][0].new_text == "{記憶}"
    server.window_show_message.assert_not_called()
