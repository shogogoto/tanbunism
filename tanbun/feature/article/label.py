"""ArticleのID制約と所有者インデックス."""

from neomodel import AsyncStructuredNode, StringProperty, UniqueIdProperty


class LArticle(AsyncStructuredNode):
    """既存Resourceとは独立した、下書きと任意の公開版を持つ記事."""

    __label__ = "Article"
    uid = UniqueIdProperty()
    owner_id = StringProperty(required=True, index=True)
