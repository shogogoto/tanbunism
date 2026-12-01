"""切り抜きのID制約と所有者検索用index."""

from neomodel import AsyncStructuredNode, StringProperty, UniqueIdProperty


class LClipping(AsyncStructuredNode):
    """切り抜き。ResourceやArticleとは独立した本人の成果物."""

    __label__ = "Clipping"
    uid = UniqueIdProperty()
    owner_id = StringProperty(required=True, index=True)
