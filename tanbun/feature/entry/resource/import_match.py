"""本文を受け取らず、本人の既存Resourceとファイル一覧を一括照合する."""

from collections import Counter, defaultdict
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from neomodel import adb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .limits import DEFAULT_RESOURCE_UPLOAD_LIMITS

MAX_MATCH_FILES = 500


class MatchStatus(StrEnum):
    """変更なし以外は従来のimport処理で最終判断する."""

    UNCHANGED = "unchanged"
    CHANGED = "changed"
    NEW = "new"
    UNKNOWN = "unknown"


class ImportFileMetadata(BaseModel):
    """ハッシュはJavaScriptで丸められない十進文字列で送る."""

    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=0)
    title: str | None = Field(default=None, max_length=2000)
    txt_hash: str | None = Field(default=None, pattern=r"^(0|[1-9][0-9]{0,18})$")
    path: list[Annotated[str, Field(max_length=512)]] = Field(
        min_length=1,
        max_length=100,
    )
    heading_count: int = Field(ge=0, le=100_000)
    size: int = Field(ge=0)

    @field_validator("txt_hash")
    @classmethod
    def exact_hash(cls, value: str | None) -> str | None:
        """DBと同じ63bitの非負整数だけを受け付ける."""
        if value is not None and int(value) >= 1 << 63:
            msg = "本文ハッシュが範囲外です。"
            raise ValueError(msg)
        return value


class ImportMatchRequest(BaseModel):
    """本文やグラフを一切含まない、上限付きの照合要求."""

    model_config = ConfigDict(extra="forbid")
    files: list[ImportFileMetadata] = Field(max_length=MAX_MATCH_FILES)

    @field_validator("files")
    @classmethod
    def unique_indices(
        cls,
        values: list[ImportFileMetadata],
    ) -> list[ImportFileMetadata]:
        """応答と元ファイルの対応を曖昧にしない."""
        if len({item.index for item in values}) != len(values):
            msg = "ファイルの番号が重複しています。"
            raise ValueError(msg)
        return values


class ImportFileMatch(BaseModel):
    """照合時点の状態。変更なしの省略はブラウザの最適化だけに使う."""

    index: int
    status: MatchStatus
    resource_id: UUID | None = None


def _matchable_files(files: list[ImportFileMetadata]) -> list[ImportFileMetadata]:
    titles = Counter(item.title for item in files)
    return [
        item
        for item in files
        if item.title
        and titles[item.title] == 1
        and item.txt_hash is not None
        and item.size <= DEFAULT_RESOURCE_UPLOAD_LIMITS.max_file_bytes
    ]


async def match_imports(
    owner: str,
    files: list[ImportFileMetadata],
) -> list[ImportFileMatch]:
    """Namespaceの復元・本文解析・DB更新をせず、最大二回のクエリで照合する."""
    results = {
        item.index: ImportFileMatch(index=item.index, status=MatchStatus.UNKNOWN)
        for item in files
    }
    valid = _matchable_files(files)
    if not valid:
        return list(results.values())
    rows, _ = await adb.cypher_query(
        """UNWIND $files AS file
        OPTIONAL MATCH (r:Resource {title:file.title})
        WHERE r.resource_key=$owner + ':' + file.title
           OR EXISTS { MATCH (r)-[:PARENT*0..100]->()-[:OWNED]->(:User {uid:$owner}) }
        OPTIONAL MATCH location=(r)-[:PARENT*0..100]->()-[:OWNED]->(:User {uid:$owner})
        OPTIONAL MATCH (r)-[:STATS]->(stats:ResourceStatsCache)
        RETURN file.index, r.uid, toString(r.txt_hash),
            CASE WHEN location IS NULL THEN null
                 ELSE reverse([n IN nodes(location)[1..-1] | n.name]) END,
            stats.n_sentence
        """,
        {
            "owner": owner,
            "files": [{"index": item.index, "title": item.title} for item in valid],
        },
    )
    candidates = defaultdict(list)
    for index, uid, text_hash, folder, sentence_count in rows:
        if uid is not None:
            candidates[index].append((uid, text_hash, folder, sentence_count))
    check_structure = []
    for item in valid:
        matches = candidates[item.index]
        if not matches:
            results[item.index].status = MatchStatus.NEW
            continue
        if len(matches) != 1:
            continue
        uid, text_hash, folder, sentence_count = matches[0]
        result = results[item.index]
        result.resource_id = UUID(uid)
        if (
            text_hash != item.txt_hash
            or folder != item.path[:-1]
            or sentence_count is None
        ):
            result.status = MatchStatus.CHANGED
        elif sentence_count == 0:
            result.status = MatchStatus.UNCHANGED
        else:
            check_structure.append({
                "index": item.index,
                "uid": uid,
                "headings": item.heading_count,
            })
    await _check_structure(check_structure, results)
    return list(results.values())


async def _check_structure(
    files: list[dict],
    results: dict[int, ImportFileMatch],
) -> None:
    if files:
        rows, _ = await adb.cypher_query(
            """UNWIND $files AS file
            MATCH (r:Resource {uid:file.uid})
            OPTIONAL MATCH (r)-[:BELOW|SIBLING*1..]->(h:Head)
            WITH file,r,count(DISTINCT h) AS headings
            RETURN file.index, EXISTS { MATCH (r)-[:BELOW]->() }
                AND headings=file.headings
            """,
            {"files": files},
        )
        for index, complete in rows:
            results[index].status = (
                MatchStatus.UNCHANGED if complete else MatchStatus.CHANGED
            )
