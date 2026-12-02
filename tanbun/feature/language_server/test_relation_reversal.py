"""関係反転のLSP接続・UTF-16・文書version・非保存の検証."""
# ruff: noqa: PLR2004

from lsprotocol import types

from .test_embedding import actions
from .test_rename import server_with_document


def test_reversal_returns_multiline_utf16_edit_without_saving(tmp_path):
    """Code Actionは現在バッファの編集案だけを返す."""
    text = "# メモ\n  親\n    -> 子😀\n"
    server, identifier = server_with_document(tmp_path, text)
    [action] = actions(server, identifier, 2)
    assert action.title == "関係を保って順番を反転: 子😀"
    assert action.kind == types.CodeActionKind.RefactorRewrite
    [edit] = action.edit.changes[identifier.uri]
    assert edit.range == types.Range(types.Position(1, 0), types.Position(2, 10))
    assert edit.new_text == "  子😀\n    <- 親"
    assert server.workspace.get_text_document(identifier.uri).source == text
    assert not (tmp_path / "日本語.tb").exists()
    assert actions(server, identifier, 2, only=[types.CodeActionKind.QuickFix]) == []


def test_reversal_version_and_embedding_coexist(tmp_path):
    """既存の埋め込み補完を消さず、対応クライアントにはversionを返す."""
    text = "# メモ\n  用語: 説明\n  親\n    -> 用語を使う\n"
    server, identifier = server_with_document(tmp_path, text)
    server.protocol.client_capabilities.workspace = types.WorkspaceClientCapabilities(
        workspace_edit=types.WorkspaceEditClientCapabilities(document_changes=True),
    )
    result = actions(server, identifier, 3, only=[types.CodeActionKind.Refactor])
    assert len(result) == 2
    reversal = next(action for action in result if "順番を反転" in action.title)
    [change] = reversal.edit.document_changes
    assert change.text_document.version == 2
    assert change.text_document.uri == identifier.uri
    assert change.edits[0].new_text == "  用語を使う\n    <- 親"
