"""全行の埋め込み候補をクライアントへ渡す、非保存のLSPコマンド."""

from lsprotocol import types
from pygls.lsp.server import LanguageServer

from tanbun.feature.language_service import preview_document_embeddings

PREVIEW_EMBEDDINGS = "tanbun.previewEmbeddings"


def review_action(server: LanguageServer, uri: str) -> list[types.CodeAction]:
    """一覧UIを持つクライアントだけに、ファイル全体の確認操作を提示する."""
    experimental = server.protocol.client_capabilities.experimental
    if not isinstance(experimental, dict) or not experimental.get(
        "tanbunEmbeddingReview",
    ):
        return []
    title = "用語の埋め込み補完を一覧で確認 (ファイル全体)"
    return [
        types.CodeAction(
            title=title,
            kind=types.CodeActionKind.RefactorRewrite,
            command=types.Command(
                title=title,
                command=PREVIEW_EMBEDDINGS,
                arguments=[uri],
            ),
        ),
    ]


def register_embedding_review(server: LanguageServer, to_client_range) -> None:
    """ExecuteCommandの応答で候補を返す。適用・保存はここでは行わない."""

    @server.command(PREVIEW_EMBEDDINGS)
    def preview(ls: LanguageServer, uri: str) -> dict:
        document = ls.workspace.get_text_document(uri)
        rows = []
        for row in preview_document_embeddings(document.source):
            edits = []
            for edit in row.completion.edits:
                span = to_client_range(
                    document.source,
                    edit.source_range,
                    document.position_codec,
                )
                edits.append({
                    "range": {
                        "start": {
                            "line": span.start.line,
                            "character": span.start.character,
                        },
                        "end": {"line": span.end.line, "character": span.end.character},
                    },
                    "newText": edit.new_text,
                })
            rows.append({
                "line": row.line,
                "before": row.before,
                "after": row.after,
                "warning": row.completion.warning,
                "edits": edits,
            })
        return {"uri": uri, "version": document.version, "rows": rows}
