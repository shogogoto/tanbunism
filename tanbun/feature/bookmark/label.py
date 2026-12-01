"""栞の検索用index・識別子制約。読み書きの実装はrepoに集約する."""

from neomodel import AsyncStructuredNode, StringProperty, UniqueIdProperty


class LBookmark(AsyncStructuredNode):
    """本人の栞を所有者キーで検索する."""

    __label__ = "Bookmark"
    uid = UniqueIdProperty()
    owner_id = StringProperty(required=True, index=True)


class LBookmarkFolder(AsyncStructuredNode):
    """栞専用の階層フォルダ。ResourceのFolderとは別物."""

    __label__ = "BookmarkFolder"
    uid = UniqueIdProperty()
    owner_id = StringProperty(required=True, index=True)
