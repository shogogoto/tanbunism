"""ArticleのID制約と所有者インデックス."""

from neomodel import AsyncStructuredNode, StringProperty, UniqueIdProperty


class LArticle(AsyncStructuredNode):
    """既存Resourceとは独立した、本人専用の下書き."""

    __label__ = "Article"
    uid = UniqueIdProperty()
    owner_id = StringProperty(required=True, index=True)
