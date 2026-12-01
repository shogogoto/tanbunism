"""Tanbun言語サービスAPIのテスト."""

from collections.abc import Generator

import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient

from tanbun.feature.language_service.router import language_router


@pytest.fixture
def client() -> Generator[TestClient]:
    """終了時にworker threadも閉じるHTTP client.

    Yields:
        テスト対象APIのclient。

    """
    app = FastAPI()
    app.include_router(language_router())
    with TestClient(app) as test_client:
        yield test_client


def test_analysis_exposes_common_diagnostics(client: TestClient) -> None:
    """Webにも共通の人向け診断を返す."""
    response = client.post("/language/analysis", json={"text": "invalid\n"})

    assert response.status_code == status.HTTP_200_OK
    result = response.json()
    assert result["diagnostics"][0]["code"] == "missing-title"
    assert result["statistics"]["line_count"] == 1


def test_document_embedding_preview_lists_candidates_and_blocked_lines(client):
    """Webでも行ごとに選択するための候補と理由を非保存で得られる."""
    response = client.post(
        "/language/embedding-preview",
        json={
            "text": "# title\n  記憶: 説明\n  心: 一\n  心: 二\n  記憶\n  心\n",
        },
    )
    assert response.status_code == status.HTTP_200_OK
    normal, blocked = response.json()
    assert normal["before"] == "  記憶"
    assert normal["after"] == "  {記憶}"
    assert normal["warning"] is None
    assert blocked["edits"] == []
    assert "心" in blocked["warning"]


def test_embedding_completion_is_shared_and_does_not_partially_edit_on_conflict(client):
    """HTTPでも同じ一括補完と、重複定義による全体中止を返す."""
    text = "# title\n  長期記憶: 説明\n  記憶: 説明\n  😀長期記憶と記憶\n"
    body = {"text": text, "position": {"line": 3, "character": 0}}
    response = client.post("/language/embedding-completion", json=body)
    assert response.status_code == status.HTTP_200_OK
    result = response.json()
    assert result["warning"] is None
    assert [edit["new_text"] for edit in result["edits"]] == ["{長期記憶}", "{記憶}"]
    assert result["edits"][0]["source_range"] == {
        "line": 3,
        "start_character": 3,
        "end_character": 7,
    }
    body["text"] += "  記憶: 再定義\n"
    conflict = client.post("/language/embedding-completion", json=body)
    assert conflict.status_code == status.HTTP_200_OK
    assert conflict.json()["edits"] == []
    assert "記憶" in conflict.json()["warning"]


def test_analysis_exposes_all_unresolved_references(client: TestClient) -> None:
    """Web簡易エディタにも未定義参照を全件返す."""
    text = "# title\n  {不足A}\n  `不足B`\n"

    response = client.post("/language/analysis", json={"text": text})

    assert response.status_code == status.HTTP_200_OK
    diagnostics = response.json()["diagnostics"]
    assert [item["code"] for item in diagnostics] == [
        "undefined-term",
        "undefined-quoterm",
    ]
    assert [item["source_range"]["line"] for item in diagnostics] == [1, 2]


def test_embedding_name_is_shared_with_http_completion_and_preview(client):
    """定義名内の補完をWebとLSPで共用する。全体一覧にも同じ案を出す."""
    text = "# title\n  記憶: 説明\n  長期記憶: 説明\n"
    response = client.post(
        "/language/embedding-completion",
        json={"text": text, "position": {"line": 2, "character": 0}},
    )
    assert response.status_code == status.HTTP_200_OK
    [edit] = response.json()["edits"]
    assert edit["new_text"] == "{記憶}"
    preview = client.post("/language/embedding-preview", json={"text": text})
    assert preview.status_code == status.HTTP_200_OK
    [row] = preview.json()
    assert row["after"] == "  長期{記憶}: 説明"
    assert row["edits"] == [edit]


def test_definition_exposes_same_document_location(client: TestClient) -> None:
    """Webにも文書内の定義位置を返す."""
    text = "# title\n  身体化: 説明\n  {身体化}\n"
    response = client.post(
        "/language/definition",
        json={"text": text, "position": {"line": 2, "character": 4}},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {
        "line": 1,
        "start_character": 2,
        "end_character": 5,
    }


def test_completion_exposes_candidates_and_replace_range(client: TestClient) -> None:
    """Webにも用語補完候補と置換範囲を返す."""
    text = "# title\n  身体化: 説明\n  文中の{身"
    response = client.post(
        "/language/completion",
        json={"text": text, "position": {"line": 2, "character": 7}},
    )

    assert response.status_code == status.HTTP_200_OK
    result = response.json()
    assert result["replace_range"] == {
        "line": 2,
        "start_character": 6,
        "end_character": 7,
    }
    assert result["symbols"] == [{"label": "身体化", "detail": "用語"}]
    assert result["closing"] == "}"


def test_references_preserve_reference_kind(client: TestClient) -> None:
    """Web APIでも参照記法の種類を失わない."""
    text = "# title\n  用語: 説明\n  {用語}\n  対象\n    <- `用語`\n"
    response = client.post(
        "/language/references",
        json={"text": text, "position": {"line": 1, "character": 3}},
    )

    assert response.status_code == status.HTTP_200_OK
    groups = response.json()
    assert [item["kind"] for item in groups] == [
        "embedded-term",
        "quoterm",
    ]
    assert [len(item["references"]) for item in groups] == [1, 1]


def test_completion_exposes_metadata_keys(client: TestClient) -> None:
    """共有APIでも@に続くメタデータキーを補完する."""
    response = client.post(
        "/language/completion",
        json={"text": "# title\n  @", "position": {"line": 1, "character": len("  @")}},
    )

    assert response.status_code == status.HTTP_200_OK
    result = response.json()
    assert [item["label"] for item in result["symbols"]] == [
        "author",
        "published",
        "url",
    ]
    assert result["closing"] == " "
    assert result["replace_range"] == {
        "line": 1,
        "start_character": len("  @"),
        "end_character": len("  @"),
    }
