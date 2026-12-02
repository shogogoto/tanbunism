"""エディタやHTTPから共有するTanbun言語機能."""

from .analysis import DocumentAnalysis, ParseStatistics, analyze, diagnose
from .completion import CompletionResult, complete_metadata, complete_terms
from .definition import (
    DefinitionLocation,
    SourceDocument,
    find_definition,
    find_definitions,
)
from .embedding import (
    EmbeddingCompletion,
    EmbeddingEdit,
    EmbeddingPreviewRow,
    TermDictionary,
    build_term_dictionary,
    complete_embeddings,
    preview_document_embeddings,
)
from .references import (
    ReferenceGroup,
    ReferenceKind,
    ReferenceLocation,
    find_references,
    group_references,
)
from .relation_reversal import RelationReversal, reverse_relations
from .rename import RenameEdit, RenameError, RenameTarget, prepare_rename, rename_term
from .symbols import TermSymbol, extract_term_symbols

__all__ = [
    "CompletionResult",
    "DefinitionLocation",
    "DocumentAnalysis",
    "EmbeddingCompletion",
    "EmbeddingEdit",
    "EmbeddingPreviewRow",
    "ParseStatistics",
    "ReferenceGroup",
    "ReferenceKind",
    "ReferenceLocation",
    "RelationReversal",
    "RenameEdit",
    "RenameError",
    "RenameTarget",
    "SourceDocument",
    "TermDictionary",
    "TermSymbol",
    "analyze",
    "build_term_dictionary",
    "complete_embeddings",
    "complete_metadata",
    "complete_terms",
    "diagnose",
    "extract_term_symbols",
    "find_definition",
    "find_definitions",
    "find_references",
    "group_references",
    "prepare_rename",
    "preview_document_embeddings",
    "rename_term",
    "reverse_relations",
]
