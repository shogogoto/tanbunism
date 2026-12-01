"""確認用のLSPコマンドは未保存文書を読み、編集や保存を実行しない."""
# ruff: noqa: PLR2004

from unittest.mock import Mock

from .embedding_review import PREVIEW_EMBEDDINGS
from .test_embedding import actions
from .test_rename import server_with_document


def test_review_command_returns_all_rows_utf16_and_blocked_reasons(tmp_path):
    """未保存の全行を読み、UTF-16位置と実行不能の理由を非保存で返す."""
    text = "# title\n  記憶: 説明\n  心: 一\n  心: 二\n  😀記憶\n  心\n"
    server, identifier = server_with_document(tmp_path, text)
    server.workspace_apply_edit = Mock()
    result = server.protocol.fm.commands[PREVIEW_EMBEDDINGS](identifier.uri)
    assert result["uri"] == identifier.uri
    assert result["version"] == 2
    assert [row["line"] for row in result["rows"]] == [4, 5]
    normal, blocked = result["rows"]
    assert normal["after"] == "  😀{記憶}"
    assert normal["edits"][0]["range"] == {
        "start": {"line": 4, "character": 4},
        "end": {"line": 4, "character": 6},
    }
    assert blocked["edits"] == []
    assert "心" in blocked["warning"]
    assert server.workspace.get_text_document(identifier.uri).source == text
    server.workspace_apply_edit.assert_not_called()


def test_review_action_requires_ui_capability_and_is_available_on_empty_current_line(
    tmp_path,
):
    """一覧UIのあるクライアントには、現在行が対象外でも全行確認を提示する."""
    server, identifier = server_with_document(
        tmp_path,
        "# title\n  記憶: 説明\n  記憶\n",
    )
    assert actions(server, identifier, 0) == []
    server.protocol.client_capabilities.experimental = {"tanbunEmbeddingReview": True}
    [action] = actions(server, identifier, 0)
    assert action.edit is None
    assert action.command.command == PREVIEW_EMBEDDINGS
    assert action.command.arguments == [identifier.uri]
    assert len(actions(server, identifier, 2)) == 2
